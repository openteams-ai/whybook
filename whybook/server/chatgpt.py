"""Sign in with ChatGPT: the analyst's ChatGPT plan answers Whybook's calls, without an API key.

OpenAI's route for open-source apps (research/model_access/chatgpt.md) is an
OAuth sign-in with PKCE that registers Whybook for the analyst's account:

- The first sign-in sends ``client_id=dynamic_agent_client``. The analyst
  approves Whybook on chatgpt.com, and the callback brings the client id that
  OpenAI issued for this account, which later sign-ins send instead.
- The callback must reach ``http://127.0.0.1:<port>/auth/callback``, so a
  sign-in opens a listener there, in this process, for its 10 minutes. A
  browser on another machine than the server cannot reach it: the analyst
  pastes the address that the browser ends at into the panel (``paste``).
- The server exchanges the code for tokens, checks the ID token against
  OpenAI's keys, and checks that the analyst allowed the use of the plan
  (``chatgpt.tokens.use.direct``). The access token lasts an hour; the
  refresh token renews it (``access_token``).

OpenAI's terms for this route decide the rest. The tokens stay in the
server's store (``keystore.py``) and reach no browser, kernel or other
tool. The plan serves only the analyst: a request from a notebook that
other people have open does not use it (``SHARED``), and the background
tasks wait for the analyst's yes (``background``). A JupyterHub, which an
organization runs for many people, is not offered the route (``hosted``).

The host id, each account's registration and the analyst's choices go in
``chatgpt.json`` in Whybook's data folder, which a sign-out keeps; the
tokens go in ``keys.json`` under ``chatgpt``. A sign-in in progress lives in
this process only.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import html
import json
import logging
import os
import re
import secrets
import time
import uuid
import weakref
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator
from urllib.parse import parse_qsl, urlencode, urlparse

from tornado.httpclient import AsyncHTTPClient, HTTPClientError

from .keystore import KeyStore, data_dir, now, read_json, write_private
from .signin import FLOW_SECONDS, REQUEST_SECONDS, Fetch, SignInError, _post_form, challenge, unreachable

log = logging.getLogger(__name__)

NAME = "chatgpt"
ISSUER = "https://auth.openai.com"
AUTHORIZE = f"{ISSUER}/api/accounts/authorize"
TOKEN = f"{ISSUER}/api/accounts/oauth/token"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"
JWKS = f"{ISSUER}/.well-known/jwks.json"
RESOURCE = "https://api.openai.com/v1"
MODELS = f"{RESOURCE}/models"
USAGE = "https://chatgpt.com/settings/usage"
FIRST_CLIENT = "dynamic_agent_client"
AGENT_NAME = "Whybook"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
CALLBACK_PATH = "/auth/callback"
# OpenAI's example port; any other port serves when it is taken.
FIRST_PORT = 1455
# An access token is renewed when it expires within this many seconds.
RENEW_SECONDS = 120
# The keys of OpenAI's ID tokens are read again after this many seconds.
JWKS_SECONDS = 3600
LOCK_SECONDS = 30.0
REVOKE_TRIES = 3
# Seconds before the second try of a revocation; the third waits twice as long.
REVOKE_WAIT = 0.5

# A refresh that fails with one of these ends the sign-in: the tokens go, the registration stays.
ENDED_CODES = ("invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused")

EXPIRED = "This sign-in has expired or was used: sign in with ChatGPT again."
ENDED = "OpenAI ended the ChatGPT sign-in. Sign in with ChatGPT again in the AI models panel."
DECLINED = "The sign-in was cancelled on chatgpt.com, so Whybook does not use the ChatGPT plan."
NO_PLAN = (
    "The ChatGPT account did not allow Whybook to use its plan. Sign in with ChatGPT again and allow it,"
    " or connect a model in another way."
)
OTHER_ACCOUNT = "The sign-in came back with another ChatGPT account than the one chosen. Choose that account, or Use another ChatGPT account."
HOSTED = (
    "Sign in with ChatGPT is for a Jupyter server that you run yourself, on your computer or on a machine"
    " that only you control. OpenAI's terms for open-source apps do not cover a JupyterHub, which an"
    " organization runs for many people."
)
SHARED = "your ChatGPT plan serves only you, so Whybook does not use it in a notebook that other people have open"
SETUP_SHARED = "Ask again when you are alone in the notebook, or connect another model in the AI models panel."
BACKGROUND_OFF = (
    "Whybook uses the ChatGPT plan for labels, titles and defaults, which it asks in the background, only after"
    ' you allow it: "Also in the background" in the AI models panel.'
)
NO_CRYPTOGRAPHY = (
    'Sign in with ChatGPT needs the cryptography package on the server, to check OpenAI\'s ID token: pip install "whybook[models]",'
    " and restart the server."
)


def hosted() -> bool:
    """Whether this server is a JupyterHub's single-user server, or Binder's: one that an organization runs."""
    return bool(os.environ.get("JUPYTERHUB_API_TOKEN") or os.environ.get("JUPYTERHUB_SERVICE_PREFIX"))


# The host id, the registrations and the analyst's choices.


def registry_path() -> str:
    return os.path.join(data_dir(), "chatgpt.json")


def read_registry() -> dict[str, Any]:
    data = read_json(registry_path())
    if not isinstance(data.get("accounts"), dict):
        data["accounts"] = {}
    return data


def write_registry(data: dict[str, Any]) -> None:
    write_private(registry_path(), data)


def host_id() -> str:
    """This installation's ``ext_agent_host_id``: a ``urn:uuid:`` with a UUIDv4, made once and kept, also across sign-outs."""
    data = read_registry()
    if not isinstance(data.get("host_id"), str) or not data["host_id"].startswith("urn:uuid:"):
        data["host_id"] = f"urn:uuid:{uuid.uuid4()}"
        write_registry(data)
    return data["host_id"]


