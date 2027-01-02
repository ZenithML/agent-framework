#!/usr/bin/env python3
"""The game-art skills' one command: check GLB budgets and run pinned upstream art tools.

Standard library only; Python 3.9 or newer; macOS and Linux. It holds the pinned versions, starts
every upstream tool without provider API keys, and refuses options that would start a paid route.
"""
import argparse
import base64
import contextlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SPRITE_GEN = "git+https://github.com/aldegad/sprite-gen@927b393b3a105346d21c9feff90345974e3d4d62"
ASSET_SCRIPTS = ("https://raw.githubusercontent.com/gamedev-skills/awesome-gamedev-agent-skills/"
                 "2edd54a2af7234030770e862b155057df79988be/skills/disciplines/create-game-assets/scripts")
# name: (repository, commit). `upstream` prints the `skills` folder of that commit.
UPSTREAM = {
    "blender-game-skills": ("https://github.com/majidmanzarpour/blender-game-skills",
                            "f5a1a73aad4a75911185df76dcafd60b1a506c6d"),
    "blender-skills": ("https://github.com/EL4CTEO/blender-skills",
                       "d26a1324ab74b5e1b952b1f7d5e776231d3aae8e"),
    "hd2d-world-builder": ("https://github.com/Return7-T/hd2d-world-builder",
                           "8d5004738401c7059b8a307de8f759d4f049c888"),
    "nb3-pixel-craft": ("https://github.com/cayden970207/nb3-pixel-craft",
                        "4735224b41d8a8e888bca3c7c32e063b5e872add"),
}
# Names fetched with only these paths (a sparse checkout). The rest of the repository is not downloaded.
SPARSE = {"nb3-pixel-craft": ("/tools/", "/mannequins/", "/starters/", "/references/", "/SKILL.md", "/LICENSE")}
# Names whose `upstream` output is the root folder, not its `skills` folder.
ROOT_FOLDER = {"nb3-pixel-craft"}
HD2D = "hd2d-world-builder"
HD2D_SCRIPTS = Path("skills/hd2d-world-builder/scripts")
NB3 = "nb3-pixel-craft"
# Pixel characters: the pinned Pillow and NumPy that character.py runs with.
CHARACTER_PACKAGES = ("pillow==13.0.0", "numpy==2.5.3")
CHARACTER_PYTHON = "3.13"
NODE_MIN = 18
GET_NODE = ("Node.js 18 or newer is not installed. Install it (brew install node, or from https://nodejs.org), "
            "then run this again.")
NO_BLENDER_WALK = ("walk needs Blender 5.2 or newer installed (blender.org or $BLENDER_BIN). The bpy package "
                   "cannot run it. Install Blender, then run this again.")
BPY = "bpy==5.3.1"
BPY_PYTHON = "3.13"
MIN_BLENDER = (5, 2)
MAC_BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"

GET_UV = ("uv is not installed. Install it (brew install uv, or "
          "curl -LsSf https://astral.sh/uv/install.sh | sh), then run this again.")
GET_AGY = ("agy (the Antigravity CLI) is not installed. Install it from https://antigravity.google, "
           "then open `agy` once to sign in.")
GET_GIT = "git is not installed. Install it, then run this again."
CLAUDE_AUTH = ["claude", "auth", "status", "--json"]
CREDITS = " (AI credits may be spent after the quota if that is switched on in your account)"


# --- Starting upstream tools ------------------------------------------------------------------

def child_env():
    """The environment without provider keys or anything that switches a tool to a paid route.

    Names match in any case, so `replicate_api_token` is cleared like `REPLICATE_API_TOKEN`.
    """
    return {
        name: value for name, value in os.environ.items()
        if not (name.lower().endswith(("_api_key", "_api_key_id", "_api_key_secret", "_api_token", "_auth_token"))
                or name.lower().startswith(("sprite_gen_", "claude_code_use_"))
                or name.lower() in ("aws_bearer_token_bedrock", "agy_adc_auth"))
    }


def say(message):
    print(f"game-art: {message}", file=sys.stderr, flush=True)


# How long a stopped child has to exit after the signal before its whole process group is killed.
STOP_GRACE = 5


# The signals that stop a child: SIGTERM, Ctrl-C and a closed terminal (SIGHUP, which a child's session no longer gets).
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


class Stopped(Exception):
    """A stop signal (SIGTERM, Ctrl-C or SIGHUP) reached game-art while it waited for a child."""

    def __init__(self, number):
        super().__init__(number)
        self.number = number


def interrupted(number, frame):
    raise Stopped(number)


def group_alive(group):
    try:
        os.killpg(group, 0)
    except (ProcessLookupError, PermissionError):  # gone, or only zombies left (macOS answers EPERM)
        return False
    return True


def send_to_group(group, number):
    with contextlib.suppress(ProcessLookupError, PermissionError):  # the group has already gone
        os.killpg(group, number)


def stop_group(process, number):
    """Pass the signal to the child's process group, wait STOP_GRACE seconds, then kill what is left."""
    if process is None:  # the signal came before the child started
        return
    group = process.pid  # the child leads its own group (see run_child)
    send_to_group(group, number)
    deadline = time.monotonic() + STOP_GRACE
    while time.monotonic() < deadline and (process.poll() is None or group_alive(group)):
        time.sleep(0.05)
    send_to_group(group, signal.SIGKILL)
    process.wait()


def run_child(argv, **options):
    """Run one program in a session of its own and return its exit code. No shell is involved.

    SIGTERM, Ctrl-C (SIGINT) or SIGHUP stops that child and its own children, and only them: the signal goes
    to the child's process group, and the group is killed after STOP_GRACE seconds. Then Stopped is raised,
    and main exits 143, 130 or 129. The child has a session of its own, so game-art's group and its parent's
    are never signalled. A stop signal that the parent started with ignored (nohup) stays ignored.
    """
    previous = {}
    for number in STOP_SIGNALS:
        if signal.getsignal(number) != signal.SIG_IGN:
            previous[number] = signal.getsignal(number)
            signal.signal(number, interrupted)
    process = None
    try:
        process = subprocess.Popen(argv, start_new_session=True, **options)
        code = process.wait()
        return code if code >= 0 else 128 - code
    except Stopped as stop:
        for number in previous:  # a second signal must not cut the stop short
            signal.signal(number, signal.SIG_IGN)
        stop_group(process, stop.number)
        raise
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler if handler is not None else signal.SIG_DFL)


def run_tool(argv, dry_run, missing):
    """Run one tool on this terminal and return its exit code. No shell is involved."""
    if dry_run:
        print(shlex.join(argv))
        return 0
    if not shutil.which(argv[0]):
        say(missing)
        return 1
    return run_child(argv, env=child_env())


def run_report(argv, missing):
    """Run a check, print its report and return its exit code. A check that exits 0 without a report is no check."""
    if not shutil.which(argv[0]):
        say(missing)
        return 1
    with tempfile.TemporaryFile() as output:
        code = run_child(argv, env=child_env(), stdout=output)
        output.seek(0)
        report = output.read().decode("utf-8", "replace")
    sys.stdout.write(report)
    if code == 0 and not report.strip():
        say("upstream printed no report, so the level was not checked and nothing passed. Run `game_art.py upstream "
            "hd2d-world-builder` to see the pinned copy, then run this again.")
        return 1
    return code


# --- pixel, paint, edit, check, sheet ---------------------------------------------------------

# The options of each upstream verb at the pinned commit: (take a value, take none). The wrapper
# needs them to tell an option from the data that follows one.
VERBS = {
    "pixel-draw": ("subject spec grid size kind frames motion style duration-ms palette candidates effort "
                   "format max-tokens pick out-dir", "walk-cycle help"),
    "gen": ("prompt prompt-file out ref mask model aspect-ratio quality resolution size alpha-mode decontam "
            "chroma-key facing facing-fix direction handed body-plan white-check report workdir",
            "transparent trim-alpha layout-guide keep-session dry-run json help"),
    "cutout": ("out key strength band erode tolerance decontam", "white-check help"),
    "slice-sheet": ("sheet out-dir chroma-key grid names prefix cell-width cell-height baseline-y target-height "
                    "key-threshold fringe-key-threshold fringe-delta fringe-unmix-reach spill-max-fraction "
                    "noise-min debris-fraction alpha-floor alpha-edge scale fit", "help"),
    "recolor": ("base run-dir atlas spec out-dir manifest alpha-threshold report", "help"),
    "recolor-palette": ("base out alpha-threshold max-colors", "help"),
    "background-tile": ("source out period axis overlap report", "help"),
    "shadow": ("source out-dir state fps anchor-x anchor-y squash shear opacity blur color", "help"),
}
EDIT_VERBS = ("cutout", "slice-sheet", "recolor", "recolor-palette", "background-tile", "shadow")
# Another provider, a paid batch or credits. A resumed run may hold a batch.
REFUSED = ("--provider", "--batch", "--batch-wait", "--yes", "--character", "--idempotency-key", "--resume")

