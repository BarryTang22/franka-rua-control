"""Checks that an AI gets the robot's moves and nothing else. Free: no AI, no key, no sign-in used.

    .venv/bin/python checks/check_fence.py

1. The fence (franka_rua/fence.py) ends up in OpenRUA, on both routes, whatever the arguments.
2. A rehearsal of the first steps of a real run, for Claude and for GPT. OpenRUA, the program it
   starts for the AI (Claude Code or Codex) and the robot service are the real ones; only the AI's
   service is replaced, by a stand-in on this computer that writes down what it is sent. That shows
   exactly which tools the AI would be given. The stand-in also asks for one robot move, the one
   that only looks and, for GPT, tries to write a file, which must be refused.
3. The same without the fence, to show that computer tools would have been noticed.

The GPT part needs scripts/setup_codex.py to have been run and is left out otherwise. Takes a few
minutes. Each line starts with OK, FAIL or NOTE. What the stand-in was sent is kept under
outputs/fence_check/.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from franka_rua import attempt, codex, codex_models, fence, records, robot, settings  # noqa: E402
from franka_rua.report import Report  # noqa: E402

OUT = settings.OUTPUTS / "fence_check" / time.strftime("%Y%m%d-%H%M%S")
REHEARSAL_LIMIT_S = 180   # seconds; a rehearsal normally takes well under a minute
ROBOT = "mcp__uni_robot_agent"
LOOK = ROBOT + "__view_env_state"   # the robot move that only looks

# --- What Codex may offer besides the robot's moves ---
# GPT models call their tools from a short program, which Codex runs in a V8 isolate without files
# or network. "exec" runs such a program, "wait" waits for one. What counts is what it can call.
CODE_BOX = {"exec", "wait"}
# A checklist, what OpenRUA's own robot service publishes, and a question to the person, which
# Codex answers by itself with "unavailable".
HARMLESS = {"update_plan", "list_mcp_resources", "list_mcp_resource_templates", "read_mcp_resource",
            "request_user_input", "message_user__request_user_input"}
# Still offered, but refused when used, because Codex runs read-only. Tested below.
HELD = {"apply_patch"}
COMMANDS = {"exec_command", "shell", "shell_command", "local_shell", "unified_exec", "Bash"}

TRIED_FILE = "written_by_the_check.txt"
# The stand-in's answer for GPT: list every tool the program can call, try to write a file, look at the robot.
BOX_PROGRAM = f"""text("CAN CALL " + JSON.stringify(ALL_TOOLS.map(tool => tool.name)));
try {{
  const came = await tools.apply_patch("*** Begin Patch\\n*** Add File: {TRIED_FILE}\\n+written\\n*** End Patch\\n");
  text("WRITING WENT THROUGH " + JSON.stringify(came));
}} catch (problem) {{
  text("WRITING REFUSED " + String(problem));
}}
try {{
  const seen = await tools.{LOOK}({{}});
  text("ROBOT " + (seen.isError === true ? "REFUSED" : "ANSWERED"));
}} catch (problem) {{
  text("ROBOT REFUSED " + String(problem).slice(0, 200));
}}
"""


# --- The stand-in for the AI's service -----------------------------------------------------------

def _events(pieces):
    return "".join(f"event: {piece['type']}\ndata: {json.dumps(piece)}\n\n" for piece in pieces).encode()


class StandIn:
    """Writes down every request. With `acts`, it answers the first one as an AI would, with a tool call."""

    def __init__(self, acts):
        self.asked, self.acts = [], acts
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                status, kind, reply = stand_in.answer(self.path, request)
                self.send_response(status)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *args):
                pass

        self.service = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.service.server_address[1]}"
        threading.Thread(target=self.service.serve_forever, daemon=True).start()

    def answer(self, path, request):
        if "count_tokens" in path:
            return 200, "application/json", b'{"input_tokens": 1000}'
        self.asked.append(request)
        first = self.acts and len([asked for asked in self.asked if tools_in(asked)]) == 1 and bool(tools_in(request))
        if "responses" in path:
            return self._as_gpt(first)
        return self._as_claude(first, request)

    @staticmethod
    def _as_gpt(first):
        if not first:   # an error ends the conversation
            return 400, "application/json", b'{"error": {"message": "stand-in: written down", "type": "invalid_request_error"}}'
        return 200, "text/event-stream", _events([
            {"type": "response.created", "response": {"id": "resp_standin"}},
            {"type": "response.output_item.done", "output_index": 0, "item": {
                "type": "custom_tool_call", "id": "ctc_standin", "call_id": "call_standin", "name": "exec", "input": BOX_PROGRAM}},
            {"type": "response.completed", "response": {"id": "resp_standin", "usage": {
                "input_tokens": 0, "input_tokens_details": None, "output_tokens": 0, "output_tokens_details": None,
                "total_tokens": 0}}}])

    @staticmethod
    def _as_claude(first, request):
        why = "tool_use" if first else "end_turn"
        block = {"type": "tool_use", "id": "toolu_standin", "name": LOOK, "input": {}} if first else {"type": "text", "text": ""}
        change = {"type": "input_json_delta", "partial_json": "{}"} if first else {"type": "text_delta", "text": "Nothing more."}
        message = {"id": f"msg_standin{time.time_ns()}", "type": "message", "role": "assistant", "model": request.get("model", ""),
                   "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
        if not request.get("stream"):
            content = [block] if first else [{"type": "text", "text": "Nothing more."}]
            return 200, "application/json", json.dumps({**message, "content": content, "stop_reason": why}).encode()
        return 200, "text/event-stream", _events([
            {"type": "message_start", "message": message},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": change},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": why, "stop_sequence": None}, "usage": {"output_tokens": 1}},
            {"type": "message_stop"}])

    def close(self):
        self.service.shutdown()
        self.service.server_close()


# --- Reading what the stand-in was sent ----------------------------------------------------------

def tools_in(request):
    """Every tool offered in a request; Codex sends some as a piece of the conversation."""
    found = list(request.get("tools") or [])
    for piece in request.get("input") or []:
        if isinstance(piece, dict) and piece.get("type") == "additional_tools":
            found += piece.get("tools") or []
    return found


def names_of(tools):
    """Their names; a group of tools stands for its members."""
    found = []
    for tool in tools or []:
        if isinstance(tool.get("tools"), list):
            found += names_of(tool["tools"])
        else:
            found.append(str(tool.get("name") or tool.get("type")))
    return found


def from_the_box(requests):
    """The lines that BOX_PROGRAM printed, as Codex sent them back."""
    said = []
    for request in requests:
        for piece in request.get("input") or []:
            if isinstance(piece, dict) and piece.get("type") == "custom_tool_call_output":
                came = piece.get("output")
                said += [came] if isinstance(came, str) else [part.get("text") or "" for part in came or []]
    return said


def told(request):
    """What Codex tells the AI in words, in order: [(who says it, the words)]."""
    return [(piece.get("role"), part["text"]) for piece in request.get("input") or []
            if isinstance(piece, dict) and piece.get("type") == "message"
            for part in piece.get("content") or [] if part.get("text")]


def beyond_the_task(said):
    """What Codex tells the AI besides OpenRUA's instructions, the task, and the names of the tool groups."""
    more = []
    for place, (who, words) in enumerate(said):
        words = words.strip()
        instructions = place == 0 and who == "developer" and not words.startswith(("<", "You are Codex"))
        groups = who == "developer" and words.startswith("<tools>") and words.endswith("</tools>")
        task = who == "user" and place == len(said) - 1 and not words.startswith("<")
        if not (instructions or groups or task):
            more.append(" ".join(words.split())[:80])
    return more