def labels(accounts: dict[str, dict[str, Any]]) -> dict[str, str]:
    """A name for each registration: its email, with the date it was registered where two share an email."""
    emails = [account.get("email") for account in accounts.values()]
    named = {}
    for client_id, account in accounts.items():
        email = account.get("email") or "a ChatGPT account"
        if account.get("email") and emails.count(account["email"]) > 1:
            email += f", registered {str(account.get('registered') or '')[:10]}"
        named[client_id] = email
    return named


def active(keys: KeyStore | None = None) -> dict[str, Any] | None:
    """The account of the saved tokens, with its client id, or None without a sign-in."""
    meta = (keys or KeyStore()).meta(NAME)
    if not meta or not meta.get("client_id"):
        return None
    account = read_registry()["accounts"].get(meta["client_id"], {})
    return {**account, "client_id": meta["client_id"], "email": meta.get("email") or account.get("email")}


def background(keys: KeyStore | None = None) -> bool:
    """Whether the analyst allowed the tasks that Whybook asks in the background to use the plan."""
    account = active(keys)
    return bool(account and account.get("background"))


def set_background(on: bool, keys: KeyStore | None = None) -> None:
    account = active(keys)
    if account is None:
        raise SignInError("Sign in with ChatGPT first.")
    data = read_registry()
    data["accounts"].setdefault(account["client_id"], {})["background"] = bool(on)
    write_registry(data)


def set_welcomed() -> None:
    """The analyst read "You're using your ChatGPT plan", which shows once on this installation."""
    data = read_registry()
    data["welcomed"] = True
    write_registry(data)


def panel_state(keys: KeyStore | None = None) -> dict[str, Any]:
    """What the AI models panel shows of the sign-in: never a token, and no subject."""
    data = read_registry()
    named = labels(data["accounts"])
    account = active(keys)
    return {
        "offered": not hosted(),
        "why_not": HOSTED if hosted() else None,
        # The registrations, newest use first, for Continue with ChatGPT.
        "accounts": [
            {"id": client_id, "label": named[client_id]}
            for client_id, _ in sorted(data["accounts"].items(), key=lambda item: str(item[1].get("used") or item[1].get("registered") or ""), reverse=True)
        ],
        "active": (
            {
                "id": account["client_id"],
                "label": named.get(account["client_id"], account.get("email") or "a ChatGPT account"),
                "background": bool(account.get("background")),
            }
            if account
            else None
        ),
        "welcomed": bool(data.get("welcomed")),
        "usage": USAGE,
    }


# A sign-in in progress.


@dataclass
class Flow:
    state: str
    verifier: str
    nonce: str
    # The issued client id of the account chosen; None registers Whybook for a new account.
    client_id: str | None
    redirect_uri: str
    started: float = field(default_factory=time.monotonic)
    server: Any = None

    def close(self) -> None:
        if self.server is not None:
            self.server.stop()
            self.server = None


