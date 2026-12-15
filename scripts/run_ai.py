"""Lets an AI model drive the simulated Franka arm once, through OpenRUA.

    .venv/bin/python scripts/run_ai.py --check             # checks the settings only: no robot, no cost
    .venv/bin/python scripts/run_ai.py --watch             # GPT tidies the table, shown in a window
    .venv/bin/python scripts/run_ai.py --ai claude         # Claude instead; needs ANTHROPIC_API_KEY
    .venv/bin/python scripts/run_ai.py --task lift         # the simpler task: lift a cube

GPT runs through Codex with your ChatGPT sign-in (scripts/codex_sign_in.py) and uses your plan's
allowance. Claude is paid for with an Anthropic API key, read from the environment.

The AI gets the robot's moves and nothing else (franka_rua/fence.py). The run stops at the first
limit it reaches; the limits are in franka_rua/settings.py. The result is saved as report.txt,
with everything else about the run, in a new folder under outputs/runs/.
"""

import argparse
import os
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from franka_rua import attempt, codex, codex_models, goals, records, settings  # noqa: E402
from franka_rua.report import Report  # noqa: E402
from franka_rua.window import RobotWindow  # noqa: E402


def last_words(report, log_file, lines=25):
    if log_file.exists():
        for line in log_file.read_text(errors="replace").splitlines()[-lines:]:
            report.note(f"  {line}")


def check_settings(report, ai, task, checking_only):
    """Everything that can be told before a run, without starting or spending anything."""
    worked, said = attempt.settings_accepted(ai, task)
    (report.ok if worked else report.fail)("OpenRUA accepts the settings" if worked else "OpenRUA rejects the settings: " + said)
    if ai.sign_in:
        if not checking_only:   # free, and it makes the next line up to date
            codex_models.refresh()
        report.note(codex_models.standing(ai)[1])
    if checking_only and ai.sign_in:
        ready, said = codex.signed_in()
        report.note(f"Codex sign-in for this project: {said}" + ("" if ready else f" (run  {codex.SIGN_IN_COMMAND}  once)"))
    elif checking_only:
        report.note(f"{ai.key_name} in the environment: {'yes' if os.environ.get(ai.key_name, '').strip() else 'no'}")
    return worked


def do_run(report, ai, task, layout, out, window=None, quiet=False):
    """The run itself, and what came of it. Returns whether it was recorded and the fence held."""
    problems = attempt.not_ready(ai)
    for problem in problems:
        report.fail(problem)
    if problems:
        return False
    report.note(f"limits: {task.max_decisions} decisions, {settings.TIME_LIMIT_S} seconds"
                + (f", {settings.SPEND_LIMIT_USD} US dollars" if ai.money_limit else ""))
    for line in goals.in_words(task):
        report.note(f"to be done: {line}")
    report.note(f"{ai.name} starts on layout {layout}; what OpenRUA prints follows")
    if window:
        window.open()
        report.note("the arm stands still while the AI thinks")
    try:
        ending = attempt.run(task, layout, out, ai=ai, run_id="run", window=window, quiet=quiet)
    finally:
        if window:
            window.close()
    if ending == "the robot did not start":
        report.fail("the simulated robot did not start; its last words:")
        last_words(report, out / "simulator_log.txt")
        return False
    (report.ok if ending == "finished" else report.note)(f"the AI's run ended: {ending}")

    summary = records.summarise(out)
    if not summary["recorded"]:
        report.fail("OpenRUA wrote no result; the last things the AI's program printed:")
        last_words(report, out / "ai_log.txt")
        return False
    report.note("result: " + (task.short[0] if summary["done"] else
                              f"{task.short[1]}" + (" (it ended before it could be judged)" if summary["done"] is None else "")))
    for what, met in summary["met"].items():
        report.note(f"  {what}: {'yes' if met else 'no'}")
    report.note(f"the AI said it was done: {'yes' if summary['said_done'] else 'no'}")
    report.note(f"decisions: {summary['decisions']}; moves: {summary['moves']}; robot steps: {summary['robot_steps']}; "
                f"time: {summary['seconds']} s")
    report.note(f"tokens read and written: {summary['tokens_read']:,} and {summary['tokens_written']:,}")
    if summary["plan_used"]:
        report.note(f"ChatGPT plan after the run: {summary['plan_used']['percent']}% of the allowance for "
                    f"{summary['plan_used']['window_minutes']} minutes used")
    if summary["why_stopped"]:
        report.note(f"why it stopped: {summary['why_stopped']}")
    if summary["problem"]:
        report.note(f"problem reported: {summary['problem']}")
    if summary["last_words"]:
        report.note("the AI's last words: " + summary["last_words"])
    for film in sorted(out.rglob("*.mp4"))[:3]:
        report.note(f"film: {film.relative_to(PROJECT)}")
    if summary["computer_tools"]:
        report.fail("the AI used computer tools, not just robot moves: " + ", ".join(summary["computer_tools"])
                    + ". The fence did not hold; look into this before another run")
        return False
    return True


def main():
    wanted = argparse.ArgumentParser(description="Lets an AI model drive the simulated Franka arm once, through OpenRUA.")
    wanted.add_argument("--ai", choices=sorted(settings.AIS), default="gpt", help="which AI model (default: gpt)")
    wanted.add_argument("--task", choices=sorted(settings.TASKS), default="tidy", help="what it is to do (default: tidy)")
    wanted.add_argument("--layout", type=int, default=7, help="which table layout: any whole number from 0 (default: 7)")
    wanted.add_argument("--watch", action="store_true", help="show the robot in a window")
    wanted.add_argument("--check", action="store_true", help="check the settings only: no robot, no cost")
    chosen = wanted.parse_args()
    if chosen.layout < 0:
        wanted.error("--layout must be 0 or more")
    ai, task = settings.AIS[chosen.ai], settings.TASKS[chosen.task]

    out = settings.OUTPUTS / "runs" / time.strftime("%Y%m%d-%H%M%S")
    report = Report(settings.OUTPUTS / "settings_check.txt" if chosen.check else out / "report.txt")
    report.note(f"{ai.name} ({ai.model}): {task.name}" + (", settings check only" if chosen.check else
                                                           f"; writing into {out.relative_to(PROJECT)}"))
    worked = check_settings(report, ai, task, chosen.check)
    if worked and not chosen.check:
        window = RobotWindow(settings.OUTPUTS / "live" / out.name, report.note, task.seconds_a_step) if chosen.watch else None
        worked = do_run(report, ai, task, chosen.layout, out, window)
    report.close("NOT EVERYTHING WORKED" if not worked else "THE SETTINGS ARE FINE" if chosen.check else "THE RUN WAS RECORDED")
    return 0 if worked else 1


if __name__ == "__main__":
    sys.exit(main())
