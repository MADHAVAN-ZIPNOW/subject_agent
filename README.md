# Subject Agent

PhD-level AI colleagues you can chat or talk with, and send into a Microsoft Teams meeting by pasting its link.

Run: double-click `start.bat` (or `.venv\Scripts\python -m uvicorn app.main:app --port 8600`), then open http://localhost:8600.
First time: `python -m venv .venv` and `.venv\Scripts\pip install -r requirements.txt`. Needs Windows and Microsoft Edge.

- Claude: `CLAUDE_CODE_OAUTH_TOKEN` in `.env`. A subscription token is for your own use.
- Hearing: Whisper, on this PC. Voice: Microsoft Edge neural voices, with the built-in Windows voice as backup.
- Meetings: the agent joins as a guest named "<name> (AI)" from a browser window on this PC. The meeting must allow guests
  (anonymous join) and someone may need to admit it. Tell people in the meeting that it is an AI that listens.
- Several agents in one meeting each answer only when their name is said.
- Agents are stored in `data/agents.json`. The app listens on this PC only.
