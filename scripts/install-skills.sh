#!/bin/bash
# install-skills.sh — copy the sdd harness directly into a consuming project's
# .claude/ directory (skills, agents, standards, templates, config, hook).
#
# Unlike vendor.sh (which installs the plugin via a local marketplace), this
# "flat" install commits the harness as plain repo-committed .claude/skills/ and
# .claude/agents/ so they load in EVERY session type — local, claude.ai/code,
# and CI — with no marketplace install step. This is the recommended method.
# Skills install WITHOUT the sdd: namespace but with a flat prefix, so they are
# invoked as /sdd-ship, /sdd-spec, /sdd-init, etc. and never shadow a built-in.
#
# Pass --with-game-art to additionally install the game-art plugin (perceptual
# verification: capture endpoint, named observation set, traps). Its skills also
# install with a flat prefix, so they are invoked as /game-art-frames,
# /game-art-tune, /game-art-trap, /game-art-init. Omit it for projects with no visual output.
# --with-render is the former name of --with-game-art and still works. The game-art skills
# are installed only when you pass the flag. A re-run without it removes the unedited game-art
# and render-* skills (the plugin is no longer shipped to that project) and keeps any you
# edited. A project that installed the render plugin has its render-* skills moved to
# game-art-* only by a run with --with-game-art or --with-render.
#
# Pass --with-ui-design to additionally install the ui-design plugin (DESIGN.md, icons,
# pictures of real pages), invoked as /ui-design-system, /ui-design-icons and
# /ui-design-look. It combines with --with-game-art, and a re-run without it removes its
# unedited files the same way. Only the /ui-design:<skill> form is rewritten.
#
# --harness picks which agent CLIs the project is wired for (default: claude,agy).
# .claude/ is always the canonical copy. agy / Antigravity and Codex both read
# skills from .agents/skills, which links to .claude/skills. codex additionally
# reads canonical Markdown roles directly through native subagent delegation.
# Its MCP definitions are synchronized from .mcp.json into .codex/config.toml.
#
# Re-running over an earlier install updates it. Harness files the project has
# edited since are kept, not overwritten (see step 2); pass --overwrite-local to
# replace them with the new release anyway.
#
# Pass --local to try the harness in a project without committing it. Every path
# the install writes is added to the repository's shared .git/info/exclude (so
# linked worktrees see the same exclusions), the SessionStart hook goes into
# .claude/settings.local.json instead of settings.json, and no AGENTS.md is
# seeded. It refuses to run if git already tracks any of those paths.
#
# Pass --status to check an existing install against this checkout without
# writing anything: installed vs source version, files a re-run would add,
# update or remove, an out-of-date ignore block, local edits, conflicts and
# pending upstream merges, and Codex MCP drift. Exit 0 when a re-run would change
# nothing, 3 when it would (or a merge is pending), 2 when the target has no
# harness install.
#
# Usage:
#   scripts/install-skills.sh [--dry-run] [--force] [--with-game-art] [--with-ui-design] [--overwrite-local] [--local] [--harness LIST] <target-project-dir>
#   scripts/install-skills.sh --status [--with-game-art] [--with-ui-design] <target-project-dir>

set -euo pipefail

HARNESS_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLUGIN_DIR="$HARNESS_DIR/plugins/sdd"
GAME_ART_DIR="$HARNESS_DIR/plugins/game-art"
UI_DESIGN_DIR="$HARNESS_DIR/plugins/ui-design"
DRY_RUN=false
FORCE=false
WITH_GAME_ART=false
WITH_UI_DESIGN=false
OVERWRITE_LOCAL=false
LOCAL=false
STATUS=false
HARNESSES="claude,agy"

usage() {
  cat <<'USAGE' >&2
Usage: scripts/install-skills.sh [--dry-run] [--force] [--with-game-art] [--with-ui-design] [--overwrite-local] [--local] [--harness LIST] <target-project-dir>
       scripts/install-skills.sh --status [--with-game-art] [--with-ui-design] <target-project-dir>
  --status          Report drift between the target's install and this checkout; writes nothing
                    (exit 0 in sync, 3 update available or merge pending, 2 no install found)
  --dry-run, -d     Show actions without copying or writing files
  --force, -f       Install even if the target .claude/ has non-harness skills/agents
  --with-game-art   Also install the game-art plugin (perceptual verification, art director)
  --with-render     Same as --with-game-art (its former name)
  --with-ui-design  Also install the ui-design plugin (DESIGN.md, icons, pictures of pages)
  --overwrite-local Replace harness files edited in the target with the new release
  --local           Personal trial install: git-excluded, hook in settings.local.json, nothing to commit
  --harness LIST    Comma list of claude, agy, codex (default: claude,agy; .claude/ is always installed)
USAGE
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run|-d) DRY_RUN=true; shift ;;
    --force|-f) FORCE=true; shift ;;
    --with-game-art|--with-render) WITH_GAME_ART=true; shift ;;
    --with-ui-design) WITH_UI_DESIGN=true; shift ;;
    --overwrite-local) OVERWRITE_LOCAL=true; shift ;;
    --local) LOCAL=true; shift ;;
    --status) STATUS=true; shift ;;
    --harness) HARNESSES="${2:-}"; [ -n "$HARNESSES" ] || usage; shift 2 ;;
    --help|-h) usage ;;
    --) shift; break ;;
    -*) echo "Unknown option: $1" >&2; usage ;;
    *) TARGET="$1"; shift; break ;;
  esac
done

[ -n "${TARGET:-}" ] || usage
[ -d "$TARGET" ] || { echo "Error: '$TARGET' is not a directory." >&2; exit 1; }

WANT_AGY=false; WANT_CODEX=false
HARNESSES="${HARNESSES//[[:space:]]/}"
IFS=',' read -ra _H <<< "$HARNESSES"
for h in "${_H[@]}"; do
  case "$h" in
    claude) ;;
    agy) WANT_AGY=true ;;
    codex) WANT_CODEX=true ;;
    *) echo "Error: unknown harness '$h' (expected claude, agy, codex)." >&2; exit 1 ;;
  esac
done
# Codex discovers skills at .agents/skills, the same path agy uses.
[ "$WANT_CODEX" = true ] && WANT_AGY=true

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required but not found in PATH." >&2
  exit 1