HELP = {
    "pixel": """usage: game_art.py pixel --grid FILE --out-dir DIR [options]
       game_art.py pixel --subject TEXT --out-dir DIR [options]

Pixel art of 8 to 48 px with sprite-gen's pixel-draw. --grid renders a character grid you wrote
(no model call). --subject has Claude draw it in a run of its own, on your Claude sign-in.
Give exactly one of the two. Needs uv.""",
    "paint": """usage: game_art.py paint --prompt TEXT --out FILE.png [options]

One painted image through your own Antigravity (agy) sign-in. FILE.report.json is written beside
it. A leading dash is fine: --prompt "-glowing". Needs uv and agy.""",
    "edit": """usage: game_art.py edit VERB [options]

Local image tools of sprite-gen, no model call. VERB is one of
cutout, slice-sheet, recolor, recolor-palette, background-tile, shadow. Needs uv.""",
    "check": """usage: game_art.py check FILE... [--expect-size WxH] [--require-alpha] [--max-colors N] [--json]

Check raster assets against limits; exits non-zero naming the file and the limit. Needs uv.""",
    "sheet": """usage: game_art.py sheet FILE... --out FILE.png [--columns N] [--cell-size N] [--padding N]

Put all the images, enlarged and labelled, on one contact sheet. Needs uv.""",
    "level": """usage: game_art.py level VERB [args]

Levels of a 3D world with hd2d-world-builder's scripts (fetched once at a pinned commit). VERB is one of
check WORLD.json [ROUTES.json]                 the map data: routes, blocked routes
preview WORLD.json NEW_FOLDER [ROUTES.json]    a walkable page, offline, and a Godot project
views WORLD.json [options]                     what the game camera hides
finished APPROVED.json WORLD.json LEVEL.glb    the approved map is the current one, the GLB has meshes
walk SCENE.blend WORLD.json ROUTES.json        every route against the models, with an installed Blender

Needs Node.js 18 or newer, and git; walk needs Blender 5.2 or newer.""",
    "character": """usage: game_art.py character cut PICTURE --body BODY --out FILE.png
       game_art.py character sheet --view VIEW --body BODY --strips FOLDER --name NAME --out FILE.png

Pixel characters from painted pictures: cut one picture into a strip, then sheet the strips of one movement.
BODY is chibi_32, cozy_48, studio_64, heroic_128, side_chibi_64 or quad_pet_64; VIEW is side, top, angle or
animal. Uses nb3-pixel-craft's tools at a pinned commit. Needs uv.""",
    "material": """usage: game_art.py material fetch NAME --out DIR [--size 1k|2k|4k]
       game_art.py material make COLOR.png --out DIR --metres N [--roughness R] [--metal M] [--depth D]
       game_art.py material check DIR [--profile pc|vr]
       game_art.py material put SOURCE.blend|.glb SETS.json --out FILE.glb

Surface sets (colour, normal and occlusion-roughness-metal pictures, and material.json): fetch a CC0 set
from Poly Haven by its name, or make one from a painted seamless tile. check names each picture that fails.
put checks the sets and puts them on the meshes that SETS.json names, such as {"art/materials/cobble": ["Quay*"]}:
a new GLB, the source stays as it is. put also needs Blender 5.2 or newer, or uv for the bpy package.
Needs uv; fetch needs the network. Poly Haven is reached at https://dl.polyhaven.org and https://api.polyhaven.com only.""",
    "look": """usage: game_art.py look check LOOK.json
       game_art.py look shot LOOK.json SCENE.glb OUT_DIR [--size WxH]
       game_art.py look bake LOOK.json LEVEL.glb --out FILE.glb [--detail 0.5]

The light of a level as plain data: check the file and print two colours to match in any engine, render its
views, or bake the light into a copy of the level for VR. shot and bake need Blender 5.2 or newer, or uv.""",
    "squint": """usage: game_art.py squint PICTURE --out FILE.png

Three panels side by side in FILE.png (the picture, its lightness in greys, its three tones), and numbers
printed: the share of near black and near white, the 5th and 95th percentile of lightness, the share of dark,
middle and light tones. No verdict: read the numbers against ART.md. Needs uv. A picture that cannot be read
or is fully transparent exits 1 and writes nothing; --out equal to PICTURE is refused.""",
}


def option_tables(verb):
    values, flags = VERBS[verb]
    return {"--" + name for name in values.split()}, {"--" + name for name in flags.split()}


def refused_option(name, allowed):
    """True when `name` is a refused option, or argparse upstream could read it as one."""
    if name in REFUSED:
        return True
    return (len(name) > 2 and any(option.startswith(name) for option in REFUSED)
            and not any(option.startswith(name) for option in allowed))


def scan(verb, tokens):
    """Read the tokens left to right: (tokens to pass on, {option: value}).

    Exits 2 on a refused option. The token after an option that takes a value is data: it is not
    read as an option, and it is joined with `=` when it starts with a dash.
    """
    takes_value, takes_none = option_tables(verb)
    passed, options, index = [], {}, 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token == "-h":
            options["--help"] = ""
        if not token.startswith("--") or token == "--":
            passed.append(token)
            continue
        name, equals, value = token.partition("=")
        if refused_option(name, takes_value | takes_none):
            say(f"{name} is refused: it names another provider, a paid batch or credits, and game-art only uses "
                "routes without a per-call charge. Remove it and run again.")
            raise SystemExit(2)
        if not equals and name in takes_value and index < len(tokens):
            value = tokens[index]
            index += 1
            passed += [f"{name}={value}"] if value.startswith("-") else [name, value]
        else:
            passed.append(token)
        options[name] = value
    return passed, options


def sprite_gen(verb, tokens, dry_run, before=()):
    return run_tool(["uvx", "--from", SPRITE_GEN, "sprite-gen", verb, *before, *tokens], dry_run, GET_UV)


def claude_ready(answer):
    """True when `claude auth status --json` (a probe result) shows a subscription sign-in."""
    try:
        status = json.loads(answer[1])
        return status["loggedIn"] is True and status["authMethod"] in ("claude.ai", "oauth_token")
    except (ValueError, KeyError, TypeError):
        return False


def pixel(tokens, dry_run):
    passed, options = scan("pixel-draw", tokens)
    if "--help" in options:
        print(HELP["pixel"])
        return 0
    if ("--grid" in options) == ("--subject" in options):
        say("pixel needs exactly one of --grid FILE (a grid you wrote) or --subject TEXT (Claude draws it).")
        return 2
    # Any other sign-in (a Console login, an apiKeyHelper) would bill the nested `claude` run.
    if "--subject" in options and not dry_run and not claude_ready(probe(CLAUDE_AUTH, 20)):
        say("pixel --subject needs Claude signed in with a subscription (run `claude`, then /login). "
            "Sign in, or write the grid yourself and use --grid.")
        return 1
    return sprite_gen("pixel-draw", passed, dry_run)


def paint(tokens, dry_run):
    passed, options = scan("gen", tokens)
    if "--help" in options:
        print(HELP["paint"])
        return 0
    if not options.get("--out"):
        say("paint needs --out FILE.png, the path the image is written to.")
        return 2
    if not dry_run and not shutil.which("agy"):
        say(GET_AGY)
        return 1
    report = os.path.splitext(options["--out"])[0] + ".report.json"
    return sprite_gen("gen", passed, dry_run, before=("--provider", "antigravity", "--report", report))


def edit(tokens, dry_run):
    if tokens[:1] in (["-h"], ["--help"]):
        print(HELP["edit"])
        return 0
    if not tokens or tokens[0] not in EDIT_VERBS:
        say(f"edit needs one of these local tools first: {', '.join(EDIT_VERBS)}. "
            "Use pixel or paint to make an image.")
        return 2
    passed, options = scan(tokens[0], tokens[1:])
    if "--help" in options:
        print(HELP["edit"])
        return 0
    return sprite_gen(tokens[0], passed, dry_run)


