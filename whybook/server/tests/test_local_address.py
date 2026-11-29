"""A model server called local whose address is outside this machine and its network.

The panel's vLLM, Ollama, LM Studio and llama.cpp rows count as local at any URL, and an
OpenAI-compatible server when the analyst ticks the box. When the address of such a server
is outside, each prompt to it has its secrets masked and goes through the privacy guard, as
for any model on another machine. The server fixes the guard to reject
(c.Whybook.review_guard). No request leaves this machine: the model client is a fake that
keeps what it would have sent, and every address is an IP address, so no host name is
looked up.
"""

import json

import pytest

from whybook.server import agent, connection, model_client, network
from whybook.server.config import Whybook
from whybook.server.connection import Connection

from .test_agent import drive

# An address of TEST-NET-3 (RFC 5737): outside this machine and its network.
OUTSIDE = "https://203.0.113.7/v1"
QUESTION = "Why did patient P042, aged 67, with diabetes stop the opioid on 2025-03-14?"
CELL = 'password = "Tr0ub4dor&3"'
PROMPT = json.dumps({"question": QUESTION, "cell": CELL})


@pytest.fixture(autouse=True)
def no_lookup(monkeypatch):
    """A test that would look a host name up fails instead."""

    def refuse(host, port):
        raise AssertionError(f"the test looked up {host}")

    monkeypatch.setattr(network, "addresses", refuse)
    monkeypatch.setattr(network, "_names", {})


@pytest.fixture
def sent(monkeypatch):
    """The prompts that structured calls send to the connected model, from a fake call."""
    prompts = []

    async def by_pydantic(chosen, key, prompt, **options):
        prompts.append(prompt)
        yield {"type": "result", "output": {}, "model": chosen.model, "cost_usd": None}

    monkeypatch.setattr(model_client, "structured_call", by_pydantic)
    return prompts


def fixed():
    """A request's config on a server that fixes the guard to reject."""
    return connection.for_request(Whybook(review_guard="reject"), {})


async def structured(prompt):
    return [event async for event in connection.structured_call(prompt, schema={}, system_prompt="s", config=fixed(), effort="low")]


async def test_vllm_at_an_address_outside_gets_a_masked_prompt_that_the_guard_read(sent):
    connection.save(Connection.from_json({"provider": "vllm", "base_url": OUTSIDE, "model": "m"}))
    found = await structured(PROMPT)
    assert "guard_held" in [event["type"] for event in found]
    assert "P042" not in sent[0] and "[identifier]" in sent[0]
    assert "Tr0ub4dor&3" not in sent[0] and "[secret: password]" in sent[0]


async def test_an_openai_compatible_server_outside_called_local_gets_a_masked_prompt_that_the_guard_read(sent):
    connection.save(Connection.from_json({"provider": "openai-compatible", "base_url": OUTSIDE, "local": True, "model": "m"}))
    found = await structured(PROMPT)
    assert "guard_held" in [event["type"] for event in found]
    assert "P042" not in sent[0] and "[identifier]" in sent[0]
    assert "Tr0ub4dor&3" not in sent[0] and "[secret: password]" in sent[0]


async def test_an_agent_on_a_server_outside_reads_masked_text_that_the_guard_read():
    connection.save(Connection.from_json({"provider": "vllm", "base_url": OUTSIDE, "model": "m"}))
    config = fixed()
    read = {}

    async def driver(run, asked, config):
        read["prompt"] = asked.prompt()
        read["result"] = json.dumps(await run.call("run_cell", {"title": "Rows", "code": "visits.head()"}))
        return {"type": "result", "answer": "a", "cells": [], "follow_up": [], "model": "m", "cost_usd": None}

    asked = agent.AgentRequest.from_json(
        {"question": {"text": QUESTION, "type": "descriptive"}, "variables": [], "packages": {}, "cells": [], "cell": {"label": "[1]", "source": CELL}}, config
    )
    printed = {"status": "ok", "cell": "[2]", "outputs": [{"kind": "text", "text": "patient P042, aged 67, diabetes\nDB_PASSWORD=hunter2hunter2"}]}
    found = await drive(agent.run_events(asked, config, driver), [printed])
    assert "guard_held" in [event["type"] for event in found]
    assert "P042" not in read["prompt"] and "Tr0ub4dor&3" not in read["prompt"]
    assert "P042" not in read["result"] and "hunter2hunter2" not in read["result"]


async def test_a_server_at_127_0_0_1_gets_the_prompt_as_written(sent):
    connection.save(Connection.from_json({"provider": "vllm", "base_url": "http://127.0.0.1:8000/v1", "model": "m"}))
    found = await structured(PROMPT)
    assert sent == [PROMPT]
    assert [event["type"] for event in found] == ["result"]
