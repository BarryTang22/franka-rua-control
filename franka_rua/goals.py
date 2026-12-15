"""A task's goals in plain words, for reports.

They are read from the "goals" and "care" lines of the task's description, the same lines the judge
goes by (franka_rua/judge.py), so a report always names what was really judged.
"""

from pathlib import Path

LET_GO = "everything let go of"


def scenario_of(task):
    """The scenario in the task's description, or {} for a task that is not defined in this project."""
    described = Path(task.folder) / "task.md"
    if not described.is_file():
        return {}
    import yaml

    return yaml.safe_load(described.read_text().split("---")[1])["robouse"]["env_kwargs"]["scenario"]


def _plain(name):
    return name.replace("_", " ")


def goal_in_words(goal):
    if "into" in goal:
        return f"{_plain(goal['put'])} in the {_plain(goal['into'])}"
    return f"{_plain(goal['put'])} standing on the {_plain(goal['onto'])}"


def care_in_words(rule):
    return f"{_plain(rule['handle'])} handled gently"


def in_words(task):
    """What counts as done, line by line; [] for a task judged by robosuite itself."""
    scenario = scenario_of(task)
    if not scenario:
        return []
    return [*map(goal_in_words, scenario["goals"]), *map(care_in_words, scenario["care"]), LET_GO]
