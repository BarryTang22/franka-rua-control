"""The list of GPT models that OpenAI offers your Codex sign-in, and the copy of it used in runs.

When Codex starts with a sign-in, OpenAI sends it the models that account may use, and Codex keeps
the list in its folder. A model that is not on the list is refused as soon as a run starts, so
scripts/run_ai.py looks here first. Reading the list is free and does not open the sign-in.

The list also decides what a model can do. Two entries give some models more than the robot's
moves, and Codex's feature switches do not undo them:

- multi_agent_version: tools to start helper agents and talk to them;
- experimental_supported_tools: further tools, such as a clock or a search of research papers.

So a run gives Codex a copy of the list with those two entries removed (without_extras). The copy
is put in place by franka_rua/fence.py and tested by checks/check_fence.py. Given a list of its
own, Codex stops fetching a new one, which is why refresh() exists.
"""

import json
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from franka_rua import codex, settings

LIST = "models_cache.json"   # the file, in Codex's folder, where Codex keeps the list
NOT_FOR_TASKS = ("codex-auto-review",)   # on the list, but used by Codex itself
HELPERS = "multi_agent_version"
EXTRA_TOOLS = "experimental_supported_tools"
FOR_RUNS = settings.OUTPUTS / "codex_models_for_runs.json"   # the copy used in runs


def offered(home=None):
    """The models on the list, in OpenAI's own order, and when Codex fetched it.

    Returns ([{"model", "called", "described", "in_menu"}, ...], "3 May, 15:53"), or ([], None)
    when Codex has not kept a list yet. "in_menu" tells whether Codex shows the model in its menu.
    """
    try:
        kept = json.loads((Path(home or settings.CODEX_HOME) / LIST).read_text())
        entries = [entry for entry in kept["models"] if isinstance(entry, dict) and entry.get("slug")]
    except (OSError, ValueError, KeyError, TypeError):
        return [], None
    entries.sort(key=lambda entry: entry.get("priority") if isinstance(entry.get("priority"), int) else 10**6)
    models = [
        {"model": entry["slug"], "called": entry.get("display_name") or entry["slug"],
         "described": " ".join(str(entry.get("description") or "").split()), "in_menu": entry.get("visibility") == "list"}
        for entry in entries if entry["slug"] not in NOT_FOR_TASKS
    ]
    try:
        fetched = datetime.fromisoformat(str(kept.get("fetched_at")).replace("Z", "+00:00")).astimezone()
        when = f"{fetched.day} {fetched:%b, %H:%M}"
    except ValueError:
        when = None
    return models, when


def in_words(home=None):
    """The whole list as one sentence, or "" when there is none yet."""
    models, when = offered(home)
    if not models:
        return ""
    return ("models OpenAI offers your sign-in in Codex" + (f" (list of {when})" if when else "") + ": "
            + "; ".join(f"{model['model']}, '{model['described']}'" + ("" if model["in_menu"] else " (not in Codex's own menu)")
                        for model in models))


def standing(ai, home=None):
    """Whether the AI's model is on the list: (True, False, or None when there is no list yet; one sentence)."""
    models, when = offered(home)
    if not models:
        return None, f"Codex has not kept a list of models yet, so it is not known whether your sign-in is offered {ai.model}"
    dated = f"the list of models OpenAI offers your sign-in ({when})" if when else "the list of models OpenAI offers your sign-in"
    for model in models:
        if model["model"] == ai.model:
            return True, f"{ai.model} is on {dated}: '{model['described']}'"
    return False, (f"{ai.model} is NOT on {dated}, so a run will most likely be refused at once; on the list: "
                   + ", ".join(model["model"] for model in models) + ". Change the model in franka_rua/settings.py")


def _built_in():
    """The models the Codex program knows by itself, for when it has not kept a list from OpenAI yet."""
    with tempfile.TemporaryDirectory(prefix="franka-rua-models-") as nowhere:   # so the sign-in is not touched
        reply = subprocess.run([str(codex.program()), "debug", "models", "--bundled"], capture_output=True, text=True,
                               input="", env={**os.environ, "CODEX_HOME": nowhere}, cwd=nowhere, timeout=120)
    if reply.returncode != 0:
        raise RuntimeError("Codex could not say which models it knows: " + (reply.stderr or reply.stdout).strip()[-300:])
    return json.loads(reply.stdout)["models"]


def without_extras(home=None, keep_at=None):
    """Write the list used in a run, without helper agents and extra tools; returns the file.

    It is the list OpenAI sent this sign-in or, before there is one, the list built into Codex. It
    is written afresh at every start.
    """
    try:
        models = json.loads((Path(home or settings.CODEX_HOME) / LIST).read_text())["models"]
        models = [model for model in models if isinstance(model, dict) and model.get("slug")]
    except (OSError, ValueError, KeyError, TypeError):
        models = []
    models = models or _built_in()
    plain = [{name: ([] if name == EXTRA_TOOLS else value) for name, value in model.items() if name != HELPERS}
             for model in models]
    place = Path(keep_at or FOR_RUNS)
    place.parent.mkdir(parents=True, exist_ok=True)
    being_written = place.with_name(f"{place.name}.{os.getpid()}.part")
    being_written.write_text(json.dumps({"models": plain}, ensure_ascii=False))
    os.replace(being_written, place)   # in one step, so a run starting meanwhile never reads half a list
    return place


def refresh():
    """Have Codex fetch the list from OpenAI again, which is free: (True or False, what happened)."""
    try:
        with tempfile.TemporaryDirectory(prefix="franka-rua-models-") as nowhere:
            reply = subprocess.run([str(codex.program()), "debug", "models"], capture_output=True, text=True, input="",
                                   env=codex.surroundings(), cwd=nowhere, timeout=120)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as problem:
        return False, str(problem)
    if reply.returncode != 0:
        return False, " ".join((reply.stderr or reply.stdout).split())[-300:] or "Codex gave no reason"
    models, when = offered()
    return bool(models), (f"{len(models)} models on the list, fetched {when}" if models else "Codex kept no list")
