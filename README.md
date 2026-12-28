# Subject Agent

PhD-level AI colleagues you can chat or talk with, and send into a Microsoft Teams meeting by pasting its link.

Needs Windows 10 or 11 with Microsoft Edge. No Docker.

1. Download: green **Code** button on GitHub, then **Download ZIP**, and unzip it.
2. Double-click `setup.bat` once. It installs what is needed, asks for your Claude token and adds a desktop icon.
3. From then on, double-click **Subject Agent** on the desktop. Keep its window open (minimised) while you use the app.

- Claude: `CLAUDE_CODE_OAUTH_TOKEN` in `.env`. A subscription token is for your own use.
- Hearing: Whisper, on this PC. Voice: Microsoft Edge neural voices, with the built-in Windows voice as backup.
- Meetings: the agent joins as a guest named "<name> (AI)" from a browser window on this PC. The meeting must allow guests
  (anonymous join) and someone may need to admit it. Tell people in the meeting that it is an AI that listens.
- Several agents in one meeting each answer only when their name is said.
- Agents are stored in `data/agents.json`, or in Postgres when `DATABASE_URL` is set. The app listens on this PC only.