FLOWS: dict[str, Flow] = {}
# How each sign-in ended, for the panel that waits for it.
RESULTS: dict[str, tuple[float, dict[str, Any]]] = {}


def _prune() -> None:
    moment = time.monotonic()
    for state in [state for state, flow in FLOWS.items() if moment - flow.started > FLOW_SECONDS]:
        FLOWS.pop(state).close()
    for state in [state for state, (ended, _) in RESULTS.items() if moment - ended > FLOW_SECONDS]:
        del RESULTS[state]


def _ended(state: str, result: dict[str, Any]) -> None:
    RESULTS[state] = (time.monotonic(), result)


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Whybook: Sign in with ChatGPT</title></head>
<body style="font: 14px/1.5 system-ui, sans-serif; margin: 3em auto; max-width: 36em; padding: 0 1em">
<p>{message}</p>
<p>Close this tab and go back to Whybook.</p>
</body></html>"""


def _page(message: str) -> str:
    return PAGE.format(message=html.escape(message))


def _listen(flow_states: dict[str, Flow]) -> tuple[Any, int]:
    """A listener on 127.0.0.1 at /auth/callback, on port 1455 or a free one: the server and its port."""
    import tornado.httpserver
    import tornado.netutil
    import tornado.web

    class Callback(tornado.web.RequestHandler):
        async def get(self) -> None:
            params = {name: value for name, value in parse_qsl(self.request.query)}
            self.set_header("Content-Type", "text/html; charset=utf-8")
            self.set_header("Cache-Control", "no-store")
            self.set_header("Referrer-Policy", "no-referrer")
            if params.get("state") not in flow_states:
                self.set_status(400)
                self.finish(_page(EXPIRED))
                return
            try:
                done = await complete(params["state"], params)
                message = f"Signed in with ChatGPT as {done['email']}. Whybook now uses your ChatGPT plan."
            except SignInError as error:
                self.set_status(409)
                message = f"The sign-in with ChatGPT failed: {error}"
            self.finish(_page(message))

    # The callback's address holds the code: the access log leaves it out.
    app = tornado.web.Application([(CALLBACK_PATH, Callback)], log_function=lambda handler: None)
    try:
        sockets = tornado.netutil.bind_sockets(FIRST_PORT, address="127.0.0.1")
    except OSError:
        sockets = tornado.netutil.bind_sockets(0, address="127.0.0.1")
    # Each connection ends with its answer, so that a stopped listener holds none open.
    server = tornado.httpserver.HTTPServer(app, no_keep_alive=True)
    server.add_sockets(sockets)
    return server, sockets[0].getsockname()[1]


def start(account: str | None, *, listen: bool = True) -> dict[str, Any]:
    """Start a sign-in: the address to open in the browser, the flow's state, and the callback that the browser comes back to.

    ``account`` is the issued client id of a saved registration, "new" to
    register Whybook for another account, or None for the registration used
    last, or a new one when there is none. Another sign-in in progress ends.
    """
    _prune()
    for state in list(FLOWS):
        FLOWS.pop(state).close()
    data = read_registry()
    accounts = data["accounts"]
    if account is None and accounts:
        account = max(accounts, key=lambda client_id: str(accounts[client_id].get("used") or accounts[client_id].get("registered") or ""))
    if account not in (None, "new") and account not in accounts:
        raise SignInError("That ChatGPT account is not saved on this server: choose it again.")
    client_id = None if account in (None, "new") else account
    flow = Flow(
        state=secrets.token_urlsafe(16),
        verifier=secrets.token_urlsafe(48),
        nonce=secrets.token_urlsafe(16),
        client_id=client_id,
        redirect_uri="",
    )
    port = FIRST_PORT
    if listen:
        flow.server, port = _listen(FLOWS)
        # The listener stops after the flow's time, also when nothing asks about it.
        asyncio.get_running_loop().call_later(FLOW_SECONDS, flow.close)
    flow.redirect_uri = f"http://127.0.0.1:{port}{CALLBACK_PATH}"
    params = {
        "client_id": client_id or FIRST_CLIENT,
        "ext_agent_host_id": host_id(),
        "response_type": "code",
        "redirect_uri": flow.redirect_uri,
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": challenge(flow.verifier),
        "code_challenge_method": "S256",
    }
    if client_id is None:
        params["agent_name_hint"] = AGENT_NAME
    else:
        saved = accounts[client_id]
        if saved.get("email"):
            params["login_hint"] = saved["email"]
        # The ID token of the last sign-in names the account; a sign-out drops it.
        if saved.get("id_token"):
            params["id_token_hint"] = saved["id_token"]
        if saved.get("plan_declined"):
            params["prompt"] = "consent"
    FLOWS[flow.state] = flow
    return {"state": flow.state, "url": f"{AUTHORIZE}?{urlencode(params)}", "redirect_uri": flow.redirect_uri}


def poll(state: str) -> dict[str, Any]:
    """How a sign-in stands: pending, done with the account's name, error with the reason, or expired."""
    _prune()
    if state in FLOWS:
        return {"status": "pending"}
    ended = RESULTS.get(state)
    return ended[1] if ended else {"status": "expired"}


