"""Tells a shared copy that a newer version is on GitHub, and installs it when the user agrees."""
import io
import json
import os
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
REPO = "MADHAVAN-ZIPNOW/subject_agent"
LATEST = f"https://raw.githubusercontent.com/{REPO}/main/version.json"
ARCHIVE = f"https://codeload.github.com/{REPO}/zip/refs/heads/main"
KEEP = {".env", "data", ".venv", ".git"}  # this PC's own settings and files are never replaced


def current() -> int:
    try:
        return json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return 0


def check() -> dict:
    """A git checkout is where the app is written, so it never offers to overwrite itself."""
    if (ROOT / ".git").exists():
        return {"available": False}
    try:
        latest = httpx.get(LATEST, timeout=10).raise_for_status().json()
        return {"available": latest["version"] > current(), "version": latest["version"], "notes": str(latest.get("notes", ""))[:300]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {"available": False}  # offline: ask again later


def apply() -> None:
    requirements = ROOT / "requirements.txt"
    before = requirements.read_bytes()
    archive = zipfile.ZipFile(io.BytesIO(httpx.get(ARCHIVE, timeout=60, follow_redirects=True).raise_for_status().content))
    if archive.testzip():
        raise ValueError("The download was damaged. Try again.")
    for item in archive.infolist():
        parts = Path(item.filename).parts[1:]  # without the "repository-branch" folder
        if item.is_dir() or not parts or parts[0] in KEEP or ".." in parts:
            continue
        target = ROOT.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read(item))
    if requirements.read_bytes() != before:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(requirements)], check=True)


def restart_soon() -> None:
    def restart():
        (ROOT / "data").mkdir(exist_ok=True)
        with (ROOT / "data" / "app.log").open("a", encoding="utf-8") as out:
            subprocess.Popen([str(Path(sys.executable).with_name("python.exe")), "-m", "app.desktop"], cwd=ROOT,
                             env={**os.environ, "SUBJECT_AGENT_RESTARTED": "1"}, stdout=out, stderr=out,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        os._exit(0)

    threading.Timer(1.0, restart).start()  # after this request has been answered
