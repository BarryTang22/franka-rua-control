"""Checks the table, its judge and the demo's routine. Free: no AI, no local port, no pictures.

    .venv/bin/python checks/check_table.py

The table, the arm, the judge and OpenRUA's move programs are the real ones. Only the connection
between them is cut short: everything runs in this process, and nothing is drawn. The demo
(scripts/demo.py) tries the same with the port and the pictures.

Each line says PASS or FAIL. Takes a few minutes.
"""

import json
import subprocess
import sys
import tempfile
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from checks.no_pictures import no_pictures  # noqa: E402
from franka_rua import goals, judge, records, robot, settings, watched, window  # noqa: E402
from franka_rua.hand import OPEN, Hand  # noqa: E402
from scripts import demo  # noqa: E402
from scripts.demo import above  # noqa: E402

TASK = settings.TIDY
TABLES = tuple(range(1, 11))
RED, BLUE, GLASS, GENTLY = ("red block in the white tray", "blue block in the black tray",
                            "glass standing on the green coaster", "glass handled gently")
ALL_MET = {RED: True, BLUE: True, GLASS: True, GENTLY: True, goals.LET_GO: True}


# --- The robot in this process -------------------------------------------------------------------

class InThisProcess:
    """Takes the place of OpenRUA's session for a Hand, with the robot in this process and no pictures."""

    def __init__(self, layout, folder):
        from uni_robot_agent.integrations.robouse.environment import adapter
        from uni_robot_agent.integrations.robouse.environment.server import create_episode
        from uni_robot_agent.integrations.robouse.tasks import load
        from uni_robot_agent.tools.gripper.motion import MotionExecutor

        self.episode = create_episode(load(robot.task_folder(TASK))[0].spec, Path(folder) / "environment" / "native", layout)
        self.robot = adapter.RoboUseAdapter(self.episode, episode_id="check", cameras=list(TASK.cameras), depth_enabled=False)
        self.motion = MotionExecutor(SimpleNamespace(description=self.robot.description, read_state=self.robot.read_state,
                                                     step_pose=self.robot.step_pose))
        self.table, self.tools = self.episode.backend.env, self

    def call(self, move, details):
        from uni_robot_agent.tools.gripper.contracts import GripperRequest, MoveRequest

        answer = {}
        if move == "move":
            answer["feedback"] = self.motion.move(MoveRequest(**details))
        elif move in ("grasp", "release"):
            answer["feedback"] = self.motion.gripper(GripperRequest(
                arms=[target["arm"] for target in details["targets"]], action=move, steps=details["steps"]))
        elif move == "finish":
            self.robot.finish(details["summary"], details["status"])
        elif move != "capture_scene":
            raise ValueError(f"this check does not know the move {move!r}")
        answer.update(state=self.robot.read_state().model_dump(mode="json"),
                      remaining_steps=self.episode.max_steps - self.episode.steps)
        return SimpleNamespace(success=True, error=None, to_dict=lambda: answer)

    def close(self, summary="left without saying it was done"):
        """End the run if the routine did not; returns whether OpenRUA counts the task as done."""
        ended = self.robot.finish(summary)
        self.robot.close()
        return ended["task_success"]


def outcome_of(layout, routine):
    """Run a routine on one table; returns (done, {goal: met}, the session as it was left, the Hand)."""
    with tempfile.TemporaryDirectory() as folder:
        session = InThisProcess(layout, folder)
        hand = Hand(session)
        routine(hand, demo.where_things_lie(layout))
        done = session.close()
        return done, records.what_was_met(folder), session, hand


# --- The checks ----------------------------------------------------------------------------------

