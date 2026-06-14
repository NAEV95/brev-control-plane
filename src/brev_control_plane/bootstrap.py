from __future__ import annotations

import re
import shlex


def render_worker_bootstrap(
    *,
    repo_url: str,
    server_url: str,
    token_env_name: str,
    worker_name: str,
    remote_env_file: str | None = None,
    repo_dir: str = "$HOME/brev-control-plane",
    work_dir: str = "$HOME/brev-control-plane-work",
) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token_env_name):
        raise ValueError("token_env_name must be a shell environment variable name")
    token_ref = f"${{{token_env_name}:?required}}"
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        'BOOTSTRAP_PYTHON="$(command -v python3 || true)"',
    ]
    if remote_env_file is not None:
        remote_env_path = shlex.quote(remote_env_file)
        lines.extend(
            [
                f"if [ ! -f {remote_env_path} ]; then",
                '  echo "required remote env file not found" >&2',
                "  exit 1",
                "fi",
            ]
        )
    lines.extend(
        [
            (
                'if ! command -v git >/dev/null || [ -z "$BOOTSTRAP_PYTHON" ] '
                '|| ! "$BOOTSTRAP_PYTHON" -m pip --version >/dev/null 2>&1; then'
            ),
            "  sudo apt-get update",
            "  sudo apt-get install -y git python3 python3-pip",
            '  BOOTSTRAP_PYTHON="$(command -v python3)"',
            "fi",
            f"rm -rf {repo_dir}",
            f"git clone {shlex.quote(repo_url)} {repo_dir}",
            f"cd {repo_dir}",
            '"$BOOTSTRAP_PYTHON" -m pip install --user --upgrade pip setuptools wheel',
            '"$BOOTSTRAP_PYTHON" -m pip install --user .',
        ]
    )
    if remote_env_file is not None:
        lines.extend(
            [
                "set -a",
                f"source {remote_env_path}",
                "set +a",
            ]
        )
    lines.extend(
        [
            f': "{token_ref}"',
            "mkdir -p " + work_dir,
            'nohup "$BOOTSTRAP_PYTHON" -m brev_control_plane worker run '
            f"--server-url {shlex.quote(server_url)} "
            f"--token-env {shlex.quote(token_env_name)} "
            f"--worker-id {shlex.quote(worker_name)} "
            f"--work-dir {work_dir} "
            f"> {work_dir}/worker.log 2>&1 &",
            "",
        ]
    )
    return "\n".join(lines)
