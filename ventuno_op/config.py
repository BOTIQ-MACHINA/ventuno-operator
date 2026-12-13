"""Configuration for ventuno-operator."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def default_docs_dir() -> Path:
    """Return the built-in public VENTUNO Q docs directory."""
    return _repo_root() / "docs"


def default_skills_dir() -> Path:
    """Return the built-in read-only micro-skills directory."""
    return _repo_root() / "skills"


def _coerce_paths(items: Iterable[str | Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[Path] = set()
    for item in items:
        p = Path(item).expanduser().resolve()
        if p not in seen:
            seen.add(p)
            result.append(p)
    return result


@dataclass
class OperatorConfig:
    """Runtime configuration for the Freehand operator loop."""

    base_url: str = field(
        default_factory=lambda: (
            os.environ.get("VENTUNO_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or "http://127.0.0.1:8080/v1"
        )
    )
    api_key: str = field(
        default_factory=lambda: (
            os.environ.get("VENTUNO_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or ""
        )
    )
    model: str = field(
        default_factory=lambda: os.environ.get("VENTUNO_MODEL") or "qwen4-35B-A3B"
    )
    target: str = "local"
    extra_skills_dirs: list[Path | str] = field(default_factory=list)
    extra_docs_dirs: list[Path | str] = field(default_factory=list)
    skills_dir: Path | None = None
    docs_dir: Path | None = None
    session_dir: Path | None = None
    max_turns: int = 24
    default_timeout_s: int = 60
    spill_line_limit: int = 120
    spill_head_lines: int = 40
    spill_tail_lines: int = 40
    temperature: float = 0.2
    max_tokens: int = 2048
    request_timeout_s: int = 120

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")
        self.extra_skills_dirs = _coerce_paths(self.extra_skills_dirs)
        self.extra_docs_dirs = _coerce_paths(self.extra_docs_dirs)
        if self.skills_dir is not None:
            self.skills_dir = Path(self.skills_dir).expanduser().resolve()
        if self.docs_dir is not None:
            self.docs_dir = Path(self.docs_dir).expanduser().resolve()
        if self.session_dir is not None:
            self.session_dir = Path(self.session_dir).expanduser().resolve()

    def resolved_docs_dirs(self) -> list[Path]:
        """Return ordered documentation directories (base first, then extras)."""
        base = self.docs_dir if self.docs_dir is not None else default_docs_dir().resolve()
        return _coerce_paths([base, *self.extra_docs_dirs])

    def resolved_skills_dirs(self) -> list[Path]:
        """Return ordered skills directories (base first, then extras)."""
        base = (
            self.skills_dir
            if self.skills_dir is not None
            else default_skills_dir().resolve()
        )
        return _coerce_paths([base, *self.extra_skills_dirs])
