"""Sign in with ChatGPT: the registration, the tokens and their renewal, the sign-out, the calls on the plan, and the routes.

A fake fetch answers for auth.openai.com and api.openai.com, and an RSA key
made here signs the ID tokens: no request leaves the process, and no
account is needed.
"""

import asyncio
import base64
import json
import time
from urllib.parse import parse_qs, urlencode, urlparse

import httpx2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from tornado.httpclient import HTTPClientError

from whybook.server import chatgpt, connection, model_client, signin
from whybook.server.config import Whybook
from whybook.server.keystore import KeyStore, read_json, write_private
from whybook.server.signin import SignInError, challenge

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PLAN_SCOPES = "chatgpt.tokens.use.direct email offline_access openid profile resource.invoke"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def jwks(key=KEY, kid="k1"):
    numbers = key.public_key().public_numbers()
    return {"keys": [{"kty": "RSA", "kid": kid, "alg": "RS256", "use": "sig", "n": b64(numbers.n.to_bytes(256, "big")), "e": b64(numbers.e.to_bytes(3, "big"))}]}


def signed(claims, key=KEY, kid="k1"):
    head = b64(json.dumps({"alg": "RS256", "kid": kid, "typ": "JWT"}).encode())
    body = b64(json.dumps(claims).encode())
    return f"{head}.{body}.{b64(key.sign(f'{head}.{body}'.encode(), padding.PKCS1v15(), hashes.SHA256()))}"


class Response:
    def __init__(self, code, body=None):
        self.code = code
        self.body = b"" if body is None else json.dumps(body).encode()


def fake_fetch(answers, sent):
    """A fetch that records each request and answers by URL, in turn."""

    async def fetch(url, **options):
        sent.append((url, options))
        answer = answers[url].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return fetch


def form_of(options):
    return {name: values[0] for name, values in parse_qs(options["body"]).items()}


def query_of(url):
    return {name: values[0] for name, values in parse_qs(urlparse(url).query).items()}


def tokens(flow, client="oaiapp_1", scope=PLAN_SCOPES, key=KEY, access="at-1", **claims):
    moment = time.time()
    claims = {"iss": chatgpt.ISSUER, "aud": client, "sub": "user-1", "email": "ana@example.org", "nonce": flow.nonce, "exp": moment + 3600, "iat": moment, **claims}
    return {"access_token": access, "refresh_token": "rt-1", "id_token": signed(claims, key), "token_type": "Bearer", "expires_in": 3600, "scope": scope}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """No sign-in in progress, no key of OpenAI's read before, and a server that no JupyterHub runs."""
    chatgpt.FLOWS.clear()
    chatgpt.RESULTS.clear()
    chatgpt._signing.update(keys=[], read=0.0)
    monkeypatch.delenv("JUPYTERHUB_API_TOKEN", raising=False)
    monkeypatch.delenv("JUPYTERHUB_SERVICE_PREFIX", raising=False)
    monkeypatch.setattr(chatgpt, "REVOKE_WAIT", 0)
    yield
    for flow in chatgpt.FLOWS.values():
        flow.close()


async def sign_in(account=None, client="oaiapp_1", **answer):
    """A sign-in that OpenAI answers with ``tokens(**answer)``: the start, the flow, the requests sent, and the outcome."""
    started = chatgpt.start(account, listen=False)
    flow = chatgpt.FLOWS[started["state"]]
    sent = []
    fetch = fake_fetch({chatgpt.TOKEN: [Response(200, tokens(flow, client, **answer))], chatgpt.JWKS: [Response(200, jwks())]}, sent)
    done = await chatgpt.complete(started["state"], {"code": "c1", "state": started["state"], "client_id": client}, fetch=fetch)
    return started, flow, sent, done