def openrua_accepts_the_tasks():
    from uni_robot_agent.integrations.robouse.tasks import load

    for task, service in ((TASK, robot.JUDGED_SERVICE), (settings.LIFT, robot.SERVICE)):
        command = robot.start_command(task, 7, "/nowhere/at/all", check_only=True)
        assert service in command, f"{task.name} is started through the wrong service"
        reply = subprocess.run(command, capture_output=True, text=True, cwd=PROJECT)
        assert reply.returncode == 0, f"OpenRUA rejects {task.name}: {reply.stderr.strip()[-300:]}"
        config = json.loads(reply.stdout)
        assert (config["task_id"], config["seed"], config["cameras"]) == (task.known_as, 7, list(task.cameras)), \
            f"OpenRUA reads {task.name} as {config}"
    spec = load(robot.task_folder(TASK))[0].spec
    assert (spec["backend"], spec["robots"]) == ("robosuite", "Panda"), "the table is not set in front of the Franka arm"
    assert spec["success_mode"] == "final", "the run would stop by itself once everything is right, which tells the AI so"
    return "both tasks, each with the Franka arm"


def wording_matches_the_goals():
    """The AI reads sentences, the judge reads the goals; they must say the same."""
    wording = (Path(TASK.folder) / "task.md").read_text().split("---", 2)[2]
    lines = [line[2:].lower() for line in wording.splitlines() if line.startswith("- ")]
    for goal in goals.scenario_of(TASK)["goals"]:
        thing, place = goal["put"].replace("_", " "), (goal.get("into") or goal["onto"]).replace("_", " ")
        told = [line for line in lines if line.startswith(f"the {thing} goes ")]
        assert len(told) == 1 and place in told[0].split(".")[0], f"the AI is not told that the {thing} goes to the {place}"
    assert "gently" in wording.lower() and "let go of at the end" in wording.lower(), "the AI is not told everything it is judged on"
    assert set(goals.in_words(TASK)) == set(ALL_MET), f"the goals read {goals.in_words(TASK)}"
    return "the AI is told exactly what the judge goes by"


def tables_differ_and_repeat():
    seen = {layout: demo.where_things_lie(layout) for layout in range(30)}
    for layout in TABLES[:3]:
        assert demo.where_things_lie(layout) == seen[layout], f"layout {layout} came out differently the second time"
    spots = [tuple(round(number, 4) for spot in lies.values() for number in spot) for lies in seen.values()]
    assert len(set(spots)) == len(spots), "two layout numbers gave the same table"
    for layout, lies in seen.items():
        for name, (x, y) in lies.items():
            assert 0.03 < x < 0.20 and abs(y) < 0.30, f"layout {layout}: {name} starts at {x:.2f}, {y:.2f}, off the table or by the trays"
        names = list(lies)
        gaps = [np.hypot(*(np.subtract(lies[a], lies[b]))) for i, a in enumerate(names) for b in names[i + 1:]]
        assert min(gaps) > 0.08, f"layout {layout}: two objects start only {min(gaps) * 100:.1f} cm apart, too close for the open hand"
    return f"{len(seen)} layout numbers give {len(seen)} different tables, each the same every time"