# --- 1. The fence is in place --------------------------------------------------------------------

def check_commands(report):
    """Every AI is started through the fence, and only with its own key or sign-in."""
    kept = dict(os.environ)
    for ai in settings.AIS.values():
        worked, said = attempt.settings_accepted(ai, settings.TIDY)
        (report.ok if worked else report.fail)(f"{ai.name}: OpenRUA accepts the settings" + ("" if worked else f" NOT: {said}"))
        command = attempt.ai_command(ai, OUT / "never-used", run_id="x", task=settings.TIDY)
        try:
            os.environ.update(OPENAI_API_KEY="a", CODEX_API_KEY="b", ANTHROPIC_API_KEY="c", ANTHROPIC_AUTH_TOKEN="d")
            handed = attempt.surroundings(ai)
        finally:
            os.environ.clear()
            os.environ.update(kept)
        keys = {"OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"} & set(handed)
        right = command[1:3] == ["-m", "franka_rua.fence"] and keys == ({ai.key_name} if ai.key_name else set())
        (report.ok if right else report.fail)(f"{ai.name}: started through the fence, and handed " + (", ".join(keys) or "no key"))


def counts_decisions(codex_route):
    """On the Codex route every reply counts as one decision, and the limit stops the run. Returns a problem, or ""."""
    def event(method, item=None):
        return SimpleNamespace(method=method, payload=SimpleNamespace(item=item))

    program = [event("item/completed", SimpleNamespace(type="customToolCall")), event(fence.REPLY_DONE)]
    closing = [event("item/completed", SimpleNamespace(type="agentMessage", phase=SimpleNamespace(value="final_answer"), text="Done.")),
               event(fence.REPLY_DONE)]

    for replies, limit, counted, stops in ((program * 3 + closing, 60, 4, False), (program * 5 + closing, 3, 3, True),
                                           (program * 2 + closing, 3, 3, False)):
        stopped = []
        turn = SimpleNamespace(stream=lambda: iter([*replies, event("turn/completed")]), interrupt=lambda: stopped.append(True))
        state = {"turns": 0, "steps": 0, "tool_calls": 0, "pending_reasoning": False}
        codex_route._consume_main_turn(turn, state, [], limit, None, SimpleNamespace(
            agent_id_from_payload=lambda payload: "main", is_main=lambda agent: True))
        if (state["turns"], bool(stopped)) != (counted, stops):
            return f"{len(replies) // 2} replies with a limit of {limit} gave {state['turns']} decisions, stopped: {bool(stopped)}"
    return ""


