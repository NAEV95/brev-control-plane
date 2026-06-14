from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import subprocess
import time
from typing import Protocol


@dataclass(frozen=True)
class ReverseTunnelSpec:
    instance_name: str
    remote_port: int
    local_host: str
    local_port: int
    ssh_config: str | None = None
    ssh_binary: str = "ssh"
    server_alive_interval: int = 30
    server_alive_count_max: int = 3
    connect_timeout: int = 15
    extra_ssh_options: tuple[str, ...] = field(default_factory=tuple)


class TunnelProcess(Protocol):
    def wait(self) -> int: ...

    def poll(self) -> int | None: ...

    def terminate(self) -> None: ...


def build_reverse_tunnel_command(spec: ReverseTunnelSpec) -> list[str]:
    if spec.remote_port <= 0:
        raise ValueError("remote_port must be positive")
    if spec.local_port <= 0:
        raise ValueError("local_port must be positive")
    command = [spec.ssh_binary]
    if spec.ssh_config is not None:
        command.extend(["-F", spec.ssh_config])
    command.extend(
        [
            "-N",
            "-T",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            f"ServerAliveInterval={spec.server_alive_interval}",
            "-o",
            f"ServerAliveCountMax={spec.server_alive_count_max}",
            "-o",
            f"ConnectTimeout={spec.connect_timeout}",
            "-o",
            "BatchMode=yes",
            "-o",
            "ControlMaster=no",
            "-o",
            "ControlPath=none",
            "-o",
            "ControlPersist=no",
        ]
    )
    for option in spec.extra_ssh_options:
        command.extend(["-o", option])
    command.extend(
        [
            "-R",
            f"{spec.remote_port}:{spec.local_host}:{spec.local_port}",
            spec.instance_name,
        ]
    )
    return command


class TunnelSupervisor:
    def __init__(
        self,
        *,
        specs: list[ReverseTunnelSpec],
        popen: Callable[[list[str]], TunnelProcess] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        emit: Callable[[dict[str, object]], None] | None = None,
        restart_delay_seconds: float = 2.0,
        max_restart_delay_seconds: float = 60.0,
        poll_interval_seconds: float = 1.0,
    ) -> None:
        if not specs:
            raise ValueError("at least one tunnel spec is required")
        if restart_delay_seconds < 0:
            raise ValueError("restart_delay_seconds must be non-negative")
        if poll_interval_seconds < 0:
            raise ValueError("poll_interval_seconds must be non-negative")
        if max_restart_delay_seconds < restart_delay_seconds:
            raise ValueError(
                "max_restart_delay_seconds must be >= restart_delay_seconds"
            )
        self.specs = specs
        self.popen = popen or (lambda command: subprocess.Popen(command))
        self.sleep = sleep
        self.emit = emit or (lambda event: None)
        self.restart_delay_seconds = restart_delay_seconds
        self.max_restart_delay_seconds = max_restart_delay_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self._restart_delays = {
            spec.instance_name: restart_delay_seconds for spec in specs
        }
        self._processes: dict[str, TunnelProcess] = {}

    def run_once(self) -> bool:
        exited = False
        for spec in self.specs:
            if spec.instance_name in self._processes:
                continue
            command = build_reverse_tunnel_command(spec)
            self.emit({"event": "fleet.tunnel.started", "instance": spec.instance_name})
            self._processes[spec.instance_name] = self.popen(command)

        for spec in self.specs:
            process = self._processes.get(spec.instance_name)
            if process is None:
                continue
            returncode = process.poll()
            if returncode is None:
                continue
            exited = True
            self.emit(
                {
                    "event": "fleet.tunnel.exited",
                    "instance": spec.instance_name,
                    "returncode": returncode,
                }
            )
            del self._processes[spec.instance_name]
            delay = (
                self._restart_delays[spec.instance_name]
                if returncode != 0
                else self.restart_delay_seconds
            )
            self.emit(
                {
                    "event": "fleet.tunnel.restart_scheduled",
                    "instance": spec.instance_name,
                    "delay_seconds": delay,
                    "returncode": returncode,
                }
            )
            if delay > 0:
                self.sleep(delay)
            if returncode != 0:
                self._restart_delays[spec.instance_name] = min(
                    self.max_restart_delay_seconds,
                    max(self.restart_delay_seconds, delay * 2),
                )
            else:
                self._restart_delays[spec.instance_name] = self.restart_delay_seconds
        return exited

    def run_forever(self, *, max_iterations: int | None = None) -> None:
        iterations = 0
        while max_iterations is None or iterations < max_iterations:
            exited = self.run_once()
            iterations += 1
            if not exited and self.poll_interval_seconds > 0:
                self.sleep(self.poll_interval_seconds)