fi

CLAUDE_DIR="$TARGET/.claude"
SETTINGS="$CLAUDE_DIR/settings.json"
HARNESS_VERSION="$(python3 -c "import json;print(json.load(open('$PLUGIN_DIR/.claude-plugin/plugin.json'))['version'])" 2>/dev/null || echo unknown)"

# Managed block for short-lived files (checklists, review output, upstream copies).
# Same markers and patterns as this repository's own .gitignore.
GI_BEGIN='# >>> sdd harness: short-lived files (managed by install-skills.sh) >>>'
GI_END='# <<< sdd harness: short-lived files <<<'

# short_lived_paths <target>: the short-lived patterns, one per line. docs.root comes
# from <target>/.claude/sdd/config.json; any failure or a bad value falls back to docs.
short_lived_paths() {
  local root=docs cfg="$1/.claude/sdd/config.json" got
  if [ -f "$cfg" ]; then
    got="$(python3 -I -c '
import json, sys
try:
    root = json.load(open(sys.argv[1], encoding="utf-8"))["docs"]["root"]
except Exception:
    sys.exit(1)
if not isinstance(root, str) or any(c in root for c in "\r\n"):
    sys.exit(1)
root = root.rstrip("/")
if not root:
    sys.exit(1)
print(root)
' "$cfg" 2>/dev/null)" || got=""
    [ -n "$got" ] && root="$got"
  fi
  printf '%s/specs/*/tasks.md\n.review/\n.claude/sdd/upstream/\n' "$root"
}

# emit_block <terminator> <pattern>...: the managed block, every line ending in <terminator>.
emit_block() {
  local t="$1" p; shift
  printf '%s%s' "$GI_BEGIN" "$t"
  for p in "$@"; do printf '%s%s' "$p" "$t"; done
  printf '%s%s' "$GI_END" "$t"
}

# block_state <file>: "none" (no marker line), "ok <start> <end>" (one start before one
# end, well-formed) or "bad". Marker lines may end in a \r.
block_state() {
  awk -v b="$GI_BEGIN" -v x="$GI_END" '
    { t = $0; if (substr(t, length(t)) == "\r") t = substr(t, 1, length(t) - 1) }
    t == b { if (!ns) s = NR; ns++ }
    t == x { if (!ne) e = NR; ne++ }
    END {
      if (ns == 0 && ne == 0) print "none"
      else if (ns == 1 && ne == 1 && s < e) print "ok", s, e
      else print "bad"
    }' "$1"
}

# exclude_file <target>: the repository's info/exclude for <target>, made absolute
# against <target> (git prints it relative to <target> from a subdirectory).
exclude_file() {
  local p
  p="$(git -C "$1" rev-parse --git-path info/exclude)" || return 1
  case "$p" in /*) ;; *) p="$1/$p" ;; esac
  printf '%s\n' "$p"
}

# write_managed_block <file> <pattern>...: leave <file> with exactly one managed block.
# A well-formed block is replaced in place; with no block one is appended (after a
# line ending if the file lacks one). A broken block: warn, leave the file, return 0.
# The new content goes to a temp file beside <file>, moved over it only when it differs.
write_managed_block() {
  local file="$1" dir base tmp eol=$'\n' cls state s e
  shift
  dir="$(dirname "$file")"; base="$(basename "$file")"
  if [ -f "$file" ] && [ "$(awk 'NR == 1 { print (substr($0, length($0)) == "\r") }' "$file")" = 1 ]; then
    eol=$'\r\n'
  fi
  state=none
  if [ -f "$file" ]; then
    cls="$(block_state "$file")" || return 1
    read -r state s e <<< "$cls"
  fi
  case "$state" in
    none|ok) ;;
    bad)
      echo "warning: $file has a broken sdd harness block; left unchanged" >&2
      return 0 ;;
    *) return 1 ;;
  esac
  tmp="$dir/.$base.tmp.$$"
  {
    if [ "$state" = ok ]; then
      # head -n 0 is an error on BSD/macOS; a block on line 1 has no lines before it.
      if [ "$s" -gt 1 ]; then head -n $((s - 1)) "$file"; fi
      emit_block "$eol" "$@"
      tail -n +$((e + 1)) "$file"
    else
      if [ -f "$file" ]; then
        cat "$file"
        if [ -s "$file" ] && [ "$(tail -c 1 "$file" | od -An -tx1 | tr -d ' ')" != 0a ]; then
          printf '%s' "$eol"
        fi
      fi
      emit_block "$eol" "$@"
    fi
  } > "$tmp" || { rm -f "$tmp"; return 1; }
  if cmp -s "$file" "$tmp"; then
    rm -f "$tmp"
  else
    mv -f "$tmp" "$file" || { rm -f "$tmp"; return 1; }
  fi
}

# remove_managed_block <file>: delete the well-formed managed block, keeping every other
# byte. A missing file or no block: no-op. A broken block: warn, leave the file, return 0.
remove_managed_block() {
  local file="$1" dir base tmp cls state s e
  [ -f "$file" ] || return 0
  cls="$(block_state "$file")" || return 1
  read -r state s e <<< "$cls"
  case "$state" in
    none) return 0 ;;
    bad)
      echo "warning: $file has a broken sdd harness block; left unchanged" >&2
      return 0 ;;
    ok) ;;
    *) return 1 ;;
  esac
  dir="$(dirname "$file")"; base="$(basename "$file")"
  tmp="$dir/.$base.tmp.$$"
  {
    if [ "$s" -gt 1 ]; then head -n $((s - 1)) "$file"; fi
    tail -n +$((e + 1)) "$file"
  } > "$tmp" || { rm -f "$tmp"; return 1; }
  mv -f "$tmp" "$file" || { rm -f "$tmp"; return 1; }
}

# report_tracked <target> <pattern>...: when <target> is in a work tree, list the files git
# still tracks under it that match the short-lived patterns, then print the count and the
# git rm command that untracks them. Patterns match as .gitignore matches them: a slash
# before the last one anchors a pattern at <target>, otherwise it matches at any depth; a
# trailing slash means a directory. Only reads the index: nothing is removed or changed.
report_tracked() {
  local target="$1" p q n line
  local -a specs=() found=()
  shift
  git -C "$target" rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 0
  for p in "$@"; do
    q="${p%/}"
    case "$q" in */*) ;; *) q="**/$q" ;; esac
    case "$p" in */) q="$q/**" ;; esac
    specs+=(":(glob)$q")
  done
  [ "${#specs[@]}" -gt 0 ] || return 0
  while IFS= read -r -d '' p; do found+=("$p"); done \
    < <(git -C "$target" ls-files -z -- "${specs[@]}" 2>/dev/null)
  n="${#found[@]}"
  [ "$n" -gt 0 ] || return 0
  echo "$n short-lived file(s) are still tracked; untrack them with:"
  line="git rm -r --cached --"
  for p in "${found[@]}"; do
    q="$(printf '%s' "$p" | sed "s/'/'\\\\''/g")"
    line="$line '$q'"
  done
  echo "$line"
}

