"""The desktop app: runs the server out of sight and shows it in its own window."""
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8600
URL = f"http://localhost:{PORT}"


def running() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1):
            return True
    except OSError:
        return False


def open_window() -> subprocess.Popen | None:
    """Edge without tabs or an address bar. Its own profile, so the process lasts as long as the window."""
    for base in (os.getenv("ProgramFiles(x86)"), os.getenv("ProgramFiles")):
        edge = Path(base or "") / "Microsoft/Edge/Application/msedge.exe"
        if edge.exists():
            profile = Path(os.environ["LOCALAPPDATA"]) / "SubjectAgent" / "window"
            return subprocess.Popen([str(edge), f"--app={URL}", f"--user-data-dir={profile}", "--window-size=1280,860",
                                     "--no-first-run", "--disable-background-mode", "--disable-background-timer-throttling",
                                     "--disable-features=IntensiveWakeUpThrottling"])
    webbrowser.open(URL)
    return None


def serve() -> None:
    import uvicorn

    from app import main

    seen = [time.monotonic()]

    @main.app.middleware("http")
    async def note_use(request, call_next):
        if request.url.path != "/health":
            seen[0] = time.monotonic()
        return await call_next(request)

    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=PORT))
    thread = threading.Thread(target=server.run)
    thread.start()
    restarted = os.environ.pop("SUBJECT_AGENT_RESTARTED", "")
    while not restarted and not running():
        if not thread.is_alive():
            return
        time.sleep(0.3)
    window = None if restarted else open_window()
    if window or restarted:
        if window:
            window.wait()
        # An open page asks for news every few seconds. Stay while one does, or while an agent is in a meeting.
        while time.monotonic() - seen[0] < 8 or any(not s.task.done() for s in list(main.sessions.values())):
            time.sleep(2)
        server.should_exit = True
    thread.join()


if __name__ == "__main__":
    if os.getenv("SUBJECT_AGENT_RESTARTED"):  # the old server is just closing: wait for it to free the port
        while running():
            time.sleep(0.3)
    if running():
        open_window()
    elif sys.stdout is None:
        # Started from the icon (pythonw). Run again with a hidden console, so helper programs open no windows.
        log = ROOT / "data" / "app.log"
        log.parent.mkdir(exist_ok=True)
        with log.open("w", encoding="utf-8") as out:
            subprocess.Popen([str(Path(sys.executable).with_name("python.exe")), "-m", "app.desktop"], cwd=ROOT,
                             stdout=out, stderr=out, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        serve()
