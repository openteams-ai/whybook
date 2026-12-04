"""The model servers that an administrator lists (c.Whybook.inside_servers).

A model server counts as running on this machine or in its network by its address. A server at a private
address can still send each prompt on to a hosted model, as a proxy does. When the administrator lists
the model servers, a server counts as inside only when its URL is one of them, and its address still
has to be inside: under "all-local", for the data that stays here, and for the prompts that the masking
of secrets and the privacy guard leave as written. No request leaves this machine: the model client is a
fake, and a host name is looked up only where the test gives the answer.
"""

import json

import pytest
from tornado.httpclient import HTTPClientError
from traitlets import TraitError

from whybook.server import connection, decision_models, model_client, network, privacy
from whybook.server.config import Whybook
from whybook.server.connection import Connection
from whybook.server.keystore import KeyStore

# The administrator's vLLM, and a proxy beside it that sends prompts on to a hosted model.
VLLM = "http://10.2.0.15:8000/v1"
PROXY = "http://10.2.0.20:4000/v1"
ALL_LOCAL = Whybook(way_to_use_models="all-local")
PROMPT = json.dumps({"question": "Why did patient P042, aged 67, with diabetes stop the opioid on 2025-03-14?", "cell": 'password = "Tr0ub4dor&3"'})


@pytest.fixture(autouse=True)
def no_list(monkeypatch):
    """Each test starts with no list and no named network, and a host name that no test answers for fails the test."""

    def refuse(host, port):
        raise AssertionError(f"the test looked up {host}")

    monkeypatch.setattr(network, "_own", ())
    monkeypatch.setattr(network, "_servers", ())
    monkeypatch.setattr(network, "_names", {})
    monkeypatch.setattr(network, "addresses", refuse)


@pytest.fixture
def corp_dns(monkeypatch):
    """The company's DNS: ml.corp.example is a private address."""
    monkeypatch.setattr(network, "addresses", lambda host, port: ["10.2.0.9"])


@pytest.fixture
def sent(monkeypatch):
    """The prompts that structured calls send to the connected model, from a fake call."""
    prompts = []

    async def by_pydantic(chosen, key, prompt, **options):
        prompts.append(prompt)
        yield {"type": "result", "output": {}, "model": chosen.model, "cost_usd": None}

    monkeypatch.setattr(model_client, "structured_call", by_pydantic)
    return prompts


async def structured(prompt):
    config = connection.for_request(Whybook(review_guard="reject"), {})
    return [event async for event in connection.structured_call(prompt, schema={}, system_prompt="s", config=config, effort="low")]


def test_a_listed_server_is_inside():
    network.register([], [VLLM])
    assert network.on_network(VLLM)


def test_a_proxy_at_a_private_address_that_the_list_leaves_out_is_outside():
    assert network.on_network(PROXY)
    network.register([], [VLLM])
    assert not network.on_network(PROXY)


def test_a_proxy_on_another_port_of_a_listed_host_is_outside():
    network.register([], ["http://10.2.0.15:8000"])
    assert not network.on_network("http://10.2.0.15:4000/v1")


def test_an_entry_holds_the_paths_under_its_own_path(corp_dns):
    network.register([], ["https://ml.corp.example/vllm"])
    inside = ["https://ml.corp.example/vllm/v1", "https://ml.corp.example/vllm", "https://ML.corp.example./vllm/v1/"]
    outside = ["https://ml.corp.example/vllm2/v1", "https://ml.corp.example/azure/v1", "https://ml.corp.example/v1"]
    assert [url for url in inside if not network.on_network(url)] == []
    assert [url for url in outside if network.on_network(url)] == []


@pytest.mark.parametrize(
    "url",
    [
        # The OpenAI client sends this to /azure/v1/chat/completions.
        "https://ml.corp.example/vllm/../azure/v1",
        # A proxy may decode the escapes, and then reads /azure/v1 too.
        "https://ml.corp.example/vllm/%2e%2e/azure/v1",
        "https://ml.corp.example/vllm%2F..%2Fazure/v1",
        "https://ml.corp.example/vllm//v1",
    ],
)
def test_a_path_that_a_client_or_a_proxy_can_read_as_another_is_outside(corp_dns, url):
    network.register([], ["https://ml.corp.example/vllm"])
    assert not network.on_network(url)


def test_http_to_a_server_listed_with_https_is_outside(corp_dns):
    # The same port: the prompt would cross the network as plain text.
    network.register([], ["https://ml.corp.example:8443/v1"])
    assert not network.on_network("http://ml.corp.example:8443/v1")


def test_localhost_is_one_host_with_its_ipv4_and_ipv6_addresses():
    network.register([], ["http://localhost:11434"])
    # Ollama's own URL in the AI models panel is the first.
    found = [network.on_network(url) for url in ("http://127.0.0.1:11434/v1", "http://[::1]:11434/v1", "http://LOCALHOST:11434/v1")]
    assert found == [True, True, True]


