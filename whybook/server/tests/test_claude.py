"""The structured Claude call, with a fake Agent SDK: no call reaches Claude."""

import json
import sys
import types
from dataclasses import dataclass, field

import pytest

from whybook.server import claude
from whybook.server.config import Whybook
from whybook.server.solve import SCHEMA, SYSTEM_PROMPT

CELL = {"summary": "Pain by week", "code": "x = 1", "assumptions": ["modelling: means"], "follow_up": []}
# An answer whose one key is a list, as of questions.
QUESTION = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False}
LIST_SCHEMA = {"type": "object", "properties": {"questions": {"type": "array", "items": QUESTION}}, "required": ["questions"], "additionalProperties": False}
LIST = {"questions": [{"text": "Does pain fall with week?"}, {"text": 'Is the "arm" effect real?'}]}


class FakeSDKError(Exception):
    pass


@dataclass
class ResultMessage:
    is_error: bool = False
    structured_output: object = None
    result: str | None = None
    errors: list = field(default_factory=list)
    subtype: str = "success"
    total_cost_usd: float = 0.01


@dataclass
class ThinkingBlock:
    thinking: str
    signature: str = ""


@dataclass
class TextBlock:
    text: str


@dataclass
class AssistantMessage:
    content: list


@dataclass
class HookMatcher:
    matcher: str | None = None
    hooks: list = field(default_factory=list)


def fake_sdk(replies):
    """An SDK whose query() answers with the next reply: a ResultMessage or an exception."""
    module = types.ModuleType("claude_agent_sdk")
    module.calls = []
    module.options = []

    class ClaudeAgentOptions:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)
            module.options.append(self)

    async def query(prompt, options):
        module.calls.append({"prompt": prompt, "structured": options.output_format is not None})
        reply = replies[len(module.calls) - 1]
        if isinstance(reply, Exception):
            raise reply
        # A list is the messages of one call, in order.
        for message in reply if isinstance(reply, list) else [reply]:
            yield message

    module.ClaudeSDKError = FakeSDKError
    module.ClaudeAgentOptions = ClaudeAgentOptions
    module.SystemMessage = type("SystemMessage", (), {})
    module.AssistantMessage = AssistantMessage
    module.ThinkingBlock = ThinkingBlock
    module.TextBlock = TextBlock
    module.ResultMessage = ResultMessage
    module.HookMatcher = HookMatcher
    module.query = query
    return module


async def events_of(monkeypatch, replies):
    sdk = fake_sdk(replies)
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
    events = [e async for e in claude.structured_call("{}", schema=SCHEMA, system_prompt="s", config=Whybook(), effort="low")]
    return events, sdk.calls


def test_the_prompt_asks_for_one_object_with_every_key():
    assert "one JSON object" in SYSTEM_PROMPT
    for key in SCHEMA["required"]:
        assert f'"{key}"' in SYSTEM_PROMPT


def test_schema_check_reports_an_item_sent_instead_of_the_object():
    problems = claude.matches({"text": "an assumption", "kind": "data"}, SCHEMA)
    assert "root lacks 'summary'" in problems
    assert "root has an unknown key 'kind'" in problems
    assert claude.matches(CELL, SCHEMA) == []
    # The lists hold strings: an assumption is never an object to send in place of the answer.
    assert SCHEMA["properties"]["assumptions"]["items"] == {"type": "string"}


@pytest.mark.parametrize("text", [json.dumps(LIST), json.dumps(LIST["questions"])], ids=["the whole answer once more", "the list alone"])
def test_a_list_that_came_as_json_text_is_read(text):
    assert claude.read_lists({"questions": text}, LIST_SCHEMA) == LIST


@pytest.mark.parametrize("text", ["Does pain fall with week?", '[{"text": 1}]', '{"questions": "[]"}', '{"answers": []}', '"[]"'])
def test_a_text_that_holds_no_list_of_the_schema_stays_as_it_came(text):
    answer = {"questions": text}
    assert claude.read_lists(answer, LIST_SCHEMA) is answer


def test_an_answer_that_fits_the_schema_keeps_its_text():
    # The code of a cell can be a JSON text itself.
    answer = {**CELL, "code": '["A", "B"]'}
    assert claude.read_lists(answer, SCHEMA) is answer


async def before_the_check(monkeypatch, answer):
    """What the hook of a structured call tells the CLI to check in place of this answer, or None for the answer itself."""
    sdk = fake_sdk([ResultMessage(structured_output=LIST)])
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
    [event async for event in claude.structured_call("{}", schema=LIST_SCHEMA, system_prompt="s", config=Whybook(), effort="low")]
    [matcher] = sdk.options[0].hooks["PreToolUse"]
    assert matcher.matcher == "StructuredOutput"
    reply = await matcher.hooks[0]({"tool_name": "StructuredOutput", "tool_input": answer}, "toolu_1", {"signal": None})
    return reply["hookSpecificOutput"]["updatedInput"] if reply else None


async def test_the_cli_checks_the_list_that_came_as_text_once_it_is_read(monkeypatch):
    assert await before_the_check(monkeypatch, {"questions": json.dumps(LIST)}) == LIST


