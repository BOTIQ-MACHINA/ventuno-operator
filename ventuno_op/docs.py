"""Deterministic BM25 documentation index and CLI (`vq-docs`)."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from ventuno_op.config import default_docs_dir, resolve_docs_dirs

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_RST_ADORN_CHARS = frozenset("=-`:\.'\"~^_*+#")


def tokenize(text: str) -> list[str]:
    """Tokenize text deterministically for BM25 indexing and querying."""
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text.lower()):
        tokens.append(raw)
        if "_" in raw:
            for part in raw.split("_"):
                if part:
                    tokens.append(part)
    return tokens


@dataclass(frozen=True)
class DocChunk:
    """A heading-bounded section of a markdown documentation file."""

    doc_name: str
    path: Path
    heading: str
    start_line: int
    end_line: int
    text: str


@dataclass(frozen=True)
class DocSearchResult:
    """Ranked BM25 search hit with exact file and line range."""

    doc_name: str
    path: Path
    heading: str
    start_line: int
    end_line: int
    score: float
    snippet: str

    def to_dict(self) -> dict[str, object]:
        return {
            "doc_name": self.doc_name,
            "path": str(self.path),
            "heading": self.heading,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "score": round(self.score, 4),
            "snippet": self.snippet,
        }


def _chunk_markdown(doc_name: str, path: Path, content: str) -> list[DocChunk]:
    lines = content.splitlines()
    if not lines:
        return []

    chunks: list[DocChunk] = []
    current_heading = doc_name
    current_start = 1
    current_lines: list[str] = []

    for idx, line in enumerate(lines, start=1):
        match = _HEADING_RE.match(line)
        if match and current_lines:
            text = "\n".join(current_lines).strip()
            if text:
                chunks.append(
                    DocChunk(
                        doc_name=doc_name,
                        path=path,
                        heading=current_heading,
                        start_line=current_start,
                        end_line=idx - 1,
                        text=text,
                    )
                )
            current_heading = match.group(2).strip()
            current_start = idx
            current_lines = [line]
        else:
            if match and not current_lines:
                current_heading = match.group(2).strip()
                current_start = idx
            current_lines.append(line)

    if current_lines:
        text = "\n".join(current_lines).strip()
        if text:
            chunks.append(
                DocChunk(
                    doc_name=doc_name,
                    path=path,
                    heading=current_heading,
                    start_line=current_start,
                    end_line=len(lines),
                    text=text,
                )
            )
    return chunks


def _is_rst_adornment(line: str) -> str | None:
    stripped = line.strip()
    if len(stripped) < 2 or len(set(stripped)) != 1:
        return None
    ch = stripped[0]
    return ch if ch in _RST_ADORN_CHARS else None


def _chunk_rst(doc_name: str, path: Path, content: str) -> list[DocChunk]:
    lines = content.splitlines()
    if not lines:
        return []

    heading_starts: dict[int, str] = {}
    idx = 0
    while idx < len(lines) - 1:
        title = lines[idx].strip()
        underline = _is_rst_adornment(lines[idx + 1])
        if (
            title
            and underline is not None
            and _is_rst_adornment(lines[idx]) is None
            and not lines[idx].lstrip().startswith((".. ", "- ", "* ", "+ "))
            and len(lines[idx + 1].strip()) >= len(title)
        ):
            start_idx = idx
            if (
                idx > 0
                and _is_rst_adornment(lines[idx - 1]) == underline
                and len(lines[idx - 1].strip()) >= len(title)
            ):
                start_idx = idx - 1
            heading_starts[start_idx] = title
            idx += 2
            continue
        idx += 1

    chunks: list[DocChunk] = []
    current_heading = doc_name
    current_start = 1
    current_lines: list[str] = []

    for lineno, line in enumerate(lines, start=1):
        new_heading = heading_starts.get(lineno - 1)
        if new_heading and current_lines:
            text = "\n".join(current_lines).strip()
            if text:
                chunks.append(
                    DocChunk(
                        doc_name=doc_name,
                        path=path,
                        heading=current_heading,
                        start_line=current_start,
                        end_line=lineno - 1,
                        text=text,
                    )
                )
            current_heading = new_heading
            current_start = lineno
            current_lines = [line]
        else:
            if new_heading and not current_lines:
                current_heading = new_heading
                current_start = lineno
            current_lines.append(line)

    if current_lines:
        text = "\n".join(current_lines).strip()
        if text:
            chunks.append(
                DocChunk(
                    doc_name=doc_name,
                    path=path,
                    heading=current_heading,
                    start_line=current_start,
                    end_line=len(lines),
                    text=text,
                )
            )
    return chunks


def _make_snippet(text: str, query_tokens: set[str], max_chars: int = 240) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    best_line = lines[0] if lines else ""
    best_hits = -1
    for ln in lines:
        if ln.startswith("#") or _is_rst_adornment(ln) is not None:
            continue
        hits = sum(1 for tok in tokenize(ln) if tok in query_tokens)
        if hits > best_hits:
            best_hits = hits
            best_line = ln
    if len(best_line) > max_chars:
        return best_line[: max_chars - 3].rstrip() + "..."
    return best_line


class DocsIndex:
    """In-memory deterministic Okapi BM25 index over markdown documentation."""

    def __init__(self, docs_dirs: Sequence[Path | str], chunks: list[DocChunk]) -> None:
        self.docs_dirs: list[Path] = [Path(d).expanduser().resolve() for d in docs_dirs]
        self.chunks: list[DocChunk] = chunks
        self._doc_files: dict[str, Path] = {}
        for chunk in chunks:
            self._doc_files.setdefault(chunk.doc_name, chunk.path)

        # Precompute BM25 statistics deterministically.
        self._tf: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        df: Counter[str] = Counter()

        for chunk in chunks:
            # Weight headings slightly more by repeating heading tokens once.
            tokens = tokenize(chunk.heading) + tokenize(chunk.text)
            counts = Counter(tokens)
            self._tf.append(counts)
            self._doc_lens.append(len(tokens))
            for term in counts:
                df[term] += 1

        n_docs = len(chunks)
        self._avgdl = (sum(self._doc_lens) / n_docs) if n_docs > 0 else 0.0
        self._idf: dict[str, float] = {}
        for term, freq in df.items():
            # Standard Okapi BM25 IDF with non-negative floor.
            self._idf[term] = math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))

    @classmethod
    def from_dirs(cls, docs_dirs: Sequence[Path | str]) -> "DocsIndex":
        """Build a DocsIndex from an ordered list of documentation directories."""
        builtin_dir = default_docs_dir().resolve()
        resolved_dirs: list[Path] = []
        seen_dirs: set[Path] = set()
        for raw in docs_dirs:
            p = Path(raw).expanduser().resolve()
            if p not in seen_dirs:
                seen_dirs.add(p)
                resolved_dirs.append(p)

        chunks: list[DocChunk] = []
        seen_names: set[str] = set()
        for root in resolved_dirs:
            if not root.is_dir():
                continue
            doc_files = sorted(
                p
                for p in root.rglob("*")
                if p.is_file()
                and p.suffix.lower() in {".md", ".rst"}
                and not any(part.startswith(".") for part in p.relative_to(root).parts)
            )
            for doc_path in doc_files:
                # Skip internal build spec in the built-in docs folder.
                if root == builtin_dir and doc_path.name == "SPEC.md":
                    continue
                rel_name = doc_path.relative_to(root).as_posix()
                if rel_name in seen_names:
                    chunks = [c for c in chunks if c.doc_name != rel_name]
                seen_names.add(rel_name)
                content = doc_path.read_text(encoding="utf-8", errors="replace")
                if doc_path.suffix.lower() == ".rst":
                    chunks.extend(_chunk_rst(rel_name, doc_path, content))
                else:
                    chunks.extend(_chunk_markdown(rel_name, doc_path, content))

        return cls(resolved_dirs, chunks)

    def list_docs(self) -> list[tuple[str, int]]:
        """List indexed documentation files and their total line counts."""
        items: list[tuple[str, int]] = []
        for doc_name in sorted(self._doc_files):
            path = self._doc_files[doc_name]
            line_count = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
            items.append((doc_name, line_count))
        return items

    def search(
        self,
        query: str,
        limit: int = 5,
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> list[DocSearchResult]:
        """Rank documentation chunks against query using Okapi BM25."""
        query_tokens = tokenize(query)
        if not query_tokens or not self.chunks or limit <= 0:
            return []

        unique_q = set(query_tokens)
        scored: list[tuple[float, DocChunk]] = []

        for idx, chunk in enumerate(self.chunks):
            tf = self._tf[idx]
            dl = self._doc_lens[idx]
            if dl == 0:
                continue
            norm = 1.0 - b + b * (dl / self._avgdl) if self._avgdl > 0 else 1.0
            score = 0.0
            for term in query_tokens:
                freq = tf.get(term, 0)
                if freq == 0:
                    continue
                idf = self._idf.get(term, 0.0)
                score += idf * ((freq * (k1 + 1.0)) / (freq + k1 * norm))
            if score > 0.0:
                scored.append((score, chunk))

        scored.sort(key=lambda item: (-item[0], item[1].doc_name, item[1].start_line))
        results: list[DocSearchResult] = []
        for score, chunk in scored[:limit]:
            results.append(
                DocSearchResult(
                    doc_name=chunk.doc_name,
                    path=chunk.path,
                    heading=chunk.heading,
                    start_line=chunk.start_line,
                    end_line=chunk.end_line,
                    score=score,
                    snippet=_make_snippet(chunk.text, unique_q),
                )
            )
        return results

    def resolve_doc(self, file_ref: str) -> Path:
        """Resolve a doc filename or path safely within configured docs directories."""
        cleaned = file_ref.strip()
        if cleaned in self._doc_files:
            return self._doc_files[cleaned]

        # Match by basename if unique or first in order.
        for doc_name, path in sorted(self._doc_files.items()):
            if Path(doc_name).name == cleaned:
                return path

        candidate = Path(cleaned).expanduser()
        if candidate.is_absolute():
            resolved = candidate.resolve()
            for root in self.docs_dirs:
                try:
                    resolved.relative_to(root)
                    if resolved.is_file():
                        return resolved
                except ValueError:
                    continue

        raise FileNotFoundError(
            f"Documentation file {file_ref!r} not found in indexed docs directories."
        )

    def read(self, file_ref: str, start_line: int, end_line: int) -> str:
        """Read an inclusive 1-based line range from a documentation file."""
        if start_line < 1:
            raise ValueError(f"start_line must be >= 1, got {start_line}")
        if end_line < start_line:
            raise ValueError(
                f"end_line ({end_line}) must be >= start_line ({start_line})"
            )

        path = self.resolve_doc(file_ref)
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        if total == 0 or start_line > total:
            return ""
        clamped_end = min(end_line, total)
        rendered = [
            f"{lineno}: {lines[lineno - 1]}"
            for lineno in range(start_line, clamped_end + 1)
        ]
        return "\n".join(rendered)


def _resolve_cli_docs_dirs(cli_dirs: list[str] | None) -> list[Path]:
    return resolve_docs_dirs(extra_dirs=cli_dirs or ())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vq-docs",
        description="Deterministic BM25 search and surgical line-range reader for VENTUNO Q docs.",
    )
    parser.add_argument(
        "--docs-dir",
        action="append",
        default=[],
        help="Additional markdown documentation directory (repeatable).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    search_p = sub.add_parser("search", help="Search docs with BM25 ranking.")
    search_p.add_argument("query", help="Search query string.")
    search_p.add_argument(
        "--limit", type=int, default=5, help="Maximum results to return (default: 5)."
    )
    search_p.add_argument(
        "--json", action="store_true", help="Emit JSON results instead of plain text."
    )

    read_p = sub.add_parser("read", help="Read an exact 1-based line range from a doc.")
    read_p.add_argument("file", help="Doc name (e.g. app-lab-cli.md) or relative path.")
    read_p.add_argument("start", type=int, help="1-based start line.")
    read_p.add_argument("end", type=int, help="1-based inclusive end line.")

    sub.add_parser("list", help="List available documentation files.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    index = DocsIndex.from_dirs(_resolve_cli_docs_dirs(args.docs_dir))

    if args.subcommand == "list":
        for name, total_lines in index.list_docs():
            print(f"{name} ({total_lines} lines)")
        return 0

    if args.subcommand == "search":
        results = index.search(args.query, limit=args.limit)
        if args.json:
            print(json.dumps([r.to_dict() for r in results], indent=2))
            return 0
        if not results:
            print("No matching documentation sections found.")
            return 0
        for r in results:
            print(
                f"{r.doc_name}:{r.start_line}-{r.end_line} "
                f"[score={r.score:.3f}] {r.heading}"
            )
            if r.snippet:
                print(f"  {r.snippet}")
        return 0

    if args.subcommand == "read":
        try:
            text = index.read(args.file, args.start, args.end)
        except (FileNotFoundError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(text)
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