def cameras_see_everything():
    """Worked out from the cameras' positions and angles, and what stands in between; nothing is drawn."""
    import mujoco

    closest, around = 1.0, [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1)]   # nine spots on top of each thing
    shown = np.array([1, 1, 1, 0, 0, 0], dtype=np.uint8)   # the geom groups a camera shows
    for layout in TABLES:
        with tempfile.TemporaryDirectory() as folder:
            session = InThisProcess(layout, folder)
            table, (scene, state) = session.table, session.episode.backend.mj_model_data()
            assert not (scene.geom_group == 0).any(), "collision shapes would be drawn over the arm in the AI's pictures"
            spots = {}
            for name, thing in table.things.items():
                half = 0.6 * thing.get("width", thing["height"]) / 2
                spots[name] = [table.position(name) + (a * half, b * half, thing["height"] / 2) for a, b in around]
            for name, where in table.places.items():   # the top of the coaster, the floors of the trays
                half, height = (0.7, table.coaster_height) if where["kind"] == "coaster" else (0.8, 0.004)
                half *= where["width"] / 2
                spots[name] = [np.array([where["at"][0] + a * half, where["at"][1] + b * half, table.top + height]) for a, b in around]
            for camera in TASK.cameras:
                number = scene.camera(camera).id
                half_width, stands = np.tan(np.radians(scene.cam_fovy[number]) / 2), state.cam_xpos[number].copy()
                for name, places in spots.items():
                    seen = 0
                    for spot in places:
                        right, up, behind = state.cam_xmat[number].reshape(3, 3).T @ (spot - stands)
                        margin = 1 - max(abs(right), abs(up)) / (-behind * half_width)
                        assert behind < 0 and margin > 0.02, f"layout {layout}: {name} is outside the {camera} camera's picture"
                        closest, met = min(closest, margin), np.zeros(1, dtype=np.int32)
                        mujoco.mj_ray(scene, state, stands, spot - stands, shown, 1, -1, met)
                        seen += scene.body(scene.geom_bodyid[met[0]]).name == name
                    # From above, the arm hides the coaster and part of a tray at the start; task.md says so.
                    needed = 9 if name in table.things or camera == "front" else 0
                    assert seen >= needed, f"layout {layout}: only {seen} of 9 spots on {name} can be seen by the {camera} camera"
            session.close()
    return f"both cameras see all three objects, and the front one the trays and the coaster too; closest to an edge: {closest:.0%}"


def it_can_be_tidied():
    belongs, steps, asked = demo.where_they_belong(), [], []
    for layout in TABLES:
        done, met, left, hand = outcome_of(layout, lambda hand, lies: demo.tidy(hand, lies, belongs))
        assert done and met == ALL_MET, f"layout {layout}: not judged tidied: {met}, {left.table.fastest_down}, {left.table.furthest_over}"
        steps.append(left.episode.steps)
        asked.append(len(hand.asked))
    limit = left.episode.max_steps
    assert max(steps) < 0.6 * limit, f"it takes up to {max(steps)} robot steps, too close to the limit of {limit}"
    assert max(asked) < 0.6 * TASK.max_decisions, f"it takes up to {max(asked)} moves, too close to the limit of {TASK.max_decisions} decisions"
    return f"{len(TABLES)} of {len(TABLES)} tables, in up to {max(asked)} moves and {max(steps)} of {limit} robot steps"


@contextmanager
def no_port():
    """Have OpenRUA's robot service answer the same requests in this process instead of at a port."""
    from starlette.testclient import TestClient
    from uni_robot_agent.integrations.robouse.environment import server
    from uni_robot_agent.services.http import HttpTransport

    kept = server.serve, HttpTransport.__init__, robot.start, robot.wait_until_ready, robot.stop, sys.argv
    up, over, service = threading.Event(), threading.Event(), {"answers": []}

    def serve(app, host, port):   # where the service would open its port and wait for requests
        service["app"] = app
        up.set()
        over.wait()

    def connect(transport, *where, **how):
        kept[1](transport, *where, **how)
        transport.client.close()
        inside = TestClient(service["app"])

        def request(method, url, timeout=None, **more):
            reply = inside.request(method, url, **more)
            service["answers"].append(reply.content.decode(errors="ignore"))
            return reply

        transport.client = SimpleNamespace(request=request, close=inside.close)

    def start(task, layout, folder, log, *, watched=None, **options):
        up.clear(), over.clear()
        sys.argv = robot.start_command(task, layout, folder, **options)[2:]   # as after "python -m"
        running = threading.Thread(target=judge.main, daemon=True)
        running.start()
        return running

    def stop(running):
        over.set()
        running.join(timeout=20)

    server.serve, HttpTransport.__init__ = serve, connect
    robot.start, robot.stop = start, stop
    robot.wait_until_ready = lambda running: up.wait(timeout=60)
    try:
        yield service["answers"]
    finally:
        server.serve, HttpTransport.__init__, robot.start, robot.wait_until_ready, robot.stop, sys.argv = kept