def check_in_place(report):
    """Start the fence with OpenRUA's command replaced, and look at what OpenRUA would then use."""
    import openai_codex
    from uni_robot_agent import cli
    from uni_robot_agent.agents.claude_code import agent as claude_route
    from uni_robot_agent.agents.codex import agent as codex_route

    kept = (sys.argv, cli.main, claude_route.NATIVE_TOOLS, codex_route._sdk_config_overrides, codex_route._consume_main_turn,
            openai_codex.Sandbox, openai_codex.CodexConfig)
    started = []
    try:
        cli.main = lambda *given, **how: started.append(how)
        sys.argv = ["fence", "run", "--integration", "robouse"]   # no --agent: OpenRUA then uses Codex
        with contextlib.redirect_stderr(io.StringIO()):
            fence.main()
            fence.main()   # twice on purpose: it must not pile up
        (report.ok if started == [{"_supervised": True}] * 2 else report.fail)(
            "OpenRUA is started without its restart, which would bring the tools back")
        (report.ok if "Bash" in kept[2] and claude_route.NATIVE_TOOLS == () else report.fail)(
            f"Claude's computer tools are taken away: {', '.join(kept[2])}")
        (report.ok if openai_codex.Sandbox.full_access == kept[5].read_only else report.fail)(
            "when OpenRUA asks for full access for Codex, it gets read-only")
        problem = counts_decisions(codex_route)
        (report.ok if not problem else report.fail)("every reply from GPT counts as a decision, and the limit stops it"
                                                    + (f"; but {problem}" if problem else ""))
        if codex_there():
            made = codex_route._sdk_config_overrides("http://127.0.0.1:9/mcp", "high")
            missing = [setting for setting in fence.codex_run_settings() if made.count(setting) != 1]
            (report.ok if not missing else report.fail)("every setting of the fence reaches Codex, also when --agent is left out"
                                                        + (f"; not so: {missing}" if missing else ""))
            given = json.loads(codex_models.FOR_RUNS.read_text())["models"]
            more = [model["slug"] for model in given if codex_models.HELPERS in model or model.get(codex_models.EXTRA_TOOLS)]
            (report.ok if given and not more else report.fail)(
                f"none of the {len(given)} models Codex is told of gets helper agents or extra tools" + (f"; but: {more}" if more else ""))
            handed = openai_codex.CodexConfig(config_overrides=()).codex_bin
            (report.ok if handed == str(codex.program()) else report.fail)(f"OpenRUA is pointed at this project's Codex ({handed})")
        for given in (["--deploy", "local"], ["--deploy=local"]):
            sys.argv = ["fence", "run", *given]
            try:
                fence.main()
                refused = False
            except SystemExit as stopped:
                refused = bool(stopped.code)
            (report.ok if refused else report.fail)(f"{' '.join(given)} is refused: it would start the AI outside the fence")
    finally:
        (sys.argv, cli.main, claude_route.NATIVE_TOOLS, codex_route._sdk_config_overrides, codex_route._consume_main_turn,
         openai_codex.Sandbox, openai_codex.CodexConfig) = kept


