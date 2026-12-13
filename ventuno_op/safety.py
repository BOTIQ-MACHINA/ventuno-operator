"""Read-only-first safety gate for destructive or state-altering bash commands."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class SafetyRule:
    """Single regex rule identifying a destructive or high-risk command pattern."""

    name: str
    pattern: re.Pattern[str]
    reason: str


@dataclass(frozen=True)
class SafetyDecision:
    """Result of assessing whether a command requires explicit user approval."""

    command: str
    requires_approval: bool
    reason: str = ""
    matched_rules: list[str] = field(default_factory=list)


ApprovalCallback = Callable[[str, str], bool]

# Prefix allowing a command to sit at the start of a line, after shell separators,
# or behind wrappers like sudo, env, timeout, or subshell quotes.
_CMD_POS = r"(?:^|[;&|(\n]\s*|[\"`']\s*)(?:(?:sudo|env|nohup|command|builtin|time)\s+|timeout\s+\S+\s+)*"

DESTRUCTIVE_RULES: tuple[SafetyRule, ...] = (
    SafetyRule(
        name="edl_or_flash",
        pattern=re.compile(
            _CMD_POS + r"(?:edl|qdl|fastboot|arduino-flasher-cli|flash(?:_image|\.sh)?)\b",
            re.IGNORECASE,
        ),
        reason="Flashing / EDL recovery operations can wipe or overwrite board storage.",
    ),
    SafetyRule(
        name="raw_dd",
        pattern=re.compile(_CMD_POS + r"dd\b(?=[^\n;|&]*\bof=)", re.IGNORECASE),
        reason="Raw block/file write with dd can overwrite partitions or disks.",
    ),
    SafetyRule(
        name="recursive_force_rm",
        pattern=re.compile(
            _CMD_POS
            + r"rm\b[^\n;|&]*(?:\s-[a-zA-Z]*[rR][a-zA-Z]*f|\s-[a-zA-Z]*f[a-zA-Z]*[rR]|\s--recursive\b[^\n;|&]*--force\b|\s--force\b[^\n;|&]*--recursive\b)",
        ),
        reason="Recursive forced deletion (rm -rf) permanently removes files.",
    ),
    SafetyRule(
        name="apt_purge_or_remove",
        pattern=re.compile(
            _CMD_POS
            + r"(?:apt|apt-get)\b[^\n;|&]*\b(?:purge|remove|autoremove)\b"
            + r"|"
            + _CMD_POS
            + r"dpkg\b[^\n;|&]*(?:\s--purge\b|\s-P\b|\s--remove\b|\s-r\b)",
        ),
        reason="Removing or purging system packages can break board dependencies.",
    ),
    SafetyRule(
        name="power_or_reboot",
        pattern=re.compile(
            _CMD_POS
            + r"(?:reboot|shutdown|poweroff|halt|telinit\s+[06]|init\s+[06]|systemctl\s+(?:reboot|poweroff|halt))\b",
        ),
        reason="Rebooting or powering off terminates active workloads and SSH sessions.",
    ),
    SafetyRule(
        name="filesystem_or_partition",
        pattern=re.compile(
            _CMD_POS + r"(?:mkfs(?:\.[a-z0-9]+)?|wipefs|fdisk|parted|sfdisk|gdisk)\b",
        ),
        reason="Filesystem formatting or partitioning destroys existing disk data.",
    ),
    SafetyRule(
        name="block_device_redirect",
        pattern=re.compile(
            r">{1,2}\s*/dev/(?:mmcblk\S*|nvme\S*|sd[a-z]\S*|vd[a-z]\S*|loop\S*)"
        ),
        reason="Redirecting output directly to a block device overwrites raw storage.",
    ),
    SafetyRule(
        name="app_or_model_delete",
        pattern=re.compile(
            _CMD_POS
            + r"arduino-app-cli\b[^\n;|&]*\b(?:model\s+delete|app\s+delete)\b",
        ),
        reason="Deleting installed App Lab models or applications modifies persistent state.",
    ),
)


def assess_command(command: str) -> SafetyDecision:
    """Evaluate a bash command and flag destructive or high-risk operations."""
    matched_rules: list[str] = []
    reasons: list[str] = []

    for rule in DESTRUCTIVE_RULES:
        if rule.pattern.search(command):
            matched_rules.append(rule.name)
            reasons.append(rule.reason)

    if not matched_rules:
        return SafetyDecision(command=command, requires_approval=False)

    return SafetyDecision(
        command=command,
        requires_approval=True,
        reason=" ".join(reasons),
        matched_rules=matched_rules,
    )


def request_approval(
    command: str,
    approval_cb: ApprovalCallback | None,
) -> tuple[SafetyDecision, bool]:
    """Check safety rules and invoke approval_cb if needed.

    Returns (decision, approved). When no approval_cb is provided and approval
    is required, this defaults to False (fail-safe deny).
    """
    decision = assess_command(command)
    if not decision.requires_approval:
        return decision, True
    if approval_cb is None:
        return decision, False
    return decision, bool(approval_cb(command, decision.reason))
