from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from typing import Any, Callable, Protocol


class CommandResult(Protocol):
    returncode: int
    stdout: str
    stderr: str


class BrevCommandError(RuntimeError):
    """Raised when the Brev CLI fails or returns malformed output."""


@dataclass
class BrevClient:
    binary: str = "brev"
    runner: Callable[[list[str]], CommandResult] | None = None

    def list_instances(self) -> list[dict[str, Any]]:
        try:
            payload = self._run_json_payload(["ls", "--json"])
        except BrevCommandError as exc:
            if "unknown flag: --json" not in str(exc):
                raise
            return self._parse_ls_table(self._run(["ls"]).stdout)
        if isinstance(payload, dict) and "workspaces" in payload:
            payload = payload["workspaces"]
        return self._expect_json_array(payload)

    def search_cpu(self) -> list[dict[str, Any]]:
        return self._run_json(["search", "cpu", "--json"])

    def create_instance(
        self,
        *,
        name: str,
        instance_type: str,
        timeout_seconds: int,
    ) -> str:
        del timeout_seconds
        result = self._run(["create", name, "--cpu", instance_type])
        return result.stdout.strip()

    def delete_instance(self, name: str) -> str:
        result = self._run(["delete", name])
        return result.stdout.strip()

    def active_org(self) -> str:
        result = self._run(["org", "ls"])
        for line in result.stdout.splitlines():
            stripped = line.strip()
            if stripped.startswith("* "):
                parts = stripped[2:].split()
                if parts:
                    return parts[0]
        raise BrevCommandError("could not determine active Brev org from 'brev org ls'")

    def exec_instances(
        self,
        names: list[str],
        command: str,
        *,
        host: bool = False,
    ) -> str:
        del host
        outputs: list[str] = []
        for name in names:
            outputs.append(self.exec_instance(name, command))
        return "\n".join(outputs)

    def exec_instance(
        self,
        name: str,
        command: str,
        *,
        host: bool = False,
    ) -> str:
        del host
        argv = ["ssh", "-F", str(Path.home() / ".brev" / "ssh_config"), name, command]
        if self.runner is not None:
            result = self.runner(argv)
        else:
            result = subprocess.run(
                argv,
                capture_output=True,
                check=False,
                text=True,
            )
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "no output"
            raise BrevCommandError(f"ssh command failed: ssh {name}: {detail}")
        return result.stdout.strip()

    def copy_to_instance(
        self,
        local_path: str | Path,
        instance_name: str,
        remote_path: str,
    ) -> str:
        result = self._run(
            ["copy", str(local_path), f"{instance_name}:{remote_path}"]
        )
        return result.stdout.strip()

    def copy_from_instance(
        self,
        instance_name: str,
        remote_path: str,
        local_path: str | Path,
    ) -> str:
        result = self._run(
            ["copy", f"{instance_name}:{remote_path}", str(local_path)]
        )
        return result.stdout.strip()

    def _run_json(self, args: list[str]) -> list[dict[str, Any]]:
        return self._expect_json_array(self._run_json_payload(args))

    def _run_json_payload(self, args: list[str]) -> Any:
        result = self._run(args)
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise BrevCommandError(f"invalid JSON from brev: {exc}") from exc

    def _expect_json_array(self, payload: Any) -> list[dict[str, Any]]:
        if not isinstance(payload, list):
            raise BrevCommandError("expected brev to return a JSON array")
        if not all(isinstance(item, dict) for item in payload):
            raise BrevCommandError("expected brev JSON array entries to be objects")
        return payload

    def _parse_ls_table(self, output: str) -> list[dict[str, Any]]:
        instances: list[dict[str, Any]] = []
        seen_header = False
        for line in output.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("NAME ") and " STATUS " in stripped:
                seen_header = True
                continue
            if not seen_header:
                continue
            parts = stripped.split()
            if len(parts) < 5:
                continue
            instances.append(
                {
                    "name": parts[0],
                    "status": parts[1],
                    "build": parts[2],
                    "shell": parts[3],
                    "id": parts[4],
                    "machine": " ".join(parts[5:]),
                }
            )
        return instances

    def _run(self, args: list[str]) -> CommandResult:
        argv = [self.binary, *args]
        if self.runner is None:
            try:
                result = subprocess.run(
                    argv,
                    capture_output=True,
                    check=False,
                    text=True,
                )
            except FileNotFoundError as exc:
                raise BrevCommandError(f"brev binary not found: {self.binary}") from exc
        else:
            result = self.runner(argv)

        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "no output"
            raise BrevCommandError(f"brev command failed: {' '.join(argv)}: {detail}")
        return result