def expire(seconds_left, earliest=None):
    """Move the saved access token's expiry to ``seconds_left`` from now, and when OpenAI allows a renewal."""
    keys = KeyStore()
    entries = read_json(keys.path)
    entries["chatgpt"]["expires_at"] = time.time() + seconds_left
    if earliest is not None:
        entries["chatgpt"]["earliest_refresh_at"] = earliest
    write_private(keys.path, entries)


def test_the_first_sign_in_registers_whybook_with_this_hosts_id():
    started = chatgpt.start(None, listen=False)
    flow = chatgpt.FLOWS[started["state"]]
    query = query_of(started["url"])
    assert started["url"].startswith(chatgpt.AUTHORIZE + "?")
    assert query["client_id"] == "dynamic_agent_client" and query["agent_name_hint"] == "Whybook"
    assert query["ext_agent_host_id"].startswith("urn:uuid:")
    assert query["redirect_uri"] == started["redirect_uri"] == "http://127.0.0.1:1455/auth/callback"
    assert query["scope"].split() == ["openid", "profile", "email", "offline_access", "resource.invoke", "chatgpt.tokens.use.direct"]
    assert query["resource"] == "https://api.openai.com/v1" and query["response_type"] == "code"
    assert query["code_challenge"] == challenge(flow.verifier) and query["code_challenge_method"] == "S256"
    assert query["state"] == flow.state and query["nonce"] == flow.nonce
    assert "login_hint" not in query and "id_token_hint" not in query
    assert flow.verifier not in started["url"]
    assert query_of(chatgpt.start(None, listen=False)["url"])["ext_agent_host_id"] == query["ext_agent_host_id"]


async def test_the_code_is_exchanged_for_tokens_that_only_the_server_keeps():
    started, flow, sent, done = await sign_in()
    assert done == {"email": "ana@example.org"}
    [options] = [options for url, options in sent if url == chatgpt.TOKEN]
    assert form_of(options) == {
        "grant_type": "authorization_code",
        "client_id": "oaiapp_1",
        "code": "c1",
        "code_verifier": flow.verifier,
        "redirect_uri": flow.redirect_uri,
        "resource": chatgpt.RESOURCE,
    }
    keys = KeyStore()
    assert keys.get("chatgpt") == "at-1" and keys.get("chatgpt", "refresh_token") == "rt-1"
    meta = keys.meta("chatgpt")
    assert meta["client_id"] == "oaiapp_1" and meta["email"] == "ana@example.org"
    assert "refresh_token" not in meta and "id_token" not in meta
    assert chatgpt.poll(started["state"]) == {"status": "done", "label": "ana@example.org"}
    account = chatgpt.read_registry()["accounts"]["oaiapp_1"]
    assert account["subject"] == "user-1"


async def test_a_later_sign_in_sends_the_issued_client_id_with_the_hints():
    await sign_in()
    query = query_of(chatgpt.start(None, listen=False)["url"])
    assert query["client_id"] == "oaiapp_1"
    assert query["login_hint"] == "ana@example.org" and query["id_token_hint"] == KeyStore().get("chatgpt", "id_token")
    assert "agent_name_hint" not in query and "prompt" not in query


async def test_a_new_registration_without_an_issued_client_id_keeps_nothing():
    started = chatgpt.start(None, listen=False)
    with pytest.raises(SignInError, match="did not register"):
        await chatgpt.complete(started["state"], {"code": "c1", "state": started["state"]}, fetch=fake_fetch({}, []))
    assert not KeyStore().has("chatgpt") and chatgpt.read_registry()["accounts"] == {}
    assert chatgpt.poll(started["state"])["status"] == "error"


async def test_a_reauthorization_that_comes_back_for_another_client_id_is_refused():
    await sign_in()
    started = chatgpt.start("oaiapp_1", listen=False)
    with pytest.raises(SignInError, match="another ChatGPT account"):
        await chatgpt.complete(started["state"], {"code": "c2", "state": started["state"], "client_id": "oaiapp_2"}, fetch=fake_fetch({}, []))
    assert KeyStore().get("chatgpt") == "at-1"


