"""An agent joins a Teams meeting as a named guest in a browser on this PC, listens, and answers aloud."""
import asyncio
import base64
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from app import brain

log = logging.getLogger("meeting")
BRIDGE = Path(__file__).with_name("bridge.js")
TEAMS_HOSTS = {"teams.microsoft.com", "teams.live.com", "teams.cloud.microsoft"}


def check_link(link: str) -> str:
    url = urlsplit(link.strip())
    if url.scheme != "https" or url.hostname not in TEAMS_HOSTS:
        raise ValueError("Paste the full Teams meeting link (it starts with https://teams.microsoft.com/).")
    return link.strip()


class Session:
    def __init__(self, sid: str, agent: dict, link: str, only_when_named: bool, headless: bool = False):
        self.id, self.agent, self.link, self.only_when_named, self.headless = sid, agent, link, only_when_named, headless
        self.status, self.detail, self.log = "starting", "", []
        self._heard: asyncio.Queue[str] = asyncio.Queue()
        self._stop = asyncio.Event()
        self.task = asyncio.create_task(self._run())

    def view(self) -> dict:
        return {"id": self.id, "agent": self.agent["name"], "agentId": self.agent["id"], "status": self.status,
                "detail": self.detail, "log": self.log[-30:]}

    def stop(self):
        self._stop.set()

    async def _run(self):
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="msedge", headless=self.headless, args=[
                    "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling"])
                try:
                    context = await browser.new_context(permissions=["microphone"], bypass_csp=True)
                    await context.add_init_script(path=str(BRIDGE))
                    page = await context.new_page()
                    await page.expose_function("agentHeard", self._heard.put_nowait)
                    page.on("close", lambda _: self._stop.set())
                    await page.goto(self.link, wait_until="domcontentloaded", timeout=60_000)
                    await self._join(page)
                    await self._converse(page)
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
        await name.fill(f"{self.agent['name']} (AI)", timeout=60_000)
        await page.locator('[data-tid="prejoin-join-button"], button:has-text("Join now")').first.click(timeout=30_000)
        self.status, self.detail = "lobby", "If asked, admit the agent from the meeting lobby."
        inside = page.locator('#hangup-button, [data-tid="hangup-main-call"], button[aria-label*="Leave" i]').first
        await inside.wait_for(timeout=600_000)
        self.status, self.detail = "in meeting", ""

    async def _say(self, page, text: str):
        self.log.append({"who": self.agent["name"], "text": text})
        # Speak sentence by sentence, preparing the next while one plays, so speaking starts early.
        parts = [s for s in re.split(r"(?<=[.?!])\s+", text) if s.strip()]
        upcoming = None
        try:
            for i, part in enumerate(parts):
                audio = await (upcoming or brain.speak(part, self.agent["voice"]))
                upcoming = asyncio.create_task(brain.speak(parts[i + 1], self.agent["voice"])) if i + 1 < len(parts) else None
                await page.evaluate("a => window.agentSpeak(a)", base64.b64encode(audio).decode())
        except Exception as e:  # noqa: BLE001 - losing one reply must not throw the agent out of the meeting
            log.warning("could not speak: %s", e)
            self.detail = "The voice service failed for one reply; its text is in the log."
        finally:
            if upcoming:
                upcoming.cancel()
                await asyncio.gather(upcoming, return_exceptions=True)

    async def _converse(self, page):
        history: list[dict] = []
        hello = (f"Hello, I am {self.agent['name']}, an AI research colleague for {self.agent['subject']}. "
                 + (f"Say my name, {self.agent['name']}, when you want me." if self.only_when_named else "What shall we dig into?"))
        await self._say(page, hello)
        while not self._stop.is_set():
            next_up = asyncio.create_task(self._heard.get())
            stopping = asyncio.create_task(self._stop.wait())
            done, pending = await asyncio.wait({next_up, stopping}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            if stopping in done:
                return
            text = await brain.hear(base64.b64decode(next_up.result()))
            if len(text) < 3:
                continue
            self.log.append({"who": "Meeting", "text": text})
            history.append({"role": "meeting", "content": text})
            if self.only_when_named and self.agent["name"].split()[0].lower() not in text.lower():
                continue
            try:
                answer = await brain.think(self.agent, history, spoken=True)
            except Exception as e:  # noqa: BLE001 - one failed answer must not drop the agent out of the meeting
                self.detail = str(e)[:200]
                continue
            history.append({"role": "you", "content": answer})
            await self._say(page, answer)
