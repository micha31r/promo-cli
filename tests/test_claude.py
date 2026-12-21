import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

from promo import claude


class Completed:
    returncode = 0
    stderr = ""

    def __init__(self, stdout: str = '{"is_error": false, "result": "ok"}'):
        self.stdout = stdout


def capture_run(monkeypatch, completed: Completed) -> dict:
    call = {}

    def fake_run(command, **options):
        call["command"] = command
        call["env"] = options["env"]
        return completed

    monkeypatch.setattr(subprocess, "run", fake_run)
    return call


def option(command: list[str], name: str) -> str:
    return command[command.index(name) + 1]


def test_run_claude_has_no_tools_by_default_and_never_bills_api_credits(monkeypatch):
    call = capture_run(monkeypatch, Completed())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")

    claude.run_claude("hello")

    assert option(call["command"], "--tools") == ""
    assert "--allowedTools" not in call["command"]
    assert "--restricted" in call["command"]
    assert "--strict-mcp-config" in call["command"]
    assert "ANTHROPIC_API_KEY" not in call["env"]
    assert call["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"


def test_run_claude_allows_only_the_named_tools(monkeypatch):
    call = capture_run(monkeypatch, Completed())

    claude.run_claude("hello", tools=("WebSearch",))

    assert option(call["command"], "--tools") == "WebSearch"
    assert option(call["command"], "--allowedTools") == "WebSearch"


def test_run_claude_puts_the_files_in_its_working_folder(monkeypatch):
    seen = {}

    def fake_run(command, **options):
        seen["text"] = (Path(options["cwd"]) / "saved_offers.json").read_text()
        return Completed()

    monkeypatch.setattr(subprocess, "run", fake_run)

    claude.run_claude("hello", files={"saved_offers.json": "[]"})

    assert seen["text"] == "[]"


def test_run_claude_reports_errors(monkeypatch):
    capture_run(monkeypatch, Completed('{"is_error": true, "result": "Usage limit reached"}'))

    with pytest.raises(claude.ClaudeError, match="Usage limit reached"):
        claude.run_claude("hello")


def test_ask_for_lists_rejects_a_reply_without_every_list(monkeypatch):
    reply = {"is_error": False, "structured_output": {"emails": []}}
    capture_run(monkeypatch, Completed(json.dumps(reply)))

    with pytest.raises(claude.ClaudeError, match="missing the list of ended"):
        claude.ask_for_lists("hello", {"required": ["emails", "ended"]})


def test_fill_leaves_placeholders_inside_values_alone():
    assert claude.fill("{{a}} {{b}}", a="{{b}}", b='{"x": 1}') == '{{b}} {"x": 1}'


def test_run_parallel_runs_items_at_the_same_time():
    together = threading.Barrier(3, timeout=5)

    results = claude.run_parallel(lambda item: (together.wait(), item)[1], ["a", "b", "c"])

    assert sorted(results) == [(0, "a"), (1, "b"), (2, "c")]


def test_run_parallel_carries_on_after_a_failure():
    def task(item):
        if item == "bad":
            raise claude.ClaudeError("Usage limit reached")
        return item

    results = dict(claude.run_parallel(task, ["bad", "good"]))

    assert str(results[0]) == "Usage limit reached"
    assert results[1] == "good"


def test_waiting_items_never_start_after_a_run_is_interrupted(monkeypatch):
    monkeypatch.setattr(claude, "MAX_PARALLEL", 1)
    started = []

    def task(item):
        started.append(item)
        time.sleep(0.05)

    runs = claude.run_parallel(task, list(range(10)))
    next(runs)
    runs.close()
    time.sleep(0.2)

    assert len(started) < 4