async def test_a_saved_registration_that_comes_back_with_another_account_is_refused():
    await sign_in()
    with pytest.raises(SignInError, match="another ChatGPT account"):
        await sign_in(account="oaiapp_1", sub="user-2", access="at-2")
    assert KeyStore().get("chatgpt") == "at-1"


@pytest.mark.parametrize(
    "claims, problem",
    [
        ({"nonce": "another"}, "nonce"),
        ({"aud": "oaiapp_9"}, "audience"),
        ({"iss": "https://auth.example.org"}, "issuer"),
        ({"exp": time.time() - 3600}, "expiry"),
    ],
)
async def test_an_id_token_of_another_sign_in_keeps_no_tokens(claims, problem):
    with pytest.raises(SignInError, match=problem):
        await sign_in(**claims)
    assert not KeyStore().has("chatgpt")


async def test_an_id_token_without_openais_signature_keeps_no_tokens():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(SignInError, match="signature"):
        await sign_in(key=other)
    assert not KeyStore().has("chatgpt")


async def test_a_sign_in_without_the_plan_keeps_no_tokens_and_asks_for_consent_next_time():
    with pytest.raises(SignInError, match="did not allow Whybook to use its plan"):
        await sign_in(scope="email offline_access openid profile")
    assert not KeyStore().has("chatgpt")
    assert query_of(chatgpt.start(None, listen=False)["url"])["prompt"] == "consent"


async def test_a_cancelled_sign_in_says_so():
    started = chatgpt.start(None, listen=False)
    with pytest.raises(SignInError, match="cancelled"):
        await chatgpt.complete(started["state"], {"error": "access_denied", "state": started["state"]})
    assert chatgpt.poll(started["state"]) == {"status": "error", "message": chatgpt.DECLINED}


async def test_a_pasted_address_finishes_the_sign_in():
    started = chatgpt.start(None, listen=False)
    flow = chatgpt.FLOWS[started["state"]]
    with pytest.raises(SignInError, match="whole address"):
        await chatgpt.paste(started["state"], "c1")
    with pytest.raises(SignInError, match="another sign-in"):
        await chatgpt.paste(started["state"], "http://127.0.0.1:1455/auth/callback?code=c1&state=other&client_id=oaiapp_1")
    fetch = fake_fetch({chatgpt.TOKEN: [Response(200, tokens(flow))], chatgpt.JWKS: [Response(200, jwks())]}, [])
    address = f"http://127.0.0.1:1455/auth/callback?{urlencode({'code': 'c1', 'state': started['state'], 'client_id': 'oaiapp_1'})}"
    assert await chatgpt.paste(started["state"], f"  {address} ", fetch=fetch) == {"email": "ana@example.org"}
    assert KeyStore().get("chatgpt") == "at-1"


class FakeClient:
    """tornado's AsyncHTTPClient, answering by URL, for the code that makes its own client."""

    answers: dict = {}
    sent: list = []

    async def fetch(self, url, **options):
        return await fake_fetch(FakeClient.answers, FakeClient.sent)(url, **options)


@pytest.fixture
def fake_http(monkeypatch):
    FakeClient.answers, FakeClient.sent = {}, []
    monkeypatch.setattr(signin, "AsyncHTTPClient", FakeClient)
    monkeypatch.setattr(chatgpt, "AsyncHTTPClient", FakeClient)
    return FakeClient


async def test_the_listener_on_127_0_0_1_takes_the_callback_once(fake_http):
    started = chatgpt.start(None)
    flow = chatgpt.FLOWS[started["state"]]
    assert urlparse(started["redirect_uri"]).hostname == "127.0.0.1"
    fake_http.answers = {chatgpt.TOKEN: [Response(200, tokens(flow))], chatgpt.JWKS: [Response(200, jwks())]}
    async with httpx2.AsyncClient() as client:
        page = await client.get(started["redirect_uri"], params={"code": "c1", "state": started["state"], "client_id": "oaiapp_1"})
        assert page.status_code == 200 and "Signed in with ChatGPT as ana@example.org" in page.text
        assert page.headers["Referrer-Policy"] == "no-referrer"
        # The listener stopped with the sign-in.
        with pytest.raises(httpx2.ConnectError):
            await client.get(started["redirect_uri"], params={"code": "c1", "state": started["state"]})
    assert KeyStore().get("chatgpt") == "at-1"