def asset_script(command, script, tokens, dry_run):
    if "-h" in tokens or "--help" in tokens:
        print(HELP[command])
        return 0
    return run_tool(["uv", "run", f"{ASSET_SCRIPTS}/{script}", *tokens], dry_run, GET_UV)


# --- doctor and Blender -----------------------------------------------------------------------

def find_blender():
    """(path or None, message when BLENDER_BIN names something that cannot run)."""
    chosen = os.environ.get("BLENDER_BIN")
    if chosen:
        path = shutil.which(chosen)
        return path, None if path else f"BLENDER_BIN={chosen} is not a program; fix or unset it."
    path = shutil.which("blender")
    if path:
        return path, None
    return (MAC_BLENDER if os.access(MAC_BLENDER, os.X_OK) else None), None


def probe(argv, timeout):
    """(exit code, output) of one quick check with no stdin; None when it gave no answer in time."""
    try:
        process = subprocess.Popen(argv, env=child_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, errors="replace",
                                   start_new_session=True)
    except OSError:
        return 127, ""
    try:
        output = process.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):  # with its children, which would hold the pipe open
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return None
    return process.returncode, output


NO_ANSWER = "no answer, try again"


def uv_status(timeout):
    if not shutil.which("uv"):
        return False, GET_UV
    answer = probe(["uv", "--version"], timeout)
    if answer is None:
        return False, f"uv: {NO_ANSWER}"
    if answer[0] != 0:
        return False, "`uv --version` failed. Reinstall uv."
    git = "" if shutil.which("git") else "; install git to use `upstream`"
    return True, f"ready ({answer[1].strip()}){git}"


def blender_status(timeout):
    path, problem = find_blender()
    wanted = "%d.%d or newer" % MIN_BLENDER
    fallback = f"`blend` still runs simple scripts with the {BPY} package through uv"
    if problem:
        return problem
    if not path:
        return f"not found: install Blender {wanted} from blender.org for characters and creatures; {fallback}"
    answer = probe([path, "--version"], timeout)
    if answer is None:
        return NO_ANSWER
    found = re.search(r"Blender (\d+)\.(\d+)(\.\d+)?", answer[1])
    if answer[0] != 0 or not found:
        return f"{path} did not name its version: install Blender {wanted}"
    version = found.group(0)
    if (int(found.group(1)), int(found.group(2))) < MIN_BLENDER:
        return f"{version} is too old for the pinned skills: install Blender {wanted}"
    return f"ready ({version} at {path})"


def claude_status(timeout):
    if not shutil.which("claude"):
        return "not found: install Claude Code to use `pixel --subject`"
    answer = probe(CLAUDE_AUTH, timeout)
    if answer is None:
        return NO_ANSWER
    if claude_ready(answer):
        return "ready (`pixel --subject`)"
    return "sign in with your Claude plan (run `claude`, then /login) to use `pixel --subject`"


def antigravity_status(timeout):
    if not shutil.which("agy"):
        return GET_AGY + CREDITS
    answer = probe(["agy", "models"], timeout)
    if answer is None:
        return NO_ANSWER + CREDITS
    return ("ready (`paint`)" if answer[0] == 0 else "open `agy` once to sign in") + CREDITS


def doctor(timeout=20, dry_run=False):
    """One line per route; no image is made. Only uv decides the exit code."""
    if dry_run:
        blender = find_blender()[0] or "blender"
        print("; ".join(shlex.join(argv) for argv in (
            ["uv", "--version"], [blender, "--version"], CLAUDE_AUTH, ["agy", "models"], ["node", "--version"])))
        return 0
    uv_ready, uv_line = uv_status(timeout)
    print(f"Local tools:  {uv_line}")
    print(f"Blender:      {blender_status(timeout)}")
    print(f"Claude:       {claude_status(timeout)}")
    print(f"Antigravity:  {antigravity_status(timeout)}")
    print(f"Levels:       {levels_status(timeout)}")
    return 0 if uv_ready else 1


def blend(script, script_args, dry_run):
    if not dry_run and not os.path.isfile(script):
        say(f"there is no script at {script}; give the path of a Python file that uses bpy.")
        return 1
    path, problem = find_blender()
    if problem:
        say(problem)
        return 1
    if path:
        say(f"running {script} with Blender at {path}")
        argv = [path, "-b", "--factory-startup", "--python-exit-code", "1", "-P", script, "--", *script_args]
    else:
        say(f"no Blender found; running {script} with the {BPY} package through uv")
        argv = ["uv", "run", "--no-project", "--python", BPY_PYTHON, "--with", BPY, script, "--", *script_args]
    return run_tool(argv, dry_run, GET_UV)


# --- upstream ---------------------------------------------------------------------------------