def the_demo_goes_the_whole_way():
    with tempfile.TemporaryDirectory() as place, no_port() as answers:
        done, note = demo.tidy_once(3, Path(place))
        assert done, f"the demo did not tidy the table: {note}"
        assert records.what_was_met(place) == ALL_MET, "the judge's findings are not in the robot's records"
    assert len(answers) > 50 and "Tidy the table" in answers[0], "the robot's answers were not followed"
    found = {word for word in ("starts_within", "falls_at_most", "fastest_down", "judge", "said_done", *ALL_MET)
             for answer in answers if word in answer}
    assert not found, f"the service's answers tell the AI's side how it is judged: {found}"
    return f"through OpenRUA's session and the robot service: {note}"


def let_the_glass_fall(hand, start, end, height):
    """Carry the glass over the coaster and let go of it this far above it."""
    table = hand.session.table
    hand.go_to(above(start, 0.15), opening=OPEN)
    hand.go_to(above(start, demo.HOLD_AT_M["glass"]), opening=OPEN, care="precision", near_enough=0.006)
    hand.close()
    hand.go_to(above(start, 0.17), care="precision", near_enough=0.01)
    hand.go_to(above(end, 0.17), care="precision", near_enough=0.01)
    stands_at = table.coaster_height + table.things["glass"]["height"] / 2
    for _ in range(3):   # the glass hangs a little lower than the hand, so the height is taken from the glass itself
        hangs = hand.position[2] - table.position("glass")[2]
        hand.go_to(above(end, height + stands_at + hangs), care="precision", near_enough=0.002)
    hand.let_go()


def mistakes_are_caught():
    belongs = demo.where_they_belong()

    def finish(hand):
        hand.ask("finish", {"status": "success", "summary": "Done."})

    def swapped(hand, lies):
        demo.tidy(hand, lies, dict(belongs, red_block=belongs["blue_block"], blue_block=belongs["red_block"]))

    def one_left_out(hand, lies):
        demo.tidy(hand, lies, {name: belongs[name] for name in ("red_block", "glass")})

    def glass_dropped(hand, lies):   # let go of 6 cm above the coaster
        hand.look()
        for name in ("red_block", "blue_block"):
            demo.put_away(hand, name, lies[name], belongs[name])
        let_the_glass_fall(hand, lies["glass"], belongs["glass"], 0.06)
        finish(hand)

    def glass_knocked_over(hand, lies):   # the closed hand goes through it, near its top
        hand.look()
        for name in ("red_block", "blue_block"):
            demo.put_away(hand, name, lies[name], belongs[name])
        hand.close()
        x, y = lies["glass"]
        hand.go_to(above((x - 0.10, y), 0.15))
        hand.go_to(above((x - 0.10, y), 0.065), care="precision", near_enough=0.01)
        hand.go_to(above((x + 0.05, y), 0.065))
        hand.go_to(above((x + 0.05, y), 0.15))
        finish(hand)

    def still_held(hand, lies):
        hand.look()
        for name in ("glass", "blue_block"):
            demo.put_away(hand, name, lies[name], belongs[name])
        hand.go_to(above(lies["red_block"], 0.15), opening=OPEN)
        hand.go_to(above(lies["red_block"], 0.02), opening=OPEN, care="precision", near_enough=0.006)
        hand.close()
        hand.go_to(above(lies["red_block"], 0.15))
        hand.go_to(above(belongs["red_block"], 0.15), near_enough=0.01)
        hand.go_to(above(belongs["red_block"], 0.025), care="precision", near_enough=0.006)
        finish(hand)

    def did_nothing(hand, lies):
        hand.look()
        finish(hand)

    expected = {
        "the trays swapped": (swapped, {RED, BLUE}),
        "a block left out": (one_left_out, {BLUE}),
        "the glass dropped": (glass_dropped, {GENTLY}),
        "the glass knocked over": (glass_knocked_over, {GLASS, GENTLY}),
        "a block still in the hand": (still_held, {goals.LET_GO}),
        "nothing done": (did_nothing, {RED, BLUE, GLASS}),
    }
    for what, (routine, wrong) in expected.items():
        done, met, left, _ = outcome_of(2, routine)
        missed = {goal for goal, so in met.items() if not so}
        assert not done, f"{what}: judged tidied all the same"
        assert wrong <= missed and (what == "the glass dropped" or missed == wrong), \
            f"{what}: the judge missed {sorted(missed)}, not {sorted(wrong)} ({left.table.fastest_down})"

    def never_says_so(hand, lies):
        demo.tidy(SimpleNamespace(
            look=hand.look, go_to=hand.go_to, close=hand.close, let_go=hand.let_go, ask=lambda *what: None), lies, belongs)

    done, met, _, _ = outcome_of(2, never_says_so)
    assert not done and met == ALL_MET, "a tidy table counted although nobody said it was done"
    return ", ".join(expected) + ": each fails, for the right reason"


