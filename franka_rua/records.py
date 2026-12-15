"""Sums up a run from the files that OpenRUA, the robot service and Codex wrote about it.

It only reads files, so it works with any Python and needs neither OpenRUA nor the simulator.
"""

import json
from pathlib import Path

from franka_rua import settings

WORKPLACE = "ai_workplace"   # the empty folder, inside a run's folder, that the AI's program starts in
# The names OpenRUA records when the AI uses a computer tool rather than a robot move, on either
# route. The fence should make these impossible; a run in which one shows up is reported as failed.
COMPUTER_TOOLS = {"Bash", "Read", "Write", "Edit", "Glob", "Grep", "command_execution", "file_change",
                  "collab_agent_tool_call", "web_search", "image_generation", "image_view"}


def read_lines(path):
    """The records in a file with one JSON record per line; a half-written last line is skipped."""
    path = Path(path)
    if not path.exists():
        return []
    records = []
    for line in path.read_text(errors="replace").splitlines():
        if line.strip():
            try:
                records.append(json.loads(line))
            except ValueError:
                pass
    return records


def session_of(run_folder):
    """The folder OpenRUA made for the AI's side of this run, or None if there is none."""
    found = sorted(Path(run_folder).glob("ai/**/trajectory.jsonl")) + sorted(Path(run_folder).glob("ai/**/result.json"))
    return found[-1].parent if found else None


def what_was_met(run_folder):
    """For our own table: which goals were met when the run ended, {in plain words: True or False}."""
    try:
        result = json.loads((Path(run_folder) / "environment" / "native" / "result.json").read_text())
    except (OSError, ValueError):
        return {}
    return (result.get("judge_detail") or {}).get("met") or {}


def met_in_words(met):
    return "; ".join(f"{what}: {'yes' if so else 'NO'}" for what, so in met.items())


def computer_tools_used(session):
    """The computer tools that OpenRUA recorded the AI using, if any."""
    used = set()
    for event in read_lines(Path(session) / "trajectory.jsonl"):
        names = [event.get("tool_name")] + list(event.get("tool_names") or [])
        used |= {str(name) for name in names if name in COMPUTER_TOOLS}
    return sorted(used)


def _tokens(session):
    """Tokens read and written, added up over OpenRUA's records of the exchanges with the AI."""
    read = written = 0
    for meta in session.rglob("meta.json"):
        try:
            usage = json.loads(meta.read_text()).get("usage")
        except (ValueError, OSError):
            continue
        if isinstance(usage, dict):
            read += sum(int(usage.get(name) or 0) for name in
                        ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            written += int(usage.get("output_tokens") or 0)
    return read, written


# --- Codex's own log -----------------------------------------------------------------------------
# When Codex uses a sign-in, OpenRUA does not record its exchanges, but Codex logs each
# conversation in its folder. Tokens, plan allowance and error messages are read from there.

def codex_log(run_folder, home=None):
    """The lines of Codex's log of this run, or []. It is the one that started in the run's empty folder."""
    workplace = str(Path(run_folder).resolve() / WORKPLACE)
    sessions = Path(home or settings.CODEX_HOME) / "sessions"
    for log in sorted(sessions.rglob("*.jsonl")) if sessions.exists() else []:
        lines = read_lines(log)
        if lines and (lines[0].get("payload") or {}).get("cwd") == workplace:
            return lines
    return []


def codex_usage(run_folder, home=None):
    """(Tokens read, tokens written, plan allowance used) for a run through Codex, or None.

    The last is Codex's figure after the run: {"percent": ..., "window_minutes": ...}, or None.
    """
    total, plan = None, None
    for line in codex_log(run_folder, home):
        payload = line.get("payload") or {}
        if payload.get("type") != "token_count":
            continue
        total = (payload.get("info") or {}).get("total_token_usage") or total
        primary = (payload.get("rate_limits") or {}).get("primary") or {}
        if isinstance(primary.get("used_percent"), (int, float)):
            plan = {"percent": primary["used_percent"], "window_minutes": primary.get("window_minutes")}
    if total:
        return int(total.get("input_tokens") or 0), int(total.get("output_tokens") or 0), plan
    return None


def codex_replies(run_folder, home=None):
    """How many replies the AI gave, from Codex's log, or None. Codex reports its usage once after each."""
    lines = codex_log(run_folder, home)
    if not lines:
        return None
    return sum(1 for line in lines if (line.get("payload") or {}).get("type") == "token_count"
               and (line.get("payload") or {}).get("info"))


def codex_problem(run_folder, home=None):
    """What Codex or OpenAI's service said went wrong, or None. OpenRUA does not pass this on."""
    said = None
    for line in codex_log(run_folder, home):
        payload = line.get("payload") or {}
        problem = payload.get("error") if payload.get("type") == "task_complete" else (
            payload if payload.get("type") in ("error", "stream_error") else None)
        if not problem:
            continue
        message = problem.get("message") if isinstance(problem, dict) else str(problem)
        try:   # the service's own answer often comes wrapped as text
            inner = json.loads(message)
            message = (inner.get("error") or {}).get("message") or message
        except (TypeError, ValueError, AttributeError):
            pass
        said = str(message)
    return said


# --- The summary ---------------------------------------------------------------------------------

def summarise(run_folder):
    """One run as a dictionary of plain facts. `recorded` is False when OpenRUA wrote no result."""
    session = session_of(run_folder)
    summary = {
        "recorded": False, "done": None, "met": what_was_met(run_folder), "said_done": False,
        "decisions": 0, "moves": 0, "robot_steps": None, "seconds": None,
        "tokens_read": 0, "tokens_written": 0, "plan_used": None,
        "why_stopped": None, "problem": None, "last_words": "", "computer_tools": [],
    }
    if session is None or not (session / "result.json").exists():
        return summary
    result = json.loads((session / "result.json").read_text())
    through_codex = result.get("agent_backend") == "codex"
    came_back = [event for event in read_lines(session / "trajectory.jsonl") if event.get("type") == "ToolResult"]
    steps = [((event.get("output") or {}).get("state") or {}).get("native_steps") for event in came_back]
    steps = [count for count in steps if isinstance(count, int)]
    read, written = _tokens(session)
    plan_used = None
    if not (read or written) and (from_codex := codex_usage(run_folder)):
        read, written, plan_used = from_codex
    decisions = int(result.get("turns_used") or 0)
    if through_codex:   # one decision per reply, as on the Claude route
        decisions = max(decisions, codex_replies(run_folder) or 0)
    done = result.get("task_success")
    summary.update(
        recorded=True,
        done=done if isinstance(done, bool) else None,   # None: the run ended before it could be judged
        said_done=bool(result.get("agent_finished")),
        decisions=decisions,
        moves=len(came_back),
        robot_steps=max(steps) if steps else None,
        seconds=result.get("elapsed_s"),
        tokens_read=read,
        tokens_written=written,
        plan_used=plan_used,
        why_stopped=result.get("stop_reason") or result.get("agent_stop_reason") or result.get("failure_category"),
        problem=result.get("error") or (codex_problem(run_folder) if through_codex else None),
        last_words=" ".join(str(result.get("agent_message") or "").split())[:300],
        computer_tools=computer_tools_used(session),
        session=str(session),
    )
    return summary
