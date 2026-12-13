"""Task-routed read-only micro-skill discovery and on-demand loader."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from ventuno_op.docs import tokenize


@dataclass(frozen=True)
class SkillMetadata:
    """Parsed metadata for a read-only micro-skill."""

    name: str
    description: str
    path: Path


def _strip_quotes(value: str) -> str:
    v = value.strip()
    if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
        return v[1:-1]
    return v


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse simple YAML-style frontmatter from a SKILL.md document."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text

    end_idx: int | None = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break

    if end_idx is None:
        return {}, text

    meta: dict[str, str] = {}
    current_key: str | None = None
    for raw_line in lines[1:end_idx]:
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        if raw_line[0] in (" ", "\t") and current_key is not None:
            meta[current_key] = (meta[current_key] + " " + raw_line.strip()).strip()
            continue
        if ":" in raw_line:
            key, val = raw_line.split(":", 1)
            k = key.strip()
            v = _strip_quotes(val)
            if v in (">", "|", ">-", "|-"):
                v = ""
            meta[k] = v
            current_key = k

    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return meta, body


def discover_skills(skills_dirs: Sequence[Path | str]) -> list[SkillMetadata]:
    """Discover micro-skills across configured directories.

    Later directories in `skills_dirs` override earlier ones on identical skill names.
    """
    by_name: dict[str, SkillMetadata] = {}
    for raw_dir in skills_dirs:
        root = Path(raw_dir).expanduser().resolve()
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            skill_file = entry / "SKILL.md"
            if not skill_file.is_file():
                continue
            content = skill_file.read_text(encoding="utf-8", errors="replace")
            meta, _ = parse_frontmatter(content)
            name = meta.get("name", "").strip() or entry.name
            description = meta.get("description", "").strip()
            by_name[name] = SkillMetadata(
                name=name,
                description=description,
                path=skill_file,
            )

    return [by_name[name] for name in sorted(by_name)]


def load_skill(skill: SkillMetadata) -> str:
    """Load the markdown body of a matched micro-skill on demand."""
    content = skill.path.read_text(encoding="utf-8", errors="replace")
    _, body = parse_frontmatter(content)
    return body.strip()


def route_skills(
    task: str,
    skills: Sequence[SkillMetadata],
    max_skills: int = 2,
) -> list[SkillMetadata]:
    """Select the top relevant micro-skills for a task using deterministic BM25 scoring."""
    query_tokens = tokenize(task)
    if not query_tokens or not skills or max_skills <= 0:
        return []

    task_lower = task.lower()
    skill_tokens: list[Counter[str]] = []
    skill_lens: list[int] = []
    df: Counter[str] = Counter()

    for skill in skills:
        # Weight skill name tokens 2x relative to description tokens.
        name_toks = tokenize(skill.name.replace("-", " ")) * 2
        desc_toks = tokenize(skill.description)
        combined = name_toks + desc_toks
        counts = Counter(combined)
        skill_tokens.append(counts)
        skill_lens.append(len(combined))
        for term in counts:
            df[term] += 1

    n_skills = len(skills)
    avgdl = (sum(skill_lens) / n_skills) if n_skills > 0 else 0.0
    idf: dict[str, float] = {
        term: math.log(1.0 + (n_skills - freq + 0.5) / (freq + 0.5))
        for term, freq in df.items()
    }

    k1 = 1.2
    b = 0.75
    scored: list[tuple[float, SkillMetadata]] = []
    for idx, skill in enumerate(skills):
        tf = skill_tokens[idx]
        dl = skill_lens[idx]
        if dl == 0:
            continue
        norm = 1.0 - b + b * (dl / avgdl) if avgdl > 0 else 1.0
        score = 0.0
        for term in query_tokens:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            score += idf.get(term, 0.0) * ((freq * (k1 + 1.0)) / (freq + k1 * norm))

        # Exact skill name mention gives an explicit routing boost.
        if skill.name.lower() in task_lower or skill.name.replace("-", " ").lower() in task_lower:
            score += 3.0

        if score > 0.0:
            scored.append((score, skill))

    scored.sort(key=lambda item: (-item[0], item[1].name))
    return [skill for _, skill in scored[:max_skills]]


def format_skill_catalog(skills: Sequence[SkillMetadata]) -> str:
    """Format a compact catalog listing available skills and descriptions."""
    if not skills:
        return "(none)"
    return "\n".join(f"- `{s.name}`: {s.description}" for s in skills)


def format_loaded_skills(skills: Sequence[SkillMetadata]) -> str:
    """Load and format matched micro-skills for prompt injection."""
    if not skills:
        return ""
    sections = []
    for skill in skills:
        body = load_skill(skill)
        sections.append(f"### Skill: {skill.name}\n{body}")
    return "\n\n".join(sections)