def only_a_fall_breaks_the_glass():
    """The limit must allow anything the arm does with the glass in hand, and catch a fall of 2 cm."""
    belongs = demo.where_they_belong()

    def hurried(hand, lies):   # every move the quick kind
        plain = hand.go_to
        hand.go_to = lambda spot, **how: plain(spot, **dict(how, care="standard"))
        demo.tidy(hand, lies, {"glass": belongs["glass"]})

    def fallen(height):
        def routine(hand, lies):
            hand.look()
            let_the_glass_fall(hand, lies["glass"], belongs["glass"], height)
        return routine

    for layout in TABLES[:3]:
        for what, routine, gentle in (("lowered quickly", hurried, True), ("let go of 0.5 cm up", fallen(0.005), True),
                                      ("let go of 2 cm up", fallen(0.02), False)):
            _, met, left, _ = outcome_of(layout, routine)
            assert met[GENTLY] == gentle, \
                f"layout {layout}: {what}, the glass counts as {'gently handled' if met[GENTLY] else 'broken'} ({left.table.fastest_down['glass']:.2f} m/s)"
    return "it survives being lowered quickly or let go of 0.5 cm up, and breaks when let go of 2 cm up"


def the_window_is_fed():
    import mujoco
    from robouse.core.session import Episode

    plain = Episode._record_frame
    try:
        with tempfile.TemporaryDirectory() as place:
            watched.show_steps(Path(place) / "live", seconds_a_step=0.0)
            done, _, left, _ = outcome_of(1, lambda hand, lies: demo.tidy(hand, lies, demo.where_they_belong()))
            scene = mujoco.MjModel.from_binary_path(str(Path(place) / "live" / watched.SCENE))
            stands = window.read_stands(Path(place) / "live" / watched.STANDS, scene.nq)
    finally:
        Episode._record_frame = plain
    assert done, "the table could not be tidied while being followed"
    assert len(stands) > left.episode.steps, f"only {len(stands)} of {left.episode.steps} steps were written down"
    state, seen = mujoco.MjData(scene), []
    for stand in stands[::20]:
        state.qpos[:] = stand
        mujoco.mj_kinematics(scene, state)
        seen.append((state.body("robot0_right_hand").xpos.copy(), state.body("glass").xpos.copy()))
    hand, glass = (np.array(spots) for spots in zip(*seen))
    assert np.ptp(hand, axis=0).min() > 0.1 and np.ptp(glass, axis=0)[1] > 0.1, "the hand or the glass would stand still"
    camera, options = mujoco.MjvCamera(), mujoco.MjvOption()
    window.dress(scene)
    window.set_view(scene, camera, options)
    on_show = {scene.body(scene.geom_bodyid[shape]).name for shape in range(scene.ngeom) if options.geomgroup[scene.geom_group[shape]]}
    missing = {*left.table.things, *left.table.places, "robot0_link7", "gripper0_right_leftfinger"} - on_show
    assert not missing, f"the window would leave out {missing}"
    assert camera.distance == window.TIDY_VIEW[1], "the window does not look at this table"
    return f"every robot step reaches the window ({len(stands)} for one table)"


