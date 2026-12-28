"""Microsoft sign-in for the hosted (chat only) version. Only the e-mails in ALLOWED_USERS get in."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

router = APIRouter(prefix="/auth")


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def base_url() -> str:
    return _env("BASE_URL") or _env("RENDER_EXTERNAL_URL") or "http://localhost:8600"


def allowed() -> set[str]:
    return {e.strip().lower() for e in _env("ALLOWED_USERS").split(",") if e.strip()}


def ready() -> bool:
    return all(_env(n) for n in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "SESSION_SECRET")) and bool(allowed())


def seal(purpose: str, data: dict, seconds: int) -> str:
    body = base64.urlsafe_b64encode(json.dumps({**data, "purpose": purpose, "exp": int(time.time()) + seconds}).encode()).decode()
    return f"{body}.{hmac.new(_env('SESSION_SECRET').encode(), body.encode(), hashlib.sha256).hexdigest()}"


def unseal(purpose: str, value: str) -> dict | None:
    body, _, signature = value.partition(".")
    good = hmac.new(_env("SESSION_SECRET").encode(), body.encode(), hashlib.sha256).hexdigest()
    if not _env("SESSION_SECRET") or not hmac.compare_digest(signature.encode(), good.encode()):
        return None
    data = json.loads(base64.urlsafe_b64decode(body))
    return data if data["purpose"] == purpose and data["exp"] > time.time() else None


def user_of(request: Request) -> str | None:
    session = unseal("session", request.cookies.get("session", ""))
    return session["email"] if session and session["email"] in allowed() else None


def profile_of(request: Request) -> dict | None:
    email = user_of(request)
    if not email:
        return None
    name = unseal("session", request.cookies.get("session", "")).get("name")
    return {"email": email, "name": name or " ".join(w.capitalize() for w in email.split("@")[0].split("."))}


def _authority() -> str:
    return f"https://login.microsoftonline.com/{_env('AZURE_TENANT_ID')}/oauth2/v2.0"


def _cookie(response, name: str, value: str, seconds: int):
    response.set_cookie(name, value, max_age=seconds, httponly=True, samesite="lax", secure=base_url().startswith("https:"))


@router.get("/login")
def login():
    if not ready():
        return RedirectResponse("/signin.html?error=setup", 302)
    flow = {"state": secrets.token_urlsafe(16), "nonce": secrets.token_urlsafe(16), "verifier": secrets.token_urlsafe(48)}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(flow["verifier"].encode()).digest()).rstrip(b"=").decode()
    query = urlencode({"client_id": _env("AZURE_CLIENT_ID"), "response_type": "code", "redirect_uri": base_url() + "/auth/callback",
                       "scope": "openid profile", "state": flow["state"], "nonce": flow["nonce"],
                       "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})
    response = RedirectResponse(f"{_authority()}/authorize?{query}", 302)
    _cookie(response, "flow", seal("flow", flow, 600), 600)
    return response


async def exchange(code: str, verifier: str) -> dict:
    """The ID token comes straight from Microsoft over TLS, so its claims are read without re-checking the signature."""
    async with httpx.AsyncClient(timeout=15) as http:
        reply = await http.post(f"{_authority()}/token", data={
            "client_id": _env("AZURE_CLIENT_ID"), "client_secret": _env("AZURE_CLIENT_SECRET"), "grant_type": "authorization_code",
            "code": code, "redirect_uri": base_url() + "/auth/callback", "code_verifier": verifier})
    reply.raise_for_status()
    part = reply.json()["id_token"].split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    failed = RedirectResponse("/signin.html?error=failed", 302)
    flow = unseal("flow", request.cookies.get("flow", ""))
    if not ready() or not flow or not code or not hmac.compare_digest(state.encode(), flow["state"].encode()):
        return failed
    try:
        claims = await exchange(code, flow["verifier"])
    except (httpx.HTTPError, KeyError, ValueError, IndexError):
        return failed
    if (claims.get("aud") != _env("AZURE_CLIENT_ID") or claims.get("tid") != _env("AZURE_TENANT_ID")
            or claims.get("nonce") != flow["nonce"] or claims.get("exp", 0) <= time.time()):
        return failed
    email = str(claims.get("preferred_username", "")).lower()
    if email not in allowed():
        return RedirectResponse("/signin.html?error=denied", 302)
    response = RedirectResponse("/", 302)
    _cookie(response, "session", seal("session", {"email": email, "name": str(claims.get("name", ""))[:60]}, 30 * 86400), 30 * 86400)
    response.delete_cookie("flow")
    return response


@router.get("/logout")
def logout():
    response = RedirectResponse("/signin.html", 302)
    response.delete_cookie("session")
    return response
