import asyncio
import json
import os
import threading
import uuid
from urllib.parse import urlsplit
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import auth, brain, update as updater

# On a hosting service: chat only, behind Microsoft sign-in. Meetings need a browser on your own PC.
CLOUD = bool(os.getenv("RENDER") or os.getenv("CLOUD"))
if not CLOUD:
    from app.meeting import Session, check_link

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "data" / "agents.json"
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
STARTERS = [("Dr. Arya", "Physics", "en-US-AvaNeural"), ("Dr. Kavin", "Mathematics and algorithms", "en-IN-PrabhatNeural"),
            ("Dr. Meera", "Chemistry", "en-IN-NeerjaNeural")]

app = FastAPI(title="Subject Agent", docs_url=None, openapi_url=None)
sessions: dict = {}


@app.middleware("http")
async def guard(request: Request, call_next):
    """This app spends your Claude account: only your own pages (on this PC) or a signed-in, allowed person may call it."""
    origin, path = request.headers.get("origin"), request.url.path
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Cross-site request refused."}, 403)
    if not CLOUD and request.url.hostname not in LOCAL_HOSTS:
        return JSONResponse({"detail": "Local use only."}, 403)
    if CLOUD and not (path.startswith("/auth/") or path in ("/signin.html", "/signin.js", "/styles.css", "/health")):
        if not auth.user_of(request):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Please sign in."}, 401)
            return RedirectResponse("/signin.html", 302)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    return response


app.include_router(auth.router)


@app.get("/health")
def health():
    return {"status": "ok"}


class AgentIn(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    subject: str = Field(min_length=2, max_length=80)
    voice: str = "en-US-AndrewNeural"
    model: str = "claude-sonnet-5-6"
    notes: str = Field(default="", max_length=60_000)


class ChatIn(BaseModel):
    history: list[dict] = Field(min_length=1, max_length=60)


class JoinIn(BaseModel):
    agent_id: str
    link: str = Field(max_length=2000)
    only_when_named: bool = False
    speaker: str = Field("", max_length=40)


class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=3000)
    voice: str = "en-US-AndrewNeural"


_db = None
_db_lock = threading.Lock()


def database_url() -> str:
    """Postgres when this is set (kept across restarts and shared with the hosted copy), else a local file."""
    return os.getenv("DATABASE_URL", "").strip()


def query(sql: str, params: tuple = ()) -> list:
    """One connection is kept open: opening a new one for every request took seconds."""
    global _db
    import psycopg
    with _db_lock:
        for attempt in (1, 2):
            try:
                if _db is None:
                    _db = psycopg.connect(database_url(), connect_timeout=15, autocommit=True)
                    _db.execute("create table if not exists subject_agents (position serial, id text primary key, data jsonb not null)")
                cursor = _db.execute(sql, params)
                return cursor.fetchall() if cursor.description else []
            except psycopg.OperationalError:  # an idle connection gets closed by the server: open it again once
                if _db is not None:
                    _db.close()
                    _db = None
                if attempt == 2:
                    raise


def read() -> list[dict] | None:
    if database_url():
        return [row[0] for row in query("select data from subject_agents order by position")] or None
    return json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else None


def load() -> list[dict]:
    agents = read()
    if agents is None:
        agents = [{"id": uuid.uuid4().hex, "name": n, "subject": s, "voice": v, "model": "claude-sonnet-5-6", "notes": ""}
                  for n, s, v in STARTERS]
        for agent in agents:
            put(agent)
    return agents


def put(agent: dict):
    if database_url():
        from psycopg.types.json import Jsonb
        query("insert into subject_agents (id, data) values (%s, %s) on conflict (id) do update set data = excluded.data",
              (agent["id"], Jsonb(agent)))
        return
    agents = read() or []
    known = any(a["id"] == agent["id"] for a in agents)
    write_file([agent if a["id"] == agent["id"] else a for a in agents] if known else agents + [agent])