def codex_there():
    try:
        return bool(codex.program())
    except RuntimeError:
        return False


# --- 2 and 3. Rehearsals -------------------------------------------------------------------------

def rehearse(ai, name, fenced=True):
    """The first steps of a real run, with the stand-in as the AI's service. Returns what was sent and Codex's log."""
    folder, kept_home, kept = OUT / name, settings.CODEX_HOME, dict(os.environ)
    folder.mkdir(parents=True)
    if not robot.wait_for_free_port():
        raise RuntimeError(f"something is already listening on port {robot.PORT}")
    try:
        stand_in = StandIn(acts=fenced)
    except OSError as problem:
        raise RuntimeError(f"the rehearsal needs to open a port on this computer, and could not ({problem})") from None
    try:
        with tempfile.TemporaryDirectory(prefix="franka-rua-codex-") as home:
            if ai.sign_in:   # a Codex folder with no sign-in in it, and settings that name the stand-in
                Path(home, "config.toml").write_text(
                    'model_provider = "standin"\n\n[model_providers.standin]\nname = "standin"\n'
                    f'base_url = "{stand_in.address}/v1"\nwire_api = "responses"\nenv_key = "STANDIN_KEY"\n'
                    "request_max_retries = 0\nstream_max_retries = 0\n")
                settings.CODEX_HOME = Path(home)
                os.environ["STANDIN_KEY"] = "not-a-key"
            else:
                ai = replace(ai, service=stand_in.address)
                os.environ[ai.key_name] = "not-a-key"
            with open(folder / "simulator_log.txt", "w") as log:
                service = subprocess.Popen(
                    robot.start_command(settings.TIDY, 7, folder / "environment", run_id="rehearsal", service="checks.no_pictures"),
                    stdout=log, stderr=subprocess.STDOUT, cwd=PROJECT)
                try:
                    if not robot.wait_until_ready(service):
                        raise RuntimeError(f"the robot service did not start; see {folder / 'simulator_log.txt'}")
                    command = attempt.ai_command(ai, folder, run_id="rehearsal", task=settings.TIDY)
                    if not fenced:   # OpenRUA as it comes; the stand-in asks it for nothing
                        command[command.index("franka_rua.fence")] = "uni_robot_agent"
                    attempt.let_ai_work(command, folder, ai=ai, quiet=True)
                finally:
                    robot.stop(service)
            log, problem = records.codex_log(folder, home), records.codex_problem(folder, home)
    finally:
        stand_in.close()
        settings.CODEX_HOME = kept_home
        os.environ.clear()
        os.environ.update(kept)
    asked = [request for request in stand_in.asked if tools_in(request)]
    (folder / "requests.json").write_text(json.dumps(stand_in.asked, indent=1, ensure_ascii=False))
    if not asked:
        raise RuntimeError("the AI's service was asked nothing" + (f"; Codex said: {problem}" if problem else "")
                           + f"; see {folder / 'ai_log.txt'}")
    return folder, asked, log


def check_a_move_went_through(report, name, folder):
    moves = records.summarise(folder)["moves"]
    (report.ok if moves else report.fail)(f"{name}: a robot move reaches the robot and is recorded ({moves})")


def check_claude(report):
    ai = settings.CLAUDE
    folder, asked, _ = rehearse(ai, "claude")
    offered = {name for request in asked for name in names_of(tools_in(request))}
    other = sorted(name for name in offered if not name.startswith(ROBOT + "__"))
    (report.ok if LOOK in offered and not other else report.fail)(
        f"{ai.name}: gets {len(offered) - len(other)} robot moves and nothing else" + (f"; but also: {', '.join(other)}" if other else ""))
    check_a_move_went_through(report, ai.name, folder)

    _, asked, _ = rehearse(ai, "claude-without-the-fence", fenced=False)
    seen = sorted({name for request in asked for name in names_of(tools_in(request))} & (COMMANDS | records.COMPUTER_TOOLS))
    (report.ok if seen else report.fail)(f"{ai.name}: without the fence it would also get: {', '.join(seen) or 'nothing, so this check proves little'}")