def test_a_listed_server_at_an_address_outside_stays_outside():
    network.register([], ["https://203.0.113.7/v1"])
    assert not network.on_network("https://203.0.113.7/v1")


def test_a_listed_server_in_a_named_network_is_inside():
    network.register(["203.0.113.0/24"], ["https://203.0.113.7/v1"])
    assert network.on_network("https://203.0.113.7/v1")


@pytest.mark.parametrize(
    "value",
    [
        "llm.corp.example",
        "10.2.0.15:8000",
        "ftp://10.2.0.15/v1",
        "https://analyst:secret@llm.corp.example/v1",
        "https://llm.corp.example/v1?key=x",
        "https://llm.corp.example/v1#models",
        "https://llm.corp.example/vllm/../v1",
        "https://llm.corp.example:99999/v1",
        "",
    ],
)
def test_the_setting_refuses_a_text_that_names_no_model_server(value):
    with pytest.raises(TraitError):
        Whybook(inside_servers=[value])


@pytest.mark.parametrize(
    "data, reason",
    [
        ({"provider": "openai-compatible", "model": "m", "base_url": PROXY, "local": True}, f"The server at {PROXY} is not listed in c.Whybook.inside_servers"),
        ({"provider": "ollama", "model": "qwen3:8b"}, "Ollama at http://127.0.0.1:11434/v1 is not listed in c.Whybook.inside_servers"),
    ],
)
def test_all_local_refuses_a_server_that_the_list_leaves_out_with_the_listed_ones(data, reason):
    network.register([], [VLLM])
    setup = f'The server sets c.Whybook.way_to_use_models = "all-local": in the AI models panel, connect one of the model servers of c.Whybook.inside_servers: {VLLM}.'
    assert connection.unavailable(Connection.from_json(data), ALL_LOCAL) == (reason, setup)


async def test_a_server_that_the_list_leaves_out_gets_a_masked_prompt_that_the_guard_read(sent):
    network.register([], [VLLM])
    connection.save(Connection.from_json({"provider": "vllm", "base_url": PROXY, "model": "m"}))
    found = await structured(PROMPT)
    assert "guard_held" in [event["type"] for event in found]
    assert "P042" not in sent[0] and "Tr0ub4dor&3" not in sent[0]


async def test_a_listed_server_gets_the_prompt_as_written(sent):
    network.register([], [VLLM])
    connection.save(Connection.from_json({"provider": "vllm", "base_url": VLLM, "model": "m"}))
    found = await structured(PROMPT)
    assert sent == [PROMPT]
    assert [event["type"] for event in found] == ["result"]


def test_the_list_keeps_the_data_from_a_server_that_it_leaves_out_where_the_analyst_keeps_it_here():
    # The analyst's setting "Keep data on this machine", with no lock of the server: the analyst's word let Ollama read the data.
    connection.save(Connection.from_json({"provider": "ollama", "model": "qwen3:8b"}))
    request = {"keep_data_local": True}
    assert not privacy.keep_local_for_remote(Whybook(), request)
    network.register([], [VLLM])
    assert privacy.keep_local_for_remote(Whybook(), request)


def test_the_panel_shows_a_server_that_the_list_leaves_out_as_a_model_elsewhere():
    connection.save(Connection.from_json({"provider": "ollama", "model": "qwen3:8b"}))
    assert connection.readiness(Whybook())["local"] is True
    network.register([], [VLLM])
    assert connection.readiness(Whybook())["local"] is False


def test_typesafe_at_a_url_that_the_list_leaves_out_cannot_answer_where_all_models_stay_in_the_network():
    KeyStore().set("openrouter", "sk-or-v1-test", signin="openrouter")
    config = Whybook(way_to_use_models="all-local", typesafe_api_key="ts-test", typesafe_base_url="http://10.0.0.7:9000")
    network.register([], [VLLM])
    assert decision_models.status(config)["jev"]["reason"] == decision_models.UNLISTED
    network.register([], [VLLM, "http://10.0.0.7:9000"])
    assert decision_models.status(config)["jev"]["available"] is True


@pytest.fixture
def jp_server_config(jp_server_config):
    return {**jp_server_config, "Whybook": {"way_to_use_models": "all-local", "inside_servers": [VLLM]}}


async def test_the_server_takes_the_list_from_its_configuration(jp_serverapp):
    assert network.listed_servers() == (VLLM,)


async def test_the_route_refuses_a_server_that_the_list_leaves_out_with_the_listed_ones(jp_fetch):
    body = {"provider": "openai-compatible", "model": "m", "base_url": PROXY, "local": True}
    with pytest.raises(HTTPClientError) as error:
        await jp_fetch("whybook", "connection", method="POST", body=json.dumps(body))
    message = json.loads(error.value.response.body)["message"]
    only = f'The server allows only the model servers of c.Whybook.inside_servers, with c.Whybook.way_to_use_models = "all-local": {VLLM}.'
    assert (error.value.code, message) == (403, f"The server at {PROXY} is not listed in c.Whybook.inside_servers. {only}")