async def test_the_access_token_is_renewed_before_it_expires_with_the_new_refresh_token_kept():
    await sign_in()
    expire(60)
    sent = []
    fetch = fake_fetch({chatgpt.TOKEN: [Response(200, {"access_token": "at-2", "refresh_token": "rt-2", "expires_in": 3600, "scope": PLAN_SCOPES})]}, sent)
    assert await chatgpt.access_token(fetch=fetch) == "at-2"
    [(_, options)] = sent
    assert form_of(options) == {"grant_type": "refresh_token", "client_id": "oaiapp_1", "refresh_token": "rt-1", "resource": chatgpt.RESOURCE}
    keys = KeyStore()
    assert keys.get("chatgpt", "refresh_token") == "rt-2" and keys.get("chatgpt", "id_token")
    assert keys.meta("chatgpt")["email"] == "ana@example.org" and keys.meta("chatgpt")["expires_at"] > time.time() + 3000


async def test_the_access_token_is_not_renewed_before_openai_allows_it():
    await sign_in()
    expire(60, earliest=time.time() + 30)
    assert await chatgpt.access_token(fetch=fake_fetch({}, [])) == "at-1"


async def test_calls_at_the_same_time_renew_the_token_once():
    await sign_in()
    expire(60)
    sent = []

    async def slow(url, **options):
        sent.append(url)
        await asyncio.sleep(0.05)
        return Response(200, {"access_token": "at-2", "refresh_token": "rt-2", "expires_in": 3600, "scope": PLAN_SCOPES})

    assert await asyncio.gather(chatgpt.access_token(fetch=slow), chatgpt.access_token(fetch=slow)) == ["at-2", "at-2"]
    assert sent == [chatgpt.TOKEN]


@pytest.mark.parametrize("code", ["invalid_grant", "refresh_token_reused", "refresh_token_expired"])
async def test_a_refused_renewal_ends_the_sign_in_and_keeps_the_registration(code):
    await sign_in()
    expire(60)
    with pytest.raises(SignInError, match="Sign in with ChatGPT again"):
        await chatgpt.access_token(fetch=fake_fetch({chatgpt.TOKEN: [Response(400, {"error": code})]}, []))
    assert not KeyStore().has("chatgpt")
    account = chatgpt.read_registry()["accounts"]["oaiapp_1"]
    # The next sign-in names the account, and its choices come back with it.
    assert account["id_token"]


async def test_a_registration_that_openai_no_longer_knows_is_dropped():
    await sign_in()
    expire(60)
    with pytest.raises(SignInError):
        await chatgpt.access_token(fetch=fake_fetch({chatgpt.TOKEN: [Response(401, {"error": "invalid_client"})]}, []))
    assert chatgpt.read_registry()["accounts"] == {}
    assert query_of(chatgpt.start(None, listen=False)["url"])["client_id"] == "dynamic_agent_client"


async def test_a_renewal_that_fails_for_a_while_keeps_the_token_until_it_expires():
    await sign_in()
    expire(60)
    assert await chatgpt.access_token(fetch=fake_fetch({chatgpt.TOKEN: [Response(503, {})]}, [])) == "at-1"
    expire(-10)
    with pytest.raises(SignInError, match="did not renew"):
        await chatgpt.access_token(fetch=fake_fetch({chatgpt.TOKEN: [Response(503, {})]}, []))
    assert KeyStore().get("chatgpt") == "at-1"


