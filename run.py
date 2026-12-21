#!/usr/bin/env python3
"""Start MeetingSync with one command: python run.py

1. Creates backend/.venv and installs the locked backend dependencies (only when missing or changed).
2. Installs frontend dependencies and builds the React app (only when missing or changed).
3. Starts FastAPI, which serves both the API and the built UI, at http://localhost:8080.

Uses only the Python standard library, so it runs before anything is installed. Works on Windows, macOS
and Linux. Press Ctrl+C to stop.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VENV = BACKEND / ".venv"
DIST = FRONTEND / "dist"
MIN_PYTHON = (3, 12)
MIN_NODE_MAJOR = 18
IS_WINDOWS = os.name == "nt"


class StartupError(Exception):
    """A problem the user can fix. Printed without a traceback."""


def log(message: str) -> None:
    print(f"[meetingsync] {message}", flush=True)


def run(command: list[str], cwd: Path, what: str) -> None:
    try:
        result = subprocess.run(command, cwd=cwd)
    except OSError as exc:
        raise StartupError(f"Could not run {command[0]} while trying to {what}: {exc}") from exc
    if result.returncode != 0:
        raise StartupError(f"Failed to {what} (exit code {result.returncode}). See the output above.")


def digest(*paths: Path) -> str:
    """Hash file contents (directories recursively, in sorted order) to detect changes between runs."""
    sha = hashlib.sha256()
    for path in paths:
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            if file.exists():
                sha.update(str(file.relative_to(ROOT)).replace("\\", "/").encode())
                sha.update(file.read_bytes())
    return sha.hexdigest()


def up_to_date(stamp: Path, expected: str) -> bool:
    return stamp.is_file() and stamp.read_text().strip() == expected


# ---------------------------------------------------------------- backend


def check_python() -> None:
    if sys.version_info < MIN_PYTHON:
        found = ".".join(map(str, sys.version_info[:3]))
        raise StartupError(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required (found {found}). "
            "Install it from https://www.python.org/downloads/ and run this script with it."
        )


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def ensure_backend() -> Path:
    python = venv_python()
    if not python.exists():
        log(f"Creating virtual environment in {VENV.relative_to(ROOT)} ...")
        try:
            venv.EnvBuilder(with_pip=True, clear=VENV.exists()).create(VENV)
        except Exception as exc:  # noqa: BLE001 - surfaced as a readable message
            raise StartupError(
                f"Could not create a virtual environment: {exc}\n"
                "On Debian/Ubuntu install the venv module first: sudo apt install python3-venv"
            ) from exc

    requirements = BACKEND / "requirements.txt"
    stamp = VENV / ".requirements.sha256"
    expected = digest(requirements)
    if not up_to_date(stamp, expected) or not _imports_ok(python):
        log("Installing backend dependencies ...")
        run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(requirements)],
            BACKEND,
            "install backend dependencies",
        )
        stamp.write_text(expected)
    else:
        log("Backend dependencies are up to date.")
    return python


def _imports_ok(python: Path) -> bool:
    check = subprocess.run([str(python), "-c", "import fastapi, uvicorn, pydantic, tzdata"], capture_output=True)
    return check.returncode == 0


# ---------------------------------------------------------------- frontend

FRONTEND_INPUTS = (
    "src",
    "public",
    "index.html",
    "package.json",
    "package-lock.json",
    "vite.config.ts",
    "tailwind.config.js",
    "postcss.config.js",
    "tsconfig.json",
)


def find_npm() -> str:
    npm = shutil.which("npm")
    node = shutil.which("node")
    if not npm or not node:
        raise StartupError(
            f"Node.js {MIN_NODE_MAJOR}+ with npm is required to build the web UI. "
            "Install it from https://nodejs.org/ and run this script again."
        )
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    try:
        major = int(version.lstrip("v").split(".")[0])
    except ValueError:
        major = 0
    if major < MIN_NODE_MAJOR:
        raise StartupError(f"Node.js {MIN_NODE_MAJOR}+ is required (found {version or 'unknown'}).")
    return npm


def ensure_frontend() -> None:
    build_stamp = DIST / ".build-stamp"
    expected_build = digest(*(FRONTEND / name for name in FRONTEND_INPUTS))
    if (DIST / "index.html").is_file() and up_to_date(build_stamp, expected_build):
        log("Frontend build is up to date.")
        return

    npm = find_npm()
    install_stamp = FRONTEND / "node_modules" / ".install-stamp"
    expected_install = digest(FRONTEND / "package-lock.json")
    if not up_to_date(install_stamp, expected_install):
        log("Installing frontend dependencies (npm ci) ...")
        run([npm, "ci", "--no-audit", "--no-fund"], FRONTEND, "install frontend dependencies")
        install_stamp.write_text(expected_install)

    log("Building the web UI ...")
    run([npm, "run", "build"], FRONTEND, "build the web UI")
    build_stamp.write_text(expected_build)


# ---------------------------------------------------------------- server


def ensure_port_free(host: str, port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError as exc:
            raise StartupError(
                f"Port {port} is already in use ({exc.strerror}). Stop the other program "
                f"or choose another port: python run.py --port {port + 1}"
            ) from exc


def wait_until_healthy(process: subprocess.Popen, url: str, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise StartupError(
                f"The server exited during startup (exit code {process.returncode}). " "See the output above."
            )
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.5)
    raise StartupError(f"The server did not become healthy within {timeout:.0f} seconds.")


def stop(process: subprocess.Popen) -> None:
    """Ask the server to shut down gracefully, then force it if it doesn't stop."""
    if process.poll() is not None:
        return
    log("Shutting down ...")
    try:
        process.send_signal(signal.CTRL_BREAK_EVENT if IS_WINDOWS else signal.SIGINT)
        process.wait(timeout=10)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        process.kill()
        process.wait()


def serve(python: Path, host: str, port: int) -> int:
    ensure_port_free(host, port)
    env = {**os.environ, "FRONTEND_DIST": str(DIST)}
    command = [str(python), "-m", "uvicorn", "app.main:app", "--host", host, "--port", str(port)]
    # The server runs in its own process group or session, so a terminal Ctrl+C reaches only this script, which
    # then forwards exactly one graceful stop signal (CTRL_BREAK on Windows, SIGINT elsewhere).
    if IS_WINDOWS:
        process = subprocess.Popen(command, cwd=BACKEND, env=env, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        process = subprocess.Popen(command, cwd=BACKEND, env=env, start_new_session=True)
    try:
        wait_until_healthy(process, f"http://127.0.0.1:{port}/api/health")
        display_host = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
        log(f"MeetingSync is running at http://{display_host}:{port}  (API docs: /docs). Press Ctrl+C to stop.")
        # Poll rather than process.wait(): on Windows an untimed wait blocks in the OS and Ctrl+C would not be
        # delivered until the server exited on its own.
        while process.poll() is None:
            time.sleep(0.5)
        return process.returncode
    finally:
        stop(process)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and start MeetingSync.")
    parser.add_argument("--port", type=int, default=8080, help="port to serve on (default 8080)")
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default 127.0.0.1)")
    args = parser.parse_args()

    # Turn termination signals into a normal Ctrl+C path so the server is always cleaned up.
    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    if IS_WINDOWS:
        signal.signal(signal.SIGBREAK, interrupt)

    try:
        check_python()
        python = ensure_backend()
        ensure_frontend()
        return serve(python, args.host, args.port)
    except StartupError as exc:
        log(f"ERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        log("Stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
