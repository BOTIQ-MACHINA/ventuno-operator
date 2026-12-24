"""Target transport for executing bash commands locally or over SSH."""

from __future__ import annotations

import os
import shlex
import subprocess
import time
from dataclasses import dataclass
from typing import Mapping
from urllib.parse import urlparse

# Shared control socket per (user, host, port); %C is ssh's own hash. Without it every
# command pays a full SSH handshake (~1.4 s on the VENTUNO Q bench vs ~0.2 s multiplexed).
DEFAULT_SSH_CONTROL_PATH = "~/.ssh/cm/%C"
DEFAULT_SSH_CONTROL_PERSIST_S = 600


@dataclass(frozen=True)
class SshTarget:
    """Parsed SSH target specification."""

    destination: str
    port: int | None = None


@dataclass
class CommandResult:
    """Outcome of executing a bash command on the target."""

    command: str
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_ms: int = 0

    @property
    def combined_output(self) -> str:
        """Return stdout and stderr combined cleanly."""
        if self.stdout and self.stderr:
            if self.stdout.endswith("\n"):
                return f"{self.stdout}{self.stderr}"
            return f"{self.stdout}\n{self.stderr}"
        return self.stdout or self.stderr


def parse_target(target: str) -> SshTarget | None:
    """Parse target string ('local' or 'ssh://[user@]host[:port]')."""
    raw = (target or "local").strip()
    if raw == "local":
        return None
    if not raw.startswith("ssh://"):
        raise ValueError(
            f"Unsupported target {target!r}; expected 'local' or 'ssh://user@host[:port]'"
        )
    parsed = urlparse(raw)
    if not parsed.hostname:
        raise ValueError(f"Invalid SSH target {target!r}: missing hostname")
    destination = f"{parsed.username}@{parsed.hostname}" if parsed.username else parsed.hostname
    return SshTarget(destination=destination, port=parsed.port)


class TargetRunner:
    """Executes bash commands on either the local machine or a remote SSH host."""

    def __init__(
        self,
        target: str = "local",
        *,
        default_timeout_s: int = 60,
        connect_timeout_s: int = 10,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        ssh_multiplex: bool = True,
        ssh_control_path: str = DEFAULT_SSH_CONTROL_PATH,
        ssh_control_persist_s: int = DEFAULT_SSH_CONTROL_PERSIST_S,
    ) -> None:
        self.target = target
        self.ssh_target = parse_target(target)
        self.default_timeout_s = default_timeout_s
        self.connect_timeout_s = connect_timeout_s
        self.cwd = cwd
        self.env = dict(env) if env is not None else None
        self.ssh_multiplex = ssh_multiplex
        self.ssh_control_path = os.path.expanduser(ssh_control_path)
        self.ssh_control_persist_s = ssh_control_persist_s

    @property
    def is_remote(self) -> bool:
        return self.ssh_target is not None

    def build_command(self, command: str) -> list[str]:
        """Build the subprocess argv list for local bash or remote SSH execution."""
        if self.ssh_target is None:
            return ["bash", "-c", command]

        argv = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={self.connect_timeout_s}",
        ]
        if self.ssh_multiplex:
            argv.extend(
                [
                    "-o",
                    "ControlMaster=auto",
                    "-o",
                    f"ControlPath={self.ssh_control_path}",
                    "-o",
                    f"ControlPersist={self.ssh_control_persist_s}",
                ]
            )
        if self.ssh_target.port is not None:
            argv.extend(["-p", str(self.ssh_target.port)])
        argv.append(self.ssh_target.destination)
        argv.append(f"bash -c {shlex.quote(command)}")
        return argv

    def _ensure_control_dir(self) -> None:
        """ssh does not create the ControlPath directory; make it before the first call."""
        if not self.ssh_multiplex or self.ssh_target is None:
            return
        parent = os.path.dirname(self.ssh_control_path)
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)

    def run(self, command: str, timeout_s: int | None = None) -> CommandResult:
        """Execute a bash command and capture exit code, stdout, and stderr."""
        effective_timeout = (
            self.default_timeout_s if timeout_s is None else max(1, int(timeout_s))
        )
        self._ensure_control_dir()
        argv = self.build_command(command)
        run_env: dict[str, str] | None = None
        if self.env is not None and not self.is_remote:
            run_env = os.environ.copy()
            run_env.update(self.env)

        started = time.monotonic()
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
                cwd=None if self.is_remote else self.cwd,
                env=run_env,
                encoding="utf-8",
                errors="replace",
            )
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return CommandResult(
                command=command,
                exit_code=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                timed_out=False,
                duration_ms=elapsed_ms,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            out = _decode_partial(exc.stdout)
            err = _decode_partial(exc.stderr)
            timeout_note = f"Command timed out after {effective_timeout}s."
            if err:
                err = err.rstrip("\n") + "\n" + timeout_note
            else:
                err = timeout_note
            return CommandResult(
                command=command,
                exit_code=124,
                stdout=out,
                stderr=err,
                timed_out=True,
                duration_ms=elapsed_ms,
            )


def _decode_partial(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value