def remove(agent_id: str):
    if database_url():
        query("delete from subject_agents where id = %s", (agent_id,))
        return
    write_file([a for a in read() or [] if a["id"] != agent_id])


def write_file(agents: list[dict]):
    STORE.parent.mkdir(exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(agents, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def find(agent_id: str) -> dict:
    for agent in load():
        if agent["id"] == agent_id:
            return agent
    raise HTTPException(404, "Agent not found.")


def check(body: AgentIn) -> dict:
    if body.voice not in brain.VOICES or body.model not in brain.MODELS:
        raise HTTPException(400, "Unknown voice or model.")
    return body.model_dump()


@app.get("/api/state")
def state(request: Request):
    return {"user": auth.profile_of(request) if CLOUD else None, "agents": load(), "voices": brain.VOICES, "models": brain.MODELS, "meetings": not CLOUD}


@app.post("/api/agents")
def create(body: AgentIn):
    agent = {"id": uuid.uuid4().hex, **check(body)}
    put(agent)
    return agent


@app.put("/api/agents/{agent_id}")
def update(agent_id: str, body: AgentIn):
    find(agent_id)
    agent = {"id": agent_id, **check(body)}
    put(agent)
    return agent


@app.delete("/api/agents/{agent_id}")
def delete(agent_id: str):
    find(agent_id)
    remove(agent_id)
    return {}


@app.post("/api/agents/{agent_id}/chat")
async def chat(agent_id: str, body: ChatIn):
    try:
        return {"reply": await brain.think(find(agent_id), body.history)}
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, str(e)[:200] or "Claude did not answer in time.")


@app.post("/api/say")
async def say(body: SayIn):
    return Response(await brain.speak(body.text, body.voice), media_type="audio/mpeg")  # browsers sniff the real format (mp3 or wav)


@app.get("/api/update")
def update_check():
    return {"available": False} if CLOUD else updater.check()


@app.post("/api/update")
def update_apply():
    if CLOUD or not updater.check()["available"]:
        raise HTTPException(400, "There is no update to install.")
    if any(not s.task.done() for s in sessions.values()):
        raise HTTPException(409, "An agent is in a meeting. Press Leave meeting first, then update.")
    try:
        updater.apply()
    except Exception as e:  # noqa: BLE001 - shown in the update window
        raise HTTPException(500, f"Update failed: {str(e)[:200]}")
    updater.restart_soon()
    return {}


@app.get("/api/sessions")
def list_sessions():
    return [s.view() for s in sessions.values()]


@app.post("/api/sessions")
async def join(body: JoinIn):
    if CLOUD:
        raise HTTPException(400, "Meetings work only in the copy running on your own PC.")
    try:
        link = check_link(body.link)
    except ValueError as e:
        raise HTTPException(400, str(e))
    agent = find(body.agent_id)
    live = [s for s in sessions.values() if not s.task.done()]
    if any(s.agent["id"] == agent["id"] for s in live):
        raise HTTPException(409, f"{agent['name']} is already in a meeting.")
    if len(live) >= 4:
        raise HTTPException(409, "Four agents are already in meetings. Remove one first.")
    # Two agents in one meeting would answer each other for ever unless each waits for its name.
    others = [s for s in live if s.link == link]
    for other in others:
        other.only_when_named = True
    session = Session(uuid.uuid4().hex, agent, link, body.only_when_named or bool(others), speaker=body.speaker)
    sessions[session.id] = session
    return session.view()


@app.delete("/api/sessions/{sid}")
async def leave(sid: str):
    session = sessions.get(sid)
    if not session:
        raise HTTPException(404, "Not found.")
    if session.task.done():
        del sessions[sid]
    else:
        session.stop()
        if session.status == "in meeting":
            session.status = "leaving"  # shown at once, while it hangs up
        else:
            session.task.cancel()
            await asyncio.gather(session.task, return_exceptions=True)
            del sessions[sid]
    return {}


app.mount("/", StaticFiles(directory=ROOT / "static", html=True))
