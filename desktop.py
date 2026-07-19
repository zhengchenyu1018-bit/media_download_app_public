"""Desktop entry point: run the local server and show the UI in a native window.

Dev run:      python desktop.py
Packaged run: built by PyInstaller via desktop.spec (Mac .app / Windows .exe)
"""
from __future__ import annotations

import os
import shutil
import socket
import stat
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any


def bundle_dir() -> Path:
    """Directory holding bundled resources (static/, ffmpeg) in dev and frozen runs."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def resolve_ffmpeg_location() -> str:
    if shutil.which("ffmpeg"):
        return ""
    try:
        import imageio_ffmpeg

        path = imageio_ffmpeg.get_ffmpeg_exe()
        current_mode = os.stat(path).st_mode
        os.chmod(path, current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path
    except Exception:  # noqa: BLE001 - ffmpeg is optional for compatible-MP4 downloads
        return ""


def configure_environment() -> None:
    # Single-user desktop app: no invitation gate, save into the user's Downloads.
    os.environ["INVITE_CODE"] = ""
    os.environ.setdefault("DOWNLOAD_DIR", str(Path.home() / "Downloads" / "Video Downloads"))
    ffmpeg_location = resolve_ffmpeg_location()
    if ffmpeg_location:
        os.environ.setdefault("FFMPEG_LOCATION", ffmpeg_location)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_server(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("The local server did not start in time.")


def start_server() -> tuple[Any, int]:
    configure_environment()
    import app as backend

    # SimpleHTTPRequestHandler serves /static/* relative to the working directory.
    os.chdir(bundle_dir())
    backend.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), backend.AppHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    wait_for_server(port)
    return server, port


def main() -> None:
    server, port = start_server()
    import webview

    from app import APP_NAME

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.create_window(
        APP_NAME,
        f"http://127.0.0.1:{port}/",
        width=1100,
        height=820,
        min_size=(760, 560),
    )
    webview.start()
    server.shutdown()


if __name__ == "__main__":
    main()