async def test_a_notebook_that_other_people_have_open_does_not_use_the_plan():
    await sign_in()
    connection.save(connection.Connection(provider="chatgpt", model="gpt-6.2-sol"))
    chatgpt.set_background(True)
    config = connection.for_request(Whybook(), {"others_present": True})
    with pytest.raises(SignInError, match="other people have open"):
        await connection.fresh_key(connection.load(config), config)
    assert "other people have open" in connection.readiness(config)["reason"]
    assert "other people have open" in connection.background_refused(config)
    alone = connection.for_request(Whybook(), {})
    assert await connection.fresh_key(connection.load(alone), alone) == "at-1"


async def test_the_sign_out_ends_the_session_at_openai_and_keeps_the_registration():
    await sign_in()
    chatgpt.set_background(True)
    revoke = "https://auth.openai.com/oauth/revoke"
    sent = []
    fetch = fake_fetch({chatgpt.DISCOVERY: [Response(200, {"revocation_endpoint": revoke})], revoke: [Response(200)]}, sent)
    assert await chatgpt.sign_out(fetch=fetch) is True
    assert form_of(sent[-1][1]) == {"token": "rt-1", "token_type_hint": "refresh_token", "client_id": "oaiapp_1"}
    assert not KeyStore().has("chatgpt")
    account = chatgpt.read_registry()["accounts"]["oaiapp_1"]
    assert account["subject"] == "user-1" and not {"id_token", "users", "background"} & set(account)
    query = query_of(chatgpt.start(None, listen=False)["url"])
    assert query["client_id"] == "oaiapp_1" and query["login_hint"] == "ana@example.org" and "id_token_hint" not in query


async def test_a_sign_out_that_openai_does_not_confirm_still_forgets_the_tokens():
    await sign_in()
    revoke = "https://auth.openai.com/oauth/revoke"
    answers = {chatgpt.DISCOVERY: [Response(200, {"revocation_endpoint": revoke})] * 3, revoke: [Response(503)] * 3}
    sent = []
    assert await chatgpt.sign_out(fetch=fake_fetch(answers, sent)) is False
    assert [url for url, _ in sent].count(revoke) == 3
    assert not KeyStore().has("chatgpt")


