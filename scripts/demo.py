"""Tidies the table without any AI: a fixed routine moves the Franka arm through OpenRUA. Free.

    .venv/bin/python scripts/demo.py --watch       # three tables, shown in a window at half speed
    .venv/bin/python scripts/demo.py               # the same without the window, faster
    .venv/bin/python scripts/demo.py --tables 10   # more tables

It uses only the moves an AI is offered (move, grasp, release, finish) and is judged the same way,
so it shows that the set-up works and the task can be done. It has an advantage over an AI, though:
it reads where the objects lie from the simulator, while an AI has to find them in the pictures.

The result is saved as report.txt, with everything else, in a new folder under outputs/demo/.
"""

import argparse
import json
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from franka_rua import goals, records, robot, settings  # noqa: E402
from franka_rua.hand import OPEN, Hand  # noqa: E402
from franka_rua.report import Report  # noqa: E402
from franka_rua.window import RobotWindow  # noqa: E402

TASK = settings.TIDY
WATCHED_AT = 2          # times slower than the robot's own speed, when shown in a window
TABLE_TOP_M = 0.80      # heights below are above the table; the robot counts them from the floor
CARRY_M = 0.15          # how high the hand travels: well above the trays' walls and the glass
HOLD_AT_M = {"red_block": 0.02, "blue_block": 0.02, "glass": 0.045}   # the hand's height when it closes on each
LET_GO_HIGHER_M = {"red_block": 0.008, "blue_block": 0.008, "glass": 0.004}   # and how much higher it lets go


def where_things_lie(layout):
    """Where each object starts, {name: (x, y)}, from a copy of the same table in this process."""
    from franka_rua.table import set_table

    world = set_table(robot.task_folder(TASK), layout)
    try:
        return {name: tuple(float(number) for number in world.env.position(name)[:2]) for name in world.env.things}
    finally:
        world.close()


def where_they_belong():
    """Where each object goes, {name: (x, y)}, from the task's goals."""
    scenario = goals.scenario_of(TASK)
    places = {place["name"]: tuple(place["at"]) for place in scenario["places"]}
    return {goal["put"]: places[goal.get("into") or goal["onto"]] for goal in scenario["goals"]}


def above(spot, height):
    """The position this high above a spot on the table, as the robot counts."""
    return [*spot, TABLE_TOP_M + height]


def put_away(hand, name, start, end):
    """Pick one object up, carry it over, put it down, let go, and move clear of it."""
    careful = "precision" if name == "glass" else "standard"
    grip_at, let_go_at = HOLD_AT_M[name], HOLD_AT_M[name] + LET_GO_HIGHER_M[name]
    hand.go_to(above(start, CARRY_M), opening=OPEN)
    hand.go_to(above(start, grip_at), opening=OPEN, care="precision", near_enough=0.006)
    hand.close()
    hand.go_to(above(start, CARRY_M), care=careful)
    hand.go_to(above(end, CARRY_M), care=careful, near_enough=0.01)
    hand.go_to(above(end, let_go_at), care="precision", near_enough=0.006)
    hand.let_go()
    hand.go_to(above(end, CARRY_M))


def tidy(hand, lies, belongs):
    """The whole routine: everything in its place, then say it is done."""
    hand.look()
    for name, end in belongs.items():
        put_away(hand, name, lies[name], end)
    hand.ask("finish", {"status": "success", "summary": "The blocks and the glass were put where they belong."})


def tidy_once(layout, folder, window=None):
    """One table: start the robot, go through the routine, have it judged. Returns (tidied, what happened)."""
    from uni_robot_agent import Session, SessionConfig

    hand, tidied, note = None, False, ""
    with open(folder / "simulator_log.txt", "w") as log:
        service = robot.start(TASK, layout, folder / "environment", log, run_id=f"demo-{layout}",
                              watched=window.for_robot(f"table-{layout}") if window else None)
        try:
            if not robot.wait_until_ready(service):
                return False, f"the simulated robot did not start; see {folder / 'simulator_log.txt'}"
            how = SessionConfig(integration="robouse", env_url=robot.address(), no_sam3=True, output_dir=str(folder / "session"))
            with Session(how) as session:
                hand = Hand(session)
                tidy(hand, where_things_lie(layout), where_they_belong())
                result = session.finish()
            tidied = bool(result.task_success)
            met = records.what_was_met(folder)
            note = f"{len(hand.asked)} moves"
            if not met:
                tidied, note = False, note + "; the judge's findings were not saved"
            elif not all(met.values()):
                note += "; " + records.met_in_words(met)
        except Exception as problem:  # noqa: BLE001 - one table failing must not stop the others
            note = f"{type(problem).__name__}: {problem}"
        finally:
            robot.stop(service)
            if hand is not None:
                (folder / "moves.json").write_text(json.dumps({"layout": layout, "moves": hand.asked}, indent=1, default=str))
    return tidied, note


def main():
    wanted = argparse.ArgumentParser(description="Tidies the table without any AI: a fixed routine moves the arm. Free.")
    wanted.add_argument("--tables", type=int, default=3, help="how many tables (default: 3)")
    wanted.add_argument("--watch", action="store_true", help="show the robot in a window, at half speed")
    chosen = wanted.parse_args()
    if chosen.tables < 1:
        wanted.error("--tables must be 1 or more")

    out = settings.OUTPUTS / "demo" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    report = Report(out / "report.txt")
    report.note(f"tidying {chosen.tables} tables without an AI; writing into {out.relative_to(PROJECT)}")
    for line in goals.in_words(TASK):
        report.note(f"to be done: {line}")
    window = RobotWindow(out / "live", report.note, WATCHED_AT * TASK.seconds_a_step) if chosen.watch else None
    if window:
        window.open()
    tidied = 0
    try:
        for layout in range(1, chosen.tables + 1):
            if not robot.wait_for_free_port():
                report.fail(f"something is already listening on port {robot.PORT}; stop it first")
                break
            folder = out / f"layout-{layout}"
            folder.mkdir()
            done, note = tidy_once(layout, folder, window)
            tidied += done
            if window:
                time.sleep(1.5)   # long enough to see how this table ended
            (report.ok if done else report.fail)(f"layout {layout}: {TASK.short[0] if done else TASK.short[1]}; {note}")
    finally:
        if window:
            window.close()
    worked = tidied == chosen.tables
    report.close(f"{tidied} OF {chosen.tables} TABLES TIDIED")
    return 0 if worked else 1


if __name__ == "__main__":
    sys.exit(main())
