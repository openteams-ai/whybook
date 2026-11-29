"""The name that a placeholder gives to a key of the AI models panel (masking.known_values).

A key typed for a model server is kept under the server's URL, and a URL can
hold a user and a password.
"""

import os

import pytest

from whybook.server import masking
from whybook.server.keystore import KeyStore

SERVER_KEY = "srv-0123456789abcdef0123"


@pytest.fixture(autouse=True)
def server(monkeypatch):
    """No token or root folder of a Jupyter server that an earlier test started, and no secret of the developer's environment."""
    monkeypatch.setattr(masking, "_server", {})
    for name in list(os.environ):
        if masking.secret_name(name):
            monkeypatch.delenv(name)


def masked(text: str) -> str:
    return masking.Masker(masking.known_values()).text(text)[0]


def test_a_servers_key_is_named_by_its_provider_and_host():
    KeyStore().set("vllm http://10.0.0.5:8000/v1", SERVER_KEY)
    assert masked(f"401 for {SERVER_KEY}") == "401 for [secret: vllm 10.0.0.5 key]"


def test_a_placeholder_holds_no_user_or_password_of_a_servers_url():
    KeyStore().set("vllm http://analyst:Summer2026x@10.0.0.5:8000/v1", SERVER_KEY)
    assert masked(f"401 for {SERVER_KEY}") == "401 for [secret: vllm 10.0.0.5 key]"


def test_a_providers_key_keeps_the_providers_name():
    KeyStore().set("openrouter", SERVER_KEY)
    assert masked(f"401 for {SERVER_KEY}") == "401 for [secret: openrouter key]"
