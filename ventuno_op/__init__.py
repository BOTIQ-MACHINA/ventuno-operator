"""ventuno-operator: Freehand-hybrid operator for the Arduino VENTUNO Q."""

from __future__ import annotations

from typing import Any

__all__ = [
    "ApprovalRequired",
    "Error",
    "FinalAnswer",
    "Meter",
    "OperatorConfig",
    "OperatorEvent",
    "ToolCall",
    "ToolOutput",
    "TranscriptEdited",
    "TurnStart",
    "run_stream",
]

__version__ = "0.1.0"


def __getattr__(name: str) -> Any:
    if name == "OperatorConfig":
        from ventuno_op.config import OperatorConfig

        return OperatorConfig
    if name in __all__:
        from ventuno_op import loop

        return getattr(loop, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