def cache_folder(name):
    """(the user cache of one upstream name, the folder of its pinned commit in it)."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "game-art" / name
    return cache, cache / UPSTREAM[name][1]


def fetch_commands(name, folder):
    """The git commands that fetch one pinned commit into `folder`. A sparse name gets its paths only."""
    url, commit = UPSTREAM[name]
    if name not in SPARSE:
        return [["git", "init", "-q", folder],
                ["git", "-C", folder, "fetch", "-q", "--depth", "1", url, commit],
                ["git", "-C", folder, "checkout", "-q", "--detach", "FETCH_HEAD"]]
    # Blobs are fetched on demand (partial clone), so only the listed paths come down.
    return [["git", "init", "-q", folder],
            ["git", "-C", folder, "remote", "add", "origin", url],
            ["git", "-C", folder, "config", "remote.origin.promisor", "true"],
            ["git", "-C", folder, "config", "remote.origin.partialclonefilter", "blob:none"],
            ["git", "-C", folder, "sparse-checkout", "set", "--no-cone", *SPARSE[name]],
            ["git", "-C", folder, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit],
            ["git", "-C", folder, "checkout", "-q", "--detach", "FETCH_HEAD"]]


def fetch(name):
    """(exit code, the pinned commit's folder), fetched once into the cache. Nothing is left half done."""
    cache, final = cache_folder(name)
    if final.is_dir():
        return 0, final
    if not shutil.which("git"):
        say(GET_GIT)
        return 1, final
    env = dict(child_env(), GIT_TERMINAL_PROMPT="0")
    for variable in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(variable, None)
    cache.mkdir(parents=True, exist_ok=True)
    # Fetched beside the final folder and renamed when complete, so a partial one is never used.
    temporary = tempfile.mkdtemp(prefix="fetch-", dir=cache)
    try:
        for argv in fetch_commands(name, temporary):
            if run_child(argv, env=env, stdout=sys.stderr) != 0:
                say(f"could not fetch {name} (git's message is above). Check the network and run this again.")
                return 1, final
        try:
            os.rename(temporary, final)
        except OSError:
            if not final.is_dir():  # otherwise another run put the same commit there first
                raise
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    return 0, final


def printed_folder(name, folder):
    return folder if name in ROOT_FOLDER else folder / "skills"


def upstream(name, dry_run):
    if name not in UPSTREAM:
        say(f"unknown upstream name '{name}'. Known names: {', '.join(UPSTREAM)}.")
        return 2
    if dry_run:
        print(" && ".join(shlex.join(argv) for argv in fetch_commands(name, str(cache_folder(name)[1]))))
        return 0
    code, folder = fetch(name)
    if code == 0:
        print(printed_folder(name, folder))
    return code


def upstream_folder(name, dry_run):
    """(exit code, folder). A dry run fetches nothing and names where the folder is."""
    if dry_run:
        return 0, cache_folder(name)[1]
    return fetch(name)


# --- glb --------------------------------------------------------------------------------------

# Triangles, materials and texture edge per asset: the presets of blender-skills' blender-game-optimization.
LIMITS = {
    "vr": {"prop": 10_000, "character": 40_000, "materials": 3, "texture": 2048},
    "pc": {"prop": 50_000, "character": 150_000, "materials": 6, "texture": 4096},
}
# The low end of Meta's Quest 3 range for a busy scene.
SCENE_LIMITS = {"triangles": 1_300_000, "draw_calls": 200}
COLLIDER = re.compile(r"^(COL_|UCX_)|-colonly$")
LOD = re.compile(r"_LOD(\d+)$")
COPY_SUFFIX = re.compile(r"\.\d{3,}$")  # Blender's `.001` on a duplicated name


def image_size(data):
    """(width, height) from a PNG, JPEG or WebP header, else None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 25:
        kind = data[12:16]
        if kind == b"VP8X" and len(data) >= 30:
            return tuple(int.from_bytes(data[at:at + 3], "little") + 1 for at in (24, 27))
        if kind == b"VP8L" and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        if kind == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            width, height = struct.unpack("<HH", data[26:30])
            return width & 0x3FFF, height & 0x3FFF
        return None
    if data[:2] == b"\xff\xd8":
        at = 2
        while at + 9 <= len(data) and data[at] == 0xFF:
            marker = data[at + 1]
            if marker == 0xFF:  # a fill byte
                at += 1
            elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = struct.unpack(">HH", data[at + 5:at + 9])
                return width, height
            elif marker == 0x01 or 0xD0 <= marker <= 0xD8:  # a marker without a length
                at += 2
            else:
                at += 2 + int.from_bytes(data[at + 2:at + 4], "big")
    return None


def read_glb(path):
    """(JSON document, binary chunk) of a GLB 2 file; ValueError says what is wrong with it."""
    data = Path(path).read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError("it is not a GLB file (empty, too short or another format)")
    version, length = struct.unpack("<II", data[4:12])
    if version != 2:
        raise ValueError(f"it is GLB version {version}; only version 2 is read")
    if length > len(data):
        raise ValueError("it is truncated")
    document, binary, at = None, b"", 12
    while at + 8 <= length:
        size, kind = struct.unpack("<I4s", data[at:at + 8])
        chunk = data[at + 8:at + 8 + size]
        if len(chunk) != size:
            raise ValueError("a chunk is truncated")
        if document is None:
            if kind != b"JSON":
                raise ValueError("its first chunk is not JSON")
            document = json.loads(chunk.decode("utf-8"))
        elif kind == b"BIN\0":
            binary = chunk
        at += 8 + size
    if not isinstance(document, dict):
        raise ValueError("it holds no JSON document")
    return document, binary


def item(items, index):
    """items[index], refusing the negative indices Python would accept."""
    if not isinstance(index, int) or index < 0:
        raise ValueError(f"bad index {index!r}")
    return items[index]


def walk_scene(document, keep):
    """The nodes of the default scene whose names pass keep(name); colliders and their children never do."""
    nodes = document.get("nodes", [])
    if "scene" in document:
        roots = item(document["scenes"], document["scene"]).get("nodes", [])
    else:
        children = {child for node in nodes for child in node.get("children", [])}
        roots = [index for index in range(len(nodes)) if index not in children]
    pending, seen = list(roots), set()
    while pending:
        index = pending.pop()
        if index in seen:
            raise ValueError("its node tree loops or shares a node")
        seen.add(index)
        node = item(nodes, index)
        name = COPY_SUFFIX.sub("", node.get("name", ""))
        if COLLIDER.search(name):
            continue  # and its children
        if not keep(name):
            continue  # and its children
        pending += node.get("children", [])
        yield node


def lod_of(node):
    """The number of a node named `*_LOD<n>`, else None."""
    match = LOD.search(COPY_SUFFIX.sub("", node.get("name", "")))
    return int(match.group(1)) if match else None


def lod_levels(document):
    """The LOD numbers among the meshes of the default scene, colliders left out."""
    return sorted({level for node in walk_scene(document, lambda name: True)
                   if "mesh" in node and (level := lod_of(node)) is not None})


def counted_nodes(document):
    """The nodes of the default scene that are rendered up close: the lowest LOD in the scene, and nodes without a LOD."""
    lods = [int(match.group(1)) for node in walk_scene(document, lambda name: True)
            if (match := LOD.search(COPY_SUFFIX.sub("", node.get("name", ""))))]
    lowest = min(lods, default=0)

    def closest(name):
        match = LOD.search(name)
        return match is None or int(match.group(1)) == lowest

    yield from walk_scene(document, closest)


def texture_indices(value):
    """The texture indices a material uses, extensions included."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key.endswith("Texture") and isinstance(child, dict) and "index" in child:
                yield child["index"]
            yield from texture_indices(child)


def texture_bytes(document, binary, index):
    texture = item(document["textures"], index)
    source = texture.get("source")
    for extension in texture.get("extensions", {}).values():
        source = extension.get("source", source)
    image = item(document["images"], source)
    if "bufferView" in image:
        view = item(document["bufferViews"], image["bufferView"])
        start = view.get("byteOffset", 0)
        return binary[start:start + view["byteLength"]]
    uri = image.get("uri", "")
    if uri.startswith("data:") and ";base64," in uri:
        return base64.b64decode(uri.split(",", 1)[1])
    return b""  # an outside file: not inside this one


def measure(path):
    document, binary = read_glb(path)
    accessors = document.get("accessors", [])
    triangles = draw_calls = 0
    materials = set()
    for node in counted_nodes(document):
        if "mesh" not in node:
            continue
        instancing = node.get("extensions", {}).get("EXT_mesh_gpu_instancing")
        copies = item(accessors, next(iter(instancing["attributes"].values())))["count"] if instancing else 1
        for primitive in item(document["meshes"], node["mesh"])["primitives"]:
            mode = primitive.get("mode", 4)
            if mode not in (4, 5, 6):
                continue
            index = primitive["indices"] if "indices" in primitive else primitive["attributes"]["POSITION"]
            count = item(accessors, index)["count"]
            triangles += copies * (count // 3 if mode == 4 else max(count - 2, 0))
            draw_calls += 1
            if "material" in primitive:
                materials.add(primitive["material"])
    textures = {index for material in materials
                for index in texture_indices(item(document["materials"], material))}
    sizes = [image_size(texture_bytes(document, binary, index)) for index in sorted(textures)]
    return {
        "path": str(path),
        "lods": lod_levels(document),
        "triangles": triangles,
        "draw_calls": draw_calls,
        "materials": len(materials),
        "largest_texture": max((max(size) for size in sizes if size), default=None),
        "unknown_textures": sum(size is None for size in sizes),
        "bones": len({joint for skin in document.get("skins", []) for joint in skin["joints"]}),
        "clips": [clip["name"] for clip in document.get("animations", []) if clip.get("name")],
    }


def measure_or_none(path):
    try:
        return measure(path)
    except OSError as error:
        say(f"cannot open {path}: {error.strerror}")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, StopIteration, RecursionError,
            struct.error) as error:
        say(f"{path} is not a readable GLB: {error}. Export it again as glTF Binary (.glb).")
    return None


def over(what, value, limit):
    return f"{what} {value:,} is over the limit of {limit:,}"


def asset_failures(report, profile, kind):
    limits = LIMITS[profile]
    checks = (("triangles", report["triangles"], limits[kind]),
              ("materials", report["materials"], limits["materials"]),
              ("largest texture edge", report["largest_texture"] or 0, limits["texture"]))
    return [over(what, value, limit) for what, value, limit in checks if value > limit]


def glb_assets(files, profile, kind, as_json):
    reports, broken = [], False
    for path in files:
        report = measure_or_none(path)
        if report is None:
            broken = True
            continue
        report["failures"] = asset_failures(report, profile, kind)
        reports.append(report)
    failed = any(report["failures"] for report in reports)
    if as_json:
        print(json.dumps({"ok": not (broken or failed), "profile": profile, "kind": kind, "files": reports},
                         indent=2))
    else:
        for report in reports:
            size = report["largest_texture"]
            texture = f"{size} px" if size else ("unknown" if report["unknown_textures"] else "none")
            if size and report["unknown_textures"]:
                texture += f" ({report['unknown_textures']} unknown)"
            print(f"{'FAIL' if report['failures'] else 'PASS'} {report['path']} ({profile} {kind}): "
                  f"{report['triangles']:,} triangles, {report['draw_calls']} draw calls, "
                  f"{report['materials']} materials, largest texture {texture}, {report['bones']} bones, "
                  f"clips: {', '.join(report['clips']) or 'none'}, "
                  f"lods: {', '.join(map(str, report['lods'])) or 'none'}")
            for failure in report["failures"]:
                print(f"  - {failure}")
    return 2 if broken else int(failed)


def glb_scene(entries, profile, as_json):
    files = []
    for path, count in entries:
        report = measure_or_none(path)
        if report is not None:
            files.append({"path": path, "count": count, "triangles": report["triangles"],
                          "draw_calls": report["draw_calls"]})
    if len(files) != len(entries):
        return 2
    total = {key: sum(entry[key] * entry["count"] for entry in files) for key in SCENE_LIMITS}
    failures = [over(key.replace("_", " "), total[key], limit)
                for key, limit in SCENE_LIMITS.items() if total[key] > limit]
    if as_json:
        print(json.dumps({"ok": not failures, "profile": profile, "scene": total, "limits": SCENE_LIMITS,
                          "files": files, "failures": failures}, indent=2))
    else:
        print(f"{'FAIL' if failures else 'PASS'} scene ({profile}): {total['triangles']:,} triangles, "
              f"{total['draw_calls']:,} draw calls (Quest 3 busy scene: from {SCENE_LIMITS['triangles']:,} "
              f"triangles and {SCENE_LIMITS['draw_calls']} draw calls)")
        for failure in failures:
            print(f"  - {failure}")
    return int(bool(failures))


def scene_entry(text):
    match = re.fullmatch(r"(.+):(\d+)", text)
    if not match:
        return text, 1
    if int(match.group(2)) < 1:
        raise argparse.ArgumentTypeError(f"the count in '{text}' must be 1 or more")
    return match.group(1), int(match.group(2))


# --- level and character ----------------------------------------------------------------------

def node_check(timeout=20):
    """(True, version) when Node.js 18 or newer runs; else (False, what to say)."""
    if not shutil.which("node"):
        return False, GET_NODE
    answer = probe(["node", "--version"], timeout)
    if answer is None:
        return False, f"node: {NO_ANSWER}"
    found = re.match(r"v?(\d+)\.(\d+)\.(\d+)", answer[1].strip()) if answer[0] == 0 else None
    if not found:
        return False, GET_NODE
    version = ".".join(found.groups())
    if int(found.group(1)) < NODE_MIN:
        return False, (f"Node.js {version} is too old for `level`: Node.js 18 or newer is needed. "
                       "Install a newer one, then run this again.")
    return True, version


def levels_status(timeout):
    ready, detail = node_check(timeout)
    if not ready:
        return detail
    return f"ready (Node.js {detail} for `level`; `level walk` also needs Blender)"


def glb_has_images(path):
    """True when the GLB holds images (a textured level, not the grey blockout). Raises ValueError or OSError."""
    document, _ = read_glb(path)
    return bool(document.get("images"))


LEVEL_VERBS = ("check", "preview", "views", "finished", "walk")
LEVEL_HELP = {
    "check": "Check the map data: routes that a wall blocks, and blocked routes that are open. Exits 1 and names "
             "the route and the place.",
    "preview": "A walkable blockout in a new folder: index.html (works offline), plan.svg, blockout.glb and a "
               "Godot project.",
    "views": "What the game camera hides. Exits 2 and lists the places to look at. Options go to check-views.mjs.",
    "finished": "Check a finished level: the approved map data must equal the current map, and the GLB must hold "
                "a mesh. Exits 1 when the layout changed.",
    "walk": "Walk every open route against the models in the scene, with the player's height and width. Needs an "
            "installed Blender; never bpy.",
}


def level_parser(verb):
    parser = parser_for(f"level {verb}", LEVEL_HELP[verb])
    if verb == "check":
        parser.add_argument("world", metavar="WORLD.json")
        parser.add_argument("routes", nargs="?", metavar="ROUTES.json")
    elif verb == "preview":
        parser.add_argument("world", metavar="WORLD.json")
        parser.add_argument("folder", metavar="NEW_FOLDER", help="a new or empty folder; an earlier preview stays")
        parser.add_argument("routes", nargs="?", metavar="ROUTES.json")
    elif verb == "views":
        parser.add_argument("world", metavar="WORLD.json")
        parser.add_argument("options", nargs=argparse.REMAINDER, help="upstream options, e.g. --model FILE.glb")
    elif verb == "finished":
        parser.add_argument("approved", metavar="APPROVED.json")
        parser.add_argument("world", metavar="WORLD.json")
        parser.add_argument("glb", metavar="LEVEL.glb")
    else:
        parser.add_argument("scene", metavar="SCENE.blend")
        parser.add_argument("world", metavar="WORLD.json")
        parser.add_argument("routes", metavar="ROUTES.json")
    return parser


def level_inputs(world, routes):
    """None when the map files can be checked, else what to say. Routes default to the file beside the world."""
    world_path = Path(world)
    routes_path = Path(routes) if routes else world_path.with_name("routes.json")
    if not world_path.is_file():
        return f"there is no world file at {world_path}; give the world.json of the level."
    if not routes_path.is_file():
        return (f"there is no routes file at {routes_path}. A level needs a routes file with at least one route "
                "that must work (its last point has no `false`).")
    for path in (world_path, routes_path):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            return f"{path} is not readable JSON: {error}"
        if path == routes_path:
            if not isinstance(data, list):
                return f"{path} must be a list of routes, each a list of points."
            if not any(isinstance(route, list) and route and isinstance(route[-1], list) and len(route[-1]) == 3
                       for route in data):
                return f"{path} needs at least one route that must work (its last point has no `false`)."
    return None


# Upstream's viewer page is in Chinese. Each row finds one text by the code around it: (before, English, after).
PREVIEW_TEXTS = (
    (r'<html lang="', "en", r'"'),
    (r"<title>", "HD-2D \u00b7 walk the grey level", r"</title>"),
    (r'<button id="overview">', "Overview", r"</button>"),
    (r'<button id="walk">', "Walk", r"</button>"),
    (r'<button id="route">', "Follow route", r"</button>"),
    (r'<select id="places" aria-label="', "Choose a place", r'"'),
    (r'<button id="home">', "Reset", r"</button>"),
    (r"<footer>", "<span>WASD / arrows: move</span><span>Shift: run</span>"
                  "<span>Drag: turn \u00b7 Wheel: zoom</span><span>Space: switch view</span>", r"</footer>"),
    (r'<div id="message">', "Loading the grey level\u2026", r"</div>"),
    (r"document\.title=w\.name\+'", " \u00b7 walk the grey level", r"'"),
    (r"catch\(e\)\{\$\('message'\)\.textContent='", "Turn on WebGL 2, or open this folder in Godot", r"'"),
    (r"\$\('route'\)\.textContent='", "Follow route", r"'\s"),
    (r"new Option\('", "Go to", r"',''\)"),
    (r"\$\('route'\)\.textContent='", "Stop ", r"'\+"),
    (r"stop\(\);\$\('message'\)\.textContent='", "This route is blocked", r"'"),
)
CHINESE = re.compile("[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]")


def english_preview(page):
    """Put the viewer page of a new preview in English. The map's own names stay. None, or what to say."""
    try:
        text = page.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        return f"the preview has no readable page at {page}: {error}"
    missing = []
    for before, english, after in PREVIEW_TEXTS:
        text, found = re.subn(f"({before})[^'\"]*?({after})" if "footer" not in before else f"({before}).*?({after})",
                              lambda m, words=english: m[1] + words + m[2], text, count=1, flags=re.S)
        if not found:
            missing.append(english)
    page.write_text(text, encoding="utf-8")
    rest = re.sub(r'(<script type="application/json" id="payload">).*?</script>', "", text, flags=re.S)
    if missing or CHINESE.search(rest):
        return (f"{page} is not fully in English, because upstream's page changed. Update PREVIEW_TEXTS in "
                f"game_art.py{': not found: ' + '; '.join(missing) if missing else ''}.")
    return None


def level(tokens, dry_run):
    if tokens[:1] in (["-h"], ["--help"]):
        print(HELP["level"])
        return 0
    if not tokens or tokens[0] not in LEVEL_VERBS:
        say(f"level needs one of these first: {', '.join(LEVEL_VERBS)}. Run `game_art.py level --help`.")
        return 2
    verb = tokens[0]
    args = level_parser(verb).parse_args(tokens[1:])
    if verb == "walk":
        return walk(args, dry_run)
    if not dry_run and verb in ("check", "preview"):
        problem = level_inputs(args.world, getattr(args, "routes", None))
        if problem:
            say(problem)
            return 1
    if not dry_run:
        ready, words = node_check()
        if not ready:
            say(words)
            return 1
    images = False
    if verb == "finished" and (not dry_run or os.path.exists(args.glb)):
        if not dry_run and not os.path.isfile(args.glb):
            say(f"there is no GLB at {args.glb}; export the level as glTF Binary (.glb) first.")
            return 2
        try:
            images = glb_has_images(args.glb)
        except (OSError, ValueError) as error:
            say(f"{args.glb} is not a readable GLB: {error}. Export it again as glTF Binary (.glb).")
            return 2
    code, folder = upstream_folder(HD2D, dry_run)
    if code:
        return code
    # Upstream runs a script only when its own path is the one node was given, and node resolves symlinks only in
    # that path; a cache reached through a symlink would otherwise print nothing.
    scripts = Path(os.path.realpath(folder / HD2D_SCRIPTS))
    if verb == "check":
        argv = ["node", str(scripts / "check-world.mjs"), args.world, *([args.routes] if args.routes else [])]
    elif verb == "preview":
        argv = ["node", str(scripts / "blockout.mjs"), args.world, args.folder,
                *([args.routes] if args.routes else [])]
    elif verb == "views":
        argv = ["node", str(scripts / "check-views.mjs"), args.world, *args.options]
    else:  # the stage check when the GLB holds images, else the modelling check
        name = "check-stage.mjs" if images else "check-modeling.mjs"
        argv = ["node", str(scripts / name), args.approved, args.world, args.glb]
    if verb == "check" and not dry_run:
        return run_report(argv, GET_NODE)
    code = run_tool(argv, dry_run, GET_NODE)
    if verb == "preview" and code == 0 and not dry_run:
        problem = english_preview(Path(args.folder) / "index.html")
        if problem:
            say(problem)
            return 1
    return code


def walk(args, dry_run):
    problems = []
    if not dry_run:
        for what, path in (("scene", args.scene), ("world", args.world), ("routes", args.routes)):
            if not os.path.isfile(path):
                problems.append(f"there is no {what} file at {path}; give the .blend, world and routes files "
                                "of the level.")
    path, problem = find_blender()
    if problem:
        problems.append(problem)
    elif not path and not dry_run:
        problems.append(NO_BLENDER_WALK)
    if problems:
        for message in problems:
            say(message)
        return 1
    code, folder = upstream_folder(HD2D, dry_run)
    if code:
        return code
    argv = [path or "blender", "-b", "--factory-startup", args.scene, "--python-exit-code", "1", "-P",
            str(folder / HD2D_SCRIPTS / "check-clearance.py"), "--", args.world, args.routes]
    return run_tool(argv, dry_run, NO_BLENDER_WALK)


def skill_script(skill, name):
    """A script of another skill of this plugin. A flat install names its folders `game-art-*`."""
    skills = Path(__file__).resolve().parents[2]
    flat = skills / f"game-art-{skill}" / "scripts" / name
    return flat if flat.is_file() else skills / skill / "scripts" / name


def character(tokens, dry_run):
    if tokens[:1] in (["-h"], ["--help"]):
        print(HELP["character"])
        return 0
    if not tokens or tokens[0] not in ("cut", "sheet"):
        say("character needs cut or sheet first. Run `game_art.py character --help`.")
        return 2
    if not dry_run and not shutil.which("uv"):
        say(GET_UV)
        return 1
    code, root = upstream_folder(NB3, dry_run)
    if code:
        return code
    script = skill_script("pixel-character", "character.py")
    if not dry_run and not script.is_file():
        say(f"there is no character script at {script}; the plugin is incomplete.")
        return 1
    packages = [item for package in CHARACTER_PACKAGES for item in ("--with", package)]
    argv = ["uv", "run", "--no-project", "--python", CHARACTER_PYTHON, *packages, str(script),
            "--tools", str(root / "tools"), *tokens]
    return run_tool(argv, dry_run, GET_UV)


def material(tokens, dry_run):
    if tokens[:1] in (["-h"], ["--help"]):
        print(HELP["material"])
        return 0
    if not tokens or tokens[0] not in ("fetch", "make", "check", "put"):
        say("material needs fetch, make, check or put first. Run `game_art.py material --help`.")
        return 2
    if tokens[0] == "put":
        return put_sets(tokens[1:], dry_run)
    if not dry_run and not shutil.which("uv"):
        say(GET_UV)
        return 1
    script = skill_script("scene-look", "material.py")
    if not dry_run and not script.is_file():
        say(f"there is no material script at {script}; the plugin is incomplete.")
        return 1
    packages = [item for package in CHARACTER_PACKAGES for item in ("--with", package)]
    argv = ["uv", "run", "--no-project", "--python", CHARACTER_PYTHON, *packages, str(script), *tokens]
    return run_tool(argv, dry_run, GET_UV)


def squint(tokens, dry_run):
    if tokens[:1] in (["-h"], ["--help"]):
        print(HELP["squint"])
        return 0
    if not dry_run and not shutil.which("uv"):
        say(GET_UV)
        return 1
    script = skill_script("art-review", "squint.py")
    if not dry_run and not script.is_file():
        say(f"there is no squint script at {script}; the plugin is incomplete.")
        return 1
    packages = [item for package in CHARACTER_PACKAGES for item in ("--with", package)]
    argv = ["uv", "run", "--no-project", "--python", CHARACTER_PYTHON, *packages, str(script), *tokens]
    return run_tool(argv, dry_run, GET_UV)


def read_sets(path):
    """{set folder: object names} of a SETS.json, else None after saying what is wrong."""
    try:
        sets = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as error:
        say(f"cannot open {path}: {error.strerror}")
        return None
    except (ValueError, RecursionError) as error:
        say(f"{path} is not readable JSON: {error}")
        return None
    if not isinstance(sets, dict) or not sets:
        say(f'{path} must name the objects of each set, such as {{"art/materials/cobble": ["Quay*", "Bridge"]}}.')
        return None
    for folder, names in sets.items():
        if not (isinstance(names, list) and names and all(isinstance(name, str) and name for name in names)):
            say(f"{path}: {folder} needs a list of object names, `*` allowed.")
            return None
        if not os.path.isdir(folder):
            say(f"{path}: there is no set at {folder}; get it with `material fetch` or `material make`.")
            return None
    return sets


def same_file(one, other):
    """Whether two names are one file. A disk may ignore the case of names, so the names alone do not say it."""
    return os.path.realpath(one) == os.path.realpath(other) or (
        os.path.exists(one) and os.path.exists(other) and os.path.samefile(one, other))


def put_sets(tokens, dry_run):
    parser = parser_for("material put", "Put material sets on named meshes and write a new GLB. Every set is checked "
                                        "first.\nOne tile is as large as the set's `metres`. Exits 1 and writes nothing "
                                        "when a name has no mesh.")
    parser.add_argument("source", metavar="SOURCE", help="a .blend or .glb; it is not changed")
    parser.add_argument("sets", metavar="SETS.json", help='such as {"art/materials/cobble": ["Quay*", "Bridge"]}')
    parser.add_argument("--out", type=baked_file, required=True, metavar="FILE.glb")
    args = parser.parse_args(tokens)
    if not dry_run:
        if not args.source.lower().endswith((".blend", ".glb")) or not os.path.isfile(args.source):
            say(f"there is no .blend or .glb file at {args.source}.")
            return 1
        if same_file(args.out, args.source):
            say(f"--out {args.out} is the source itself. Give another name, so that the source stays as it is.")
            return 1
        sets = read_sets(args.sets)
        if sets is None:
            return 1
        for folder in sets:  # needs uv, and says so
            code = material(["check", folder], dry_run)
            if code:
                return code
    script = skill_script("scene-look", "put_on.py")
    return blend(str(script), [args.source, args.sets, "--out", args.out], dry_run)


# --- look -------------------------------------------------------------------------------------

LOOK_VERBS = ("check", "shot", "bake")
# The numbers of a look file: field: (lowest, highest, unit). A height of 0 would put the sun on the horizon.
LOOK_RANGES = {
    "sun": {"azimuth": (0, 360, "degrees"), "height": (0, 90, "degrees"), "strength": (0, 20, ""),
            "softness": (0, 20, "degrees")},
    "sky": {"strength": (0, 5, "")},
    "fog": {"start": (0, math.inf, "metres"), "density": (0, math.inf, "per metre")},
    "lamps": {"strength": (0, 5000, "watts"), "radius": (0, 2, "metres")},
    "views": {"fov": (8, 100, "degrees, top to bottom")},
}
LOOK_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")
LOOK_NAME = re.compile(r"[A-Za-z0-9_-]+")
TEST_FLOOR = 0.8  # linear; #E7E7E7 on screen
LOOK_HELP = {
    "check": "Check a look file and print what a near-white test floor looks like in the sun and in the shadow.\n"
             "Exits 1 naming each wrong field. Needs only Python.",
    "shot": "Render a GLB from every view of a look, as OUT_DIR/<look file name>-<view>.png.",
    "bake": "Write a copy of a level with the light and shadow of the look in its corner colours and unlit "
            "materials.\nA skinned, morphing or animated mesh is refused. Fog is not baked.",
}


def is_number(value):
    """A plain number. NaN, infinity and sizes no level has are none."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -1e9 < value < 1e9


def number_problem(field, value, limits):
    low, high, unit = limits
    above = field.endswith(".height")  # the only range without its lowest value
    if is_number(value) and (low < value if above else low <= value) and value <= high:
        return []
    words = f"{low} or more" if high == math.inf else f"{'above ' if above else ''}{low} to {high}"
    return [f"{field} must be a number, {words}{' ' + unit if unit else ''}, not {json.dumps(value)}"]


def colour_problem(field, value):
    if isinstance(value, str) and LOOK_COLOUR.fullmatch(value):
        return []
    return [f"{field} must be a colour such as #FFB873, not {json.dumps(value)}"]


def point_problem(field, value):
    if isinstance(value, list) and len(value) == 3 and all(map(is_number, value)):
        return []
    return [f"{field} must be a point [x, z, y] in metres, not {json.dumps(value)}"]


def name_problem(field, value):
    if isinstance(value, str) and LOOK_NAME.fullmatch(value):
        return []
    return [f"{field} must be letters, digits, - and _ only, because it becomes a file name, not {json.dumps(value)}"]


def text_problem(field, value):
    return [] if isinstance(value, str) and value.strip() else [f"{field} must be a text, not {json.dumps(value)}"]


def part_problems(field, part, checks):
    """What is wrong with one object of the look file; checks is {name: function(field, value)}."""
    if not isinstance(part, dict):
        return [f"{field} must be an object with {', '.join(checks)}"]
    problems = []
    for name, check in checks.items():
        problems += check(f"{field}.{name}", part[name]) if name in part else [f"{field}.{name} is missing"]
    return problems + [f"{field}.{name} is not a field of a look; remove it" for name in part if name not in checks]


def look_problems(look):
    """Every problem of a look file's data, each starting with the field it is about."""
    def ranges(part):
        return {name: lambda field, value, limits=limits: number_problem(field, value, limits)
                for name, limits in LOOK_RANGES[part].items()}

    checks = {
        "sun": {**ranges("sun"), "color": colour_problem},
        "sky": {**ranges("sky"), "color": colour_problem},
        "fog": {**ranges("fog"), "color": colour_problem},
        "lamps": {"name": name_problem, "at": point_problem, "color": colour_problem, **ranges("lamps")},
        "views": {"name": name_problem, "eye": point_problem, "look_at": point_problem, **ranges("views")},
    }
    problems = [f"{name} is missing" for name in ("version", "name", "sun", "sky", "views") if name not in look]
    if "version" in look and (look["version"] != 1 or isinstance(look["version"], bool)):
        problems.append(f"version must be 1, not {json.dumps(look['version'])}")
    if "name" in look:
        problems += text_problem("name", look["name"])
    for part in ("sun", "sky", "fog"):
        if part in look:
            problems += part_problems(part, look[part], checks[part])
    for part in ("lamps", "views"):
        if part not in look:
            continue
        if not isinstance(look[part], list) or (part == "views" and not look[part]):
            problems.append(f"{part} must be a list{' with at least one view' if part == 'views' else ''}")
            continue
        seen = set()
        for index, entry in enumerate(look[part]):
            field = f"{part}[{index}]"
            found = part_problems(field, entry, checks[part])
            problems += found
            if found:
                continue
            if entry["name"].lower() in seen:
                problems.append(f"{field}.name is used twice ({entry['name']}); upper and lower case count as the same")
            seen.add(entry["name"].lower())
            if part == "views" and math.dist(entry["eye"], entry["look_at"]) < 0.001:
                problems.append(f"{field}.look_at is the same point as its eye")
    known = {"version", "name", *checks}
    return problems + [f"{name} is not a field of a look; remove it" for name in look if name not in known]


def linear_colour(text):
    """#RRGGBB as three linear values from 0 to 1."""
    values = [int(text[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    return [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values]


def screen_colour(values):
    """(#RRGGBB, the names of the channels that were over 1 and are cut) of three linear values."""
    cut = [name for name, value in zip(("red", "green", "blue"), values) if value > 1 + 1e-9]
    shown = [min(value, 1) for value in values]
    shown = [value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055 for value in shown]
    return "#" + "".join(f"{round(value * 255):02X}" for value in shown), cut


def look_colours(look):
    """What a horizontal floor of linear 0.8 looks like in the sun and in the shadow."""
    sun, sky = look["sun"], look["sky"]
    shadow = [TEST_FLOOR * value * sky["strength"] for value in linear_colour(sky["color"])]
    share = sun["strength"] * math.sin(math.radians(sun["height"])) / math.pi
    lit = [dark + TEST_FLOOR * value * share for dark, value in zip(shadow, linear_colour(sun["color"]))]
    return {"sun": screen_colour(lit), "shadow": screen_colour(shadow)}


def read_look(path):
    """The data of a right look file, else None after saying what is wrong."""
    try:
        look = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as error:
        say(f"cannot open the look {path}: {error.strerror}")
        return None
    except (ValueError, RecursionError) as error:
        say(f"{path} is not readable JSON: {error}")
        return None
    problems = look_problems(look) if isinstance(look, dict) else ["it must be one JSON object"]
    for problem in problems:
        say(f"{path}: {problem}")
    return None if problems else look


def print_look(path, look):
    print(f"PASS {path} ({look['name']})")
    for place, (colour, cut) in look_colours(look).items():
        words = f" ({' and '.join(cut)} over the brightest value, cut; lower the strength)" if cut else ""
        print(f"test floor in the {place + ':':<8}{colour}{words}")
    near = f", nearer than {look['fog']['start']} m (fog.start)" if "fog" in look else ""
    print(f"Compare with a horizontal square of base colour #E7E7E7, roughness 1, no specular, on open ground, "
          f"without lamps and tone mapping{near}.")


def picture_size(text):
    if not re.fullmatch(r"[1-9]\d{0,4}x[1-9]\d{0,4}", text):
        raise argparse.ArgumentTypeError(f"'{text}' is not a size such as 960x540")
    return text


def bake_detail(text):
    if not 0.25 <= float(text) <= 4:  # a text that is no number raises ValueError, which argparse names
        raise argparse.ArgumentTypeError("must be from 0.25 to 4 metres")
    return text


def baked_file(text):
    if not text.lower().endswith(".glb"):
        raise argparse.ArgumentTypeError(f"'{text}' does not end in .glb")
    return text


def look_parser(verb):
    parser = parser_for(f"look {verb}", LOOK_HELP[verb])
    parser.add_argument("look", metavar="LOOK.json")
    if verb == "shot":
        parser.add_argument("scene", metavar="SCENE.glb")
        parser.add_argument("out_dir", metavar="OUT_DIR")
        parser.add_argument("--size", type=picture_size, default="960x540", metavar="WxH")
    elif verb == "bake":
        parser.add_argument("scene", metavar="LEVEL.glb")
        parser.add_argument("--out", type=baked_file, required=True, metavar="FILE.glb")
        parser.add_argument("--detail", type=bake_detail, default="0.5", metavar="METRES",
                            help="edges longer than this are split, 0.25 to 4; shadow edges are as sharp as this")
    return parser


def look_command(tokens, dry_run):
    if tokens[:1] in (["-h"], ["--help"]):
        print(HELP["look"])
        return 0
    if not tokens or tokens[0] not in LOOK_VERBS:
        say(f"look needs one of these first: {', '.join(LOOK_VERBS)}. Run `game_art.py look --help`.")
        return 2
    verb = tokens[0]
    args = look_parser(verb).parse_args(tokens[1:])
    if dry_run and verb == "check":
        print("# look check reads the file itself; it runs no command")
        return 0
    if not dry_run:
        look = read_look(args.look)
        if look is None:
            return 1
        if verb == "check":
            print_look(args.look, look)
            return 0
        if not os.path.isfile(args.scene):
            say(f"there is no GLB at {args.scene}; export the level as glTF Binary (.glb) first.")
            return 1
        if verb == "bake" and same_file(args.out, args.scene):
            say(f"--out {args.out} is the level itself. Give another name, so that the level can be baked again.")
            return 1
    options = ([args.out_dir, "--size", args.size] if verb == "shot" else
               ["--out", args.out, "--detail", args.detail])
    return blend(str(skill_script("scene-look", "look.py")), [verb, args.look, args.scene, *options], dry_run)


# --- command line -----------------------------------------------------------------------------

USAGE = """usage: game_art.py [--dry-run] COMMAND ...

  doctor    say which routes work on this machine
  glb       check GLB files against a PC or VR budget
  motion    measure the clips of a rigged GLB: frozen, loop seam, sliding and sinking feet
  upstream  fetch a pinned Blender skill set and print its folder
  blend     run a bpy script with Blender, or with the bpy package
  pixel     pixel art from a grid you wrote, or drawn by Claude
  paint     one painted image through Antigravity
  edit      local image tools (cutout, slice-sheet, recolor, ...)
  check     check images against size, transparency and colour limits
  sheet     one labelled contact sheet of several images
  level     check, preview, views, finished and walk a 3D level (needs Node.js 18)
  character cut and sheet pixel characters from painted pictures
  material  fetch, make or check a surface set (Poly Haven or a tile)
  look      check, render or bake the light of a level
  squint    three panels and brightness numbers of a picture (needs uv)

game_art.py COMMAND --help explains a command. --dry-run prints the command line it would run
and runs nothing. Provider API keys are never passed to a tool."""


def parser_for(command, description):
    return argparse.ArgumentParser(prog=f"game_art.py {command}", description=description,
                                   formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)


def command_doctor(tokens, dry_run):
    parser_for("doctor", "Say for each route (uv, Blender, Claude, Antigravity) that it is ready, or what to do.\n"
                         "Makes no image. Exits 1 only when uv is missing.").parse_args(tokens)
    return doctor(dry_run=dry_run)


def command_glb(tokens, dry_run):
    parser = parser_for("glb", "Count triangles (most detailed LOD), draw calls, materials, texture size, bones, "
                               "clips and LOD levels.\nExits 0 within budget, 1 over it (naming each limit), 2 for a file "
                               "that cannot be read.")
    parser.add_argument("files", nargs="*", metavar="FILE", help="GLB files, each checked on its own")
    parser.add_argument("--scene", nargs="+", action="extend", type=scene_entry, metavar="FILE[:COUNT]",
                        help="sum these files, each COUNT times, against a VR scene budget")
    parser.add_argument("--profile", required=True, choices=sorted(LIMITS))
    parser.add_argument("--kind", choices=("prop", "character"), help="needed without --scene")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(tokens)
    if bool(args.files) == bool(args.scene):
        parser.error("give either FILE... or --scene FILE[:COUNT]..., not both")
    if args.scene and args.profile != "vr":
        parser.error("--scene compares with Quest 3 and needs --profile vr")
    if args.files and not args.kind:
        parser.error("add --kind prop or --kind character")
    if dry_run:
        print("# glb reads the files itself; it runs no command")
        return 0
    if args.scene:
        return glb_scene(args.scene, args.profile, args.json)
    return glb_assets(args.files, args.profile, args.kind, args.json)


def command_motion(tokens, dry_run):
    import motion

    parser = parser_for("motion", "Measure the clips of a rigged GLB: a frozen clip, a loop whose last pose is not its "
                                  "first,\nand, in loops, feet that slide or go into the ground. The same of other clips, "
                                  "and pops, are\nthings to look at. Prints the speed at which the game must move a walk.\n"
                                  "Exits 0 when nothing fails, 1 when a clip does, 2 for a file that cannot be measured.")
    names = {"type": lambda text: [name for name in text.split(",") if name], "default": [], "action": "extend"}
    parser.add_argument("file", metavar="FILE", help="a GLB, before gltfpack compresses it")
    parser.add_argument("--clip", metavar="NAME,...", help="only these clips", **names)
    parser.add_argument("--loop", metavar="NAME,...", help="these clips loop too; *_loop always do", **names)
    parser.add_argument("--feet", metavar="BONE,...", help="the bones that stand on the ground, when their names do "
                                                           "not say foot, toe, ankle, paw or hoof", **names)
    parser.add_argument("--skip", action="append", default=[], choices=motion.CHECKS,
                        help="leave out a check that the movement breaks on purpose (a slide, a limp)")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(tokens)
    if dry_run:
        print("# motion reads the file itself; it runs no command")
        return 0
    try:
        document, binary = read_glb(args.file)
        report = motion.inspect(document, binary, args.clip, args.feet, args.loop, args.skip)
    except OSError as error:
        say(f"cannot open {args.file}: {error.strerror}")
        return 2
    except LookupError as error:
        if isinstance(error, (KeyError, IndexError)):
            say(f"{args.file} is not a readable GLB: {error!r}. Export it again as glTF Binary (.glb).")
        else:
            say(f"{args.file}: {error}.")
        return 2
    except (ValueError, TypeError, AttributeError, RecursionError, struct.error) as error:
        say(f"{args.file} cannot be measured: {error}.")
        return 2
    failed = any(clip["failures"] for clip in report["clips"])
    if args.json:
        print(json.dumps({"ok": not failed, "path": args.file, "skipped": args.skip, **report}, indent=2))
        return int(failed)
    print(f"{args.file}: skeleton {report['size_m']} m, feet: {', '.join(report['feet']) or 'none found'}")
    if not report["feet"]:
        print("  ! sliding and sinking feet were not measured: name the bones with --feet")
    if args.skip:
        print(f"  ! not checked: {', '.join(args.skip)}")
    for clip in report["clips"]:
        speed = clip.get("ground_speed", 0)
        pace = f", move it at {speed} m/s" if clip["loops"] and speed >= 0.1 else ""
        print(f"{'FAIL' if clip['failures'] else 'PASS'} {clip['clip']}: {clip['seconds']} s"
              f"{', loops' if clip['loops'] else ''}{pace}")
        for failure in clip["failures"]:
            print(f"  - {failure['check']}: {failure['text']}")
        for text in clip["look"]:
            print(f"  ? look: {text}")
    return int(failed)


def command_upstream(tokens, dry_run):
    parser = parser_for("upstream", "Fetch one pinned commit of a skill set into the user cache (once) and print "
                                    "its skills folder.\nNeeds git.")
    parser.add_argument("name", help=", ".join(UPSTREAM))
    return upstream(parser.parse_args(tokens).name, dry_run)


def command_blend(tokens, dry_run):
    parser = parser_for("blend", "Run a Python script that uses bpy: with an installed Blender ($BLENDER_BIN, "
                                 f"PATH or /Applications), else with the {BPY} package through uv.\n"
                                 "The script reads its own arguments after `--`; its exit code is returned.")
    parser.usage = "game_art.py blend SCRIPT.py [-- ARGS...]"
    parser.add_argument("script", metavar="SCRIPT.py")
    cut = tokens.index("--") if "--" in tokens else len(tokens)
    args = parser.parse_args(tokens[:cut])
    return blend(args.script, tokens[cut + 1:], dry_run)


COMMANDS = {
    "doctor": command_doctor,
    "glb": command_glb,
    "motion": command_motion,
    "upstream": command_upstream,
    "blend": command_blend,
    "pixel": pixel,
    "paint": paint,
    "edit": edit,
    "check": lambda tokens, dry_run: asset_script("check", "asset_report.py", tokens, dry_run),
    "sheet": lambda tokens, dry_run: asset_script("sheet", "build_preview_sheet.py", tokens, dry_run),
    "level": level,
    "character": character,
    "material": material,
    "look": look_command,
    "squint": squint,
}


def main(argv=None):
    tokens = list(sys.argv[1:] if argv is None else argv)
    dry_run = tokens[:1] == ["--dry-run"]
    if dry_run:
        tokens = tokens[1:]
    if tokens[:1] in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    if not tokens or tokens[0] not in COMMANDS:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        return COMMANDS[tokens[0]](tokens[1:], dry_run)
    except Stopped as stop:  # SIGHUP is 1, Ctrl-C is 2, SIGTERM is 15
        return 128 + stop.number


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
