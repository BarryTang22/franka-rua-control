"""Judges the tidied table: is everything in its place, and was the glass handled gently?

robosuite cannot judge an environment it does not know. This judge looks at the table once, at the
end of a run, after the AI has said it is done. It goes by the "goals" and "care" lines of the
task's description, and only says yes if every one of them is met. Which ones were met is saved
with the run's result. The AI is not told the outcome.

Run as a program, this starts OpenRUA's simulator service with our table and this judge added.
"""

import numpy as np

from franka_rua import goals

STANDS_WITHIN_M = 0.005   # how far off the coaster's surface the glass may be and still stand on it


def _in_its_place(table, goal):
    name, place = goal["put"], table.places[goal.get("into") or goal["onto"]]
    height = table.things[name]["height"]
    middle = table.position(name)
    sideways, above_table = np.abs(middle[:2] - place["at"]), middle[2] - table.top
    if "into" in goal:   # between the walls, and its centre below their edge: in the tray, not on its rim
        return bool(sideways.max() < place["width"] / 2 and above_table < place["wall"])
    resting = abs(above_table - height / 2 - table.coaster_height) < STANDS_WITHIN_M
    return bool(np.hypot(*sideways) < place["width"] / 2 and resting and table.tilt(name) <= goal["leans_at_most"])


def _handled_gently(table, rule):
    name = rule["handle"]
    return bool(table.fastest_down[name] <= rule["falls_at_most"] and table.furthest_over[name] <= rule["leans_at_most"])


def what_was_met(table):
    """Which goals are met as things stand now: {in plain words: True or False}."""
    met = {goals.goal_in_words(goal): _in_its_place(table, goal) for goal in table.scenario["goals"]}
    for rule in table.scenario["care"]:
        met[goals.care_in_words(rule)] = _handled_gently(table, rule)
    met[goals.LET_GO] = not table.touched()
    return met


def install():
    """Make our table available by name, judged by us. Other environments are judged as before."""
    from robouse.backends.robosuite.backend import RobosuiteBackend

    from franka_rua.table import FrankaTable

    if getattr(RobosuiteBackend, "judges_our_table", False):
        return
    build_as_usual = RobosuiteBackend._build

    def build(world, seed):
        build_as_usual(world, seed)
        if not isinstance(world.env, FrankaTable):
            return

        def judge(outcome, text=""):   # RoboUse calls this at the end of a run, and saves last_judge
            met = what_was_met(world.env)
            world.last_judge = {"met": met, "said_done": outcome == "done"}
            return outcome == "done" and all(met.values())

        world.judge = judge

    RobosuiteBackend._build, RobosuiteBackend.judges_our_table = build, True


def main():
    from uni_robot_agent.integrations.robouse.environment import server

    install()
    server.main()


if __name__ == "__main__":
    main()