async def paste(state: str, address: str, keys: KeyStore | None = None, fetch: Fetch | None = None) -> dict[str, Any]:
    """Finish a sign-in with the address that the browser ended at, pasted by the analyst whose browser cannot reach the server's 127.0.0.1."""
    parsed = urlparse((address or "").strip())
    if parsed.path.rstrip("/") != CALLBACK_PATH or not parsed.query:
        raise SignInError(f"Paste the whole address that the tab ended at: it has {CALLBACK_PATH}?code=… in it.")
    params = dict(parse_qsl(parsed.query))
    if params.get("state") != state:
        raise SignInError("That address belongs to another sign-in: paste the address of the last one, or sign in again.")
    return await complete(state, params, keys, fetch)


async def complete(state: str, params: dict[str, str], keys: KeyStore | None = None, fetch: Fetch | None = None) -> dict[str, Any]:
    """Finish a sign-in with the callback's parameters: exchange the code, check the ID token and the plan's scope, and keep the tokens."""
    _prune()
    flow = FLOWS.pop(state, None)
    if flow is None:
        raise SignInError(EXPIRED)
    try:
        done = await _complete(flow, params, keys or KeyStore(), fetch)
    except SignInError as error:
        _ended(state, {"status": "error", "message": str(error)})
        raise
    finally:
        flow.close()
    _ended(state, {"status": "done", "label": done["email"]})
    return done


async def _complete(flow: Flow, params: dict[str, str], keys: KeyStore, fetch: Fetch | None) -> dict[str, Any]:
    error = params.get("error")
    if error:
        if error == "access_denied":
            raise SignInError(DECLINED)
        detail = params.get("error_description")
        raise SignInError(f"OpenAI ended the sign-in ({error}{': ' + detail if detail else ''}).")
    issued = params.get("client_id") or None
    if flow.client_id is None:
        if not issued or issued == FIRST_CLIENT:
            raise SignInError("OpenAI did not register Whybook for this account: sign in with ChatGPT again.")
        client_id = issued
        # Kept before the exchange: a failed exchange leaves a registration that the next sign-in reuses.
        data = read_registry()
        data["accounts"].setdefault(client_id, {"registered": now()})
        write_registry(data)
    else:
        if issued and issued != flow.client_id:
            raise SignInError(OTHER_ACCOUNT)
        client_id = flow.client_id
    code = params.get("code")
    if not code:
        raise SignInError("OpenAI gave no code: sign in with ChatGPT again.")
    form = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "code_verifier": flow.verifier,
        "redirect_uri": flow.redirect_uri,
        "resource": RESOURCE,
    }
    status, tokens = await _post_form(TOKEN, form, fetch, "OpenAI")
    tokens = tokens if isinstance(tokens, dict) else {}
    if status != 200 or not tokens.get("access_token") or not tokens.get("id_token"):
        if _code(tokens) == "invalid_grant":
            raise SignInError("The code of this sign-in did not serve: sign in with ChatGPT again.")
        detail = _code(tokens)
        raise SignInError(f"OpenAI did not give the tokens (HTTP {status}{': ' + detail if detail else ''}): sign in with ChatGPT again.")
    claims = await verified_claims(str(tokens["id_token"]), client_id, flow.nonce, fetch)
    data = read_registry()
    account = data["accounts"].setdefault(client_id, {"registered": now()})
    if account.get("subject") and account["subject"] != claims["sub"]:
        raise SignInError(OTHER_ACCOUNT)
    account.update(subject=claims["sub"], email=claims.get("email") or account.get("email"), id_token=str(tokens["id_token"]), used=now())
    if PLAN_SCOPE not in str(tokens.get("scope") or "").split():
        # The next sign-in of this account asks for the consent again.
        account["plan_declined"] = True
        write_registry(data)
        raise SignInError(NO_PLAN)
    account["plan_declined"] = False
    previous = keys.meta(NAME) or {}
    if previous.get("client_id") and previous["client_id"] != client_id:
        # Another account takes the place of the signed-in one: its session ends at OpenAI too.
        old = keys.get(NAME, "refresh_token")
        if old:
            await revoke(old, previous["client_id"], fetch)
    write_registry(data)
    _keep(keys, tokens, client_id=client_id, subject=claims["sub"], email=account.get("email"))
    return {"email": account.get("email") or "a ChatGPT account"}


