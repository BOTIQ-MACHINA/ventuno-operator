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


def default_ros2_docs_cache_dir() -> Path:
    """Return the XDG cache directory for optional upstream ROS 2 docs."""
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    cache_root = Path(xdg_cache).expanduser() if xdg_cache else Path.home() / ".cache"
    return (cache_root / "ventuno-operator" / "ros2-docs").resolve()


def env_docs_dirs() -> list[Path]:
    """Parse colon-separated documentation directories from VENTUNO_DOCS_DIRS."""
    raw = os.environ.get("VENTUNO_DOCS_DIRS", "")
    if not raw:
        return []
    entries = [entry.strip() for entry in raw.split(":") if entry.strip()]
    return _coerce_paths(entries)


def default_ros_concepts_dir() -> Path:
    """Return the pre-built ROS 2 + VENTUNO Q concepts sections directory (no Graphify)."""
    return (Path.home() / "ros-concepts-vault" / "sections").resolve()


def default_botiq_graph_vault_dir() -> Path:
    """Return the clean botiq-machina Obsidian knowledge vault directory (no Graphify)."""
    return (Path.home() / "botiq-machina" / "graph-vault").resolve()


def resolve_docs_dirs(
    base_dir: Path | str | None = None,
    extra_dirs: Iterable[str | Path] = (),
    *,
    include_env: bool = True,
    include_ros2_cache: bool = True,
    include_knowledge_vaults: bool = True,
) -> list[Path]:
    """Return ordered, deduplicated documentation directories."""
    base = (
        Path(base_dir).expanduser().resolve()
        if base_dir is not None
        else default_docs_dir().resolve()
    )
    candidates: list[Path | str] = [base]
    if include_ros2_cache:
        cache_dir = default_ros2_docs_cache_dir()
        if cache_dir.is_dir():
            candidates.append(cache_dir)
    if include_knowledge_vaults:
        for vault_dir in (default_ros_concepts_dir(), default_botiq_graph_vault_dir()):
            if vault_dir.is_dir():
                candidates.append(vault_dir)
    if include_env:
        candidates.extend(env_docs_dirs())
    candidates.extend(extra_dirs)
    return _coerce_paths(candidates)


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
    ane_spill_enabled: bool = field(
        default_factory=lambda: os.environ.get("VENTUNO_ANE_SPILL", "1").strip().lower()
        not in {"0", "false", "no", "off"}
    )
    ane_spill_url: str = field(
        default_factory=lambda: os.environ.get("VENTUNO_ANE_URL", "http://127.0.0.1:18100/v1")
    )
    ane_spill_model: str = field(
        default_factory=lambda: os.environ.get("VENTUNO_ANE_MODEL", "gemma4-e2b-ane")
    )
    ane_spill_min_bytes: int = 20_000
    ane_spill_timeout_s: int = 30
    ane_spill_max_input_chars: int = 48_000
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
        """Return ordered documentation directories (base, cached ROS 2 docs, VENTUNO_DOCS_DIRS, extras)."""
        return resolve_docs_dirs(
            base_dir=self.docs_dir,
            extra_dirs=self.extra_docs_dirs,
        )

    def resolved_skills_dirs(self) -> list[Path]:
        """Return ordered skills directories (base first, then extras)."""
        base = (
            self.skills_dir
            if self.skills_dir is not None
            else default_skills_dir().resolve()
        )
        return _coerce_paths([base, *self.extra_skills_dirs])