# --local: every path this install writes, relative to the project root. They
# go into .git/info/exclude, so they must not already be tracked.
LOCAL_PATHS=()
EXCLUDE_FILE=""
if [ "$LOCAL" = true ]; then
  if [ "$(git -C "$TARGET" rev-parse --show-toplevel 2>/dev/null)" != "$(cd "$TARGET" && pwd -P)" ]; then
    echo "Error: --local needs '$TARGET' to be the root of a git working tree." >&2
    exit 1
  fi
  SETTINGS="$CLAUDE_DIR/settings.local.json"
  EXCLUDE_FILE="$(exclude_file "$TARGET")"
  LOCAL_PATHS=(.claude/skills .claude/agents .claude/standards .claude/scripts .claude/templates
               .claude/sdd .claude/hooks .claude/settings.local.json)
  [ "$WANT_AGY" = true ] && LOCAL_PATHS+=(.agents/skills)
  [ "$WANT_CODEX" = true ] && LOCAL_PATHS+=(.codex/config.toml)
  TRACKED="$(git -C "$TARGET" ls-files -- "${LOCAL_PATHS[@]}")"
  if [ -n "$TRACKED" ]; then
    echo "Error: --local would change files git already tracks:" >&2
    printf '%s\n' "$TRACKED" | sed 's/^/  /' >&2
    echo "Install without --local and commit the result instead." >&2
    exit 1
  fi
  # With nothing under .claude/ tracked, exclude .claude itself too, so a linked
  # worktree can symlink its .claude to this one and still show a clean status.
  [ -z "$(git -C "$TARGET" ls-files -- .claude)" ] && LOCAL_PATHS+=(.claude)
fi

# --status: read-only. Needs an earlier install; picks up the game-art (under either the
# game-art or the former render names) and ui-design plugins when that install has them,
# so those files are not reported as retired.
if [ "$STATUS" = true ]; then
  if [ ! -f "$CLAUDE_DIR/sdd/.harness-version" ] && [ ! -f "$CLAUDE_DIR/sdd/.harness-manifest" ]; then
    echo "No sdd harness install found in $TARGET/.claude/ (no .harness-version or .harness-manifest)." >&2
    exit 2
  fi
  if [ -f "$CLAUDE_DIR/sdd/.harness-manifest" ] && grep -Eq '"skills/(render|game-art)-' "$CLAUDE_DIR/sdd/.harness-manifest"; then
    WITH_GAME_ART=true
  fi
  if [ -f "$CLAUDE_DIR/sdd/.harness-manifest" ] && grep -q '"skills/ui-design-' "$CLAUDE_DIR/sdd/.harness-manifest"; then
    WITH_UI_DESIGN=true
  fi
fi

[ "$STATUS" = true ] || echo "Installing sdd harness v${HARNESS_VERSION} into $TARGET/.claude/ (flat copy)..."

if [ "$DRY_RUN" = true ] && [ "$STATUS" = false ]; then
  echo "DRY-RUN: no changes will be made."
  echo "Planned actions:"
  echo "  - copy plugins/sdd/{skills,agents,standards,scripts,templates/docs,config,hooks} into $CLAUDE_DIR/"
  [ "$WITH_GAME_ART" = true ] && echo "  - copy plugins/game-art/{skills,standards} into $CLAUDE_DIR/"
  [ "$WITH_UI_DESIGN" = true ] && echo "  - copy plugins/ui-design/skills into $CLAUDE_DIR/"
  echo "  - rewrite \${CLAUDE_PLUGIN_ROOT} -> .claude and /sdd:<skill> -> /sdd-<skill> in copied markdown"
  echo "  - keep harness files edited since the last install (manifest: $CLAUDE_DIR/sdd/.harness-manifest)"
  echo "  - declare the SessionStart hook in $SETTINGS"
  [ "$WANT_AGY" = true ] && echo "  - symlink $TARGET/.agents/skills -> ../.claude/skills (for agy / Antigravity / Codex)"
  [ "$WANT_CODEX" = true ] && echo "  - use shared Markdown roles and synchronize .mcp.json into $TARGET/.codex/config.toml"
  if [ "$LOCAL" = true ]; then
    echo "  - add ${LOCAL_PATHS[*]} to $EXCLUDE_FILE; seed no AGENTS.md"
  else
    echo "  - seed AGENTS.md routing only if absent; preserve existing project guidance"
  fi
  if [ "$LOCAL" = true ]; then
    echo "  - write the short-lived files block to $EXCLUDE_FILE"
  else
    echo "  - write the short-lived files block to $TARGET/.gitignore (and remove it from info/exclude)"
  fi
  echo "  - report tracked short-lived files with the command that untracks them"
  echo "  - write $CLAUDE_DIR/sdd/.harness-version ($HARNESS_VERSION)"
  echo "Re-run without --dry-run to apply."
  exit 0
fi

# Guard against clobbering a .claude/ that this script did not create. A prior
# harness install leaves a version stamp, so re-running over it is a normal
# update and proceeds. Without that stamp, an existing skills/ or agents/ dir
# means a foreign .claude/ — abort unless the caller passes --force.
if [ "$STATUS" = false ] && [ "$FORCE" = false ] && [ ! -f "$CLAUDE_DIR/sdd/.harness-version" ] \
   && { [ -d "$CLAUDE_DIR/skills" ] || [ -d "$CLAUDE_DIR/agents" ]; }; then
  echo "Error: $CLAUDE_DIR already has skills/ or agents/ but no harness version" >&2
  echo "stamp — this looks like a non-harness .claude/ directory. Re-run with" >&2
  echo "--force to install anyway (existing same-named files will be overwritten)." >&2
  exit 1