def _code(answer: Any) -> str | None:
    """The OAuth error code of an answer: ``{"error": "invalid_grant"}``, or ``{"error": {"code": ...}}``."""
    if not isinstance(answer, dict):
        return None
    error = answer.get("error")
    if isinstance(error, dict):
        error = error.get("code") or error.get("type")
    return str(error) if error else None


def _moment(value: Any) -> float | None:
    """A time of OpenAI's answer, as seconds since 1970: a number, or an ISO 8601 string."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _keep(keys: KeyStore, tokens: dict[str, Any], *, client_id: str, subject: str, email: str | None, refresh_token: str | None = None, id_token: str | None = None) -> None:
    """Keep a token set in the store: the access token as the key, with the refresh token, the ID token and when each may be renewed."""
    meta: dict[str, Any] = {"signin": NAME, "client_id": client_id, "subject": subject, "email": email, "scope": str(tokens.get("scope") or "")}
    meta["expires_at"] = time.time() + int(tokens.get("expires_in") or 3600)
    earliest = _moment(tokens.get("earliest_refresh_at"))
    if earliest is not None:
        meta["earliest_refresh_at"] = earliest
    renewal = tokens.get("refresh_token") or refresh_token
    if renewal:
        meta["refresh_token"] = str(renewal)
    if tokens.get("id_token") or id_token:
        meta["id_token"] = str(tokens.get("id_token") or id_token)
    keys.set(NAME, str(tokens["access_token"]), **meta)


# The ID token.


_signing: dict[str, Any] = {"keys": [], "read": 0.0}


async def _get_json(url: str, fetch: Fetch | None) -> tuple[int, Any]:
    fetch = fetch or AsyncHTTPClient().fetch
    try:
        response = await fetch(url, method="GET", headers={"Accept": "application/json"}, request_timeout=REQUEST_SECONDS, raise_error=False)
    except (OSError, HTTPClientError) as error:
        raise unreachable("OpenAI", error, "try again.") from error
    try:
        return response.code, json.loads(response.body or b"{}")
    except ValueError:
        return response.code, {}


async def signing_keys(fetch: Fetch | None = None, again: bool = False) -> list[dict[str, Any]]:
    """OpenAI's keys that sign ID tokens (its JWKS), read again after an hour, or at once for a key it does not list."""
    if again or not _signing["keys"] or time.monotonic() - _signing["read"] > JWKS_SECONDS:
        status, data = await _get_json(JWKS, fetch)
        found = data.get("keys") if isinstance(data, dict) else None
        if status != 200 or not isinstance(found, list):
            raise SignInError(f"OpenAI's keys of its ID tokens could not be read (HTTP {status}): sign in with ChatGPT again.")
        _signing.update(keys=[key for key in found if isinstance(key, dict)], read=time.monotonic())
    return list(_signing["keys"])