def runs_are_read_back():
    """A made-up run through Codex, written as OpenRUA and Codex write one."""
    with tempfile.TemporaryDirectory() as place:
        folder, home = Path(place) / "run", Path(place) / "codex"
        session, native, log = folder / "ai" / "robouse" / "run", folder / "environment" / "native", home / "sessions" / "2026"
        for needed in (session, native, log):
            needed.mkdir(parents=True)
        met = {**ALL_MET, BLUE: False}
        (native / "result.json").write_text(json.dumps({"success": False, "judge_detail": {"met": met, "said_done": True}}))
        (session / "result.json").write_text(json.dumps({
            "task_success": False, "agent_finished": True, "turns_used": 1, "agent_backend": "codex", "elapsed_s": 12.5,
            "agent_message": "All  done.", "stop_reason": None}))
        moves = [{"type": "ToolCall", "tool_name": "move"},
                 {"type": "ToolResult", "tool_name": "move", "output": {"state": {"native_steps": 40}}},
                 {"type": "ToolResult", "tool_name": "finish", "output": {"state": {"native_steps": 55}}}]
        (session / "trajectory.jsonl").write_text("\n".join(map(json.dumps, moves)) + '\n{"cut off')
        usage = {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 900, "output_tokens": 80}},
                 "rate_limits": {"primary": {"used_percent": 3.0, "window_minutes": 10080}}}
        lines = [{"payload": {"cwd": str((folder / records.WORKPLACE).resolve())}}, {"payload": usage}, {"payload": usage}]
        (log / "log.jsonl").write_text("\n".join(map(json.dumps, lines)))
        kept, settings.CODEX_HOME = settings.CODEX_HOME, home
        try:
            read = records.summarise(folder)
            wanted = {"recorded": True, "done": False, "met": met, "said_done": True, "decisions": 2, "moves": 2, "robot_steps": 55,
                      "tokens_read": 900, "tokens_written": 80, "last_words": "All done.", "computer_tools": [],
                      "plan_used": {"percent": 3.0, "window_minutes": 10080}}
            wrong = {name: read[name] for name, value in wanted.items() if read[name] != value}
            assert not wrong, f"read back wrongly: {wrong}"
            with open(session / "trajectory.jsonl", "a") as more:
                more.write('\n' + json.dumps({"type": "ToolCall", "tool_name": "Bash"}))
            assert records.summarise(folder)["computer_tools"] == ["Bash"], "a computer tool in the records was overlooked"
            assert not records.summarise(Path(place) / "nothing")["recorded"], "a run without records counts as recorded"
        finally:
            settings.CODEX_HOME = kept
    return "result, goals, moves, tokens and any computer tool are read from a run's files"


CHECKS = [
    ("OpenRUA accepts both tasks", openrua_accepts_the_tasks),
    ("The wording matches the goals", wording_matches_the_goals),
    ("Every layout is a table of its own", tables_differ_and_repeat),
    ("The cameras see everything", cameras_see_everything),
    ("The table can be tidied", it_can_be_tidied),
    ("The demo goes the whole way", the_demo_goes_the_whole_way),
    ("Mistakes are caught", mistakes_are_caught),
    ("Only a fall breaks the glass", only_a_fall_breaks_the_glass),
    ("The window is fed", the_window_is_fed),
    ("Runs are read back", runs_are_read_back),
]


def main():
    failed = 0
    for name, check in CHECKS:
        try:
            with no_pictures():
                print(f"PASS  {name}: {check()}", flush=True)
        except Exception as problem:  # noqa: BLE001 - one check failing must not stop the others
            failed += 1
            print(f"FAIL  {name}: {problem}", flush=True)
            if not isinstance(problem, AssertionError):
                traceback.print_exc()
    print("\nALL CHECKS PASSED" if not failed else f"\n{failed} OF {len(CHECKS)} CHECKS FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
