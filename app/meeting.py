"""An agent joins a Teams meeting as a named guest in a browser on this PC, listens, and answers aloud."""
import asyncio
import base64
import contextlib
import json
import logging
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.async_api import async_playwright

from app import brain

log = logging.getLogger("meeting")
BRIDGE = Path(__file__).with_name("bridge.js")
HANGUP = '#hangup-button, [data-tid="hangup-main-call"], button[aria-label*="Leave" i]'
TEAMS_HOSTS = {"teams.microsoft.com", "teams.live.com", "teams.cloud.microsoft"}


def check_link(link: str) -> str:
    url = urlsplit(link.strip())
    if url.scheme != "https" or url.hostname not in TEAMS_HOSTS:
        raise ValueError("Paste the full Teams meeting link (it starts with https://teams.microsoft.com/).")
    return link.strip()


def named(text: str, name: str) -> bool:
    """Was the agent called? Speech recognition often bends names (Arya, Aria, area), so near matches count."""
    key = name.split()[-1].lower()
    return any(SequenceMatcher(None, word, key).ratio() >= 0.7 for word in re.findall(r"[a-z]+", text.lower()))


FOLLOW_UP = 30  # seconds after the agent speaks in which a question to "you" needs no name
ASKING = re.compile(r"\?|\b(you|your|tell|explain|what|why|how|when|where|which|who|can|could)\b", re.IGNORECASE)


def meant_for(text: str, name: str, seconds_since_agent_spoke: float) -> bool:
    """With "answer only when named" on: the name, or a question straight after the agent's own words."""
    return named(text, name) or (seconds_since_agent_spoke < FOLLOW_UP and bool(ASKING.search(text)))


def web_link(link: str) -> str:
    """Go straight to the web meeting screen, skipping the page that offers to open the desktop app."""
    url = urlsplit(link)
    if url.hostname not in TEAMS_HOSTS:
        return link
    query = dict(parse_qsl(url.query, keep_blank_values=True))
    short = re.fullmatch(r"/meet/(\d+)", url.path)
    if short and url.hostname != "teams.live.com" and query.get("p"):
        # The page Teams itself ends up on after two redirects; opening it directly halves the wait to join.
        anon = {"anon": "true", "lightExperience": "true"}
        meeting = f"https://{url.netloc}{url.path}?{urlencode({'p': query['p'], **anon})}"
        coords = json.dumps({"meetingUrl": meeting, "meetingCode": short[1], "passcode": query["p"]}, separators=(",", ":"))
        return f"https://{url.netloc}/light-meetings/launch?" + urlencode(
            {"p": query["p"], **anon, "agent": "web", "coords": base64.b64encode(coords.encode()).decode()})
    if url.hostname != "teams.live.com" and url.path.startswith(("/l/meetup-join/", "/meet/")):
        query["anon"] = "true"
        return f"https://{url.netloc}/v2/?meetingjoin=true#{url.path}?{urlencode(query)}"
    query.update(msLaunch="false", suppressPrompt="true", directDl="true")
    return urlunsplit(url._replace(query=urlencode(query)))


def guest_name(name: str) -> str:
    """Teams allows only letters, numbers, spaces and - ' . _ @ in a guest's name (brackets keep "Join now" greyed out)."""
    return re.sub(r"[^\w .'@-]", "", name).strip() + " - AI"


