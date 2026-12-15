"""Runs OpenRUA with the AI allowed to use the robot's moves and nothing else.

As shipped, OpenRUA also gives the AI general access to the computer it runs on:

- On the Claude route it hands over six tools (Bash, Read, Write, Edit, Glob, Grep), approved
  automatically and without a sandbox. Here that list is emptied.
- On the Codex route, Codex brings its own tools (commands, file changes, a browser, screen
  control, helper agents, plugins), and OpenRUA starts it with full access and no approvals. Here
  those tools are switched off through Codex's own settings, and as a second layer full access
  becomes read-only. Codex's additions to the AI's instructions are left out as well.

The AI still gets its pictures: they arrive inside the answers to its moves.

All of this happens in memory just before OpenRUA starts; its files are not modified. It relies on
internals of OpenRUA 0.2.0, the version setup.sh installs, and stops with an error rather than
running unfenced if they have changed. checks/check_fence.py tests it without calling an AI.

Used in place of OpenRUA's own command, with the same arguments:

    python -m franka_rua.fence run --integration robouse ...

OpenRUA normally restarts itself as a second process that enforces the time limit, and that
process would get the tools back. So the restart is skipped, and the caller must watch the clock
(franka_rua/attempt.py does).
"""

import sys

# Features of Codex that are switched off. `codex features list` shows the names.
CODEX_TOOLS_OFF = (
    "shell_tool", "unified_exec",                                   # running commands
    "apps", "plugins", "remote_plugin", "tool_suggest",             # plugins and connected services
    "skill_search", "skill_mcp_dependency_install", "workspace_dependencies",
    "browser_use", "browser_use_external", "browser_use_full_cdp_access", "in_app_browser",
    "computer_use",                                                 # screen control
    "image_generation", "view_image",
    "multi_agent", "multi_agent_v2",                                # helper agents
    "goals", "hooks", "memories", "personality",
)
# Left on: "code_mode_host". Newer GPT models call every tool from a short program that Codex runs
# in a V8 isolate, with no files and no network. The switches above decide what it can call.
CODEX_FENCE = tuple(f"features.{name}=false" for name in CODEX_TOOLS_OFF) + (
    'web_search="disabled"',
    # What Codex would otherwise add to the AI's instructions.
    "skills.include_instructions=false", "skills.bundled.enabled=false",
    "include_permissions_instructions=false", "include_apps_instructions=false",
    "include_collaboration_mode_instructions=false", "include_environment_context=false",
    "project_doc_max_bytes=0",
)

# Codex 0.177.4 wants approval for each call to an MCP tool, and OpenRUA starts it with nobody to
# ask, so every robot move would be refused. This approves the tools of OpenRUA's own robot service
# in advance, and nothing else.
CODEX_ROBOT_SERVICE = "uni_robot_agent"
CODEX_ROBOT_MOVES = (f'mcp_servers.{CODEX_ROBOT_SERVICE}.default_tools_approval_mode="approve"',)


def codex_fence():
    """The fence for one start of Codex: the switches above, and a model list without extras.

    The switches do not stop everything: Codex's model list gives some models helper agents and
    tools of their own. So Codex is given a copy of the list without those entries
    (franka_rua/codex_models.py).
    """
    import json

    from franka_rua import codex_models

    return CODEX_FENCE + (f"model_catalog_json={json.dumps(str(codex_models.without_extras()))}",)


def codex_run_settings():
    """What a robot run adds to OpenRUA's own Codex settings."""
    return codex_fence() + CODEX_ROBOT_MOVES


def _mentions(code, name):
    """Whether a code object, or anything defined inside it, uses this name."""
    return name in code.co_names or any(_mentions(inner, name) for inner in code.co_consts if hasattr(inner, "co_names"))


