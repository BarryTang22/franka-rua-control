"""Tasks, AI models and limits, all in one place."""

from dataclasses import dataclass
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
OUTPUTS = PROJECT / "outputs"   # everything a run writes goes in here


# --- Tasks ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Task:
    key: str                # the name used on the command line
    name: str
    known_as: str           # the id OpenRUA writes into each run's records
    folder: str             # where task.md is: in this project, or in the RoboUse collection
    cameras: tuple          # the cameras the AI looks through
    short: tuple            # how a run ended, for reports: (done, not done)
    max_decisions: int      # how many replies the AI may give
    seconds_a_step: float   # how long one robot step takes in simulated time

    @property
    def ours(self):
        """Whether the scene is defined in this project rather than shipped with RoboUse."""
        return Path(self.folder).is_absolute()


TIDY = Task(
    key="tidy", name="Tidy the table", known_as="franka-tidy-table",
    folder=str(PROJECT / "franka_rua" / "tasks" / "tidy_table"), cameras=("front", "top"),
    short=("table tidied", "table not tidied"), max_decisions=200, seconds_a_step=0.05,
)
LIFT = Task(
    key="lift", name="Lift the cube", known_as="robosuite-lift-panda",
    folder="robosuite/robosuite-lift-panda", cameras=("agentview",),
    short=("cube lifted", "cube not lifted"), max_decisions=60, seconds_a_step=0.05,
)
TASKS = {task.key: task for task in (TIDY, LIFT)}


# --- AI models -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class AI:
    name: str
    model: str            # the model id its service knows it by
    route: str            # how OpenRUA runs it: "codex" or "claude_code"
    service: str = ""     # the service's address ("" lets Codex find OpenAI by itself)
    key_name: str = ""    # the environment variable that holds the access key, if it needs one
    effort: str = ""      # reasoning effort ("" keeps the route's default)
    sign_in: bool = False       # paid through a ChatGPT sign-in in Codex rather than an access key
    money_limit: bool = False   # whether SPEND_LIMIT_USD can be enforced


# The model must be one that OpenAI offers your account in Codex; scripts/codex_sign_in.py lists them.
# Keep the effort at "high" or below: some higher ones let the model hand work to helper agents.
GPT = AI(name="GPT-6.3 Astra through Codex", model="gpt-6.3-astra", route="codex", effort="high", sign_in=True)

# OpenRUA's Claude route needs an API key; a Claude Code sign-in does not work with it.
CLAUDE = AI(name="Claude Opus", model="claude-opus-5-5", route="claude_code", service="https://api.anthropic.com",
            key_name="ANTHROPIC_API_KEY", money_limit=True)

AIS = {"gpt": GPT, "claude": CLAUDE}


# --- Limits for one run --------------------------------------------------------------------------

TIME_LIMIT_S = 1200     # seconds
SPEND_LIMIT_USD = 5     # enforced by Claude Code; a run through Codex uses plan allowance instead


# --- Codex ---------------------------------------------------------------------------------------

# Codex's own folder for this project, apart from your personal ~/.codex. It holds your sign-in
# and is ignored by git: never share or commit it.
CODEX_HOME = PROJECT / ".codex_home"
# OpenRUA installs Codex 0.147.0, which OpenAI no longer offers its newer models to. A newer one is
# kept in the project and OpenRUA is pointed at it. The fence (franka_rua/fence.py) was checked
# against exactly this version; after changing it, run checks/check_fence.py.
CODEX_VERSION = "0.177.4"
CODEX_PROGRAM_HOME = PROJECT / ".codex_program"