class Session:
    def __init__(self, sid: str, agent: dict, link: str, only_when_named: bool, headless: bool = True, speaker: str = ""):
        self.speaker = re.sub(r"[^\w .'-]", "", speaker).strip()
        self._sorry = None
        self.id, self.agent, self.link, self.only_when_named, self.headless = sid, agent, link, only_when_named, headless
        self.status, self.detail, self.log = "starting", "", []
        self.hearing = "no meeting sound has reached the agent yet"
        self._interrupted = False
        self._spoke = 0.0
        self._heard: asyncio.Queue[str] = asyncio.Queue()
        self._stop = asyncio.Event()
        self.task = asyncio.create_task(self._run())

    def view(self) -> dict:
        return {"id": self.id, "agent": self.agent["name"], "agentId": self.agent["id"], "status": self.status, "link": self.link,
                "detail": self.detail or (self.hearing if self.status == "in meeting" else ""), "log": self.log[-30:]}

    def stop(self):
        self._stop.set()

    def _stats(self, streams: int, peak: float):
        self.hearing = f"listening: {streams} audio stream(s), loudest level {peak:.3f}"
        log.warning("hearing %s: %s streams, peak %.3f", self.agent["name"], streams, peak)

    def _interrupt(self):
        self._interrupted = True

    async def _run(self):
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="msedge", headless=self.headless, args=[
                    "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",  # never this PC's microphone
                    "--mute-audio",  # never play the meeting out of this PC's speakers
                    "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling"])
                try:
                    # A private context: otherwise Edge signs in with the Windows account and joins as that person.
                    major = browser.version.split(".")[0]
                    context = await browser.new_context(
                        permissions=["microphone", "camera"], bypass_csp=True,
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                   f"Chrome/{major}.0.0.0 Safari/537.36 Edg/{major}.0.0.0")
                    await context.add_init_script(path=str(BRIDGE))
                    page = await context.new_page()
                    await page.expose_function("agentHeard", self._heard.put_nowait)
                    await page.expose_function("agentStats", self._stats)
                    await page.expose_function("agentInterrupted", self._interrupt)
                    page.on("close", lambda _: self._stop.set())
                    await page.goto(web_link(self.link), wait_until="domcontentloaded", timeout=60_000)
                    await self._join(page)
                    # Leave must work at once, even while the agent is talking, listening or thinking.
                    talking = asyncio.create_task(self._converse(page))
                    stopping = asyncio.create_task(self._stop.wait())
                    await asyncio.wait({talking, stopping}, return_when=asyncio.FIRST_COMPLETED)
                    stopping.cancel()
                    if talking.done():
                        talking.result()  # show why it ended, if it failed
                    else:
                        talking.cancel()
                    # hang up properly, so the agent disappears from the meeting at once
                    with contextlib.suppress(Exception):
                        await page.locator(HANGUP).first.click(timeout=3000)
                        await page.wait_for_timeout(1000)
                finally:
                    await browser.close()
            self.status, self.detail = "left", ""
        except Exception as e:  # noqa: BLE001 - shown to the user on the session card
            log.exception("meeting session failed")
            self.status, self.detail = "failed", str(e).split("\n")[0][:200]

    async def _join(self, page):
        self.status = "joining"
        self._warm = asyncio.create_task(asyncio.to_thread(brain.load_ears))
        web = page.locator('[data-tid="joinOnWeb"], button:has-text("Continue on this browser")').first
        name = page.locator('[data-tid="prejoin-display-name-input"], input[placeholder*="name" i]').first
        await web.or_(name).first.wait_for(timeout=60_000)
        if await web.is_visible():
            await web.click()
        await name.fill(guest_name(self.agent["name"]), timeout=60_000)
        await page.locator('[data-tid="prejoin-join-button"], button:has-text("Join now")').first.click(timeout=30_000)
        self.status, self.detail = "lobby", "If asked, admit the agent from the meeting lobby."
        inside = page.locator(HANGUP).first
        await inside.wait_for(timeout=600_000)
        self.status, self.detail = "in meeting", ""

    async def _say(self, page, sentences):
        """Speaks sentences as they arrive: the next one is voiced while the current one plays."""
        entry = {"who": self.agent["name"], "text": ""}
        self.log.append(entry)
        ready: asyncio.Queue = asyncio.Queue()
        self._interrupted = False

        async def play():
            while (voicing := await ready.get()) is not None:
                if self._interrupted:  # someone spoke: drop the rest of this answer
                    voicing.cancel()
                    continue
                try:
                    await page.evaluate("a => window.agentSpeak(a)", base64.b64encode(await voicing).decode())
                except Exception as e:  # noqa: BLE001 - losing a sentence must not throw the agent out of the meeting
                    log.warning("could not speak: %s", e)
                    self.detail = "One sentence could not be spoken; its text is in the log."

        player = asyncio.create_task(play())
        try:
            async for sentence in sentences:
                entry["text"] = f"{entry['text']} {sentence}".strip()
                ready.put_nowait(asyncio.create_task(brain.speak(sentence, self.agent["voice"])))
        finally:
            ready.put_nowait(None)
            await player
            if self._interrupted and self._sorry:
                # said aside: the ears stay open, so what the other person is saying is not lost
                try:
                    await page.evaluate("a => window.agentSpeak(a, true)", base64.b64encode(await self._sorry).decode())
                except Exception as e:  # noqa: BLE001
                    log.warning("could not apologise: %s", e)
            self._spoke = time.monotonic()

    async def _converse(self, page):
        async def only(text):
            yield text

        to = f", {self.speaker}" if self.speaker else ""
        self._sorry = asyncio.create_task(brain.speak(f"Sorry{to}, please go ahead.", self.agent["voice"]))  # ready before needed
        async with brain.Mind(self.agent, self.speaker) as mind:
            hello = (f"Hello, {self.agent['name']} here. "
                     + (f"Ask me anything, or say my name, {self.agent['name'].split()[-1]}, to call me." if self.only_when_named else "What shall we dig into?"))
            await self._say(page, only(hello))
            unasked: list[str] = []  # what was said without naming the agent, kept as context for its next answer
            while not self._stop.is_set():
                next_up = asyncio.create_task(self._heard.get())
                stopping = asyncio.create_task(self._stop.wait())
                done, pending = await asyncio.wait({next_up, stopping}, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                if stopping in done:
                    return
                text = await brain.hear(base64.b64decode(next_up.result()), f"Talking with {self.agent['name']} about {self.agent['subject']}.",
                                        self.agent["name"].split()[-1])
                if len(text) < 3:
                    continue
                self.log.append({"who": "Meeting", "text": text})
                unasked = (unasked + [text])[-20:]
                if self.only_when_named and not meant_for(text, self.agent["name"], time.monotonic() - self._spoke):
                    continue
                heard, unasked = "\n".join(unasked), []
                try:
                    async with asyncio.timeout(120):
                        await self._say(page, mind.reply(heard))
                except Exception as e:  # noqa: BLE001 - one failed answer must not drop the agent out of the meeting
                    self.detail = str(e)[:200] or "That answer took too long."