fi

# Validate shared MCP input before writing any consumer files.
if [ "$STATUS" = false ] && [ "$WANT_CODEX" = true ]; then
  python3 - "$HARNESS_DIR/scripts" "$TARGET" <<'PYMCP'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from sync_mcp import plan
plan(Path(sys.argv[2]))
PYMCP
fi

# 1. Stage the harness in a temp dir: copy skills, agents, standards, templates,
#    config schema/examples and hook, then rewrite them for a flat install. The
#    staged tree is synced into the target in step 2, which is what lets a re-run
#    tell an upstream change apart from a local edit.
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
S="$STAGE/.claude"
mkdir -p "$S/skills" "$S/agents" "$S/standards" "$S/templates/docs" "$S/sdd" "$S/hooks" "$S/scripts"
cp -r "$PLUGIN_DIR/skills/." "$S/skills/"
cp -r "$PLUGIN_DIR/agents/." "$S/agents/"
cp -r "$PLUGIN_DIR/standards/." "$S/standards/"
cp -r "$PLUGIN_DIR/scripts/." "$S/scripts/"
cp -r "$PLUGIN_DIR/templates/." "$S/templates/"
cp "$PLUGIN_DIR/config/"*.json "$S/sdd/"
cp "$PLUGIN_DIR/hooks/remote-session-start.sh" "$S/hooks/"
cp "$HARNESS_DIR/scripts/sync_mcp.py" "$S/sdd/"

# 1b. The game-art plugin is opt-in: most projects have nothing to look at.
if [ "$WITH_GAME_ART" = true ]; then
  cp -r "$GAME_ART_DIR/skills/." "$S/skills/"
  cp -r "$GAME_ART_DIR/standards/." "$S/standards/"
fi

if [ "$WITH_UI_DESIGN" = true ]; then
  cp -r "$UI_DESIGN_DIR/skills/." "$S/skills/"
fi

# 1b1. Python bytecode a source checkout picks up from running its own tests is
#      host- and version-specific; it is never part of a release.
find "$S" \( -name __pycache__ -type d -prune -exec rm -rf {} + \) -o \( -name '*.pyc' -type f -exec rm -f {} + \)

# 1b2. Flat skills carry their plugin prefix: <skill> -> <plugin>-<skill> (unless
#      it already starts with it). Rename the staged dirs, set the frontmatter
#      name:, and record the map in $S/../renames.json (never installed).
#      ui-design skills are renamed the same way but stay out of the map: their names
#      (system, icons, look) are everyday words, so bare uses and a project's own skills
#      of those names are left alone.
python3 - "$S" "$STAGE/renames.json" "$WITH_GAME_ART" "$PLUGIN_DIR/skills" "$GAME_ART_DIR/skills" \
  "$WITH_UI_DESIGN" "$UI_DESIGN_DIR/skills" <<'PYEOF'
import json, os, re, sys
root, out, with_game_art, sdd_src, game_art_src, with_ui_design, ui_design_src = sys.argv[1:8]
plugins = [('sdd', sdd_src)] + ([('game-art', game_art_src)] if with_game_art == 'true' else [])
plugins += [('ui-design', ui_design_src)] if with_ui_design == 'true' else []
renames = {}
for plugin, src in plugins:
    for skill in sorted(os.listdir(src)):
        if not os.path.isdir(os.path.join(src, skill)):
            continue
        flat = skill if skill.startswith(plugin + '-') else plugin + '-' + skill
        if plugin == 'game-art':
            # The former flat names of the render plugin, for the migration of an install
            # made before the rename: render-frames -> game-art-frames, render-init -> game-art-init.
            base = skill[len('game-art-'):] if skill.startswith('game-art-') else skill
            renames['render-' + base] = flat
        if flat == skill:
            continue
        if plugin != 'ui-design':
            renames[skill] = flat
        old = os.path.join(root, 'skills', skill)
        os.rename(old, os.path.join(root, 'skills', flat))
        md = os.path.join(root, 'skills', flat, 'SKILL.md')
        if os.path.isfile(md):
            with open(md, encoding='utf-8', newline='') as fh:
                text = fh.read()
            text = re.sub(r'(?m)\A(---\r?\n(?:(?!---).*\r?\n)*?)name:[ \t]*[^\r\n]*', lambda m: m.group(1) + 'name: ' + flat, text, count=1)
            with open(md, 'w', encoding='utf-8', newline='') as fh:
                fh.write(text)
with open(out, 'w') as fh:
    json.dump(renames, fh, indent=2, sort_keys=True)
    fh.write('\n')
PYEOF

# 1c. Rewrite the staged markdown for a flat install. Done in Python for
#     portability — BSD/macOS `sed -i` is incompatible with GNU.
#     - ${CLAUDE_PLUGIN_ROOT} -> repo-relative .claude/ paths. Order matters: the
#       /config special case must run before the generic rule. A plugin-root
#       line that becomes a copy of a line already in the same fenced block (a
#       list naming both .claude/skills/ and the plugin's skills/) is dropped.
#     - Skill paths .claude/skills/<skill>/ -> .claude/skills/<flat>/.
#     - Invocations /<skill>, $<skill>, /sdd:<skill>, /game-art:<skill>, and the
#       former /render:<skill> (former name) ->
#       /<flat>, $<flat>: flat-installed skills carry no namespace but a prefix.
#       A note that names the namespaced form on purpose ("or `/sdd:x` when
#       installed as a plugin") is left as is.
python3 - "$S" "$STAGE/renames.json" <<'PYEOF'
import json, os, re, sys
root = sys.argv[1]
with open(sys.argv[2]) as fh:
    RENAMES = json.load(fh)