def fence_codex():
    """Put the fence into OpenRUA's Codex route."""
    import openai_codex
    from uni_robot_agent.agents.codex import agent as codex_route

    from franka_rua import codex

    run = codex_route.CodexAgent.run.__code__
    for name in ("_sdk_config_overrides", "Sandbox", "CodexConfig"):
        if not _mentions(run, name):
            raise RuntimeError(f"OpenRUA has changed: its Codex route no longer uses {name}, so the fence cannot be put in place")

    # Its settings: ours are added after OpenRUA's own.
    plain = getattr(codex_route._sdk_config_overrides, "__wrapped__", codex_route._sdk_config_overrides)

    def fenced(*args, **kwargs):
        made = plain(*args, **kwargs)
        if not any(setting.startswith(f"mcp_servers.{CODEX_ROBOT_SERVICE}.") for setting in made):
            raise RuntimeError("OpenRUA has changed: its robot service is no longer called " + CODEX_ROBOT_SERVICE)
        return [*made, *codex_run_settings()]

    fenced.__wrapped__ = plain
    codex_route._sdk_config_overrides = fenced

    # Its sandbox: OpenRUA asks for full access; whatever it asks for, it gets read-only.
    real = getattr(openai_codex.Sandbox, "real", openai_codex.Sandbox)

    class ReadOnly:
        """Stands in for openai_codex.Sandbox: every choice means read-only."""
        read_only = workspace_write = full_access = real.read_only

    ReadOnly.real = real
    openai_codex.Sandbox = ReadOnly

    # Its program: the project's newer Codex instead of the one installed with OpenRUA.
    as_installed = getattr(openai_codex.CodexConfig, "as_installed", openai_codex.CodexConfig)

    def with_newer_codex(*args, **kwargs):
        kwargs.setdefault("codex_bin", str(codex.program()))
        return as_installed(*args, **kwargs)

    with_newer_codex.as_installed = as_installed
    openai_codex.CodexConfig = with_newer_codex
    count_codex_decisions(codex_route)


# One decision is one reply from the AI. OpenRUA counts every reply on the Claude route, but only
# replies in words on the Codex route, where newer GPT models act through programs; its limit on
# decisions would never be reached. Codex reports its token usage once after every reply, so each
# such report is counted here, and the run is stopped when the limit is used up.
REPLY_DONE = "thread/tokenUsage/updated"


def counted_turn(turn, state, max_turns, get=lambda value, key, default=None: getattr(value, key, default)):
    """The AI's turn as OpenRUA reads it, with every reply counted as a decision and the limit kept.

    Events are passed on unchanged. At the limit the run is stopped the way OpenRUA stops one,
    unless that last reply was the AI's closing answer.
    """

    class Counted:
        def interrupt(self):
            return turn.interrupt()

        def stream(self):
            replies, closing = 0, False
            for event in turn.stream():
                method = get(event, "method", "")
                payload = get(event, "payload")
                if method == "item/completed":
                    item = getattr(get(payload, "item"), "root", get(payload, "item"))
                    phase = get(item, "phase")
                    if get(item, "type") == "agentMessage" and getattr(phase, "value", phase) == "final_answer":
                        closing = True
                yield event
                if method != REPLY_DONE:
                    continue
                replies += 1
                state["turns"] = max(state.get("turns", 0), replies)
                state["replies"] = replies
                if max_turns and replies >= max_turns and not closing:
                    state["stop_reason"] = "max_turns"
                    turn.interrupt()
                    return
                closing = False

    return Counted()


def count_codex_decisions(codex_route):
    """Put counted_turn into OpenRUA's Codex route."""
    import inspect

    plain = getattr(codex_route._consume_main_turn, "__wrapped__", codex_route._consume_main_turn)
    if list(inspect.signature(plain).parameters)[:4] != ["turn", "state", "texts", "max_turns"]:
        raise RuntimeError("OpenRUA has changed: the place where its Codex route reads the AI's turn is not as expected")

    def counting(turn, state, texts, max_turns, *rest, **named):
        return plain(counted_turn(turn, state, max_turns, codex_route._get), state, texts, max_turns, *rest, **named)

    counting.__wrapped__ = plain
    codex_route._consume_main_turn = counting


def fence_claude():
    """Empty the list of general tools on OpenRUA's Claude route; returns what was on it."""
    from uni_robot_agent.agents.claude_code import agent as claude_route

    removed = tuple(claude_route.NATIVE_TOOLS)   # an error here means that OpenRUA has changed
    claude_route.NATIVE_TOOLS = ()
    return removed


def main():
    if any(given.split("=")[0] == "--deploy" for given in sys.argv[1:]):
        sys.exit("--deploy starts the AI in a second process that the fence does not reach, so it is refused here; "
                 "start the robot separately, as franka_rua/attempt.py does")
    from uni_robot_agent.cli import main as openrua

    # Both routes every time: OpenRUA uses Codex when no --agent is given.
    removed = fence_claude()
    fence_codex()
    print("robot moves only; taken away: " + ", ".join(removed) + ", and Codex's own tools", file=sys.stderr, flush=True)
    openrua(_supervised=True)


if __name__ == "__main__":
    main()
