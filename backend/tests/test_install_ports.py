from __future__ import annotations

import socket
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _port_functions() -> str:
    text = (ROOT / "install.sh").read_text(encoding="utf-8")
    start = text.index("port_free() {")
    end = text.index("\n}\n", text.index("choose_port() {")) + 3
    return text[start:end]


def _run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_choose_port_skips_busy_default():
    sock = socket.socket()
    while True:
        sock.bind(("0.0.0.0", 0))
        port = sock.getsockname()[1]
        probe = socket.socket()
        try:
            probe.bind(("0.0.0.0", port + 1))
            probe.close()
            break
        except OSError:
            probe.close()
            sock.close()
            sock = socket.socket()
    sock.listen(1)
    try:
        result = _run(
            _port_functions()
            + f'\nUSED_PORTS=""\nchoose_port "CinePick" WEB_PORT {port} 0\n'
            + 'printf "%s" "$CHOSEN_PORT"\n'
        )
    finally:
        sock.close()

    assert result.returncode == 0
    assert result.stdout.strip() == str(port + 1)
    assert "занят" in result.stderr


def test_choose_port_refuses_explicit_busy_port():
    sock = socket.socket()
    sock.bind(("0.0.0.0", 0))
    sock.listen(1)
    port = sock.getsockname()[1]
    try:
        result = _run(
            _port_functions()
            + f'\nUSED_PORTS=""\nchoose_port "CinePick" WEB_PORT {port} 1\n'
        )
    finally:
        sock.close()

    assert result.returncode != 0
    assert "WEB_PORT=" in result.stderr


def test_choose_port_keeps_free_default():
    sock = socket.socket()
    sock.bind(("0.0.0.0", 0))
    port = sock.getsockname()[1]
    sock.close()

    result = _run(
        _port_functions()
        + f'\nUSED_PORTS=""\nchoose_port "CinePick" WEB_PORT {port} 0\n'
        + 'printf "%s" "$CHOSEN_PORT"\n'
    )

    assert result.returncode == 0
    assert result.stdout.strip() == str(port)
    assert "занят" not in result.stderr
