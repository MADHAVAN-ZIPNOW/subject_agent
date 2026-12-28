# Subject Agent

PhD-level AI colleagues you can chat or talk with, and send into a Microsoft Teams meeting by pasting its link.

Needs Windows 10 or 11 with Microsoft Edge. No Docker.

1. Unzip `SubjectAgent.zip` (or GitHub: green **Code** button, **Download ZIP**) into a folder you will keep.
2. Double-click `setup.bat` once. It installs what is needed, asks for your Claude token and adds a desktop icon.
3. From then on, double-click **Subject Agent** on the desktop. It opens in its own window; closing the window closes the app
   (an agent already in a meeting stays until you remove it or the meeting ends). Problems are logged in `data/app.log`.

- Claude: `CLAUDE_CODE_OAUTH_TOKEN` in `.env`. A subscription token is for your own use.
- Hearing: Whisper, on this PC. Voice: Microsoft Edge neural voices, with the built-in Windows voice as backup.
- Meetings: the agent joins as a guest named "<name> - AI" from a browser window on this PC. The meeting must allow guests
  (anonymous join) and someone may need to admit it. Tell people in the meeting that it is an AI that listens.
- Several agents in one meeting each answer only when their name is said.
- Agents are stored in `data/agents.json`, or in Postgres when `DATABASE_URL` is set. The app listens on this PC only.

## Releasing an update
Raise `version` in `version.json`, write one line in `notes`, and push to `main`. Shared copies show "Update available"
when they open (and every 30 minutes); **Update now** downloads `main`, keeps `.env` and `data/`, and restarts the app.
A git checkout never shows the pop-up.
