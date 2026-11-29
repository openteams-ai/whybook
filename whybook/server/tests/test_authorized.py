"""Every route of Whybook asks the Jupyter server's Authorizer, as the server's own routes do (routes.py).

A server whose Authorizer allows a user less than everything, such as a
read-only user of a shared server, refuses that user what it does not allow.
"""

import json

import pytest
import tornado.web
from jupyter_server.auth import Authorizer
from tornado.httpclient import HTTPClientError

from whybook.server import providers, routes
from whybook.server.config import Whybook


class Nothing(Authorizer):
    """A user who may do nothing, on any resource."""

    def is_authorized(self, handler, user, action, resource):
        return False


class OnlyRead(Authorizer):
    """A user who may read and do nothing else. ``asked`` keeps each action and resource that the server asked about."""

    def is_authorized(self, handler, user, action, resource):
        self.asked = [*getattr(self, "asked", []), (action, resource)]
        return action == "read"


@pytest.fixture
def authorizer():
    return Nothing


@pytest.fixture
def jp_server_config(jp_server_config, authorizer):
    return {"ServerApp": {**jp_server_config["ServerApp"], "authorizer_class": authorizer}}


@pytest.fixture(autouse=True)
def no_probe(monkeypatch):
    """A route that ran without asking the Authorizer would probe this machine's model servers: it fails instead."""

    async def refuse(*args, **kwargs):
        raise AssertionError("a route ran without asking the Authorizer")

    monkeypatch.setattr(providers, "discover", refuse)


def whybook_routes():
    """Each method and path that setup_route_handlers serves, the path without the server's base URL."""

    class App:
        settings = {"base_url": "/"}

        def add_handlers(self, host, handlers):
            self.handlers = handlers

    app = App()
    routes.setup_route_handlers(app, Whybook())
    found = []
    for pattern, handler, _ in app.handlers:
        spec = tornado.web.URLSpec(pattern, handler)
        # A part of the path that the pattern matches, such as the state of a sign-in.
        path = spec.reverse(*["x"] * spec.regex.groups).lstrip("/")
        for method in ("get", "post", "put", "patch", "delete"):
            if getattr(handler, method) is not getattr(tornado.web.RequestHandler, method):
                found.append((method.upper(), path))
    return found


async def status_of(jp_fetch, path, method, body=None):
    try:
        return (await jp_fetch(path, method=method, body=body)).code
    except HTTPClientError as error:
        return error.code


async def test_a_user_who_may_do_nothing_is_refused_every_route(jp_fetch):
    answers = {}
    for method, path in whybook_routes():
        # A body that is not JSON: a route that does not ask the Authorizer refuses it before it changes anything.
        answers[f"{method} {path}"] = await status_of(jp_fetch, path, method, None if method == "GET" else b"not JSON")
    assert "POST whybook/connection" in answers
    assert {route: code for route, code in answers.items() if code != 403} == {}


@pytest.mark.parametrize("authorizer", [OnlyRead])
async def test_a_user_who_may_read_gets_the_status(jp_fetch, jp_serverapp):
    assert await status_of(jp_fetch, "whybook/status", "GET") == 200
    assert ("read", "whybook") in getattr(jp_serverapp.authorizer, "asked", [])


@pytest.mark.parametrize("authorizer", [OnlyRead])
async def test_a_user_who_may_only_read_cannot_change_the_connection(jp_fetch, whybook_data):
    chosen = {"provider": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "local": True, "model": "any", "key": "key-chosen-by-a-reader-0000", "check": False}
    assert await status_of(jp_fetch, "whybook/connection", "POST", json.dumps(chosen)) == 403
    assert not (whybook_data / "connection.json").exists()
