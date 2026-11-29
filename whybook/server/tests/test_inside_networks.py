"""The networks of an organisation that an administrator names (c.Whybook.inside_networks).

A model server counts as running on this machine or in its network by its address: a loopback, a private
or a link-local one. A company's own servers can have other addresses, such as global IPv6 ones or those
of a VPN, and a name of the company's DNS can have one of each. The administrator names those networks,
and a server there counts as inside: under "all-local", and for the prompts that the masking of secrets
and the privacy guard leave as written. No request leaves this machine: the model client is a fake, and
a host name is looked up only where the test gives the answer.
"""

import json

import pytest
from traitlets import TraitError

from whybook.server import connection, model_client, network
from whybook.server.config import Whybook
from whybook.server.connection import Connection

# Addresses of TEST-NET-3 and TEST-NET-2 (RFC 5737), and of the range for documentation of RFC 3849.
OUTSIDE = "https://203.0.113.7/v1"
PROMPT = json.dumps({"question": "Why did patient P042, aged 67, with diabetes stop the opioid on 2025-03-14?", "cell": 'password = "Tr0ub4dor&3"'})


@pytest.fixture(autouse=True)
def no_named_network(monkeypatch):
    """Each test starts with no network of an organisation, and a host name that no test answers for fails the test."""

    def refuse(host, port):
        raise AssertionError(f"the test looked up {host}")

    monkeypatch.setattr(network, "_own", ())
    monkeypatch.setattr(network, "_names", {})
    monkeypatch.setattr(network, "addresses", refuse)


def test_an_address_in_a_named_network_is_inside():
    assert not network.on_network(OUTSIDE)
    network.register(["203.0.113.0/24"])
    assert network.on_network(OUTSIDE)


def test_an_address_in_no_named_network_stays_outside():
    network.register(["203.0.113.0/24"])
    assert not network.on_network("https://198.51.100.9/v1")


def test_a_named_ipv6_network_holds_its_addresses_alone():
    network.register(["2001:db8:1::/48"])
    assert network.on_network("https://[2001:db8:1::15]/v1")
    assert not network.on_network("https://[2001:db8:2::15]/v1")


def test_a_name_with_a_private_address_and_a_named_global_one_is_inside(monkeypatch):
    # A dual-stack name of a company's DNS: every address has to be inside.
    monkeypatch.setattr(network, "addresses", lambda host, port: ["10.2.0.15", "2001:db8:1::15"])
    assert not network.on_network("https://llm.corp.example/v1")
    network.register(["2001:db8:1::/48"])
    assert network.on_network("https://llm.corp.example/v1")


def test_the_networks_of_the_setting_reach_the_address_check_one_by_one():
    network.register(Whybook(inside_networks=["203.0.113.0/24", "100.64.0.0/10"]).inside_networks)
    assert network.on_network(OUTSIDE) and network.on_network("http://100.100.1.2:11434/v1")


@pytest.mark.parametrize("value", ["corp.example", "10.0.0.0/33", "0.0.0.0/0", "::/0", ""])
def test_the_setting_refuses_a_text_that_names_no_network_or_every_address(value):
    with pytest.raises(TraitError):
        Whybook(inside_networks=[value])


def test_a_server_in_a_named_network_is_no_longer_refused_where_all_models_stay_in_the_network():
    config = Whybook(way_to_use_models="all-local")
    server = Connection.from_json({"provider": "vllm", "base_url": OUTSIDE, "model": "m"})
    assert connection.outside(server, config) == "vLLM runs outside this machine and its network"
    network.register(["203.0.113.0/24"])
    assert connection.outside(server, config) is None


async def test_a_server_in_a_named_network_gets_the_prompt_as_written(monkeypatch):
    prompts = []

    async def by_pydantic(chosen, key, prompt, **options):
        prompts.append(prompt)
        yield {"type": "result", "output": {}, "model": chosen.model, "cost_usd": None}

    monkeypatch.setattr(model_client, "structured_call", by_pydantic)
    network.register(["203.0.113.0/24"])
    connection.save(Connection.from_json({"provider": "vllm", "base_url": OUTSIDE, "model": "m"}))
    config = connection.for_request(Whybook(review_guard="reject"), {})
    found = [event async for event in connection.structured_call(PROMPT, schema={}, system_prompt="s", config=config, effort="low")]
    assert prompts == [PROMPT]
    assert [event["type"] for event in found] == ["result"]


@pytest.fixture
def jp_server_config(jp_server_config):
    return {**jp_server_config, "Whybook": {"inside_networks": ["203.0.113.0/24"]}}


async def test_the_server_takes_the_networks_from_its_configuration(jp_serverapp):
    assert network.on_network(OUTSIDE)
