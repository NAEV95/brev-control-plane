from brev_control_plane.tunnel import (
    ReverseTunnelSpec,
    TunnelSupervisor,
    build_reverse_tunnel_command,
)


def test_reverse_tunnel_command_runs_foreground_with_keepalives():
    spec = ReverseTunnelSpec(
        instance_name="worker-001",
        remote_port=8774,
        local_host="127.0.0.1",
        local_port=8776,
        ssh_config="/tmp/brev_ssh_config",
    )

    command = build_reverse_tunnel_command(spec)

    assert command[:2] == ["ssh", "-F"]
    assert "/tmp/brev_ssh_config" in command
    assert "-f" not in command
    assert "-N" in command
    assert "-T" in command
    assert "-R" in command
    assert "8774:127.0.0.1:8776" in command
    assert "ExitOnForwardFailure=yes" in command
    assert "ServerAliveInterval=30" in command
    assert "ServerAliveCountMax=3" in command
    assert "BatchMode=yes" in command
    assert "ControlMaster=no" in command
    assert "ControlPath=none" in command
    assert "ControlPersist=no" in command
    assert command[-1] == "worker-001"


class FakeProcess:
    def __init__(self, returncode: int | None) -> None:
        self.returncode = returncode
        self.terminated = False

    def wait(self) -> int:
        if self.returncode is None:
            raise AssertionError("supervisor must not block on a healthy tunnel")
        return self.returncode

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True


def test_tunnel_supervisor_restarts_exited_processes_without_shell():
    commands: list[list[str]] = []
    sleeps: list[float] = []
    events: list[dict[str, object]] = []
    processes = [FakeProcess(255), FakeProcess(0)]

    spec = ReverseTunnelSpec(
        instance_name="worker-001",
        remote_port=8774,
        local_host="127.0.0.1",
        local_port=8776,
    )
    supervisor = TunnelSupervisor(
        specs=[spec],
        popen=lambda command: commands.append(command) or processes.pop(0),
        sleep=sleeps.append,
        emit=events.append,
        restart_delay_seconds=2.0,
        max_restart_delay_seconds=10.0,
    )

    supervisor.run_once()
    supervisor.run_once()

    assert len(commands) == 2
    assert commands[0][0] == "ssh"
    assert sleeps == [2.0, 2.0]
    assert [event["event"] for event in events] == [
        "fleet.tunnel.started",
        "fleet.tunnel.exited",
        "fleet.tunnel.restart_scheduled",
        "fleet.tunnel.started",
        "fleet.tunnel.exited",
        "fleet.tunnel.restart_scheduled",
    ]


def test_tunnel_supervisor_starts_all_specs_before_polling():
    commands: list[list[str]] = []
    events: list[dict[str, object]] = []

    specs = [
        ReverseTunnelSpec(
            instance_name="worker-001",
            remote_port=8774,
            local_host="127.0.0.1",
            local_port=8776,
        ),
        ReverseTunnelSpec(
            instance_name="worker-002",
            remote_port=8774,
            local_host="127.0.0.1",
            local_port=8776,
        ),
    ]
    supervisor = TunnelSupervisor(
        specs=specs,
        popen=lambda command: commands.append(command) or FakeProcess(None),
        emit=events.append,
    )

    supervisor.run_once()

    assert [command[-1] for command in commands] == ["worker-001", "worker-002"]
    assert [event["instance"] for event in events] == ["worker-001", "worker-002"]


def test_tunnel_supervisor_delays_restart_after_clean_exit():
    sleeps: list[float] = []
    events: list[dict[str, object]] = []

    spec = ReverseTunnelSpec(
        instance_name="worker-001",
        remote_port=8774,
        local_host="127.0.0.1",
        local_port=8776,
    )
    supervisor = TunnelSupervisor(
        specs=[spec],
        popen=lambda command: FakeProcess(0),
        sleep=sleeps.append,
        emit=events.append,
        restart_delay_seconds=2.0,
        max_restart_delay_seconds=10.0,
    )

    supervisor.run_once()

    assert sleeps == [2.0]
    assert [event["event"] for event in events] == [
        "fleet.tunnel.started",
        "fleet.tunnel.exited",
        "fleet.tunnel.restart_scheduled",
    ]


def test_tunnel_supervisor_run_forever_sleeps_between_healthy_polls():
    commands: list[list[str]] = []
    sleeps: list[float] = []

    spec = ReverseTunnelSpec(
        instance_name="worker-001",
        remote_port=8774,
        local_host="127.0.0.1",
        local_port=8776,
    )
    supervisor = TunnelSupervisor(
        specs=[spec],
        popen=lambda command: commands.append(command) or FakeProcess(None),
        sleep=sleeps.append,
        poll_interval_seconds=0.25,
    )

    supervisor.run_forever(max_iterations=3)

    assert len(commands) == 1
    assert sleeps == [0.25, 0.25, 0.25]
