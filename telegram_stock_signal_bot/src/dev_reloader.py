from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path


def watched_files(project_dir: Path) -> list[Path]:
    files = [project_dir / "main.py", project_dir / "config.py", project_dir / ".env"]
    files.extend((project_dir / "src").rglob("*.py"))
    return sorted(path for path in files if path.is_file())


def file_snapshot(project_dir: Path) -> dict[Path, int]:
    return {path: path.stat().st_mtime_ns for path in watched_files(project_dir)}


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def run_bot_with_reload(project_dir: Path, interval: float = 0.75) -> int:
    """Run the Telegram bot and restart it whenever its source/config changes."""
    command = [sys.executable, str(project_dir / "main.py"), "bot"]
    snapshot = file_snapshot(project_dir)
    process: subprocess.Popen | None = None

    print("Auto-reload enabled. Watching Python source and .env files. Press Ctrl+C once to stop.")
    try:
        while True:
            if process is None:
                process = subprocess.Popen(command, cwd=project_dir)

            time.sleep(interval)
            current = file_snapshot(project_dir)
            if current == snapshot:
                continue

            changed = sorted(path.name for path in set(snapshot) | set(current) if snapshot.get(path) != current.get(path))
            print(f"Change detected ({', '.join(changed)}). Restarting bot...")
            snapshot = current
            _stop_process(process)
            process = None
    except KeyboardInterrupt:
        print("Stopping auto-reload and Telegram bot...")
        return 0
    finally:
        if process is not None:
            _stop_process(process)
