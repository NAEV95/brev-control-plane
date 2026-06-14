from brev_control_plane.bootstrap import render_worker_bootstrap


def test_bootstrap_renderer_launches_worker_with_user_install_and_token_env_reference_only():
    script = render_worker_bootstrap(
        repo_url="https://example.invalid/org/repo.git",
        server_url="https://queue.example.invalid",
        token_env_name="QUEUE_TOKEN",
        worker_name="worker-001",
    )

    assert "git clone https://example.invalid/org/repo.git" in script
    assert '"$BOOTSTRAP_PYTHON" -m pip install --user --upgrade pip setuptools wheel' in script
    assert '"$BOOTSTRAP_PYTHON" -m pip install --user .' in script
    assert "python3 -m pip install -e" not in script
    assert "--server-url https://queue.example.invalid" in script
    assert "--token-env QUEUE_TOKEN" in script
    assert "--worker-id worker-001" in script
    assert "QUEUE_TOKEN" in script
    assert ': "${QUEUE_TOKEN:?required}"' in script
    assert "secret-token" not in script


def test_bootstrap_renderer_sources_remote_env_file_after_install_without_secret_values():
    secret_value = "secret-token"
    script = render_worker_bootstrap(
        repo_url="https://example.invalid/org/repo.git",
        server_url="https://queue.example.invalid",
        token_env_name="QUEUE_TOKEN",
        worker_name="worker-001",
        remote_env_file="/tmp/control-plane-worker.env",
    )

    assert "if [ ! -f /tmp/control-plane-worker.env ]; then" in script
    assert "set -a\nsource /tmp/control-plane-worker.env\nset +a" in script
    assert script.index('"$BOOTSTRAP_PYTHON" -m pip install --user .') < script.index(
        "source /tmp/control-plane-worker.env"
    )
    assert script.index("source /tmp/control-plane-worker.env") < script.index(
        ': "${QUEUE_TOKEN:?required}"'
    )
    assert "--token-env QUEUE_TOKEN" in script
    assert secret_value not in script


def test_bootstrap_renderer_uses_bootstrap_python_after_remote_env_path_changes():
    script = render_worker_bootstrap(
        repo_url="https://example.invalid/org/repo.git",
        server_url="https://queue.example.invalid",
        token_env_name="QUEUE_TOKEN",
        worker_name="worker-001",
        remote_env_file="/tmp/control-plane-worker.env",
    )

    assert 'BOOTSTRAP_PYTHON="$(command -v python3)"' in script
    assert '"$BOOTSTRAP_PYTHON" -m pip --version' in script
    assert '"$BOOTSTRAP_PYTHON" -m pip install --user .' in script
    assert "nohup \"$BOOTSTRAP_PYTHON\" -m brev_control_plane worker run" in script
    assert script.index('BOOTSTRAP_PYTHON="$(command -v python3)"') < script.index(
        "source /tmp/control-plane-worker.env"
    )