@pytest.mark.parametrize("answer", [LIST, {"questions": "no list"}], ids=["fits the schema", "holds no list"])
async def test_the_cli_checks_any_other_answer_as_it_came(monkeypatch, answer):
    assert await before_the_check(monkeypatch, answer) is None


async def test_a_structured_output_failure_retries_as_plain_json(monkeypatch):
    failure = FakeSDKError("Claude Code returned an error result: Failed to provide valid structured output after 5 attempts")
    events, calls = await events_of(monkeypatch, [failure, ResultMessage(result='Here it is:\n```json\n{"summary": "Pain by week", "code": "x = 1", "assumptions": ["modelling: means"], "follow_up": []}\n```')])
    assert [c["structured"] for c in calls] == [True, False]
    assert events[-1]["type"] == "result"
    assert events[-1]["output"] == CELL


async def test_every_attempt_sends_the_prompt_to_the_cli_as_written(monkeypatch):
    # Without verbatim_prompts, the CLI reads the file of an @path in the notebook's text and sends it with the prompt.
    failure = FakeSDKError("Claude Code returned an error result: Failed to provide valid structured output after 5 attempts")
    sdk = fake_sdk([failure, ResultMessage(result='{"summary": "s", "code": "x = 1", "assumptions": [], "follow_up": []}')])
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
    [e async for e in claude.structured_call("{}", schema=SCHEMA, system_prompt="s", config=Whybook(), effort="low")]
    assert [getattr(options, "verbatim_prompts", False) for options in sdk.options] == [True, True]


async def test_a_retry_that_breaks_the_schema_is_an_error(monkeypatch):
    failure = ResultMessage(is_error=True, errors=["Failed to provide valid structured output after 5 attempts"])
    events, _ = await events_of(monkeypatch, [failure, ResultMessage(result='{"text": "one assumption", "kind": "data"}')])
    assert events[-1]["type"] == "error"
    assert "does not match the schema" in events[-1]["message"]


async def test_other_errors_are_not_retried(monkeypatch):
    events, calls = await events_of(monkeypatch, [ResultMessage(is_error=True, errors=["budget exceeded"])])
    assert len(calls) == 1
    # A call that failed after it reached the model says what it cost.
    assert events[-1] == {"type": "error", "message": "budget exceeded", "elapsed": events[-1]["elapsed"], "cost_usd": 0.01}


async def test_an_answer_in_words_says_so(monkeypatch):
    # The CLI ends such a call with the subtype "success" and no structured output.
    events, calls = await events_of(monkeypatch, [ResultMessage(result="The analysis looks sound to me.")])
    assert len(calls) == 1
    assert (events[-1]["type"], events[-1]["message"]) == ("error", "The AI model answered in words, and not in the form asked for.")


async def test_an_error_of_the_api_keeps_its_words(monkeypatch):
    # The CLI gives it the subtype "success" too, and its words in the result.
    events, _ = await events_of(monkeypatch, [ResultMessage(is_error=True, result="API Error: 529 Overloaded")])
    assert events[-1]["message"] == "API Error: 529 Overloaded"


async def test_a_retry_costs_what_both_attempts_cost(monkeypatch):
    # The structured attempt failed after it cost $0.03; the retry as plain JSON cost $0.01.
    failure = ResultMessage(is_error=True, errors=["Failed to provide valid structured output after 5 attempts"], total_cost_usd=0.03)
    answer = ResultMessage(result='{"summary": "Pain by week", "code": "x = 1", "assumptions": ["modelling: means"], "follow_up": []}')
    events, _ = await events_of(monkeypatch, [failure, answer])
    assert events[-1]["type"] == "result"
    assert events[-1]["cost_usd"] == 0.04
    # An exception of the SDK after a paid attempt keeps what that attempt cost.
    events, _ = await events_of(monkeypatch, [failure, FakeSDKError("the CLI went away")])
    assert (events[-1]["type"], events[-1]["cost_usd"]) == ("error", 0.03)


async def test_a_retry_stopped_by_the_cost_cap_says_so_in_short(monkeypatch):
    failure = FakeSDKError("Claude Code returned an error result: Failed to provide valid structured output after 5 attempts")
    budget = ResultMessage(is_error=True, errors=["Claude Code returned an error result: Reached maximum budget ($0.5)"])
    events, _ = await events_of(monkeypatch, [failure, budget])
    assert events[-1]["message"] == (
        "The AI model's answer did not have the form asked for, and a second try failed: "
        "the call reached its cost cap of $0.50 (c.Whybook.claude_budget_usd)."
    )



def with_a_cap_of_its_own():
    """The config of a call that review_budget_usd caps, and not claude_budget_usd."""
    config = Whybook(review_budget_usd=2.5)
    config.budget_setting = "review_budget_usd"
    return config


async def test_the_cli_stops_a_call_at_the_cap_of_its_setting(monkeypatch):
    sdk = fake_sdk([ResultMessage(structured_output=CELL)])
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
    [event async for event in claude.structured_call("{}", schema=SCHEMA, system_prompt="s", config=with_a_cap_of_its_own(), effort="low")]
    assert sdk.options[0].max_budget_usd == 2.5