SOURCE_SKILLS = [d for d in os.listdir(os.path.join(root, "skills")) if os.path.isdir(os.path.join(root, "skills", d))]
_skills = sorted(set(RENAMES) | set(RENAMES.values()) | set(SOURCE_SKILLS), key=len, reverse=True)
_alt = '|'.join(re.escape(n) for n in _skills)
INVOKE = re.compile(r"(?<![^\s`(\['\"])([/$])(?:(?:sdd|game-art|render):)?(" + _alt + r")(?![\w/-]|\.\w)")
PLACEHOLDER = re.compile(r"(?<![^\s`(\['\"])([/$])(sdd|game-art|render):(?=<)")
PATH = re.compile(r'\.claude/skills/(' + _alt + r')/')
# ui-design: only the namespaced invocation, and its own script paths inside its own skills.
UI_INVOKE = re.compile(r"(?<![^\s`(\['\"])([/$])ui-design:(?=[a-z<])")
UI_PATH = re.compile(r'\.claude/skills/(system|icons|look)/')
PLUGIN_NOTE = '` when installed as a plugin'

def invoke(m, text):
    if m.group(0)[1:].startswith(('sdd:', 'game-art:', 'render:')) and text.startswith(PLUGIN_NOTE, m.end()):
        return m.group(0)
    return m.group(1) + RENAMES.get(m.group(2), m.group(2))

def rewrite(text, ui_design=False):
    out, block, in_fence = [], set(), False
    for line in text.split('\n'):
        if 'pre-0.20 marker' in line:  # names the old unprefixed path on purpose
            out.append(line)
            continue
        if line.lstrip().startswith('```'):
            in_fence, block = not in_fence, set()
            out.append(line)
            continue
        new = line.replace('${CLAUDE_PLUGIN_ROOT}/config', '.claude/sdd')
        new = new.replace('${CLAUDE_PLUGIN_ROOT}', '.claude')
        if in_fence and new != line and new in block:
            continue
        if in_fence:
            block.add(new)
        new = PATH.sub(lambda m: '.claude/skills/' + RENAMES.get(m.group(1), m.group(1)) + '/', new)
        if ui_design:
            new = UI_PATH.sub(lambda m: '.claude/skills/ui-design-' + m.group(1) + '/', new)
        new = UI_INVOKE.sub(lambda m: m.group(1) + 'ui-design-', new)
        new = INVOKE.sub(lambda m: invoke(m, new), new)
        new = PLACEHOLDER.sub(lambda m: m.group(1) + m.group(2) + '-', new)
        out.append(new)
    return '\n'.join(out)

targets = []
for sub in ('skills', 'agents', 'standards'):
    for dirpath, _dirs, files in os.walk(os.path.join(root, sub)):
        targets += [os.path.join(dirpath, n) for n in files if n.endswith('.md')]
targets.append(os.path.join(root, 'templates', 'agent-routing.md'))
# Evaluation queries invoke skills too: only the invocation rule applies there.
json_targets = []
for dirpath, _dirs, files in os.walk(os.path.join(root, 'skills')):
    if os.path.basename(dirpath) == 'evaluations':
        json_targets += [os.path.join(dirpath, n) for n in files if n.endswith('.json')]
for path in json_targets:
    with open(path, encoding='utf-8', newline='') as fh:
        text = fh.read()
    new = '\n'.join(INVOKE.sub(lambda m, ln=ln: invoke(m, ln), ln) for ln in text.split('\n'))
    new = UI_INVOKE.sub(lambda m: m.group(1) + 'ui-design-', new)
    if new != text:
        json.loads(new)
        with open(path, 'w', encoding='utf-8', newline='') as fh:
            fh.write(new)
for path in targets:
    if not os.path.isfile(path):
        continue
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    new = rewrite(text, os.path.relpath(path, root).startswith(os.path.join('skills', 'ui-design-')))
    if new != text:
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(new)
PYEOF

# 1d. --status: compare the staged release with the target and stop. Classifies
#     every file the way step 2 would treat it, so "in sync" means a re-run
#     changes nothing. Writes nothing to the target.
if [ "$STATUS" = true ]; then
  # The ignore block step 4d would write: to info/exclude for a --local install, else
  # to .gitignore. Rewrite a staged copy and compare, so the target stays untouched.
  ignore_file="$TARGET/.gitignore"
  if ex="$(exclude_file "$TARGET" 2>/dev/null)" && grep -qF '# sdd harness --local install' "$ex" 2>/dev/null; then
    ignore_file="$ex"
  fi
  SHORT_LIVED=()
  while IFS= read -r sl_pattern; do SHORT_LIVED+=("$sl_pattern"); done < <(short_lived_paths "$TARGET")
  if [ -f "$ignore_file" ]; then cp "$ignore_file" "$STAGE/ignore-check"; fi
  write_managed_block "$STAGE/ignore-check" "${SHORT_LIVED[@]}" 2>/dev/null
  ignore_stale=""
  cmp -s "$ignore_file" "$STAGE/ignore-check" || ignore_stale="${ignore_file#"$TARGET"/}"
  rc=0
  python3 - "$S" "$CLAUDE_DIR" "$HARNESS_VERSION" "$WITH_GAME_ART" "$TARGET" "$ignore_stale" "$STAGE/renames.json" \
    "$WITH_UI_DESIGN" <<'PYEOF' || rc=$?
import hashlib, json, os, sys
stage, dest, source_version, with_game_art, target, ignore_stale, renames_path, with_ui_design = sys.argv[1:9]
manifest_path = os.path.join(dest, 'sdd', '.harness-manifest')
upstream_dir = os.path.join(dest, 'sdd', 'upstream')
stamp = os.path.join(dest, 'sdd', '.harness-version')
with open(renames_path) as fh:
    RENAMES = json.load(fh)

