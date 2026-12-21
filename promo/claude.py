import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from importlib import resources
from pathlib import Path
from typing import Callable, Iterator

MODEL = "sonnet"
TIMEOUT_SECONDS = 30 * 60
MAX_PARALLEL = 5
CLAUDE_MISSING = "Claude Code must be installed. Visit https://claude.com/claude-code"

# Sessions read text from senders and websites nobody vetted, so each one starts without
# MCP servers, skills or settings, with only the tools its caller names, and with file
# access confined to its working folder by --restricted.
LOCKED_DOWN = [
    "--restricted",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--no-session-persistence",
]

# Claude Code bills these to API credits instead of the user's subscription.
API_BILLING_VARIABLES = {
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
}


class ClaudeError(Exception):
    pass


def require_claude() -> None:
    if not shutil.which("claude"):
        raise ClaudeError(CLAUDE_MISSING)


def load_prompt(name: str) -> str:
    return (resources.files("promo") / "prompts" / f"{name}.md").read_text(encoding="utf-8")


def fill(template: str, **values: str) -> str:
    """
    Replace each {{name}} in a single pass, so an email that contains "{{flags}}" stays
    as it is.
    """
    return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match.group(1)], template)


def run_claude(
    prompt: str,
    schema: dict | None = None,
    tools: tuple[str, ...] = (),
    files: dict[str, str] | None = None,
) -> dict:
    """
    Run one session in an empty folder that holds only `files`, the only place its Read
    tool can reach.
    """
    tool_names = ",".join(tools)
    command = [
        "claude",
        "-p",
        *LOCKED_DOWN,
        "--tools",
        tool_names,
        "--model",
        MODEL,
        "--output-format",
        "json",
    ]
    if tools:
        command += ["--allowedTools", tool_names]
    if schema:
        command += ["--json-schema", json.dumps(schema)]
    environment = {
        name: value for name, value in os.environ.items() if name not in API_BILLING_VARIABLES
    }
    # A subagent in the background can still be working when the session gives its answer.
    environment["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"

    with tempfile.TemporaryDirectory() as workdir:
        for name, content in (files or {}).items():
            path = Path(workdir) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        try:
            completed = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                cwd=workdir,
                env=environment,
                timeout=TIMEOUT_SECONDS,
            )
        except FileNotFoundError:
            raise ClaudeError(CLAUDE_MISSING)
        except subprocess.TimeoutExpired:
            raise ClaudeError("Claude took more than 30 minutes.")

    try:
        reply = json.loads(completed.stdout)
    except ValueError:
        details = completed.stderr.strip() or completed.stdout.strip()
        raise ClaudeError(details or f"claude exited with code {completed.returncode}.")

    if reply.get("is_error") or completed.returncode != 0:
        raise ClaudeError(str(reply.get("result") or reply.get("subtype") or "unknown error"))
    return reply


def ask_for_lists(
    prompt: str,
    schema: dict,
    tools: tuple[str, ...] = (),
    files: dict[str, str] | None = None,
) -> dict[str, list]:
    """
    Return Claude's reply to a schema whose required fields are all lists.
    """
    output = run_claude(prompt, schema, tools, files).get("structured_output")
    for key in schema["required"]:
        if not isinstance(output, dict) or not isinstance(output.get(key), list):
            raise ClaudeError(f"Claude's reply was missing the list of {key}.")
    return output


def run_parallel(task: Callable, items: list) -> Iterator[tuple[int, object]]:
    """
    Run `task` on every item, up to MAX_PARALLEL at once, and yield (position, result) as
    each finishes. A ClaudeError is yielded as the result, so the other items carry on.
    """
    pool = ThreadPoolExecutor(MAX_PARALLEL)
    positions = {pool.submit(task, item): position for position, item in enumerate(items)}
    try:
        for future in as_completed(positions):
            try:
                result = future.result()
            except ClaudeError as error:
                result = error
            yield positions[future], result
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
