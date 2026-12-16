from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
    result = _run(
        _port_functions()
        + '\nport_free() { [ "$1" != 65000 ]; }\n'
        + 'USED_PORTS=""\nchoose_port "CinePick" WEB_PORT 65000 0\n'
        + 'printf "%s" "$CHOSEN_PORT"\n'
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "65001"
    assert "занят" in result.stderr


def test_choose_port_refuses_explicit_busy_port():
    result = _run(
        _port_functions()
        + '\nport_free() { [ "$1" != 65000 ]; }\n'
        + 'USED_PORTS=""\nchoose_port "CinePick" WEB_PORT 65000 1\n'
    )

    assert result.returncode != 0
    assert "WEB_PORT=" in result.stderr


def test_choose_port_keeps_free_default():
    result = _run(
        _port_functions()
        + '\nport_free() { return 0; }\n'
        + 'USED_PORTS=""\nchoose_port "CinePick" WEB_PORT 65000 0\n'
        + 'printf "%s" "$CHOSEN_PORT"\n'
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "65000"
    assert "занят" not in result.stderr


def test_port_free_detects_busy_socket():
    sock = socket.socket()
    sock.bind(("0.0.0.0", 0))
    sock.listen(1)
    port = sock.getsockname()[1]
    try:
        result = _run(
            _port_functions()
            + f'\nif port_free {port}; then printf "usable"; else printf "busy"; fi\n'
        )
    finally:
        sock.close()

    assert result.returncode == 0
    assert result.stdout.strip() == "busy"


def test_update_checks_web_on_port_from_env(tmp_path):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Health)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        docker = bin_dir / "docker"
        docker.write_text(
            """#!/bin/sh
if [ "$1" = "compose" ]; then
  case " $* " in
    *" ps -q api "*) echo cid123 ;;
    *" exec -T "*) printf '<config><ApiKey>test-key-1234</ApiKey></config>\\n' ;;
  esac
  exit 0
fi
if [ "$1" = "inspect" ]; then echo healthy; exit 0; fi
exit 0
""",
            encoding="utf-8",
        )
        docker.chmod(0o755)
        work = tmp_path / "work"
        work.mkdir()
        shutil.copy2(ROOT / "install.sh", work / "install.sh")
        (work / ".env").write_text(
            f"""WEB_PORT={port}
SETUP_TOKEN=test-setup-token-1234
QBITTORRENT_PASSWORD=test-qbit-pass
PROWLARR_API_KEY=test-key-1234
RADARR_API_KEY=test-key-1234
SONARR_API_KEY=test-key-1234
""",
            encoding="utf-8",
        )
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
        env.pop("WEB_PORT", None)
        result = subprocess.run(
            ["sh", str(work / "install.sh"), "--update"],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()

    assert result.returncode == 0, result.stderr
    assert f"на порту {port}" in result.stdout
    assert f"Веб-интерфейс отвечает на порту {port}." in result.stdout
