# franka-rua-control

Let an AI model drive a simulated Franka Panda arm. It looks through two cameras, decides on a move, sees what came of it, and goes on until the job is done.

This is built on [OpenRUA](https://github.com/Open-RUA/uni-robot-agent), which connects AI agents to robots. This project adds:

- **A table to tidy.** Two blocks go into their trays and a fragile glass goes onto a coaster. A judge checks the result, including whether the glass was handled gently.
- **A fence.** As shipped, OpenRUA also lets the AI run commands and change files on your computer. Here it gets the robot's moves and nothing else.
- **A demo without AI.** A fixed routine tidies the table, for free, so you can see that everything works.
- **A live window** that shows the arm as it moves.

It is an independent project, not affiliated with the makers of OpenRUA, Franka Robotics, OpenAI or Anthropic. It is for simulation only: do not connect it to a real arm.

## What you need

- A Mac with Apple silicon. Linux may work but has not been tried; Windows will not.
- git, and Python 3.11 or 3.12.
- About 2.5 GB of disk space.
- For AI runs, one of these:
  - **GPT:** a ChatGPT plan that includes Codex.
  - **Claude:** an Anthropic API key. A Claude Code sign-in does not work here.

## Set up

Download or clone this repository, then run this in its folder:

```bash
bash setup.sh
```

It fetches OpenRUA and the simulator into the folder and changes nothing outside it, apart from pip's download cache. If it does not find the right Python, name one: `PYTHON=/path/to/python3.12 bash setup.sh`.

## Try it without AI

```bash
.venv/bin/python scripts/demo.py --watch
```

A window opens and the arm tidies three tables at half speed. Drag to turn the view, scroll to zoom. Leave out `--watch` to run it faster without the window.

## Let an AI drive

**With GPT**, fetch Codex and sign in once:

```bash
.venv/bin/python scripts/setup_codex.py
.venv/bin/python scripts/codex_sign_in.py
.venv/bin/python scripts/run_ai.py --watch
```

**With Claude**, put your API key in the environment:

```bash
read -s ANTHROPIC_API_KEY      # paste the key and press Enter; nothing shows
export ANTHROPIC_API_KEY
.venv/bin/python scripts/run_ai.py --ai claude --watch
```

Other options:

| Option | What it does |
| --- | --- |
| `--task lift` | A simpler task: lift a cube |
| `--layout 12` | Another starting position of the objects; each number always gives the same table |
| `--check` | Only checks the settings; starts nothing and costs nothing |

The report says what was done and what was not. It is saved with a film of the run in a new folder under `outputs/runs/`.

### What it costs

- **GPT** runs use your ChatGPT plan's allowance.
- **Claude** runs are billed to your API key, up to 5 US dollars each.

Tidying the table is not cheap: in two trial runs, GPT-6.3 Astra made 71 and 87 decisions and read more than 2 million tokens each time. Lifting the cube took 19 decisions or fewer and about 0.3 million tokens. A Claude run may reach its 5 dollar limit before the table is tidy.

A run also stops after 20 minutes, or after 200 decisions (60 for the cube). All limits, and the models used, are in [`franka_rua/settings.py`](franka_rua/settings.py).

## How the AI is kept to the robot

[`franka_rua/fence.py`](franka_rua/fence.py) changes OpenRUA in memory as it starts; no file of OpenRUA is modified.

- **Claude:** the list of computer tools is emptied.
- **GPT:** Codex's own tools are switched off, helper agents and extra tools are removed from its model list, and Codex runs read-only. Codex still offers one tool for editing files, but using it is refused.

If a computer tool turns up in a run's records anyway, the run is reported as failed.

You can check the fence yourself, for free. This starts the real programs with a stand-in for the AI's service and shows which tools the AI would get:

```bash
.venv/bin/python checks/check_fence.py
```

The fence relies on the exact versions that the set-up installs. If you change the version of OpenRUA or Codex, run this check before letting an AI drive. The fence limits what the AI can do through its tools; it is not a security boundary against malicious software.

**Keep these private:** `.codex_home/` holds your ChatGPT sign-in, and `outputs/` holds records of your runs. Git ignores both.

## What has been tried

- Everything was developed on one Mac with Apple silicon.
- **GPT-6.3 Astra** has driven the arm for real. It lifted the cube in 3 of 3 runs. On an earlier version of the table it moved all three objects and set the glass down gently. It has not yet been run on the table as published here.
- **Claude** has not driven the arm yet. Its route has been rehearsed with a stand-in only.

## Change the task

The table is described in [`franka_rua/tasks/tidy_table/task.md`](franka_rua/tasks/tidy_table/task.md): the objects, where they go, the cameras, and the text the AI reads. If you change the goals, change the text to match, then run:

```bash
.venv/bin/python checks/check_table.py
```

## Where things are

| Place | What is there |
| --- | --- |
| `scripts/` | The commands above |
| `franka_rua/settings.py` | Tasks, models and limits |
| `franka_rua/table.py`, `judge.py` | The table, and how it is judged |
| `franka_rua/robot.py`, `attempt.py` | Starting the robot, and one AI run |
| `franka_rua/fence.py`, `codex_models.py` | What keeps the AI to the robot's moves |
| `franka_rua/window.py`, `watched.py` | The live window |
| `checks/` | Checks that need no AI and cost nothing |

## Licence

MIT, see [`LICENSE`](LICENSE). OpenRUA (MIT), RoboUse (Apache-2.0 and MIT), robosuite (MIT), MuJoCo (Apache-2.0) and Codex (Apache-2.0) are not part of this repository; the set-up fetches them, under their own licences.
