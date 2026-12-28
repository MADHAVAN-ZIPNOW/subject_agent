"""The questions setup.bat asks: settings, the speech model and a desktop icon."""
import subprocess

import claude_agent_sdk

from app import brain

ENV = brain.ROOT / ".env"
CLAUDE = next((brain.Path(claude_agent_sdk.__file__).parent / "_bundled").glob("claude*.exe"), None)


def ask_token() -> str:
    print("\nThe agents need your own Claude token (needs a Claude Pro, Max, Team or Enterprise plan).")
    while True:
        token = input("Paste it here, or just press Enter to create one now: ").strip()
        if token.startswith("sk-ant-"):
            return token
        if token:
            print("That does not look like a Claude token. It starts with sk-ant-")
        elif CLAUDE:
            print("A browser opens. Sign in to Claude, then copy the token it shows and paste it below.")
            subprocess.run([str(CLAUDE), "setup-token"])


def shortcut() -> None:
    script = ("$d=[Environment]::GetFolderPath('Desktop');"
              "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(\"$d\\Subject Agent.lnk\");"
              "$s.TargetPath=$env:APP_RUN;$s.Arguments='-m app.desktop';$s.WorkingDirectory=$env:APP_DIR;"
              "$s.IconLocation=$env:APP_ICON;$s.Save()")
    env = {**brain.os.environ, "APP_RUN": str(brain.ROOT / ".venv" / "Scripts" / "pythonw.exe"),
           "APP_DIR": str(brain.ROOT), "APP_ICON": str(brain.ROOT / "static" / "app.ico")}
    subprocess.run(["powershell", "-NoProfile", "-Command", script], env=env, check=True)


def main() -> None:
    if ENV.exists():
        print("Keeping your existing settings (.env).")
    else:
        lines = [f"CLAUDE_CODE_OAUTH_TOKEN={ask_token()}"]
        print("\nTo see the same agents as your team, paste the database link they give you.")
        database = input("Database link, or just press Enter to keep your own agents: ").strip()
        if database:
            lines.append(f"DATABASE_URL={database}")
        ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\nDownloading the speech model (one time)...")
    brain.load_ears()
    shortcut()


if __name__ == "__main__":
    main()