def test_a_call_over_its_cap_names_the_setting_that_an_administrator_changes():
    assert claude.reason("Reached maximum budget ($2.5)", with_a_cap_of_its_own()) == "the call reached its cost cap of $2.50 (c.Whybook.review_budget_usd)."


async def test_the_models_thinking_goes_to_the_view_as_it_comes(monkeypatch):
    thinking = AssistantMessage([ThinkingBlock("**Reading the frames**\n\nThe analyst wants weekly means; weekly has week and pain_score.\n")])
    answer = AssistantMessage([TextBlock("{}")])
    events, _ = await events_of(monkeypatch, [[thinking, answer, ResultMessage(structured_output=CELL)]])
    progress = [event for event in events if event["type"] == "progress"]
    assert progress[0]["stage"] == "thinking"
    assert progress[0]["message"] == "The analyst wants weekly means; weekly has week and pain_score."
    assert progress[1]["stage"] == "writing"
    assert "message" not in progress[1]
    assert events[-1]["type"] == "result"


def clean_environment(monkeypatch, home):
    """A server environment with no credential: no variables, and a home without a login."""
    monkeypatch.setenv("HOME", str(home))
    for name in (*claude.CREDENTIAL_VARIABLES, *claude.CLOUD_VARIABLES, "CLAUDE_CONFIG_DIR", "CLAUDE_SECURESTORAGE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(claude.sys, "platform", "linux")

    def no_process(*args, **kwargs):
        raise AssertionError("the status must not start a process")

    monkeypatch.setattr(claude.subprocess, "run", no_process)


def test_the_status_checks_the_cli_and_a_credential_without_a_call(tmp_path, monkeypatch):
    clean_environment(monkeypatch, tmp_path)
    # The SDK comes first in the status: without the claude extra, as on CI,
    # the status would name it and not the CLI.
    monkeypatch.setattr(claude, "is_installed", lambda: True)
    config = Whybook(claude_cli_path=str(tmp_path / "missing" / "claude"))
    missing = claude.readiness(config)
    assert missing["available"] is False
    assert missing["reason"] == f"the Claude Code CLI is not at {tmp_path / 'missing' / 'claude'}, where c.Whybook.claude_cli_path points"
    assert "c.Whybook.claude_cli_path" in missing["setup"]

    cli = tmp_path / "claude"
    cli.write_text("#!/bin/sh\nexit 1\n")
    cli.chmod(0o755)
    config = Whybook(claude_cli_path=str(cli))
    unset = claude.readiness(config)
    assert (unset["available"], unset["cli"]) == (False, str(cli))
    assert unset["reason"] == "the Claude Code CLI on the server has no credential: no ANTHROPIC_API_KEY and no login"
    assert unset["setup"].startswith("Set ANTHROPIC_API_KEY where the server starts")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert claude.readiness(config) == {"available": True, "cli": str(cli), "credential": "ANTHROPIC_API_KEY", "reason": None, "setup": None}
    monkeypatch.delenv("ANTHROPIC_API_KEY")

    # The login of `claude`, in its folder or in the folder CLAUDE_CONFIG_DIR names.
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / ".credentials.json").write_text("{}")
    assert claude.readiness(config)["credential"] == "the Claude Code login"
    (tmp_path / ".claude" / ".credentials.json").unlink()
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / ".credentials.json").write_text("{}")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    assert claude.is_available(config) is True


def test_the_status_says_when_the_sdk_is_missing(tmp_path, monkeypatch):
    clean_environment(monkeypatch, tmp_path)
    monkeypatch.setattr(claude, "is_installed", lambda: False)
    status = claude.readiness(Whybook())
    assert (status["available"], status["reason"]) == (False, "claude-agent-sdk is not installed on the server")
    assert 'pip install "whybook[claude]"' in status["setup"]


def test_on_macos_the_login_is_looked_for_in_the_keychain(tmp_path, monkeypatch):
    clean_environment(monkeypatch, tmp_path)
    monkeypatch.setattr(claude.sys, "platform", "darwin")
    commands = []

    def security(command, **kwargs):
        commands.append(command)
        return types.SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(claude.subprocess, "run", security)
    returncode = 44
    assert claude.credential() is None
    returncode = 0
    assert claude.credential() == "the Claude Code login"
    # The item is found by its name, and its secret is not read: no -w.
    assert commands[-1][:2] == ["security", "find-generic-password"]
    assert "-w" not in commands[-1]


def test_known_failures_of_the_cli_are_worded_plainly():
    config = Whybook()
    assert claude.reason("Claude Code not found at: /nonexistent/claude", config).startswith(
        "No AI model answered: the Claude Code CLI is missing on the server."
    )
    assert claude.reason("Not logged in · Please run /login", config).startswith(
        "No AI model answered: the Claude Code CLI on the server has no valid login."
    )
    assert claude.reason("some other failure", config) == "some other failure"