def test_the_models_are_those_that_the_catalogue_lists_for_display():
    catalogue = {
        "models": [
            {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2 Sol", "visibility": "list"},
            {"slug": "codex-auto-review", "display_name": "Review", "visibility": "hide"},
            {"slug": "gpt-6.2-luna", "visibility": "list"},
        ]
    }
    assert chatgpt.models_of(catalogue) == [
        {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol", "note": None},
        {"id": "gpt-6.2-luna", "label": "gpt-6.2-luna", "note": None},
    ]


@pytest.mark.parametrize(
    "message, words",
    [
        ("subscription_sharing_usage_limit_exceeded: You reached the limit.", chatgpt.USAGE),
        ("status_code: 403, model_name: m, body: {'error': {'code': 'subscription_sharing_user_not_eligible'}}", "ChatGPT Plus and Pro"),
        ("status_code: 400, model_name: m, body: {'error': {'code': 'subscription_sharing_unsupported_capability', 'param': 'tools[0]'}}", "(tools[0])"),
        ("chatpass_v2_scope_not_authorized", "allow Whybook to use the plan"),
        ("subscription_sharing_v3_new_code", "(subscription_sharing_v3_new_code)"),
    ],
)
def test_the_plans_refusals_say_what_to_do(message, words):
    assert words in model_client.reason(message, "ChatGPT: gpt-6.2-sol", chatgpt.RESOURCE, Whybook())


def test_only_a_failed_response_in_the_stream_is_read_as_one():
    assert chatgpt.failed_event(b'data: {"type":"response.output_text.delta","delta":"{\\"type\\":\\"error\\"}"}') is None
    assert chatgpt.failed_event(b'data: {"type":"response.completed","response":{"error":null}}') is None
    assert chatgpt.failed_event(b'data: {"type":"error","code":"subscription_sharing_user_unavailable","message":"Try later"}') == (
        "subscription_sharing_user_unavailable: Try later"
    )


def sse(events):
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()


RESPONSE = {
    "id": "resp_1",
    "object": "response",
    "created_at": 1,
    "model": "gpt-6.2-sol",
    "status": "in_progress",
    "output": [],
    "parallel_tool_calls": True,
    "tool_choice": "auto",
    "tools": [],
    "error": None,
    "incomplete_details": None,
    "instructions": None,
    "metadata": {},
}
CALL = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "final_result", "arguments": json.dumps({"x": 1}), "status": "completed"}
USAGE = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}
ANSWERED = [
    {"type": "response.created", "sequence_number": 0, "response": RESPONSE},
    {"type": "response.output_item.added", "sequence_number": 1, "output_index": 0, "item": {**CALL, "arguments": "", "status": "in_progress"}},
    {"type": "response.function_call_arguments.delta", "sequence_number": 2, "item_id": "fc_1", "output_index": 0, "delta": CALL["arguments"]},
    {"type": "response.output_item.done", "sequence_number": 3, "output_index": 0, "item": CALL},
    {"type": "response.completed", "sequence_number": 4, "response": {**RESPONSE, "status": "completed", "output": [CALL], "usage": USAGE}},
]
LIMITED = [
    {"type": "response.created", "sequence_number": 0, "response": RESPONSE},
    {
        "type": "response.failed",
        "sequence_number": 1,
        "response": {**RESPONSE, "status": "failed", "error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "You reached the limit."}},
    },
]


@pytest.fixture
def plan_route(monkeypatch):
    """The plan's route, answered by ``plan_route.answer``: the requests it got, with their headers and bodies."""
    route = type("Route", (), {"sent": [], "answer": None})()

    def handler(request):
        route.sent.append(request)
        return route.answer

    client = httpx2.AsyncClient(transport=chatgpt.watched(httpx2.MockTransport(handler)))
    monkeypatch.setattr(chatgpt, "http_client", lambda: client)
    return route


async def ask(key="at-1"):
    schema = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}
    chosen = connection.Connection(provider="chatgpt", model="gpt-6.2-sol")
    return [
        event
        async for event in model_client.structured_call(chosen, key, "Say x", schema=schema, system_prompt="Answer with x.", config=Whybook(), effort="low")
    ]


async def test_a_call_on_the_plan_streams_without_storage_and_costs_nothing(plan_route):
    await sign_in()
    plan_route.answer = httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(ANSWERED))
    result = (await ask())[-1]
    assert result["type"] == "result" and result["output"] == {"x": 1} and result["cost_usd"] is None
    [request] = plan_route.sent
    assert str(request.url) == "https://api.openai.com/v1/responses" and request.headers["Authorization"] == "Bearer at-1"
    body = json.loads(request.content)
    assert body["store"] is False and body["stream"] is True
    assert not {"temperature", "top_p", "max_output_tokens", "metadata", "user", "truncation", "background", "previous_response_id"} & set(body)
    assert "system" not in [item.get("role") for item in body["input"]]


async def test_a_usage_limit_inside_the_stream_says_where_to_manage_usage(plan_route):
    plan_route.answer = httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(LIMITED))
    error = (await ask())[-1]
    assert error["type"] == "error" and chatgpt.USAGE in error["message"]
    assert len(plan_route.sent) == 1