def _b64(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def check_claims(claims: dict[str, Any], client_id: str, nonce: str, moment: float | None = None) -> dict[str, Any]:
    """The claims of an ID token whose issuer, audience, expiry, nonce and subject are this sign-in's; SignInError otherwise."""
    moment = time.time() if moment is None else moment
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    problems = [
        what
        for what, wrong in (
            ("issuer", claims.get("iss") != ISSUER),
            ("audience", client_id not in audiences),
            ("expiry", not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < moment - 60),
            ("nonce", not isinstance(claims.get("nonce"), str) or not secrets.compare_digest(claims["nonce"].encode(), nonce.encode())),
            ("subject", not isinstance(claims.get("sub"), str) or not claims["sub"]),
        )
        if wrong
    ]
    if problems:
        raise SignInError(f"OpenAI's ID token does not belong to this sign-in ({', '.join(problems)}): sign in with ChatGPT again.")
    return claims


async def verified_claims(id_token: str, client_id: str, nonce: str, fetch: Fetch | None = None) -> dict[str, Any]:
    """The claims of an ID token signed by one of OpenAI's keys (RS256) and issued for this sign-in."""
    # OpenID Connect lets a client skip the signature of a token from the token endpoint, but OpenAI's guide asks for it:
    # https://developers.openai.com/siwc/token-sharing-open-source/sign-in
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
    except ImportError as error:
        raise SignInError(NO_CRYPTOGRAPHY) from error
    try:
        head, body, signature = id_token.split(".")
        header = json.loads(_b64(head))
        claims = json.loads(_b64(body))
    except ValueError as error:
        raise SignInError("OpenAI's ID token could not be read: sign in with ChatGPT again.") from error
    if not isinstance(header, dict) or not isinstance(claims, dict) or header.get("alg") != "RS256":
        raise SignInError("OpenAI's ID token is not signed as OpenAI signs them: sign in with ChatGPT again.")
    found = None
    for again in (False, True):
        found = next((key for key in await signing_keys(fetch, again) if key.get("kid") == header.get("kid") and key.get("kty") == "RSA"), None)
        if found:
            break
    if found is None:
        raise SignInError("OpenAI's ID token is signed with a key that OpenAI does not list: sign in with ChatGPT again.")
    try:
        public = rsa.RSAPublicNumbers(int.from_bytes(_b64(found["e"]), "big"), int.from_bytes(_b64(found["n"]), "big")).public_key()
        public.verify(_b64(signature), f"{head}.{body}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError, KeyError, TypeError) as error:
        raise SignInError("OpenAI's ID token does not carry OpenAI's signature: sign in with ChatGPT again.") from error
    return check_claims(claims, client_id, nonce)


# Renewal and sign-out.


_locks: weakref.WeakKeyDictionary[Any, asyncio.Lock] = weakref.WeakKeyDictionary()


@contextlib.asynccontextmanager
async def _one_at_a_time() -> AsyncIterator[None]:
    """One renewal or sign-out at a time, in this process and in other Jupyter servers that share the data folder: the refresh token changes at each renewal."""
    loop = asyncio.get_running_loop()
    lock = _locks.setdefault(loop, asyncio.Lock())
    async with lock:
        path = os.path.join(data_dir(), ".chatgpt.lock")
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        try:
            import fcntl
        except ImportError:  # Windows: the lock of this process alone
            yield
            return
        with open(path, "a") as handle:
            deadline = time.monotonic() + LOCK_SECONDS
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise SignInError("Another Jupyter server renews the ChatGPT sign-in and does not finish: try again.") from None
                    await asyncio.sleep(0.1)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _due(meta: dict[str, Any], moment: float) -> bool:
    """Whether the access token is to be renewed: it expires within two minutes, and OpenAI allows a renewal by now."""
    expires_at = meta.get("expires_at")
    earliest = meta.get("earliest_refresh_at")
    if not isinstance(expires_at, (int, float)) or expires_at - moment > RENEW_SECONDS:
        return False
    return not isinstance(earliest, (int, float)) or moment >= earliest


async def access_token(keys: KeyStore | None = None, fetch: Fetch | None = None) -> str | None:
    """The access token for a call, renewed first when it expires within two minutes; None without a sign-in.

    A renewal that OpenAI refuses for good forgets the tokens and keeps the
    registration, so that the next sign-in is short. A renewal that fails
    for a while, as a network error, keeps them: the token serves until it expires.
    """
    keys = keys or KeyStore()
    if not keys.get(NAME) or not _due(keys.meta(NAME) or {}, time.time()):
        return keys.get(NAME)
    async with _one_at_a_time():
        # Another call may have renewed it, or the analyst signed out, meanwhile.
        token, meta = keys.get(NAME), keys.meta(NAME) or {}
        if not token or not _due(meta, time.time()):
            return token
        refresh_token = keys.get(NAME, "refresh_token")
        client_id = meta.get("client_id")
        if not refresh_token or not client_id:
            keys.delete(NAME)
            raise SignInError(ENDED)
        form = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh_token, "resource": RESOURCE}
        try:
            status, tokens = await _post_form(TOKEN, form, fetch, "OpenAI")
        except SignInError:
            if meta.get("expires_at", 0) > time.time():
                return token
            raise
        if status == 200 and isinstance(tokens, dict) and tokens.get("access_token"):
            _keep(
                keys,
                tokens,
                client_id=client_id,
                subject=str(meta.get("subject") or ""),
                email=meta.get("email"),
                refresh_token=refresh_token,
                id_token=keys.get(NAME, "id_token"),
            )
            return str(tokens["access_token"])
        code = _code(tokens)
        if code in ENDED_CODES or code == "invalid_client":
            log.warning("OpenAI refused to renew the ChatGPT sign-in: %s", code)
            keys.delete(NAME)
            if code == "invalid_client":
                # The registration is gone at OpenAI: the next sign-in registers Whybook again.
                data = read_registry()
                data["accounts"].pop(client_id, None)
                write_registry(data)
            raise SignInError(ENDED)
        if meta.get("expires_at", 0) > time.time():
            return token
        raise SignInError(f"OpenAI did not renew the ChatGPT sign-in (HTTP {status}). Try again in a minute.")


async def token_for(keys: KeyStore | None = None, fetch: Fetch | None = None) -> str | None:
    """The access token for a call, or None without a sign-in; SignInError on a JupyterHub's server."""
    keys = keys or KeyStore()
    if not keys.get(NAME):
        return None
    # A home folder that a JupyterHub mounts can hold the tokens of a server that the analyst ran alone.
    if hosted():
        raise SignInError(HOSTED)
    return await access_token(keys, fetch)


async def revoke(refresh_token: str, client_id: str, fetch: Fetch | None = None) -> bool:
    """End the session of a refresh token at OpenAI: True when OpenAI confirmed it, with an empty HTTP 200.

    The address comes from OpenAI's discovery document. A network error or an
    answer of 5xx is tried again, three times in all.
    """
    for attempt in range(REVOKE_TRIES):
        try:
            status, discovery = await _get_json(DISCOVERY, fetch)
            endpoint = discovery.get("revocation_endpoint") if isinstance(discovery, dict) else None
            if status == 200 and not endpoint:
                return False
            if status == 200:
                status, _ = await _post_form(str(endpoint), {"token": refresh_token, "token_type_hint": "refresh_token", "client_id": client_id}, fetch, "OpenAI")
                if status == 200:
                    return True
            if status < 500:
                return False
        except SignInError as error:
            log.info("the revocation of the ChatGPT sign-in failed: %s", error)
        if attempt < REVOKE_TRIES - 1:
            await asyncio.sleep(REVOKE_WAIT * (attempt + 1))
    return False


async def sign_out(keys: KeyStore | None = None, fetch: Fetch | None = None) -> bool:
    """Sign out: end the session at OpenAI, forget the tokens, and keep the registration for a later sign-in.

    Returns whether OpenAI confirmed the end of the session. The account's
    choice of background use and its ID token go: the next sign-in asks for
    the account again.
    """
    keys = keys or KeyStore()
    async with _one_at_a_time():
        meta = keys.meta(NAME) or {}
        refresh_token = keys.get(NAME, "refresh_token")
        confirmed = bool(refresh_token and meta.get("client_id")) and await revoke(str(refresh_token), str(meta["client_id"]), fetch)
        keys.delete(NAME)
        data = read_registry()
        account = data["accounts"].get(meta.get("client_id"))
        if account is not None:
            for name in ("id_token", "background"):
                account.pop(name, None)
            write_registry(data)
    return confirmed


# The models and the calls.


def models_of(data: Any) -> list[dict[str, Any]]:
    """The models that the account's catalogue lists for display (``visibility: "list"``), in its order."""
    listed = data.get("models") if isinstance(data, dict) else None
    return [
        {"id": item["slug"], "label": item.get("display_name") or item["slug"], "note": None}
        for item in listed or []
        if isinstance(item, dict) and isinstance(item.get("slug"), str) and item.get("visibility") == "list"
    ]


# OpenAI's codes of a refusal on the plan's route, in an HTTP answer or inside the stream.
PLAN_CODE = re.compile(r"\b(subscription_sharing_[a-z0-9_]+|chatpass_v2_[a-z0-9_]+)")
PARAM = re.compile(r"""param['"]?\s*[:=]\s*\(?['"]?([\w.\[\]-]+)""")
PLAN_WORDS = {
    "subscription_sharing_user_not_eligible": "this ChatGPT account cannot use its plan in other apps: OpenAI allows it for ChatGPT Plus and Pro. Connect a model in another way in the AI models panel.",
    "subscription_sharing_usage_limit_exceeded": f"the ChatGPT plan reached a usage limit, of the plan or of what it allows Whybook. Manage usage: {USAGE}",
    "subscription_sharing_usage_unavailable": "OpenAI could not check the usage of the ChatGPT plan just now. Try again in a minute.",
    "subscription_sharing_route_not_supported": "OpenAI does not let the ChatGPT plan answer this kind of request.",
    "subscription_sharing_invalid_user": "OpenAI could not check the ChatGPT sign-in. Sign out, then sign in with ChatGPT again in the AI models panel.",
    "subscription_sharing_user_unavailable": "OpenAI could not read the ChatGPT account just now. Try again in a minute.",
    "chatpass_v2_scope_not_authorized": "the ChatGPT sign-in does not allow this request. Sign out, then sign in with ChatGPT again and allow Whybook to use the plan.",
    "chatpass_v2_invalid_authorization_context": "the ChatGPT sign-in does not allow this request. Sign out, then sign in with ChatGPT again and allow Whybook to use the plan.",
}


def refusal(message: str) -> str | None:
    """Why the plan's route refused a call, in words the analyst can act on, from OpenAI's code in the error; None without such a code."""
    found = PLAN_CODE.search(message)
    if not found:
        return None
    code = found.group(1)
    if code == "subscription_sharing_unsupported_capability":
        param = PARAM.search(message[found.end() :])
        part = f" ({param.group(1)})" if param else ""
        return f"No AI model answered: the ChatGPT plan does not take part of the request{part}. Choose another model in the AI models panel."
    words = PLAN_WORDS.get(code, f"OpenAI refused the use of the ChatGPT plan ({code}).")
    return f"No AI model answered: {words}"


class PlanRefused(RuntimeError):
    """A response of the plan's route that failed inside its stream: ``response.failed`` or ``error``, with OpenAI's code."""


def failed_event(line: bytes) -> str | None:
    """The words of a failed response in one line of the stream, ``data: {...}``, or None for any other line."""
    if not line.startswith(b"data:") or (b'"response.failed"' not in line and b'"error"' not in line):
        return None
    try:
        event = json.loads(line[len(b"data:") :])
    except ValueError:
        return None
    if not isinstance(event, dict) or event.get("type") not in ("response.failed", "error"):
        return None
    response = event.get("response") if isinstance(event.get("response"), dict) else {}
    error = response.get("error") if isinstance(response.get("error"), dict) else event.get("error") if isinstance(event.get("error"), dict) else event
    code = error.get("code") or error.get("type") or "unknown_error"
    message = error.get("message") or ""
    param = error.get("param")
    return f"{code}{f' (param: {param})' if param else ''}{f': {message}' if message else ''}"


def watched(transport: Any) -> Any:
    """An httpx2 transport whose streams raise PlanRefused at a failed response, with its code.

    Pydantic AI 2.51 reads ``response.failed`` as an empty answer and drops
    the code, such as the usage limit, which OpenAI can send after the
    stream starts.
    """
    import httpx2

    class Watched(httpx2.AsyncByteStream):
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        async def __aiter__(self) -> AsyncIterator[bytes]:
            rest = b""
            async for chunk in self.inner:
                lines = (rest + chunk).split(b"\n")
                rest = lines.pop()
                for line in lines:
                    words = failed_event(line.rstrip(b"\r"))
                    if words:
                        raise PlanRefused(words)
                yield chunk
            words = failed_event(rest.rstrip(b"\r"))
            if words:
                raise PlanRefused(words)

        async def aclose(self) -> None:
            await self.inner.aclose()

    class Transport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: Any) -> Any:
            # The stream is read as it comes off the wire, so it comes uncompressed.
            request.headers["Accept-Encoding"] = "identity"
            response = await transport.handle_async_request(request)
            if not response.headers.get("content-type", "").startswith("text/event-stream"):
                return response
            return httpx2.Response(
                status_code=response.status_code,
                headers=response.headers,
                stream=Watched(response.stream),
                extensions=response.extensions,
                request=request,
            )

        async def aclose(self) -> None:
            await transport.aclose()

    return Transport()


_clients: weakref.WeakKeyDictionary[Any, Any] = weakref.WeakKeyDictionary()


def http_client() -> Any:
    """The HTTP client of the calls to the plan's route, one for each event loop, which watches their streams."""
    import httpx2

    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None or client.is_closed:
        client = httpx2.AsyncClient(transport=watched(httpx2.AsyncHTTPTransport()), timeout=httpx2.Timeout(600, connect=10))
        _clients[loop] = client
    return client