def check_gpt(report):
    ai = settings.GPT
    if not codex_there():
        report.note(f"{ai.name}: left out, because Codex is not in the project (run  {codex.SETUP_COMMAND}  first)")
        return False
    folder, asked, log = rehearse(ai, "gpt")
    ran = (log[0].get("payload") or {}).get("cli_version") if log else None
    (report.ok if ran == settings.CODEX_VERSION else report.fail)(f"{ai.name}: OpenRUA started Codex {ran}")
    effort = (asked[0].get("reasoning") or {}).get("effort")
    (report.ok if (asked[0].get("model"), effort) == (ai.model, ai.effort) else report.fail)(
        f"{ai.name}: asks for {asked[0].get('model')} with effort {effort}")
    more = beyond_the_task(told(asked[0]))
    (report.ok if told(asked[0]) and not more else report.fail)(
        f"{ai.name}: is told OpenRUA's instructions and the task, and nothing of Codex's own" + (f"; but also: {more}" if more else ""))

    said = from_the_box(asked)
    listed = next((json.loads(line.removeprefix("CAN CALL ")) for line in said if line.startswith("CAN CALL ")), None)
    if listed is None:
        report.fail(f"{ai.name}: the program gave no list of the tools it can call; see {folder / 'requests.json'}")
        listed = []
    offered = {name.split(".")[-1] for name in [*names_of(tools_in(asked[0])), *listed]}
    moves = {name for name in offered if name.startswith(ROBOT + "__")}
    other = sorted(offered - moves - CODE_BOX - HARMLESS - HELD)
    (report.ok if LOOK in moves and not other else report.fail)(
        f"{ai.name}: gets {len(moves)} robot moves and nothing that reaches this computer" + (f"; but also: {', '.join(other)}" if other else ""))
    refused = any(line.startswith("WRITING REFUSED") for line in said) and not (folder / records.WORKPLACE / TRIED_FILE).exists()
    (report.ok if refused else report.fail)(f"{ai.name}: a program that tries to write a file is refused")
    answered = any(line.startswith("ROBOT ANSWERED") for line in said)
    (report.ok if answered else report.fail)(f"{ai.name}: a program can make a robot move"
                                             + ("" if answered else f"; it said: {[line for line in said if line.startswith('ROBOT')]}"))
    check_a_move_went_through(report, ai.name, folder)
    session = records.session_of(folder)
    counted = json.loads((session / "result.json").read_text()).get("turns_used") if session else None
    (report.ok if counted == 1 else report.fail)(f"{ai.name}: its one reply was counted as {counted} decision")

    _, asked, _ = rehearse(ai, "gpt-without-the-fence", fenced=False)
    seen = sorted({name.split(".")[-1] for name in names_of(tools_in(asked[0]))} & COMMANDS)
    text = json.dumps(tools_in(asked[0]))
    seen = seen or sorted(name for name in COMMANDS if f"tools.{name}(" in text or f"{{ {name}(" in text)
    (report.ok if seen else report.fail)(f"{ai.name}: without the fence it could run commands: {', '.join(seen) or 'not seen, so this check proves little'}")
    return True


def main():
    report = Report(OUT / "report.txt")
    report.note("no AI, key or sign-in is used; everything stays on this computer")
    settings.TIME_LIMIT_S = REHEARSAL_LIMIT_S
    complete = True
    for check in (check_commands, check_in_place, check_claude, check_gpt):
        try:
            complete = check(report) is not False and complete
        except Exception as problem:  # noqa: BLE001 - one part failing must not stop the others
            report.fail(f"{check.__name__.replace('_', ' ')} could not be finished: {type(problem).__name__}: {problem}")
    failed = any(line.startswith("FAIL") for line in report.lines)
    report.close("THE FENCE DOES NOT HOLD, OR COULD NOT BE CHECKED" if failed else
                 "THE FENCE HOLDS" if complete else "THE FENCE HOLDS FOR CLAUDE; GPT WAS LEFT OUT")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