async def test_a_usage_limit_before_the_stream_is_not_asked_again(plan_route):
    refusal = {"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "You reached the limit.", "type": "usage_limit"}}
    plan_route.answer = httpx2.Response(429, json=refusal)
    error = (await ask())[-1]
    assert error["type"] == "error" and chatgpt.USAGE in error["message"]
    assert len(plan_route.sent) == 1


async def test_a_jupyterhub_server_does_not_offer_the_sign_in(jp_fetch, monkeypatch):
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/user/ana/")
    state = json.loads((await jp_fetch("whybook", "connection")).body)
    assert state["chatgpt"]["offered"] is False and "JupyterHub" in state["chatgpt"]["why_not"]
    with pytest.raises(HTTPClientError) as error:
        await jp_fetch("whybook", "auth", "chatgpt", method="POST", body="{}")
    assert error.value.code == 403


async def test_a_jupyterhub_server_does_not_use_a_sign_in_that_it_finds_in_the_data_folder(monkeypatch):
    await sign_in()
    connection.save(connection.Connection(provider="chatgpt", model="gpt-6.2-sol"))
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub")
    with pytest.raises(SignInError, match="JupyterHub"):
        await chatgpt.token_for()
    status = connection.readiness(Whybook())
    assert status["available"] is False and "JupyterHub" in status["reason"]


async def test_the_routes_sign_in_with_a_pasted_address_and_sign_out(jp_fetch, fake_http):
    started = json.loads((await jp_fetch("whybook", "auth", "chatgpt", method="POST", body=json.dumps({"account": None}))).body)
    flow = chatgpt.FLOWS[started["state"]]
    fake_http.answers = {chatgpt.TOKEN: [Response(200, tokens(flow))], chatgpt.JWKS: [Response(200, jwks())]}
    address = f"{started['redirect_uri']}?{urlencode({'code': 'c1', 'state': started['state'], 'client_id': 'oaiapp_1'})}"
    state = json.loads((await jp_fetch("whybook", "auth", "chatgpt", "paste", method="POST", body=json.dumps({"state": started["state"], "address": address}))).body)
    assert "at-1" not in json.dumps(state) and "rt-1" not in json.dumps(state)
    assert state["chatgpt"]["active"] == {"id": "oaiapp_1", "label": "ana@example.org", "background": False}
    state = json.loads((await jp_fetch("whybook", "auth", "chatgpt", "choices", method="POST", body=json.dumps({"background": True, "welcomed": True}))).body)
    assert state["chatgpt"]["active"]["background"] is True and state["chatgpt"]["welcomed"] is True
    revoke = "https://auth.openai.com/oauth/revoke"
    fake_http.answers = {chatgpt.DISCOVERY: [Response(200, {"revocation_endpoint": revoke})], revoke: [Response(200)]}
    state = json.loads((await jp_fetch("whybook", "auth", "signout", method="POST", body=json.dumps({"provider": "chatgpt"}))).body)
    assert state["revoked"] is True and state["chatgpt"]["active"] is None
    assert state["chatgpt"]["accounts"] == [{"id": "oaiapp_1", "label": "ana@example.org"}]


async def test_the_background_tasks_wait_for_the_analysts_yes(jp_fetch):
    await sign_in()
    connection.save(connection.Connection(provider="chatgpt", model="gpt-6.2-sol"))
    titles = json.dumps({"model": "remote", "cells": [{"id": "c1", "code": "df.describe()"}]})
    with pytest.raises(HTTPClientError) as error:
        await jp_fetch("whybook", "cells", "title", method="POST", body=titles)
    assert error.value.code == 403 and "Also in the background" in json.loads(error.value.response.body)["message"]
    status = json.loads((await jp_fetch("whybook", "connection")).body)
    assert status["readiness"]["available"] is True


async def test_a_title_in_a_notebook_that_other_people_have_open_waits(jp_fetch):
    await sign_in()
    connection.save(connection.Connection(provider="chatgpt", model="gpt-6.2-sol"))
    chatgpt.set_background(True)
    titles = json.dumps({"model": "remote", "cells": [{"id": "c1", "code": "df.describe()"}], "others_present": True})
    with pytest.raises(HTTPClientError) as error:
        await jp_fetch("whybook", "cells", "title", method="POST", body=titles)
    assert error.value.code == 403 and "other people have open" in json.loads(error.value.response.body)["message"]