def sha(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()

installed = open(stamp, encoding='utf-8').read().strip() if os.path.isfile(stamp) else 'unknown'
old = None
if os.path.isfile(manifest_path):
    with open(manifest_path, encoding='utf-8') as fh:
        old = json.load(fh).get('files', {})

staged = set()
for dirpath, _dirs, files in os.walk(stage):
    for name in files:
        staged.add(os.path.relpath(os.path.join(dirpath, name), stage).replace(os.sep, '/'))

# A re-run moves an installed file under a former name to its new name (step 2), when the
# new name is not there yet. An unedited file is a rename; an edited one is kept by the move,
# so it is reported as a conflict.
moves, moved_from, moved_to = [], set(), set()
for key in sorted(old or {}):
    parts = key.split('/')
    if len(parts) < 3 or parts[0] != 'skills' or parts[1] not in RENAMES:
        continue
    if os.path.islink(os.path.join(dest, 'skills', parts[1])):
        continue
    newrel = '/'.join(['skills', RENAMES[parts[1]]] + parts[2:])
    src = os.path.join(dest, key)
    if newrel not in staged or not os.path.isfile(src) or os.path.lexists(os.path.join(dest, newrel)):
        continue
    moved_from.add(key)
    moved_to.add(newrel)
    moves.append((key, newrel, sha(src) != old[key]))

add, update, edited, conflict, remove = [], [], [], [], []
for key, newrel, is_edited in moves:
    if is_edited:
        conflict.append(f'{key} -> {newrel}')
for rel in sorted(staged):
    if rel in moved_to:
        continue
    dst = os.path.join(dest, rel)
    if not os.path.exists(dst):
        add.append(rel)
        continue
    current, incoming = sha(dst), sha(os.path.join(stage, rel))
    if current == incoming:
        continue
    if old is not None and rel in old and current != old[rel]:
        (conflict if incoming != old[rel] else edited).append(rel)
    else:
        update.append(rel)
for rel, digest in (old or {}).items():
    dst = os.path.join(dest, rel)
    if rel in staged or rel in moved_from or not os.path.exists(dst):
        continue
    (edited if sha(dst) != digest else remove).append(rel)
pending = []
if os.path.isdir(upstream_dir):
    for dirpath, _dirs, files in os.walk(upstream_dir):
        pending += [os.path.relpath(os.path.join(dirpath, n), upstream_dir).replace(os.sep, '/') for n in files]

if installed == source_version:
    relation = 'same version'
else:
    def ver(v):
        try:
            return tuple(int(p) for p in v.split('.'))
        except ValueError:
            return None
    a, b = ver(installed), ver(source_version)
    relation = 'behind' if a and b and a < b else 'ahead of this checkout' if a and b else 'differs'
print(f'sdd harness status: {target}')
print(f'  installed: {installed}   this checkout: {source_version}   ({relation})')
if with_game_art == 'true':
    print('  includes the game-art plugin')
if with_ui_design == 'true':
    print('  includes the ui-design plugin')
if old is None:
    print('  no .harness-manifest: a re-run cannot tell local edits from upstream changes and overwrites them')

def show(label, items, note=''):
    if not items:
        return
    print(f'  {label}: {len(items)}{note}')
    for rel in sorted(items):
        print(f'    {rel}')
show('would rename', [f'{k} -> {n}' for k, n, e in moves if not e], ' (a re-run moves them to the new name)')
show('would add', add)
show('would update', update, ' (unedited, changed upstream)')
show('would remove', remove, ' (no longer shipped)')
show('conflicts', conflict, ' (edited locally and changed upstream, or edited under a former name; a re-run keeps yours and saves upstream to .claude/sdd/upstream/)')
show('pending merges', pending, ' in .claude/sdd/upstream/ (merge by hand, then delete)')
show('local edits kept', edited, ' (a re-run leaves these alone)')
if ignore_stale:
    print(f'  ignore block out of date: {ignore_stale} (a re-run rewrites the managed block)')

stale = installed != source_version or add or update or remove or conflict or pending or ignore_stale or moves
if stale:
    flag = ' --with-game-art' if with_game_art == 'true' else ''
    flag += ' --with-ui-design' if with_ui_design == 'true' else ''
    print(f'Update: scripts/install-skills.sh{flag} {target}   (then review git diff and commit)')
    sys.exit(3)
print('In sync: a re-run would change no harness file.')
PYEOF
  # Codex MCP drift, when the project carries a generated Codex block.
  if [ -f "$TARGET/.codex/config.toml" ] && [ -f "$TARGET/.mcp.json" ]; then
    if python3 "$HARNESS_DIR/scripts/sync_mcp.py" --check --target "$TARGET"; then
      echo "  Codex MCP block matches .mcp.json"
    else
      echo "  Codex MCP block drifted from .mcp.json: run python3 .claude/sdd/sync_mcp.py"
      [ "$rc" -eq 0 ] && rc=3
    fi
  fi
  exit "$rc"
fi

# 2. Sync the staged tree into the target. .claude/sdd/.harness-manifest records
#    the sha256 of every file as this script installed it, so a re-run can tell
#    a local edit (target differs from the manifest) from an upstream change
#    (staged file differs from the manifest):
#    - unedited files are updated to the new release;
#    - a locally edited file is kept. If upstream also changed it, the new
#      upstream copy goes to .claude/sdd/upstream/<path> for a manual merge,
#      unless --overwrite-local is given;
#    - a file the new release no longer ships is deleted, unless edited locally.
#    With no manifest (first install, or an install that predates it) every
#    harness file is overwritten, as before.
python3 - "$S" "$CLAUDE_DIR" "$OVERWRITE_LOCAL" "$STAGE/renames.json" <<'PYEOF'
import hashlib, json, os, re, shutil, sys
stage, dest, overwrite_local = sys.argv[1], sys.argv[2], sys.argv[3] == 'true'
with open(sys.argv[4]) as fh:
    RENAMES = json.load(fh)
manifest_path = os.path.join(dest, 'sdd', '.harness-manifest')
upstream_dir = os.path.join(dest, 'sdd', 'upstream')

def sha(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()

old = None
if os.path.exists(manifest_path):
    with open(manifest_path) as fh:
        old = json.load(fh).get('files', {})
NAME_LINE = re.compile(r'\A(---\r?\n(?:(?!---).*\r?\n)*?)name:[ \t]*[^\r\n]*')

def prune(path, stop):
    parent = os.path.dirname(path)
    while parent != stop and parent.startswith(stop) and os.path.isdir(parent) and not os.listdir(parent):
        os.rmdir(parent)
        parent = os.path.dirname(parent)

def move(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)

# Migrate an unprefixed install: skills/<skill>/<rest> -> skills/<flat>/<rest>.
# A legacy dir that is a symlink is never moved or followed.
def legacy(skill):
    return not os.path.islink(os.path.join(dest, 'skills', skill))

skills_dir = os.path.join(dest, 'skills')
if old is not None and RENAMES:
    renamed = []
    for key in sorted(old):
        parts = key.split('/')
        if len(parts) < 3 or parts[0] != 'skills' or parts[1] not in RENAMES or not legacy(parts[1]):
            continue
        skill, flat = parts[1], RENAMES[parts[1]]
        newkey = '/'.join(['skills', flat] + parts[2:])
        src, dst = os.path.join(dest, key), os.path.join(dest, newkey)
        if os.path.isfile(src) and not os.path.lexists(dst):
            edited = sha(src) != old[key]
            move(src, dst)
            old[newkey] = old.pop(key)
            if edited and len(parts) == 3 and parts[2] == 'SKILL.md':
                with open(dst, encoding='utf-8', newline='') as fh:
                    text = fh.read()
                text = NAME_LINE.sub(lambda m: m.group(1) + 'name: ' + flat, text, count=1)
                with open(dst, 'w', encoding='utf-8', newline='') as fh:
                    fh.write(text)
            prune(src, skills_dir)
            if skill not in renamed:
                renamed.append(skill)
        elif not os.path.lexists(src) and os.path.isfile(dst) and newkey not in old:
            old[newkey] = old.pop(key)
    for skill in RENAMES:
        up = os.path.join(upstream_dir, 'skills', skill)
        if os.path.islink(up) or not os.path.isdir(up):
            continue
        for dirpath, _dirs, files in os.walk(up):
            for name in files:
                src = os.path.join(dirpath, name)
                dst = os.path.join(upstream_dir, 'skills', RENAMES[skill], os.path.relpath(src, up))
                if not os.path.lexists(dst):
                    move(src, dst)
        for dirpath, _dirs, _files in os.walk(up, topdown=False):
            if not os.listdir(dirpath):
                os.rmdir(dirpath)
    for skill in renamed:
        print(f'  Renamed skills/{skill}/ -> skills/{RENAMES[skill]}/')

# Preserve unresolved incoming copies across reruns. The manifest advances to
# the incoming baseline, so deleting this directory can lose the only conflict copy.

new, kept, conflicts, removed = {}, [], [], []
for dirpath, _dirs, files in os.walk(stage):
    for name in files:
        src = os.path.join(dirpath, name)
        rel = os.path.relpath(src, stage)
        dst = os.path.join(dest, rel)
        new[rel] = sha(src)
        if os.path.exists(dst):
            current = sha(dst)
            if current == new[rel]:
                continue
            edited = old is not None and rel in old and current != old[rel]
            if edited and not overwrite_local:
                kept.append(rel)
                if new[rel] != old[rel]:
                    conflicts.append(rel)
                    os.makedirs(os.path.dirname(os.path.join(upstream_dir, rel)), exist_ok=True)
                    shutil.copy2(src, os.path.join(upstream_dir, rel))
                continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        incoming = os.path.join(upstream_dir, rel)
        if os.path.isfile(incoming):
            os.remove(incoming)

for rel, digest in (old or {}).items():
    dst = os.path.join(dest, rel)
    if rel in new or not os.path.exists(dst):
        continue
    if rel.startswith('skills/') and not legacy(rel.split('/')[1]):
        continue  # a symlinked skill dir is never followed
    if sha(dst) != digest and not overwrite_local:
        new[rel] = digest  # Retain retired edits for a later explicit overwrite.
        kept.append(rel)
        continue
    os.remove(dst)
    removed.append(rel)
    parent = os.path.dirname(dst)
    while parent != dest and not os.listdir(parent):
        os.rmdir(parent)
        parent = os.path.dirname(parent)

with open(manifest_path, 'w') as fh:
    json.dump({'files': dict(sorted(new.items()))}, fh, indent=2)
    fh.write('\n')

print('  Synced harness files into .claude/')
if old is None:
    print('  No .harness-manifest found: harness files were overwritten. Review `git diff`')
    print('  for local edits to re-apply; later re-runs keep them automatically.')
for rel in removed:
    print(f'  Removed {rel} (no longer shipped)')
for rel in sorted(set(kept) - set(conflicts)):
    print(f'  Kept local edits: {rel}')
for skill in sorted(RENAMES):
    if os.path.lexists(os.path.join(dest, 'skills', skill)):
        reason = 'no .harness-manifest' if old is None else 'holds files the installer did not move'
        print(f'Warning: legacy skill directory .claude/skills/{skill}/ left in place ({reason})', file=sys.stderr)
if conflicts:
    print('  Kept local edits, but upstream changed these too — merge by hand from', file=sys.stderr)
    print('  .claude/sdd/upstream/ (do not commit that dir), or re-run with --overwrite-local:', file=sys.stderr)
    for rel in conflicts:
        print(f'    {rel}', file=sys.stderr)
PYEOF

# 3. Declare the SessionStart hook in settings.json (no plugin to auto-load it).
python3 - "$SETTINGS" <<'PYEOF'
import json, os, sys
path = sys.argv[1]
settings = {}
if os.path.exists(path):
    with open(path, encoding='utf-8') as fh:
        settings = json.load(fh)
def is_sdd_plugin_enabled(candidate):
    enabled_plugins = candidate.get('enabledPlugins')
    return isinstance(enabled_plugins, dict) and any(
        name.startswith('sdd@') and enabled for name, enabled in enabled_plugins.items())
# --local writes settings.local.json; the plugin may still be enabled in the shared file.
other = os.path.join(os.path.dirname(path), 'settings.json')
other_settings = {}
if other != path and os.path.exists(other):
    with open(other, encoding='utf-8') as fh:
        other_settings = json.load(fh)
if is_sdd_plugin_enabled(settings) or is_sdd_plugin_enabled(other_settings):
    print('Warning: the sdd plugin is still enabled. After reviewing the flat snapshot, disable that pipeline plugin registration to avoid loading duplicate skills. Settings were preserved.', file=sys.stderr)
# bash, not sh: the hook script uses `set -o pipefail`, which dash (/bin/sh on
# Debian/Ubuntu) rejects.
cmd = 'bash "${CLAUDE_PROJECT_DIR}/.claude/hooks/remote-session-start.sh"'
script = 'remote-session-start.sh'
hooks = settings.setdefault('hooks', {}).setdefault('SessionStart', [])
# Match on the script path so a re-run replaces an older or hand-edited
# invocation (e.g. `sh ...`) instead of appending a duplicate.
found = False
for entry in hooks:
    for h in entry.get('hooks', []):
        if script in h.get('command', ''):
            h['command'] = cmd
            found = True
if not found:
    hooks.append({'hooks': [{'type': 'command', 'command': cmd}]})
before = open(path, encoding='utf-8').read() if os.path.exists(path) else None
after = json.dumps(settings, indent=2) + '\n'
if before != after:
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(after)
    print(f"  Updated {path}")
PYEOF

# 4. Expose the skills to Antigravity (agy) and Codex, which scan .agents/skills/
#    and not .claude/skills/. A relative symlink keeps a single copy of the skills.
#    Never clobber an existing .agents/skills that is not already our link.
if [ "$WANT_AGY" = true ]; then
LINK="$TARGET/.agents/skills"
EXPECTED="../.claude/skills"
if [ -L "$LINK" ]; then
  if [ "$(readlink "$LINK")" = "$EXPECTED" ]; then
    echo "  .agents/skills symlink already in place"
  else
    echo "  Warning: foreign .agents/skills symlink left untouched; expose installed skills there manually." >&2
  fi
elif [ -e "$LINK" ]; then
  echo "  Warning: $LINK exists and is not a symlink to $EXPECTED; left as is." >&2
  echo "           agy / Codex will not see the sdd skills until you link or copy them there." >&2
else
  mkdir -p "$TARGET/.agents"
  ln -s "$EXPECTED" "$LINK"
  echo "  Linked .agents/skills -> $EXPECTED (agy / Antigravity / Codex discovery)"
fi
fi

# 4b. Codex uses the canonical Markdown roles; no copied agent definitions.
# MCP configuration is the only generated Codex block.
if [ "$WANT_CODEX" = true ]; then
  python3 "$CLAUDE_DIR/sdd/sync_mcp.py" --target "$TARGET"
  if [ -d "$TARGET/.codex/agents" ] && grep -rl 'Generated by agent-framework scripts/codex_adapt.py' "$TARGET/.codex/agents" >/dev/null 2>&1; then
    echo "Warning: legacy generated Codex agents remain untouched. Review and retire them manually; pipeline dispatchers now read the canonical Markdown roles." >&2
  fi
fi

# Existing project rules stay authoritative. Seed routing only for a fresh project,
# and never for a --local trial, which must leave nothing to commit.
if [ "$LOCAL" = false ] && [ ! -e "$TARGET/AGENTS.md" ] && [ ! -L "$TARGET/AGENTS.md" ]; then
  cp "$CLAUDE_DIR/templates/agent-routing.md" "$TARGET/AGENTS.md"
fi

# 4c. --local: keep every installed path out of git. info/exclude lives in the
#     common git dir, so linked worktrees share it. Re-runs add no duplicates.
if [ "$LOCAL" = true ]; then
  python3 - "$EXCLUDE_FILE" "${LOCAL_PATHS[@]}" <<'PYEOF'
import os, sys
path, wanted = sys.argv[1], ['/' + p for p in sys.argv[2:]]
header = '# sdd harness --local install (personal trial, never committed)'
lines = open(path, encoding='utf-8').read().splitlines() if os.path.exists(path) else []
missing = [p for p in wanted if p not in lines]
if missing:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a', encoding='utf-8') as fh:
        if lines and lines[-1].strip():
            fh.write('\n')
        if header not in lines:
            fh.write(header + '\n')
        fh.write('\n'.join(missing) + '\n')
print(f'  Excluded the installed paths from git in {path}')
PYEOF
fi

# 4d. Keep short-lived files out of git. Flat: the managed block goes to .gitignore, and
#     any block left in the repository's info/exclude by a --local install is removed.
#     --local: the block goes to info/exclude only; .gitignore is never touched.
SHORT_LIVED=()
while IFS= read -r sl_pattern; do SHORT_LIVED+=("$sl_pattern"); done < <(short_lived_paths "$TARGET")
if [ "$LOCAL" = true ]; then
  mkdir -p "$(dirname "$EXCLUDE_FILE")"
  write_managed_block "$EXCLUDE_FILE" "${SHORT_LIVED[@]}"
else
  write_managed_block "$TARGET/.gitignore" "${SHORT_LIVED[@]}"
  if git -C "$TARGET" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    remove_managed_block "$(exclude_file "$TARGET")"
  fi
fi
report_tracked "$TARGET" "${SHORT_LIVED[@]}"

# 5. Write a version stamp so consumers can detect when an update is available.
printf '%s\n' "$HARNESS_VERSION" > "$CLAUDE_DIR/sdd/.harness-version"

echo ""
EXTRAS=""
[ "$WITH_GAME_ART" = true ] && EXTRAS="$EXTRAS + game-art plugin"
[ "$WITH_UI_DESIGN" = true ] && EXTRAS="$EXTRAS + ui-design plugin"
if [ -n "$EXTRAS" ]; then
  echo "Done. sdd harness v${HARNESS_VERSION}${EXTRAS} installed into .claude/."
else
  echo "Done. sdd harness v${HARNESS_VERSION} installed into .claude/ (skills, agents, standards, templates, config, hook)."
fi
echo ""
echo "Next steps:"
if [ "$LOCAL" = true ]; then
  echo "  Nothing to commit: this --local install is excluded from git."
  echo "  To share it with a linked worktree that has no .claude of its own:"
  echo "    ln -s \"$(realpath "$TARGET")/.claude\" <worktree>/.claude"
else
  echo "  cd \"$(realpath "$TARGET")\""
  echo "  git add AGENTS.md .gitignore .claude/ $([ "$WANT_AGY" = true ] && echo .agents/) $([ "$WANT_CODEX" = true ] && echo .codex/)"
  echo "  git commit -m 'chore: install sdd harness (flat) v${HARNESS_VERSION}'"
fi
echo ""
if [ "$WANT_CODEX" = true ]; then
  echo "Commit .codex/ and .agents/ too. Codex loads project .codex/ config only for a trusted project."
  echo "After changing .mcp.json: python3 .claude/sdd/sync_mcp.py (or --check for drift). Requires Python 3.11+ or tomli; servers Codex cannot express are skipped with a warning."
  echo "Then open Claude Code or Codex and run /sdd-init (Codex: \$sdd-init)."
else
  echo "Then open Claude Code and run /sdd-init."
fi
echo "To update later, re-run this script from an updated harness checkout."
