#!/usr/bin/env bash
#
# install-paths.sh — verify every route a consumer can use to install the
# framework. CI runs this on every pull request; it also runs locally and never
# touches your ~/.claude (marketplace checks use a throwaway CLAUDE_CONFIG_DIR).
#
#   flat         scripts/install-skills.sh into an empty project: skills, agents,
#                hook, version stamp; a re-run is idempotent and keeps local
#                edits; --with-game-art adds game-art (--with-render is its alias); a render install
#                moves to game-art-* keeping edits; --with-ui-design adds ui-design; --dry-run writes nothing; a project's own skills survive;
#                --local leaves nothing to commit, even from a worktree symlinked to it;
#                --status reports drift (add/update/remove, edits, conflicts, pending merges, MCP) read-only
#   vendor       scripts/vendor.sh: the vendored marketplace installs sdd@<key>
#                at this repo's version; --dry-run writes nothing
#   marketplace  install every plugin from this repo's marketplace into an empty
#                project and check its version
#
# Usage: tests/install-paths.sh [flat|vendor|marketplace ...]   (default: all)
# Needs git and python3; "vendor" and "marketplace" also need the claude CLI.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MARKETPLACE="$ROOT/.claude-plugin/marketplace.json"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

FAILS=0
pass() { echo "  ok    $*"; }
fail() { echo "  FAIL  $*"; FAILS=$((FAILS + 1)); }
check() { local msg="$1"; shift; if "$@" >/dev/null 2>&1; then pass "$msg"; else fail "$msg"; fi; }
SKIPS=0
skip() { echo "  skip  $*"; SKIPS=$((SKIPS + 1)); }
have_toml() { python3 -c 'import sys
try:
    import tomllib
except ImportError:
    import tomli' >/dev/null 2>&1; }
py_version() { python3 -c 'import platform; print(platform.python_version())'; }

mp() { python3 -c "import json,sys; m=json.load(open('$MARKETPLACE')); $1"; }
MP_NAME="$(mp 'print(m["name"])')"
SDD_VERSION="$(python3 -c "import json;print(json.load(open('$ROOT/plugins/sdd/.claude-plugin/plugin.json'))['version'])")"
SDD_SKILLS="$(find "$ROOT/plugins/sdd/skills" -name SKILL.md | wc -l)"
SDD_AGENTS="$(ls "$ROOT/plugins/sdd/agents" | wc -l)"

new_project() { local d="$WORK/$1"; mkdir -p "$d"; git -C "$d" init -q; echo "$d"; }

isolated_claude() {
  command -v claude >/dev/null 2>&1 || { fail "claude CLI on PATH"; return 1; }
  export CLAUDE_CONFIG_DIR="$WORK/claude-config-$1"; mkdir -p "$CLAUDE_CONFIG_DIR"
}


# Simulate a pre-0.20 (unprefixed) install: rename each flat skill dir back to its
# source name, restore its SKILL.md name:, and rename the manifest keys (rehashing
# SKILL.md so it counts as unedited). Robust in CI: needs no old tag.
downgrade() {
  python3 - "$1/.claude" "$ROOT/plugins" <<'PY'
import hashlib, json, os, re, sys
claude, plugins = sys.argv[1:3]
mf = os.path.join(claude, 'sdd', '.harness-manifest')
data = json.load(open(mf))
back = {}
for plug in ('sdd',):
    for s in os.listdir(os.path.join(plugins, plug, 'skills')):
        flat = s if s.startswith(plug + '-') else plug + '-' + s
        if flat != s:
            back[flat] = s
files = {}
for key, h in data['files'].items():
    parts = key.split('/')
    if parts[0] == 'skills' and parts[1] in back:
        old = back[parts[1]]
        newkey = '/'.join(['skills', old] + parts[2:])
        src, dst = os.path.join(claude, key), os.path.join(claude, newkey)
        if os.path.exists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.rename(src, dst)
            if len(parts) == 3 and parts[2] == 'SKILL.md':
                t = open(dst, newline='').read()
                t = re.sub(r'(?m)^name: .*$', 'name: ' + old, t, count=1)
                open(dst, 'w', newline='').write(t)
                h = hashlib.sha256(t.encode()).hexdigest()
        key = newkey
    files[key] = h
for flat in back:
    d = os.path.join(claude, 'skills', flat)
    if os.path.isdir(d):
        os.rmdir(d) if not os.listdir(d) else None
data['files'] = files
json.dump(data, open(mf, 'w'), indent=2)
PY
  find "$1/.claude/skills" -mindepth 1 -type d -empty -delete 2>/dev/null
}

# Simulate an install of the former render plugin (flat names render-*), from a game-art
# install made by the new installer: rename the game-art skill dirs back to their render
# names (render-init for game-art-init), restore each SKILL.md name: and rehash it, and
# rename the manifest keys. The body text stays as the new release wrote it, as downgrade does.
as_render_flat() {
  python3 - "$1/.claude" <<'PY'
import hashlib, json, os, re, sys
claude = sys.argv[1]
mf = os.path.join(claude, 'sdd', '.harness-manifest')
data = json.load(open(mf))
former = {'game-art-frames': 'render-frames', 'game-art-tune': 'render-tune',
          'game-art-trap': 'render-trap', 'game-art-dcg': 'render-dcg', 'game-art-init': 'render-init'}
files = {}
for key, h in data['files'].items():
    parts = key.split('/')
    if parts[0] == 'skills' and parts[1] in former:
        old = former[parts[1]]
        newkey = '/'.join(['skills', old] + parts[2:])
        src, dst = os.path.join(claude, key), os.path.join(claude, newkey)
        if os.path.exists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.rename(src, dst)
            if len(parts) == 3 and parts[2] == 'SKILL.md':
                t = open(dst, newline='').read()
                t = re.sub(r'(?m)^name: .*$', 'name: ' + old, t, count=1)
                open(dst, 'w', newline='').write(t)
                h = hashlib.sha256(t.encode()).hexdigest()
        key = newkey
    files[key] = h
data['files'] = files
json.dump(data, open(mf, 'w'), indent=2)
PY
  find "$1/.claude/skills" -mindepth 1 -type d -empty -delete 2>/dev/null
}

# ── flat ─────────────────────────────────────────────────────────────────────
test_flat_codex() {
  local install="$ROOT/scripts/install-skills.sh"
  # Codex: shared Markdown roles, discovery link, and managed MCP configuration.
  local c; c="$(new_project codex)"
  printf '%s\n' '{"mcpServers":{"gh":{"type":"http","url":"https://x.test/mcp","headers":{"Authorization":"Bearer ${GH_TOKEN}"}},"pw":{"command":"npx","args":["pw"],"env":{"A":"b"}}}}' > "$c/.mcp.json"
  printf '[features]\nfoo = true\n' > "$c/.codex-seed"; mkdir -p "$c/.codex"; mv "$c/.codex-seed" "$c/.codex/config.toml"
  "$install" --harness claude,codex "$c" >/dev/null 2>&1
  check "codex: no generated role files" test ! -e "$c/.codex/agents"
  check "codex: .agents/skills lists sdd-ship" bash -c "ls '$c/.agents/skills/' | grep -qx sdd-ship"
  check "codex: closing hint says \$sdd-init" bash -c "'$install' --harness claude,codex '$c' 2>&1 | grep -qF '\$sdd-init'"
  check "codex: canonical critic role available" test -f "$c/.claude/agents/critic.md"
  check "codex: .agents/skills reaches the skills" test -f "$c/.agents/skills/sdd-ship/SKILL.md"
  check "codex: config.toml parses, keeps existing keys, mirrors .mcp.json" \
    python3 -c "import sys; toml=__import__('tomllib' if sys.version_info >= (3, 11) else 'tomli'); d=toml.load(open('$c/.codex/config.toml','rb')); m=d['mcp_servers']; sys.exit(not(d['features']['foo'] and m['gh']['bearer_token_env_var']=='GH_TOKEN' and m['pw']['command']=='npx'))"
  git -C "$c" add -A && git -C "$c" -c user.name=t -c user.email=t@t commit -qm installed
  "$install" --harness claude,codex "$c" >/dev/null 2>&1
  check "codex: re-run is idempotent" test -z "$(git -C "$c" status --porcelain)"
  rm "$c/.mcp.json"; "$install" --harness codex "$c" >/dev/null 2>&1
  check "codex: dropping .mcp.json removes the generated block" bash -c "! grep -q mcp_servers '$c/.codex/config.toml' && grep -q foo '$c/.codex/config.toml'"
  # Malformed MCP input fails before writing any consumer snapshot.
  local u; u="$(new_project codex-odd)"
  printf '%s\n' '{"mcpServers":{"broken":{"args":["no command"]}}}' > "$u/.mcp.json"
  check "codex: malformed MCP input fails without mutation" bash -c '
    ! "$1" --harness codex "$2" >/dev/null 2>&1 && test ! -e "$2/.claude" && test ! -e "$2/.codex"
  ' _ "$install" "$u"
  # A server Codex cannot express is skipped with a warning; the install still succeeds.
  local w; w="$(new_project codex-skip)"
  printf '%s\n' '{"mcpServers":{"dyn":{"url":"https://d.test/mcp","headersHelper":"echo {}"},"ok":{"url":"https://o.test/mcp"}}}' > "$w/.mcp.json"
  check "codex: unsupported MCP server is skipped with a warning" bash -c '
    out="$("$1" --harness codex "$2" 2>&1)" && printf "%s" "$out" | grep -q "skipped server dyn" &&
    python3 -c "import sys; toml=__import__(\"tomllib\" if sys.version_info >= (3, 11) else \"tomli\"); m=toml.load(open(sys.argv[1],\"rb\"))[\"mcp_servers\"]; sys.exit(set(m)!={\"ok\"})" "$2/.codex/config.toml"
  ' _ "$install" "$w"
  printf '%s\n' '{"mcpServers":{"hosted":{"serverUrl":"https://s.test/mcp"}}}' > "$u/.mcp.json"
  "$install" --harness codex "$u" >/dev/null 2>&1
  check "codex: installed standalone sync helper detects no drift" python3 "$u/.claude/sdd/sync_mcp.py" --target "$u" --check
  printf '%s\n' '{"mcpServers":{}}' > "$u/.mcp.json"
  python3 "$u/.claude/sdd/sync_mcp.py" --target "$u" >/dev/null 2>&1
  check "codex: standalone sync removes retired entries" test ! -e "$u/.codex/config.toml"
}

test_flat() {
  echo "== flat"
  local install="$ROOT/scripts/install-skills.sh" p
  p="$(new_project flat)"
  if ! "$install" "$p" >"$WORK/flat.log" 2>&1; then
    fail "install-skills.sh exits 0"; sed 's/^/        /' "$WORK/flat.log"; return
  fi
  pass "install-skills.sh exits 0"
  # The printed git add must stage the managed .gitignore block with the harness.
  check "flat next steps: git add stages .gitignore with AGENTS.md and .claude/" \
    grep -q '^  git add AGENTS.md .gitignore .claude/' "$WORK/flat.log"
  check "$SDD_SKILLS sdd skills"    test "$(find "$p/.claude/skills" -name SKILL.md | wc -l)" -eq "$SDD_SKILLS"
  check "$SDD_AGENTS agents"        test "$(ls "$p/.claude/agents" | wc -l)" -eq "$SDD_AGENTS"
  check "hook script copied"        test -f "$p/.claude/hooks/remote-session-start.sh"
  check "hook declared once"        test "$(grep -c remote-session-start "$p/.claude/settings.json")" -eq 1
  check ".harness-version = $SDD_VERSION" grep -qx "$SDD_VERSION" "$p/.claude/sdd/.harness-version"
  check "no plugin-root paths left" bash -c "! grep -rq 'CLAUDE_PLUGIN_ROOT' '$p/.claude/skills' '$p/.claude/agents'"
  check "no /sdd: skill names left" bash -c "! grep -rE '/sdd:[a-z<]' '$p/.claude' | grep -v 'when installed as a plugin'"
  check "plugin-root rewrite adds no duplicate lines" \
    test "$(grep -cx '.claude/skills/\*/SKILL.md' "$p/.claude/skills/sdd-lint-harness/SKILL.md")" -eq 1
  check "manifest written"          test -s "$p/.claude/sdd/.harness-manifest"

  # Flat names: every skill carries its plugin prefix, and text follows.
  local sk="$p/.claude/skills"
  check "sdd-ship installed with name: sdd-ship" grep -qx 'name: sdd-ship' "$sk/sdd-ship/SKILL.md"
  check "no unprefixed ship/ dir" test ! -e "$sk/ship"
  check "every skill dir starts sdd-" bash -c "! ls '$sk' | grep -v '^sdd-'"
  check "no double prefix: sdd-init keeps its name" \
    bash -c "grep -qx 'name: sdd-init' '$sk/sdd-init/SKILL.md' && ! ls '$sk' | grep -q '^sdd-sdd-'"
  check "no source-form skill invocations left in installed markdown" python3 - "$ROOT/plugins/sdd/skills" "$p/.claude" <<'PY'
import os, re, sys
src, root = sys.argv[1:3]
names = sorted((n for d in (src, os.path.join(os.path.dirname(os.path.dirname(src)), 'game-art', 'skills')) for n in os.listdir(d)
                if not n.startswith(('sdd-', 'game-art-'))), key=len, reverse=True)
rx = re.compile(r"(?<![^\s`(\['\"])([/$])(?:(?:sdd|game-art|render):)?(" + '|'.join(map(re.escape, names)) + r")(?![\w/-]|\.\w)")
bad = []
for base in ('skills', 'agents', 'standards', 'templates/agent-routing.md'):
    path = os.path.join(root, base)
    files = [path] if path.endswith('.md') else [os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs if f.endswith('.md')]
    for f in files:
        text = open(f, encoding='utf-8').read()
        for m in rx.finditer(text):
            if text[m.end():].startswith('` when installed as a plugin'):
                continue
            bad.append((f, m.group(0)))
for b in bad[:10]:
    print(b)
sys.exit(1 if bad else 0)
PY
  check "no source-form invocations in installed evaluations JSON (still valid JSON)" python3 - "$ROOT/plugins/sdd/skills" "$p/.claude/skills" <<'PY'
import glob, json, os, re, sys
src, root = sys.argv[1:3]
names = sorted((n for n in os.listdir(src) if not n.startswith('sdd-')), key=len, reverse=True)
rx = re.compile(r"(?<![^\s`(\['\"])([/$])(?:sdd:)?(" + '|'.join(map(re.escape, names)) + r")(?![\w/-]|\.\w)")
files = glob.glob(os.path.join(root, '*', 'evaluations', '*.json'))
bad = [f for f in files if (json.load(open(f)) is None) or rx.search(open(f, encoding='utf-8').read())]
print(bad[:5])
sys.exit(1 if bad or not files else 0)
PY
  check "longest-first: /sdd-qa-explore and /sdd-review-diff intact, no mangling" \
    bash -c "grep -rqF '/sdd-qa-explore' '$p/.claude' && grep -rqF '/sdd-review-diff' '$p/.claude' && ! grep -rqE 'sdd-sdd-|/sdd-qa-explore-explore|/sdd-qa -explore|/sdd-review-pr-diff' '$p/.claude'"
  # The plugin-note exception: a renamed skill followed by the note stays verbatim.
  local h="$WORK/harness-note" hp; hp="$(new_project note)"
  mkdir -p "$h" && cp -r "$ROOT/scripts" "$ROOT/plugins" "$h/"
  printf '\nSee `/sdd:ship` when installed as a plugin; otherwise /sdd:ship.\n' >> "$h/plugins/sdd/skills/plan/SKILL.md"
  "$h/scripts/install-skills.sh" "$hp" >/dev/null 2>&1
  check "plugin note kept verbatim for a renamed skill, plain use rewritten" \
    grep -qxF 'See `/sdd:ship` when installed as a plugin; otherwise /sdd-ship.' "$hp/.claude/skills/sdd-plan/SKILL.md"
  # Bytecode a source checkout picks up from running its own tests is never installed.
  local hb="$WORK/harness-pyc" hbp; hbp="$(new_project pyc)"
  mkdir -p "$hb" && cp -r "$ROOT/scripts" "$ROOT/plugins" "$hb/"
  mkdir -p "$hb/plugins/sdd/skills/triage-pr/scripts/__pycache__" "$hb/plugins/sdd/scripts/__pycache__"
  echo x > "$hb/plugins/sdd/skills/triage-pr/scripts/__pycache__/triage.cpython-313.pyc"
  echo x > "$hb/plugins/sdd/scripts/__pycache__/gate.cpython-313.pyc"
  echo x > "$hb/plugins/sdd/scripts/stray.pyc"
  "$hb/scripts/install-skills.sh" "$hbp" >/dev/null 2>&1
  check "no __pycache__ or .pyc installed or in the manifest" \
    bash -c "test -z \"\$(find '$hbp/.claude' -name __pycache__ -o -name '*.pyc')\" && ! grep -qE 'pycache|\.pyc' '$hbp/.claude/sdd/.harness-manifest'"
  check "triage-pr script path prefixed" \
    bash -c "grep -q '.claude/skills/sdd-triage-pr/scripts' '$sk/sdd-triage-pr/SKILL.md' && ! grep -rq '.claude/skills/triage-pr/' '$p/.claude'"
  check "non-invocations untouched (docs/specs/<domain>/tasks.md)" grep -q 'docs/specs/<domain>/tasks.md' "$p/.claude/agents/planner.md"
  check "plugin note survives" grep -rq 'when installed as a plugin' "$sk/sdd-init/SKILL.md"
  check "seeded AGENTS.md names /sdd-ship and \$sdd-ship" \
    bash -c "grep -q '/sdd-ship' '$p/AGENTS.md' && grep -qF '\$sdd-ship' '$p/AGENTS.md' && ! grep -q '\`/ship\`' '$p/AGENTS.md'"
  check "closing hint says /sdd-init" grep -q 'run /sdd-init' "$WORK/flat.log"
  check "sdd-init names both flat-install markers" \
    bash -c "grep -q 'skills/sdd-ship/SKILL.md' '$sk/sdd-init/SKILL.md' && grep -q 'skills/ship/SKILL.md' '$sk/sdd-init/SKILL.md'"
  check "docs give /sdd-ship for flat installs" \
    bash -c "grep -q '/sdd-ship' '$ROOT/docs/installation.md' && grep -q '/sdd-ship' '$ROOT/docs/plugins.md'"
  check "plugin source keeps name: ship" bash -c "head -3 '$ROOT/plugins/sdd/skills/ship/SKILL.md' | grep -qx 'name: ship'"
  # The prefix arrived in sdd 0.20.0 / render 0.3.0 (game-art 0.4.0 is the render plugin renamed);
  # both manifests must agree on a version at least that.
  check "sdd >= 0.20.0 and game-art >= 0.4.0, same in both manifests" python3 - "$ROOT" <<'PY'
import json, sys
root = sys.argv[1]
v = lambda s: tuple(int(x) for x in s.split("."))
m = {x['name']: x['version'] for x in json.load(open(f'{root}/.claude-plugin/marketplace.json'))['plugins']}
sdd = json.load(open(f'{root}/plugins/sdd/.claude-plugin/plugin.json'))['version']
game_art = json.load(open(f'{root}/plugins/game-art/.claude-plugin/plugin.json'))['version']
sys.exit(not (m['sdd'] == sdd and m['game-art'] == game_art and v(sdd) >= (0, 20, 0) and v(game_art) >= (0, 4, 0)))
PY
  check "marketplace renames.render is game-art" \
    bash -c "python3 -c \"import json,sys; sys.exit(json.load(open('$MARKETPLACE')).get('renames',{}).get('render') != 'game-art')\""

  git -C "$p" add -A && git -C "$p" -c user.name=t -c user.email=t@t commit -qm installed
  "$install" "$p" >/dev/null 2>&1
  check "re-run is idempotent" test -z "$(git -C "$p" status --porcelain)"

  # Settings are read and written as UTF-8 whatever the locale (non-ASCII survives a C-locale run).
  local u="$(new_project flat-utf8)"
  mkdir -p "$u/.claude"
  printf '{"note": "caf\xc3\xa9 \xe2\x9c\x93"}\n' > "$u/.claude/settings.json"
  check "non-ASCII settings.json survives a C-locale install" \
    env LC_ALL=C LANG=C PYTHONUTF8=0 PYTHONCOERCECLOCALE=0 PYTHONIOENCODING=ascii "$install" "$u"
  check "non-ASCII value preserved and hook declared" python3 - "$u/.claude/settings.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding='utf-8'))
sys.exit(not (d['note'] == 'caf\u00e9 \u2713' and 'remote-session-start' in json.dumps(d)))
PY

  # Local edits survive a re-run; the manifest is what tells them from upstream changes.
  local ship="$p/.claude/skills/sdd-ship/SKILL.md" m="$p/.claude/sdd/.harness-manifest"
  echo "local edit" >> "$ship"
  "$install" "$p" >/dev/null 2>&1
  check "re-run keeps a local edit" grep -qx "local edit" "$ship"
  check "no upstream copy when upstream is unchanged" test ! -e "$p/.claude/sdd/upstream"
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); d['files']['skills/sdd-ship/SKILL.md']='0'*64; json.dump(d,open(sys.argv[1],'w'))" "$m"
  "$install" "$p" >/dev/null 2>&1
  check "edited + upstream-changed: local kept" grep -qx "local edit" "$ship"
  check "edited + upstream-changed: upstream copy saved" test -f "$p/.claude/sdd/upstream/skills/sdd-ship/SKILL.md"
  "$install" --overwrite-local "$p" >/dev/null 2>&1
  check "--overwrite-local replaces the edit" bash -c "! grep -qx 'local edit' '$ship'"

  # A file the release stops shipping is removed, unless it was edited.
  mkdir -p "$p/.claude/skills/retired" && echo "old" > "$p/.claude/skills/retired/SKILL.md"
  echo "old2" > "$p/.claude/agents/retired-agent.md"
  python3 - "$m" "$p/.claude" <<'PY'
import hashlib, json, sys
d = json.load(open(sys.argv[1]))
d['files']['skills/retired/SKILL.md'] = hashlib.sha256(b'old\n').hexdigest()
d['files']['agents/retired-agent.md'] = hashlib.sha256(b'edited-since\n').hexdigest()
json.dump(d, open(sys.argv[1], 'w'))
PY
  "$install" "$p" >/dev/null 2>&1
  check "unedited retired file removed" test ! -e "$p/.claude/skills/retired"
  check "edited retired file kept" test -f "$p/.claude/agents/retired-agent.md"

  check "gate scripts installed" test -x "$p/.claude/scripts/gate-design.py"
  check "gate-review installed" test -x "$p/.claude/scripts/gate-review.py"

  local r; r="$(new_project game-art)"
  "$install" --with-game-art "$r" >/dev/null 2>&1
  check "--with-game-art adds game-art skills" test -f "$r/.claude/skills/game-art-frames/SKILL.md"
  check "--with-game-art adds dcg skill" test -f "$r/.claude/skills/game-art-dcg/SKILL.md"
  check "--with-game-art names: game-art-frames, game-art-init, no double prefix" \
    bash -c "grep -qx 'name: game-art-frames' '$r/.claude/skills/game-art-frames/SKILL.md' && grep -qx 'name: game-art-init' '$r/.claude/skills/game-art-init/SKILL.md' && test ! -e '$r/.claude/skills/game-art-game-art-init' && test ! -e '$r/.claude/skills/frames' && test ! -e '$r/.claude/skills/render-frames'"
  check "--with-game-art: no source-form game-art invocations or paths" \
    bash -c "! grep -rnE '[/$](game-art:)?(frames|tune|trap|dcg|director|model-3d|draw-2d)([^[:alnum:]/._-]|\$)|\.claude/skills/(frames|tune|trap|dcg|director|model-3d|draw-2d|game-art-init)/' '$r/.claude' | grep -v 'when installed as a plugin'"
  check "--with-game-art: /game-art-frames and /game-art-tune referenced" \
    bash -c "grep -rqF '/game-art-frames' '$r/.claude/skills' && grep -rqF '/game-art-tune' '$r/.claude/skills'"
  check "--with-game-art: no /game-art:, /sdd: or /render: invocation left (except plugin notes)" python3 - "$r/.claude" <<'PY'
import os, re, sys
rx = re.compile(r"(?<![^\s`(\['\"])[/$](?:sdd|game-art|render):[a-z][\w-]*")
bad = []
for d, _, fs in os.walk(sys.argv[1]):
    for f in fs:
        if not f.endswith('.md'):
            continue
        p = os.path.join(d, f)
        t = open(p, encoding='utf-8').read()
        for m in rx.finditer(t):
            if not t.startswith('` when installed as a plugin', m.end()):
                bad.append(p + ': ' + m.group(0))
print('\n'.join(bad))
sys.exit(1 if bad else 0)
PY
  check "--with-game-art names: director, model-3d, draw-2d carry the prefix" \
    bash -c "for n in game-art-director game-art-model-3d game-art-draw-2d; do grep -qx \"name: \$n\" '$r/.claude/skills/'\$n/SKILL.md || exit 1; done; grep -qF '/game-art-model-3d' '$r/.claude/skills/game-art-director/SKILL.md' && grep -qF '/game-art-draw-2d' '$r/.claude/skills/game-art-director/SKILL.md'"
  check "--with-game-art adds dcg standard" test -f "$r/.claude/standards/digital-content-generation.md"
  # --with-render is the former name of the flag: it still installs game-art, and no render- dir.
  local ra; ra="$(new_project render-alias)"
  "$install" --with-render "$ra" >/dev/null 2>&1
  check "--with-render (alias) installs game-art-frames and game-art-init" \
    bash -c "test -f '$ra/.claude/skills/game-art-frames/SKILL.md' && test -f '$ra/.claude/skills/game-art-init/SKILL.md'"
  check "--with-render (alias) creates no render- skill dir" bash -c "! ls '$ra/.claude/skills' | grep -q '^render-'"

  local d; d="$(new_project dry)"
  "$install" --dry-run --harness codex "$d" >/dev/null 2>&1
  check "--dry-run writes nothing" bash -c "test ! -e '$d/.claude' && test ! -e '$d/.codex'"

  # --dry-run plans the short-lived block: .gitignore for a flat install, and the
  # untrack report in both modes. It writes nothing, not even the block.
  local df; df="$(new_project dry-flat)"
  "$install" --dry-run "$df" >"$WORK/dry-flat.log" 2>&1
  check "flat --dry-run writes nothing, not even .gitignore" \
    bash -c "test ! -e '$df/.claude' && test ! -e '$df/.gitignore'"
  check "flat --dry-run plans the short-lived block in .gitignore" \
    grep -qE 'write the short-lived files block to .*/\.gitignore \(and remove it from info/exclude\)$' "$WORK/dry-flat.log"
  check "flat --dry-run plans the tracked short-lived report" \
    grep -qxF '  - report tracked short-lived files with the command that untracks them' "$WORK/dry-flat.log"

  # Codex MCP sync validates TOML, which needs Python 3.11+ (tomllib) or tomli.
  if have_toml; then
    test_flat_codex
  elif [ -n "${CI:-}" ]; then
    fail "codex: python3 $(py_version) has no tomllib or tomli (CI must run Python 3.11+)"
  else
    skip "codex checks: python3 $(py_version) has no tomllib or tomli; install Python 3.11+ or 'pip install tomli' to run them (CI runs them)"
  fi
  local n; n="$(new_project no-codex)"; "$install" "$n" >/dev/null 2>&1
  check "default install writes no .codex/" test ! -e "$n/.codex"
  check "unknown harness is rejected" bash -c "! '$install' --harness bogus '$n'"

  # --local: a personal trial that leaves nothing to commit, shared with worktrees by a symlink.
  local l; l="$(new_project local)"
  echo "app" > "$l/README.md"
  git -C "$l" add -A && git -C "$l" -c user.name=t -c user.email=t@t commit -qm base
  local exclude="$l/.git/info/exclude"
  cp "$exclude" "$WORK/exclude.before" 2>/dev/null || : > "$WORK/exclude.before"
  "$install" --dry-run --local "$l" >/dev/null 2>&1
  check "--local --dry-run writes nothing" \
    bash -c "test ! -e '$l/.claude' && cmp -s '$exclude' '$WORK/exclude.before'"
  "$install" --dry-run --local "$l" >"$WORK/dry-local.log" 2>&1
  check "--local --dry-run plans the short-lived block in info/exclude" \
    grep -qE 'write the short-lived files block to .*info/exclude$' "$WORK/dry-local.log"
  check "--local --dry-run plans no .gitignore block" \
    bash -c "! grep -q 'short-lived files block to .*\.gitignore' '$WORK/dry-local.log'"
  check "--local --dry-run plans the tracked short-lived report" \
    grep -qxF '  - report tracked short-lived files with the command that untracks them' "$WORK/dry-local.log"
  if "$install" --local "$l" >"$WORK/local.log" 2>&1; then pass "--local exits 0"
  else fail "--local exits 0"; sed 's/^/        /' "$WORK/local.log"; fi
  check "--local installs the skills" test -f "$l/.claude/skills/sdd-ship/SKILL.md"
  check "--local leaves a clean git status" test -z "$(git -C "$l" status --porcelain)"
  check "--local declares the hook in settings.local.json" \
    test "$(grep -c remote-session-start "$l/.claude/settings.local.json")" -eq 1
  check "--local writes no settings.json" test ! -e "$l/.claude/settings.json"
  check "--local seeds no AGENTS.md" test ! -e "$l/AGENTS.md"
  "$install" --local "$l" >/dev/null 2>&1
  check "--local re-run adds no duplicate excludes" test "$(grep -cx '/.claude/skills' "$exclude")" -eq 1
  local wt="$WORK/local-wt"
  git -C "$l" worktree add -q "$wt" -b trial
  ln -s "$l/.claude" "$wt/.claude"
  check "--local: a worktree symlinked to the install stays clean" test -z "$(git -C "$wt" status --porcelain)"
  local t; t="$(new_project local-tracked)"
  mkdir -p "$t/.claude/skills/team" && echo "team" > "$t/.claude/skills/team/SKILL.md"
  git -C "$t" add -A && git -C "$t" -c user.name=t -c user.email=t@t commit -qm base
  check "--local refuses when it would change tracked files" bash -c "! '$install' --local --force '$t'"
  check "--local refusal writes nothing" test ! -e "$t/.claude/skills/sdd-ship"

  local o; o="$(new_project own)"
  mkdir -p "$o/.claude/skills/my-own-skill" && echo "own" > "$o/.claude/skills/my-own-skill/SKILL.md"
  "$install" "$o" >/dev/null 2>&1
  check "refuses a foreign .claude/ without --force" test ! -f "$o/.claude/skills/sdd-ship/SKILL.md"
  "$install" --force "$o" >/dev/null 2>&1
  check "--force installs alongside the project's own skills" \
    bash -c "test -f '$o/.claude/skills/sdd-ship/SKILL.md' && grep -qx own '$o/.claude/skills/my-own-skill/SKILL.md'"

  # ── upgrade from an unprefixed install ──
  local u1 u1c
  u1="$(new_project up-clean)"; "$install" "$u1" >/dev/null 2>&1; downgrade "$u1"
  check "simulated old install has ship/ and no sdd-ship/" bash -c "test -f '$u1/.claude/skills/ship/SKILL.md' && test ! -e '$u1/.claude/skills/sdd-ship'"
  "$install" "$u1" >"$WORK/up1.out" 2>"$WORK/up1.err"; u1c=$?
  check "story 4: upgrade exits 0" test "$u1c" -eq 0
  check "story 4: sdd-ship moved, name flat" grep -qx 'name: sdd-ship' "$u1/.claude/skills/sdd-ship/SKILL.md"
  check "story 4: no unprefixed skill dirs left" bash -c "! ls '$u1/.claude/skills' | grep -v '^sdd-'"
  check "story 4: manifest has no skills/ship/ keys" bash -c "! grep -q '\"skills/ship/' '$u1/.claude/sdd/.harness-manifest'"
  check "story 4: Renamed line printed" grep -qxF '  Renamed skills/ship/ -> skills/sdd-ship/' "$WORK/up1.out"
  check "story 4: no legacy warning" bash -c "! grep -q 'legacy skill directory' '$WORK/up1.err'"
  check "story 4: closing says /sdd-init" grep -q 'run /sdd-init' "$WORK/up1.out"
  git -C "$u1" add -A && git -C "$u1" -c user.name=t -c user.email=t@t commit -qm up
  "$install" "$u1" >"$WORK/up1b.out" 2>"$WORK/up1b.err"
  check "story 8: re-run is quiet (no Renamed, no warning, no changes)" \
    bash -c "! grep -q Renamed '$WORK/up1b.out' && ! test -s '$WORK/up1b.err' && test -z \"\$(git -C '$u1' status --porcelain)\""

  # Story 5: edited SKILL.md keeps the edit under the flat dir with the flat name.
  local u2; u2="$(new_project up-edit)"; "$install" "$u2" >/dev/null 2>&1; downgrade "$u2"
  echo "my edit" >> "$u2/.claude/skills/ship/SKILL.md"
  "$install" "$u2" >"$WORK/up2.out" 2>"$WORK/up2.err"
  check "story 5: edit kept under sdd-ship with flat name" \
    bash -c "grep -qx 'my edit' '$u2/.claude/skills/sdd-ship/SKILL.md' && grep -qx 'name: sdd-ship' '$u2/.claude/skills/sdd-ship/SKILL.md' && test ! -e '$u2/.claude/skills/ship'"
  check "story 5: upstream copy saved" test -f "$u2/.claude/sdd/upstream/skills/sdd-ship/SKILL.md"
  check "story 5: conflict block lists skills/sdd-ship/SKILL.md" grep -q 'skills/sdd-ship/SKILL.md' "$WORK/up2.err"

  # Story 5b: a pending upstream copy under the old path moves.
  local u3; u3="$(new_project up-pending)"; "$install" "$u3" >/dev/null 2>&1; downgrade "$u3"
  mkdir -p "$u3/.claude/sdd/upstream/skills/ship" && echo pending > "$u3/.claude/sdd/upstream/skills/ship/pending.md"
  "$install" "$u3" >/dev/null 2>&1
  check "story 5b: pending upstream copy moves" \
    bash -c "grep -qx pending '$u3/.claude/sdd/upstream/skills/sdd-ship/pending.md' && test ! -e '$u3/.claude/sdd/upstream/skills/ship'"

  # Existing destination: unedited old file deleted; edited one kept and warned.
  local u4; u4="$(new_project up-both)"; "$install" "$u4" >/dev/null 2>&1; downgrade "$u4"
  mkdir -p "$u4/.claude/skills/sdd-ship" && echo dest > "$u4/.claude/skills/sdd-ship/SKILL.md"
  mkdir -p "$u4/.claude/skills/sdd-plan" && echo dest > "$u4/.claude/skills/sdd-plan/SKILL.md"
  echo "edited" >> "$u4/.claude/skills/ship/SKILL.md"
  "$install" "$u4" >/dev/null 2>"$WORK/up4.err"
  check "both present: unedited old file deleted" test ! -e "$u4/.claude/skills/plan"
  check "both present: edited old file kept and dir warned" \
    bash -c "grep -qx edited '$u4/.claude/skills/ship/SKILL.md' && grep -qF 'Warning: legacy skill directory .claude/skills/ship/ left in place (holds files the installer did not move)' '$WORK/up4.err'"

  # Story 6: a user file in the old dir survives and is named.
  local u5 u5c; u5="$(new_project up-userfile)"; "$install" "$u5" >/dev/null 2>&1; downgrade "$u5"
  echo mine > "$u5/.claude/skills/ship/notes.md"
  "$install" "$u5" >/dev/null 2>"$WORK/up5.err"; u5c=$?
  check "story 6: exit 0, file survives, warning names dir" \
    bash -c "test $u5c -eq 0 && grep -qx mine '$u5/.claude/skills/ship/notes.md' && grep -qxF 'Warning: legacy skill directory .claude/skills/ship/ left in place (holds files the installer did not move)' '$WORK/up5.err' && test -f '$u5/.claude/skills/sdd-ship/SKILL.md' && test ! -e '$u5/.claude/skills/ship/SKILL.md'"

  # Story 7: no manifest -> warning, nothing moved or deleted.
  local u6 u6c; u6="$(new_project up-nomanifest)"; "$install" "$u6" >/dev/null 2>&1; downgrade "$u6"
  rm "$u6/.claude/sdd/.harness-manifest"
  "$install" "$u6" >/dev/null 2>"$WORK/up6.err"; u6c=$?
  check "story 7: no manifest exits 0 with the no-manifest warning" \
    bash -c "test $u6c -eq 0 && grep -qxF 'Warning: legacy skill directory .claude/skills/ship/ left in place (no .harness-manifest)' '$WORK/up6.err' && test -f '$u6/.claude/skills/ship/SKILL.md'"

  # Symlinked legacy dir: warned, never followed or moved.
  local u7; u7="$(new_project up-symlink)"; "$install" "$u7" >/dev/null 2>&1; downgrade "$u7"
  mv "$u7/.claude/skills/ship" "$WORK/ship-target"; ln -s "$WORK/ship-target" "$u7/.claude/skills/ship"
  "$install" "$u7" >/dev/null 2>"$WORK/up7.err"
  check "symlinked legacy dir: still a symlink, target intact, warned" \
    bash -c "test -L '$u7/.claude/skills/ship' && test -f '$WORK/ship-target/SKILL.md' && grep -qF 'legacy skill directory .claude/skills/ship/' '$WORK/up7.err'"

  # Edited SKILL.md without a name line moves byte-identical; CRLF name line keeps CRLF.
  local u8 u9; u8="$(new_project up-noname)"; "$install" "$u8" >/dev/null 2>&1; downgrade "$u8"
  printf 'no frontmatter here\nedited\n' > "$u8/.claude/skills/ship/SKILL.md"
  cp "$u8/.claude/skills/ship/SKILL.md" "$WORK/noname.expected"
  "$install" "$u8" >/dev/null 2>&1
  check "edited SKILL.md without a name line moves byte-identical" cmp -s "$WORK/noname.expected" "$u8/.claude/skills/sdd-ship/SKILL.md"
  u9="$(new_project up-crlf)"; "$install" "$u9" >/dev/null 2>&1; downgrade "$u9"
  printf -- '---\r\nname: ship\r\ndescription: x\r\n---\r\nbody\r\n' > "$u9/.claude/skills/ship/SKILL.md"
  "$install" "$u9" >/dev/null 2>&1
  check "CRLF name line replaced keeping CRLF" \
    bash -c "printf -- '---\r\nname: sdd-ship\r\ndescription: x\r\n---\r\nbody\r\n' | cmp -s - '$u9/.claude/skills/sdd-ship/SKILL.md'"

  # Interrupted upgrade: file moved by hand and edited, manifest still old.
  local u10; u10="$(new_project up-interrupted)"; "$install" "$u10" >/dev/null 2>&1; downgrade "$u10"
  mv "$u10/.claude/skills/ship/SKILL.md" "$WORK/hand.md"; rmdir "$u10/.claude/skills/ship" 2>/dev/null
  mkdir -p "$u10/.claude/skills/sdd-ship"; mv "$WORK/hand.md" "$u10/.claude/skills/sdd-ship/SKILL.md"
  echo "hand edit" >> "$u10/.claude/skills/sdd-ship/SKILL.md"
  "$install" "$u10" >/dev/null 2>&1
  check "interrupted upgrade: hand-moved edit kept, key renamed" \
    bash -c "grep -qx 'hand edit' '$u10/.claude/skills/sdd-ship/SKILL.md' && ! grep -q '\"skills/ship/SKILL.md' '$u10/.claude/sdd/.harness-manifest' && grep -q '\"skills/sdd-ship/SKILL.md' '$u10/.claude/sdd/.harness-manifest'"

  # Mutant guards: unedited old file with an older body is overwritten, not kept.
  local m1; m1="$(new_project up-oldbody)"; "$install" "$m1" >/dev/null 2>&1; downgrade "$m1"
  echo "older release body" >> "$m1/.claude/skills/ship/SKILL.md"
  python3 - "$m1/.claude" <<'PY'
import hashlib, json, sys
c = sys.argv[1]; mf = c + '/sdd/.harness-manifest'
d = json.load(open(mf)); d['files']['skills/ship/SKILL.md'] = hashlib.sha256(open(c + '/skills/ship/SKILL.md', 'rb').read()).hexdigest()
json.dump(d, open(mf, 'w'))
PY
  "$install" "$m1" >"$WORK/m1.out" 2>"$WORK/m1.err"
  check "unedited old SKILL.md with an older body: overwritten by the new release, no conflict" \
    bash -c "! grep -q 'older release body' '$m1/.claude/skills/sdd-ship/SKILL.md' && grep -qx 'name: sdd-ship' '$m1/.claude/skills/sdd-ship/SKILL.md' && test ! -e '$m1/.claude/sdd/upstream' && ! grep -q 'Kept local' '$WORK/m1.out' '$WORK/m1.err'"

  # An edited non-SKILL.md file (nested, with a name: line) moves byte-identical.
  local m2; m2="$(new_project up-nested)"; "$install" "$m2" >/dev/null 2>&1; downgrade "$m2"
  printf -- '---\nname: keep-me\n---\nedited\n' > "$m2/.claude/skills/triage-pr/scripts/triage.py"
  cp "$m2/.claude/skills/triage-pr/scripts/triage.py" "$WORK/triage.expected"
  "$install" "$m2" >/dev/null 2>&1
  check "edited nested file moves byte-identical (name: line untouched)" \
    cmp -s "$WORK/triage.expected" "$m2/.claude/skills/sdd-triage-pr/scripts/triage.py"

  # Manifest holds both keys; the old file was deleted by hand: the new file stays unedited.
  local m3; m3="$(new_project up-bothkeys)"; "$install" "$m3" >/dev/null 2>&1; downgrade "$m3"
  python3 - "$m3/.claude" <<'PY'
import hashlib, json, os, sys
c = sys.argv[1]; mf = c + '/sdd/.harness-manifest'
body = b'older release body\n'
os.makedirs(c + '/skills/sdd-ship', exist_ok=True)
open(c + '/skills/sdd-ship/SKILL.md', 'wb').write(body)
d = json.load(open(mf)); d['files']['skills/sdd-ship/SKILL.md'] = hashlib.sha256(body).hexdigest()
json.dump(d, open(mf, 'w'))
os.remove(c + '/skills/ship/SKILL.md')
PY
  "$install" "$m3" >/dev/null 2>&1
  check "both manifest keys, old file deleted: unedited new file is updated" \
    bash -c "grep -qx 'name: sdd-ship' '$m3/.claude/skills/sdd-ship/SKILL.md' && test ! -e '$m3/.claude/sdd/upstream'"

  # A pending upstream copy never overwrites a newer one at the flat path.
  local m4; m4="$(new_project up-upstream-both)"; "$install" "$m4" >/dev/null 2>&1; downgrade "$m4"
  mkdir -p "$m4/.claude/sdd/upstream/skills/ship" "$m4/.claude/sdd/upstream/skills/sdd-ship"
  echo old > "$m4/.claude/sdd/upstream/skills/ship/x.md"; echo newer > "$m4/.claude/sdd/upstream/skills/sdd-ship/x.md"
  "$install" "$m4" >/dev/null 2>&1
  check "pending upstream copy does not overwrite an existing flat copy" \
    grep -qx newer "$m4/.claude/sdd/upstream/skills/sdd-ship/x.md"

  # Render upgrade: an install of the former render plugin (render-* names) moves to game-art-*.
  local r1 r2 r3; r1="$(new_project up-render)"; "$install" --with-game-art "$r1" >/dev/null 2>&1; as_render_flat "$r1"
  check "simulated old render install has render-frames/ and render-init/" \
    bash -c "test -f '$r1/.claude/skills/render-frames/SKILL.md' && test -f '$r1/.claude/skills/render-init/SKILL.md' && test ! -e '$r1/.claude/skills/game-art-frames'"
  "$install" --with-game-art "$r1" >"$WORK/r1.out" 2>"$WORK/r1.err"
  check "game-art upgrade: render-* moved to game-art-*, Renamed printed" \
    bash -c "test ! -e '$r1/.claude/skills/render-frames' && test -f '$r1/.claude/skills/game-art-frames/SKILL.md' && grep -qxF '  Renamed skills/render-frames/ -> skills/game-art-frames/' '$WORK/r1.out' && grep -qxF 'name: game-art-frames' '$r1/.claude/skills/game-art-frames/SKILL.md'"
  check "game-art upgrade: render-init/ moved to game-art-init/" \
    bash -c "test ! -e '$r1/.claude/skills/render-init' && grep -qxF 'name: game-art-init' '$r1/.claude/skills/game-art-init/SKILL.md' && grep -qxF '  Renamed skills/render-init/ -> skills/game-art-init/' '$WORK/r1.out'"
  check "game-art upgrade: no render- dir and no render- manifest key left" \
    bash -c "! ls '$r1/.claude/skills' | grep -q '^render-' && ! grep -q 'skills/render-' '$r1/.claude/sdd/.harness-manifest'"

  # An edited render skill keeps its edit under the new name; upstream's copy is named for a merge.
  r3="$(new_project up-render-edited)"; "$install" --with-game-art "$r3" >/dev/null 2>&1; as_render_flat "$r3"
  echo "local edit" >> "$r3/.claude/skills/render-tune/SKILL.md"
  "$install" --with-game-art "$r3" >"$WORK/r3.out" 2>"$WORK/r3.err"
  check "game-art upgrade keeps an edited render skill as game-art-tune with its edit" \
    bash -c "grep -qx 'local edit' '$r3/.claude/skills/game-art-tune/SKILL.md' && grep -qx 'name: game-art-tune' '$r3/.claude/skills/game-art-tune/SKILL.md' && test ! -e '$r3/.claude/skills/render-tune'"
  check "game-art upgrade names the conflict and saves upstream to .claude/sdd/upstream/" \
    bash -c "grep -qF 'skills/game-art-tune/SKILL.md' '$WORK/r3.err' && test -f '$r3/.claude/sdd/upstream/skills/game-art-tune/SKILL.md'"

  # A run stopped half way through the move leaves both names. The next run removes the
  # unedited old file, keeps the edited one with a warning, and writes the release copy.
  local h1; h1="$(new_project half-moved)"; "$install" --with-game-art "$h1" >/dev/null 2>&1; as_render_flat "$h1"
  mkdir -p "$h1/.claude/skills/game-art-frames" && cp "$h1/.claude/skills/render-frames/SKILL.md" "$h1/.claude/skills/game-art-frames/SKILL.md"
  cp -r "$h1/.claude/skills/render-tune" "$h1/.claude/skills/game-art-tune"
  echo "local edit" >> "$h1/.claude/skills/render-tune/SKILL.md"
  "$install" --with-game-art "$h1" >"$WORK/h1.out" 2>"$WORK/h1.err"
  check "half-moved: unedited render-frames/ removed, game-art-frames/ is the release copy" \
    bash -c "test ! -e '$h1/.claude/skills/render-frames' && grep -qxF 'name: game-art-frames' '$h1/.claude/skills/game-art-frames/SKILL.md'"
  check "half-moved: edited render-tune/ kept, named in a warning" \
    bash -c "grep -qx 'local edit' '$h1/.claude/skills/render-tune/SKILL.md' && grep -qF 'legacy skill directory .claude/skills/render-tune/' '$WORK/h1.err'"

  r2="$(new_project up-render-noflag)"; "$install" --with-game-art "$r2" >/dev/null 2>&1; as_render_flat "$r2"
  "$install" "$r2" >/dev/null 2>"$WORK/r2.err"
  check "render upgrade without --with-game-art retires unedited render files" \
    bash -c "test ! -e '$r2/.claude/skills/render-frames' && test ! -e '$r2/.claude/skills/game-art-frames' && test ! -e '$r2/.claude/skills/render-dcg' && test -f '$r2/.claude/skills/sdd-ship/SKILL.md'"

  # --status: read-only drift report. 0 in sync, 3 update available, 2 no install.
  local s0 rc; s0="$(new_project status-none)"
  "$install" --status "$s0" >/dev/null 2>&1; rc=$?
  check "--status: no install exits 2" test "$rc" -eq 2
  check "--status: no install writes nothing" test ! -e "$s0/.claude"
  local s1; s1="$(new_project status)"; "$install" "$s1" >/dev/null 2>&1
  git -C "$s1" add -A && git -C "$s1" -c user.name=t -c user.email=t@t commit -qm installed
  "$install" --status "$s1" >"$WORK/s1.out" 2>&1; rc=$?
  check "--status: fresh install is in sync (exit 0)" test "$rc" -eq 0
  check "--status: reports the installed version" grep -qF "installed: $SDD_VERSION" "$WORK/s1.out"
  echo '# local note' >> "$s1/.claude/skills/sdd-ship/SKILL.md"
  "$install" --status "$s1" >"$WORK/s1e.out" 2>&1; rc=$?
  check "--status: a local edit alone stays in sync (exit 0) and is listed" \
    bash -c "test $rc -eq 0 && grep -qF 'local edits kept: 1' '$WORK/s1e.out' && grep -qF 'skills/sdd-ship/SKILL.md' '$WORK/s1e.out'"
  rm "$s1/.claude/skills/sdd-plan/SKILL.md"
  echo 0.0.1 > "$s1/.claude/sdd/.harness-version"
  python3 - "$s1/.claude/sdd/.harness-manifest" <<'PY2'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d['files']['skills/sdd-ship/SKILL.md'] = '0' * 64      # upstream "changed" an edited file -> conflict
d['files']['skills/sdd-retired/SKILL.md'] = '0' * 64   # shipped before, gone now
for k in d['files']:
    if k.startswith('skills/sdd-spec/'):
        d['files'][k] = '1' * 64                           # recorded hash differs: counts as edited, not updated
json.dump(d, open(p, 'w'), indent=2)
PY2
  mkdir -p "$s1/.claude/skills/sdd-retired" "$s1/.claude/sdd/upstream/skills/sdd-test"
  printf '%s\n' '---' 'name: sdd-retired' '---' > "$s1/.claude/skills/sdd-retired/SKILL.md"
  python3 -c "import hashlib,json,sys; p=sys.argv[1]; d=json.load(open(p)); d['files']['skills/sdd-retired/SKILL.md']=hashlib.sha256(open(sys.argv[2],'rb').read()).hexdigest(); json.dump(d,open(p,'w'),indent=2)" \
    "$s1/.claude/sdd/.harness-manifest" "$s1/.claude/skills/sdd-retired/SKILL.md"
  echo x > "$s1/.claude/sdd/upstream/skills/sdd-test/SKILL.md"
  echo 'stale' > "$s1/.claude/skills/sdd-tasks/SKILL.md"
  python3 -c "import hashlib,json,sys; p=sys.argv[1]; d=json.load(open(p)); d['files']['skills/sdd-tasks/SKILL.md']=hashlib.sha256(b'stale\n').hexdigest(); json.dump(d,open(p,'w'),indent=2)" "$s1/.claude/sdd/.harness-manifest"
  local before; before="$(cd "$s1" && find . -path ./.git -prune -o -type f -print | sort | xargs shasum)"
  "$install" --status "$s1" >"$WORK/s2.out" 2>&1; rc=$?
  check "--status: drift exits 3" test "$rc" -eq 3
  check "--status: behind is reported" grep -qF "installed: 0.0.1   this checkout: $SDD_VERSION   (behind)" "$WORK/s2.out"
  check "--status: deleted harness file is 'would add'" bash -c "grep -A1 -F 'would add: 1' '$WORK/s2.out' | grep -qF skills/sdd-plan/SKILL.md"
  check "--status: unedited stale file is 'would update'" bash -c "grep -A1 -F 'would update: 1' '$WORK/s2.out' | grep -qF skills/sdd-tasks/SKILL.md"
  check "--status: retired unedited file is 'would remove'" bash -c "grep -A1 -F 'would remove: 1' '$WORK/s2.out' | grep -qF skills/sdd-retired/SKILL.md"
  check "--status: edited + changed upstream is a conflict" bash -c "grep -A1 -F 'conflicts: 1' '$WORK/s2.out' | grep -qF skills/sdd-ship/SKILL.md"
  check "--status: pending upstream merge is listed" bash -c "grep -A1 -F 'pending merges: 1' '$WORK/s2.out' | grep -qF skills/sdd-test/SKILL.md"
  check "--status: prints the update command" grep -qF "Update: scripts/install-skills.sh $s1" "$WORK/s2.out"
  check "--status: writes nothing" test "$before" = "$(cd "$s1" && find . -path ./.git -prune -o -type f -print | sort | xargs shasum)"
  local s5; s5="$(new_project status-gitignore)"; "$install" "$s5" >/dev/null 2>&1
  rm "$s5/.gitignore"
  "$install" --status "$s5" >"$WORK/s5.out" 2>&1; rc=$?
  check "--status: a missing ignore block exits 3 and names .gitignore" \
    bash -c "test $rc -eq 3 && grep -qF 'ignore block out of date: .gitignore' '$WORK/s5.out'"
  check "--status: does not restore the ignore block" test ! -e "$s5/.gitignore"
  local s6; s6="$(new_project status-local)"; "$install" --local "$s6" >/dev/null 2>&1
  "$install" --status "$s6" >"$WORK/s6.out" 2>&1; rc=$?
  check "--status: a --local install is in sync without a .gitignore" test "$rc" -eq 0
  local s3; s3="$(new_project status-render)"; "$install" --with-render "$s3" >/dev/null 2>&1
  "$install" --status "$s3" >"$WORK/s3.out" 2>&1; rc=$?
  check "--status: a game-art install (via the --with-render alias) is detected and in sync" \
    bash -c "test $rc -eq 0 && grep -qF 'includes the game-art plugin' '$WORK/s3.out'"

  # --status on a former render install: renames are listed, not as added, removed or kept.
  local s7; s7="$(new_project status-render-flat)"; "$install" --with-game-art "$s7" >/dev/null 2>&1; as_render_flat "$s7"
  "$install" --status "$s7" >"$WORK/s7.out" 2>&1; rc=$?
  check "--status: a former render install exits 3" test "$rc" -eq 3
  check "--status: lists the renames under would rename" \
    bash -c "grep -qF 'would rename: ' '$WORK/s7.out' && grep -qxF '    skills/render-frames/SKILL.md -> skills/game-art-frames/SKILL.md' '$WORK/s7.out' && grep -qxF '    skills/render-init/SKILL.md -> skills/game-art-init/SKILL.md' '$WORK/s7.out'"
  check "--status: renamed files are not reported as added, removed or kept" \
    bash -c "! grep -qE 'would add|would remove|local edits kept' '$WORK/s7.out'"
  check "--status: the update hint says --with-game-art" grep -qF "Update: scripts/install-skills.sh --with-game-art $s7" "$WORK/s7.out"
  local s8; s8="$(new_project status-render-edited)"; "$install" --with-game-art "$s8" >/dev/null 2>&1; as_render_flat "$s8"
  echo "local edit" >> "$s8/.claude/skills/render-tune/SKILL.md"
  "$install" --status "$s8" >"$WORK/s8.out" 2>&1; rc=$?
  check "--status: an edited former file is a conflict, not a rename" \
    bash -c "test $rc -eq 3 && grep -A1 -F 'conflicts: 1' '$WORK/s8.out' | grep -qF 'skills/render-tune/SKILL.md -> skills/game-art-tune/SKILL.md'"
  local s4; s4="$(new_project status-codex)"
  printf '%s\n' '{"mcpServers":{"ok":{"url":"https://o.test/mcp"}}}' > "$s4/.mcp.json"
  "$install" --harness codex "$s4" >/dev/null 2>&1
  "$install" --status "$s4" >/dev/null 2>&1; rc=$?
  check "--status: codex MCP in sync exits 0" test "$rc" -eq 0
  printf '%s\n' '{"mcpServers":{"ok":{"url":"https://o.test/mcp"},"new":{"url":"https://n.test/mcp"}}}' > "$s4/.mcp.json"
  "$install" --status "$s4" >"$WORK/s4.out" 2>&1; rc=$?
  check "--status: codex MCP drift exits 3 and says so" bash -c "test $rc -eq 3 && grep -qF 'Codex MCP block drifted' '$WORK/s4.out'"

  flat_ui_design "$p"
  flat_gitignore
  exclude_block
  line_one_block
  tracked_report
}

# ── flat: the ui-design plugin ───────────────────────────────────────────────
# flat_ui_design <plain install>: --with-ui-design, alone and with game-art.
flat_ui_design() {
  local install="$ROOT/scripts/install-skills.sh" plain="$1" rc
  check "without --with-ui-design: no ui-design skill" bash -c "! ls '$plain/.claude/skills' | grep -qE '^(ui-design-|system\$|icons\$|look\$)'"

  local u; u="$(new_project ui)"
  "$install" --with-ui-design "$u" >"$WORK/ui.log" 2>&1
  local sk="$u/.claude/skills"
  check "--with-ui-design: the three flat names, and name: matches" \
    bash -c "for n in ui-design-system ui-design-icons ui-design-look; do grep -qx \"name: \$n\" '$sk/'\$n/SKILL.md || exit 1; done; test ! -e '$sk/system' && test ! -e '$sk/icons' && test ! -e '$sk/look'"
  check "--with-ui-design: no game-art skill" bash -c "! ls '$sk' | grep -q '^game-art'"
  check "--with-ui-design: the closing line names the plugin" grep -qF '+ ui-design plugin installed' "$WORK/ui.log"
  check "--with-ui-design: no source-form invocations or paths left" \
    bash -c "! grep -rnE 'CLAUDE_PLUGIN_ROOT|[/\$]ui-design:|\.claude/skills/(system|icons|look)/|[\`(]/(system|icons|look)([^[:alnum:]/._-]|\$)' '$sk'/ui-design-*"
  check "--with-ui-design: the skills invoke their flat names" \
    bash -c "grep -qF '/ui-design-system' '$sk/ui-design-system/SKILL.md' && grep -qF '/ui-design-icons' '$sk/ui-design-icons/SKILL.md' && grep -qF '/ui-design-look' '$sk/ui-design-look/SKILL.md'"
  check "--with-ui-design: evaluations are still valid JSON" \
    python3 -c "import glob,json,sys; f=glob.glob('$sk/ui-design-*/evaluations/*.json'); [json.load(open(x)) for x in f]; sys.exit(len(f) != 3)"
  check "--with-ui-design: every script path in the skills exists in the installed tree" python3 - "$u" <<'PY'
import glob, os, re, sys
root = sys.argv[1]
paths = []
for skill in glob.glob(os.path.join(root, '.claude/skills/ui-design-*/SKILL.md')):
    found = re.findall(r'\.claude/skills/[\w./-]+\.(?:py|mjs)', open(skill, encoding='utf-8').read())
    if not found:
        sys.exit('no script path in ' + skill)
    paths += found
missing = [p for p in paths if not os.path.isfile(os.path.join(root, p))]
print(missing)
sys.exit(1 if missing or not paths else 0)
PY
  check "--with-ui-design: the installed command runs" python3 "$sk/ui-design-system/scripts/ui_design.py" --help

  "$install" --status "$u" >"$WORK/ui-s.out" 2>&1; rc=$?
  check "--status: a ui-design install is detected and in sync" \
    bash -c "test $rc -eq 0 && grep -qF 'includes the ui-design plugin' '$WORK/ui-s.out' && ! grep -qF 'game-art' '$WORK/ui-s.out'"
  echo 0.0.1 > "$u/.claude/sdd/.harness-version"
  "$install" --status "$u" >"$WORK/ui-s2.out" 2>&1
  check "--status: the update hint says --with-ui-design" grep -qF "Update: scripts/install-skills.sh --with-ui-design $u" "$WORK/ui-s2.out"
  "$install" --status "$plain" >"$WORK/ui-s3.out" 2>&1
  check "--status: a plain install does not mention ui-design" bash -c "! grep -q ui-design '$WORK/ui-s3.out'"

  echo "local edit" >> "$sk/ui-design-look/SKILL.md"
  "$install" "$u" >"$WORK/ui-r.log" 2>&1
  check "re-run without the flag removes unedited ui-design files" \
    bash -c "test ! -e '$sk/ui-design-system' && test ! -e '$sk/ui-design-icons' && test ! -e '$sk/ui-design-look/scripts'"
  check "re-run without the flag keeps an edited ui-design file" grep -qx 'local edit' "$sk/ui-design-look/SKILL.md"

  local b; b="$(new_project ui-both)"
  "$install" --with-game-art --with-ui-design "$b" >/dev/null 2>&1
  check "--with-game-art --with-ui-design installs both" \
    bash -c "test -f '$b/.claude/skills/game-art-frames/SKILL.md' && test -f '$b/.claude/skills/ui-design-system/SKILL.md'"
  "$install" --status "$b" >"$WORK/ui-b.out" 2>&1; rc=$?
  check "--status: both plugins are detected and in sync" \
    bash -c "test $rc -eq 0 && grep -qF 'includes the game-art plugin' '$WORK/ui-b.out' && grep -qF 'includes the ui-design plugin' '$WORK/ui-b.out'"
  echo 0.0.1 > "$b/.claude/sdd/.harness-version"
  "$install" --status "$b" >"$WORK/ui-b2.out" 2>&1
  check "--status: the update hint has both flags" \
    grep -qF "Update: scripts/install-skills.sh --with-game-art --with-ui-design $b" "$WORK/ui-b2.out"

  # A copy of this checkout: without plugins/ui-design a plain install is the same, byte for byte.
  local h="$WORK/harness-no-ui" hp; hp="$(new_project ui-absent)"
  mkdir -p "$h" && cp -r "$ROOT/scripts" "$ROOT/plugins" "$h/" && rm -rf "$h/plugins/ui-design"
  "$h/scripts/install-skills.sh" "$hp" >/dev/null 2>&1
  local hq; hq="$(new_project ui-plain)"; "$install" "$hq" >/dev/null 2>&1
  check "an install without the flag is unchanged by the plugin" diff -r "$hp/.claude" "$hq/.claude"

  # Only the /ui-design: form is rewritten: /look or $system in other text is not.
  local n="$WORK/harness-bare" np; np="$(new_project ui-bare)"
  mkdir -p "$n" && cp -r "$ROOT/scripts" "$ROOT/plugins" "$n/"
  printf '\nTry /look, `$system`, /icons and /ui-design:look.\n' >> "$n/plugins/sdd/skills/plan/SKILL.md"
  mkdir -p "$np/.claude/skills/look" "$np/.claude/sdd" && echo mine > "$np/.claude/skills/look/SKILL.md"
  "$n/scripts/install-skills.sh" --force --with-ui-design "$np" >/dev/null 2>&1
  check "bare /look, \$system and /icons are not rewritten, /ui-design:look is" \
    grep -qxF 'Try /look, `$system`, /icons and /ui-design-look.' "$np/.claude/skills/sdd-plan/SKILL.md"
  "$n/scripts/install-skills.sh" --with-ui-design "$np" >"$WORK/ui-bare.log" 2>&1
  check "a project's own look skill is left alone, without a warning" \
    bash -c "grep -qx mine '$np/.claude/skills/look/SKILL.md' && ! grep -qF 'legacy skill directory' '$WORK/ui-bare.log'"

  local d; d="$(new_project ui-dry)"
  "$install" --dry-run --with-ui-design "$d" >"$WORK/ui-dry.log" 2>&1
  check "--dry-run --with-ui-design plans the copy and writes nothing" \
    bash -c "grep -qF 'plugins/ui-design/skills' '$WORK/ui-dry.log' && test ! -e '$d/.claude'"
}

# ── flat: managed .gitignore block ───────────────────────────────────────────
# The block text is the contract: the same markers and patterns as this repo's
# own .gitignore. gi_block <terminator> <pattern>...: the block exactly as written.
GI_BEGIN='# >>> sdd harness: short-lived files (managed by install-skills.sh) >>>'
GI_END='# <<< sdd harness: short-lived files <<<'
gi_block() {
  local t="$1" p; shift
  printf '%s%s' "$GI_BEGIN" "$t"
  for p in "$@"; do printf '%s%s' "$p" "$t"; done
  printf '%s%s' "$GI_END" "$t"
}

flat_gitignore() {
  local install="$ROOT/scripts/install-skills.sh" p rc LF=$'\n' CRLF=$'\r\n' kind
  local -a docs=('docs/specs/*/tasks.md' '.review/' '.claude/sdd/upstream/')

  echo "  -- managed .gitignore block"
  # New repo: one block; tasks.md ignored, the spec documents still tracked.
  p="$(new_project gi-new)"
  "$install" "$p" >"$WORK/gi-new.log" 2>&1
  gi_block "$LF" "${docs[@]}" > "$WORK/gi-new.exp"
  check "gitignore: fresh repo gets exactly the block" cmp -s "$p/.gitignore" "$WORK/gi-new.exp"
  mkdir -p "$p/docs/specs/x"; touch "$p/docs/specs/x/tasks.md" "$p/docs/specs/x/requirements.md" "$p/docs/specs/x/design.md"
  check "gitignore: tasks.md under a spec is ignored" git -C "$p" check-ignore -q docs/specs/x/tasks.md
  check "gitignore: requirements.md is not ignored" bash -c '! git -C "$1" check-ignore -q docs/specs/x/requirements.md' _ "$p"
  check "gitignore: design.md is not ignored" bash -c '! git -C "$1" check-ignore -q docs/specs/x/design.md' _ "$p"

  # Existing user lines (one a hand-written upstream line) stay in order; block appended once.
  p="$(new_project gi-user)"
  printf '%s\n' 'node_modules/' '.claude/sdd/upstream/' '*.log' > "$p/.gitignore"
  { printf '%s\n' 'node_modules/' '.claude/sdd/upstream/' '*.log'; gi_block "$LF" "${docs[@]}"; } > "$WORK/gi-user.exp"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: user lines kept in order, block appended once" cmp -s "$p/.gitignore" "$WORK/gi-user.exp"

  # Second run is a byte-for-byte no-op and leaves no temp file behind.
  p="$(new_project gi-rerun)"
  "$install" "$p" >/dev/null 2>&1
  cp "$p/.gitignore" "$WORK/gi-rerun.before"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: second run is byte-identical" cmp -s "$p/.gitignore" "$WORK/gi-rerun.before"
  check "gitignore: no temp file left beside it" bash -c 'test -z "$(ls -A "$1" | grep -e "^\.gitignore.")"' _ "$p"

  # docs.root from config.json feeds the first pattern; a trailing slash is stripped.
  p="$(new_project gi-docs-root)"; mkdir -p "$p/.claude/sdd"
  printf '%s\n' '{"docs":{"root":"documentation"}}' > "$p/.claude/sdd/config.json"
  "$install" "$p" >/dev/null 2>&1
  gi_block "$LF" 'documentation/specs/*/tasks.md' '.review/' '.claude/sdd/upstream/' > "$WORK/gi-docs.exp"
  check "gitignore: docs.root=documentation gives documentation/specs/*/tasks.md once" cmp -s "$p/.gitignore" "$WORK/gi-docs.exp"
  p="$(new_project gi-docs-slash)"; mkdir -p "$p/.claude/sdd"
  printf '%s\n' '{"docs":{"root":"documentation/"}}' > "$p/.claude/sdd/config.json"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: docs.root with trailing slash is stripped" cmp -s "$p/.gitignore" "$WORK/gi-docs.exp"

  # Invalid config JSON falls back to docs.
  p="$(new_project gi-bad-config)"; mkdir -p "$p/.claude/sdd"
  printf '%s\n' '{"docs": ' > "$p/.claude/sdd/config.json"
  "$install" "$p" >/dev/null 2>&1; rc=$?
  gi_block "$LF" "${docs[@]}" > "$WORK/gi-bad.exp"
  check "gitignore: invalid config.json falls back to docs" cmp -s "$p/.gitignore" "$WORK/gi-bad.exp"
  check "gitignore: invalid config.json still exits 0" test "$rc" -eq 0

  # Missing final newline: one LF is added before the block.
  p="$(new_project gi-no-eol)"; printf '%s' 'node_modules/' > "$p/.gitignore"
  { printf 'node_modules/\n'; gi_block "$LF" "${docs[@]}"; } > "$WORK/gi-no-eol.exp"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: no trailing newline gets one before the block" cmp -s "$p/.gitignore" "$WORK/gi-no-eol.exp"

  # CRLF file: original bytes kept, block lines end CRLF.
  p="$(new_project gi-crlf)"; printf 'node_modules/\r\n*.log\r\n' > "$p/.gitignore"
  { printf 'node_modules/\r\n*.log\r\n'; gi_block "$CRLF" "${docs[@]}"; } > "$WORK/gi-crlf.exp"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: CRLF file keeps its bytes and gets a CRLF block" cmp -s "$p/.gitignore" "$WORK/gi-crlf.exp"

  # CRLF file without a final terminator: one CRLF is added first.
  p="$(new_project gi-crlf-no-eol)"; printf 'node_modules/\r\n*.log' > "$p/.gitignore"
  { printf 'node_modules/\r\n*.log\r\n'; gi_block "$CRLF" "${docs[@]}"; } > "$WORK/gi-crlf-no-eol.exp"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: CRLF without final terminator gets one CRLF" cmp -s "$p/.gitignore" "$WORK/gi-crlf-no-eol.exp"

  # Broken blocks are left alone: warning names the file, install exits 0.
  for kind in start-only end-only two-starts; do
    p="$(new_project "gi-bad-$kind")"
    case "$kind" in
      start-only) printf '%s\n' 'node_modules/' "$GI_BEGIN" 'docs/specs/*/tasks.md' > "$p/.gitignore" ;;
      end-only)   printf '%s\n' 'node_modules/' 'docs/specs/*/tasks.md' "$GI_END" > "$p/.gitignore" ;;
      two-starts) printf '%s\n' "$GI_BEGIN" 'docs/specs/*/tasks.md' "$GI_BEGIN" "$GI_END" > "$p/.gitignore" ;;
    esac
    cp "$p/.gitignore" "$WORK/gi-$kind.before"
    "$install" "$p" >/dev/null 2>"$WORK/gi-$kind.err"; rc=$?
    check "gitignore: $kind block left unchanged" cmp -s "$p/.gitignore" "$WORK/gi-$kind.before"
    check "gitignore: $kind warning names .gitignore" grep -q 'warning:.*\.gitignore' "$WORK/gi-$kind.err"
    check "gitignore: $kind install exits 0" test "$rc" -eq 0
  done

  # Old block for another docs.root between user lines: only the block changes.
  p="$(new_project gi-replace-lf)"
  { printf 'node_modules/\n'; gi_block "$LF" 'other/specs/*/tasks.md' '.review/' '.claude/sdd/upstream/'; printf '*.log\n'; } > "$p/.gitignore"
  { printf 'node_modules/\n'; gi_block "$LF" "${docs[@]}"; printf '*.log\n'; } > "$WORK/gi-replace-lf.exp"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: LF block replaced, surrounding lines identical" cmp -s "$p/.gitignore" "$WORK/gi-replace-lf.exp"
  p="$(new_project gi-replace-crlf)"
  { printf 'node_modules/\r\n'; gi_block "$CRLF" 'other/specs/*/tasks.md' '.review/' '.claude/sdd/upstream/'; printf '*.log\r\n'; } > "$p/.gitignore"
  { printf 'node_modules/\r\n'; gi_block "$CRLF" "${docs[@]}"; printf '*.log\r\n'; } > "$WORK/gi-replace-crlf.exp"
  "$install" "$p" >/dev/null 2>&1
  check "gitignore: CRLF block replaced, surrounding bytes identical" cmp -s "$p/.gitignore" "$WORK/gi-replace-crlf.exp"

  # Read-only target: the temp file cannot be created, so the old bytes stay and the install fails.
  if [ "$(id -u)" -eq 0 ]; then
    echo "  skip  gitignore: read-only target (running as root, chmod does not stop writes)"
  else
    p="$(new_project gi-ro)"; "$install" "$p" >/dev/null 2>&1
    printf 'node_modules/\n' > "$p/.gitignore"; cp "$p/.gitignore" "$WORK/gi-ro.before"
    chmod a-w "$p"
    "$install" "$p" >/dev/null 2>&1; rc=$?
    chmod u+w "$p"
    check "gitignore: read-only target keeps .gitignore bytes" cmp -s "$p/.gitignore" "$WORK/gi-ro.before"
    check "gitignore: read-only target makes the install exit non-zero" test "$rc" -ne 0
  fi

  # Not a git repository: the block is still written, exit 0.
  p="$WORK/gi-plain"; mkdir -p "$p"
  "$install" "$p" >/dev/null 2>&1; rc=$?
  gi_block "$LF" "${docs[@]}" > "$WORK/gi-plain.exp"
  check "gitignore: plain directory gets the block" cmp -s "$p/.gitignore" "$WORK/gi-plain.exp"
  check "gitignore: plain directory install exits 0" test "$rc" -eq 0
}

# ── flat and --local: managed info/exclude block ─────────────────────────────
# --local writes the block to the repository's info/exclude; a flat install moves
# it to .gitignore and removes it from info/exclude.
exclude_block() {
  local install="$ROOT/scripts/install-skills.sh" p ex before exp rc LF=$'\n'
  local -a docs=('docs/specs/*/tasks.md' '.review/' '.claude/sdd/upstream/')

  echo "  -- managed info/exclude block"
  # --local twice: no .gitignore, one block in info/exclude, tasks.md ignored, no temp file.
  p="$(new_project ex-local-twice)"; ex="$p/.git/info/exclude"
  "$install" --local "$p" >/dev/null 2>&1
  "$install" --local "$p" >/dev/null 2>&1; rc=$?
  gi_block "$LF" "${docs[@]}" > "$WORK/ex-local.exp"
  awk -v b="$GI_BEGIN" -v x="$GI_END" '$0 == b { f = 1 } f { print } $0 == x { f = 0 }' "$ex" > "$WORK/ex-local.got"
  check "exclude: --local twice leaves no .gitignore" test ! -e "$p/.gitignore"
  check "exclude: --local twice keeps exactly one block in info/exclude" \
    test "$(grep -cxF -- "$GI_BEGIN" "$ex")" -eq 1
  check "exclude: --local block lists the three patterns" cmp -s "$WORK/ex-local.got" "$WORK/ex-local.exp"
  mkdir -p "$p/docs/specs/x"; touch "$p/docs/specs/x/tasks.md"
  check "exclude: --local ignores docs/specs/x/tasks.md" git -C "$p" check-ignore -q docs/specs/x/tasks.md
  check "exclude: --local exits 0" test "$rc" -eq 0
  check "exclude: --local leaves no temp file beside info/exclude" \
    bash -c 'test -z "$(ls -A "$1" | grep -e "^\.exclude\.")"' _ "$(dirname "$ex")"

  # --local creates the info/ directory when it is missing.
  p="$(new_project ex-local-noinfo)"; rm -rf "$p/.git/info"
  "$install" --local "$p" >/dev/null 2>&1
  check "exclude: --local creates a missing info/ directory with one block" \
    test "$(grep -cxF -- "$GI_BEGIN" "$p/.git/info/exclude" 2>/dev/null)" -eq 1

  # --local then flat: block moves to .gitignore; info/exclude keeps its other lines.
  p="$(new_project ex-local-flat)"; ex="$p/.git/info/exclude"
  printf '%s\n' '# my own note' 'scratch/' >> "$ex"
  "$install" --local "$p" >/dev/null 2>&1
  check "exclude: precondition, --local wrote the block" test "$(grep -cxF -- "$GI_BEGIN" "$ex")" -eq 1
  cp "$ex" "$WORK/ex-lf.before"
  "$install" "$p" >/dev/null 2>&1
  grep -vxF -e "$GI_BEGIN" -e "$GI_END" -e 'docs/specs/*/tasks.md' -e '.review/' -e '.claude/sdd/upstream/' \
    "$WORK/ex-lf.before" > "$WORK/ex-lf.exp"
  gi_block "$LF" "${docs[@]}" > "$WORK/ex-lf-gi.exp"
  check "exclude: flat install removes the --local block from info/exclude" cmp -s "$ex" "$WORK/ex-lf.exp"
  check "exclude: other info/exclude lines unchanged after flat install" \
    bash -c 'grep -qxF "# my own note" "$1" && grep -qxF "scratch/" "$1"' _ "$ex"
  check "exclude: flat install writes the block to .gitignore" cmp -s "$p/.gitignore" "$WORK/ex-lf-gi.exp"

  # flat then --local: .gitignore is byte-identical; info/exclude gets one block.
  p="$(new_project ex-flat-local)"
  "$install" "$p" >/dev/null 2>&1
  cp "$p/.gitignore" "$WORK/ex-fl.before"
  "$install" --local "$p" >/dev/null 2>&1
  check "exclude: --local after flat leaves .gitignore byte-identical" cmp -s "$p/.gitignore" "$WORK/ex-fl.before"
  check "exclude: --local after flat puts one block in info/exclude" \
    test "$(grep -cxF -- "$GI_BEGIN" "$p/.git/info/exclude")" -eq 1

  # Flat install leaves a plain info/exclude alone: missing, or only user lines.
  p="$(new_project ex-flat-none)"; rm -f "$p/.git/info/exclude"
  "$install" "$p" >/dev/null 2>&1
  check "exclude: flat install does not create a missing info/exclude" test ! -e "$p/.git/info/exclude"

  p="$(new_project ex-flat-plain)"; printf '%s\n' '# mine' 'scratch/' > "$p/.git/info/exclude"
  cp "$p/.git/info/exclude" "$WORK/ex-plain.before"
  "$install" "$p" >/dev/null 2>&1
  check "exclude: flat install leaves a plain info/exclude unchanged" \
    cmp -s "$p/.git/info/exclude" "$WORK/ex-plain.before"

  # Flat install in a subdirectory of a repository removes the block from the repository's exclude.
  p="$(new_project ex-flat-subdir)"
  "$install" --local "$p" >/dev/null 2>&1
  check "exclude: precondition, --local wrote the block (subdirectory case)" \
    test "$(grep -cxF -- "$GI_BEGIN" "$p/.git/info/exclude")" -eq 1
  mkdir -p "$p/pkg"
  "$install" "$p/pkg" >/dev/null 2>&1
  check "exclude: flat install in a subdirectory removes the block from the repository exclude" \
    test "$(grep -cxF -- "$GI_BEGIN" "$p/.git/info/exclude")" -eq 0
  check "exclude: flat install in a subdirectory writes pkg/.gitignore" cmp -s "$p/pkg/.gitignore" "$WORK/ex-lf-gi.exp"

  # Malformed block in info/exclude: flat install leaves it, warns naming it, exits 0.
  p="$(new_project ex-bad)"; ex="$p/.git/info/exclude"
  printf '%s\n' '# mine' "$GI_BEGIN" 'docs/specs/*/tasks.md' > "$ex"
  cp "$ex" "$WORK/ex-bad.before"
  "$install" "$p" >/dev/null 2>"$WORK/ex-bad.err"; rc=$?
  check "exclude: malformed block in info/exclude left unchanged" cmp -s "$ex" "$WORK/ex-bad.before"
  check "exclude: malformed info/exclude warning names the file" grep -q 'warning:.*info/exclude' "$WORK/ex-bad.err"
  check "exclude: malformed info/exclude install exits 0" test "$rc" -eq 0
  check "exclude: no temp file beside info/exclude after a flat install" \
    bash -c 'test -z "$(ls -A "$1" | grep -e "^\.exclude\.")"' _ "$(dirname "$ex")"
}

# ── flat: managed block on line 1, under a head that rejects -n 0 ────────────
# BSD/macOS head exits 1 for a zero line count. A block on line 1 makes the installer
# ask for head -n 0; a shim first on PATH reproduces that on any platform.
line_one_block() {
  local install="$ROOT/scripts/install-skills.sh" p ex rc shim real
  shim="$WORK/head-shim"; real="$(command -v head)"; mkdir -p "$shim"
  cat > "$shim/head" <<EOF
#!/usr/bin/env bash
# Like BSD head: a zero line count is an error.
prev=
for a in "\$@"; do
  if [ "\$prev" = -n ] && [ "\$a" = 0 ]; then echo "head: illegal line count -- 0" >&2; exit 1; fi
  prev="\$a"
done
exec "$real" "\$@"
EOF
  chmod +x "$shim/head"

  echo "  -- managed block on line 1 with a head that rejects -n 0"
  check "line 1 shim: head -n 0 fails as on BSD" bash -c '! "$1" -n 0 /dev/null 2>/dev/null' _ "$shim/head"

  # (1) Fresh repo, no .gitignore: the first install writes the block on line 1; a second
  # flat install must exit 0 and leave .gitignore byte-identical.
  p="$(new_project gi-line1)"
  PATH="$shim:$PATH" "$install" "$p" >/dev/null 2>&1
  check "line 1 gitignore: precondition, block starts on line 1" \
    test "$(sed -n 1p "$p/.gitignore")" = "$GI_BEGIN"
  cp "$p/.gitignore" "$WORK/gi-line1.before"
  PATH="$shim:$PATH" "$install" "$p" >"$WORK/gi-line1.out" 2>"$WORK/gi-line1.err"; rc=$?
  check "line 1 gitignore: second flat install exits 0" test "$rc" -eq 0
  check "line 1 gitignore: .gitignore byte-identical after second install" \
    cmp -s "$p/.gitignore" "$WORK/gi-line1.before"
  # The shim's error must never reach the installer: a clean re-run is silent on stderr.
  check "line 1 gitignore: second flat install prints no head error" \
    bash -c '! grep -q "illegal line count" "$1"' _ "$WORK/gi-line1.err"

  # (2) --local block alone in info/exclude (line 1); a flat install must exit 0 and
  # remove the block from info/exclude.
  p="$(new_project ex-line1)"; ex="$p/.git/info/exclude"
  "$install" --local "$p" >/dev/null 2>&1
  awk -v b="$GI_BEGIN" -v x="$GI_END" '$0 == b { f = 1 } f { print } $0 == x { f = 0 }' "$ex" > "$WORK/ex-line1.block"
  cp "$WORK/ex-line1.block" "$ex"
  check "line 1 exclude: precondition, info/exclude is only the block on line 1" \
    test "$(sed -n 1p "$ex")" = "$GI_BEGIN"
  PATH="$shim:$PATH" "$install" "$p" >"$WORK/ex-line1.out" 2>"$WORK/ex-line1.err"; rc=$?
  check "line 1 exclude: flat install exits 0" test "$rc" -eq 0
  check "line 1 exclude: flat install removes the block from info/exclude" \
    test "$(grep -cxF -- "$GI_BEGIN" "$ex")" -eq 0
  check "line 1 exclude: flat install prints no head error" \
    bash -c '! grep -q "illegal line count" "$1"' _ "$WORK/ex-line1.err"
}

# ── flat and --local: tracked short-lived files report ───────────────────────
# After the block is written, each install lists the short-lived files git still
# tracks and prints one command that untracks them. It never runs git rm itself.
commit_fixture() {
  git -C "$1" add -A && git -C "$1" -c user.name=test -c user.email=test@example.invalid commit -q -m fixture
}

# report_lines <log>: the count line and the command line that follow it.
report_lines() {
  awk '/ short-lived file\(s\) are still tracked; untrack them with:$/ { print; if ((getline l) > 0) print l }' "$1"
}

tracked_report() {
  local install="$ROOT/scripts/install-skills.sh" p mode rc n

  echo "  -- tracked short-lived files report"
  # Three tracked short-lived files; a flat install and a --local install both report them.
  for mode in flat local; do
    p="$(new_project "rep-$mode")"
    mkdir -p "$p/docs/specs/a" "$p/docs/specs/b c" "$p/.review"
    printf 'x\n' > "$p/docs/specs/a/tasks.md"
    printf 'x\n' > "$p/docs/specs/b c/tasks.md"
    printf '{}\n' > "$p/.review/findings.json"
    commit_fixture "$p"
    if [ "$mode" = local ]; then "$install" --local "$p" > "$WORK/rep-$mode.log" 2>&1
    else "$install" "$p" > "$WORK/rep-$mode.log" 2>&1; fi
    cat > "$WORK/rep-$mode.exp" <<'EOF2'
3 short-lived file(s) are still tracked; untrack them with:
git rm -r --cached -- '.review/findings.json' 'docs/specs/a/tasks.md' 'docs/specs/b c/tasks.md'
EOF2
    report_lines "$WORK/rep-$mode.log" > "$WORK/rep-$mode.got"
    check "tracked report ($mode): exactly the count line and the command" cmp -s "$WORK/rep-$mode.got" "$WORK/rep-$mode.exp"
    check "tracked report ($mode): git rm line printed once" test "$(grep -c '^git rm ' "$WORK/rep-$mode.log")" -eq 1
    check "tracked report ($mode): the three files stay tracked and on disk" \
      bash -c 'test "$(git -C "$1" ls-files | wc -l | tr -d " ")" -eq 3 && test -f "$1/docs/specs/a/tasks.md" && test -f "$1/docs/specs/b c/tasks.md" && test -f "$1/.review/findings.json"' _ "$p"
    (cd "$p" && eval "$(sed -n 2p "$WORK/rep-$mode.got")") >/dev/null 2>&1; rc=$?
    check "tracked report ($mode): running the printed command exits 0" bash -c 'test "$1" -eq 0 && test -s "$2"' _ "$rc" "$WORK/rep-$mode.got"
    check "tracked report ($mode): running it untracks exactly those three, files stay on disk" \
      bash -c 'test -z "$(git -C "$1" ls-files)" && test -f "$1/docs/specs/a/tasks.md" && test -f "$1/docs/specs/b c/tasks.md" && test -f "$1/.review/findings.json"' _ "$p"
  done

  # Quotes: a ' in a path is written as '\'' ; a nested .review/ is matched at any depth.
  p="$(new_project rep-quote)"; mkdir -p "$p/docs/specs/it's" "$p/sub/.review"
  printf 'x\n' > "$p/docs/specs/it's/tasks.md"; printf '{}\n' > "$p/sub/.review/x.json"
  commit_fixture "$p"
  "$install" "$p" > "$WORK/rep-quote.log" 2>&1
  cat > "$WORK/rep-quote.exp" <<'EOF2'
2 short-lived file(s) are still tracked; untrack them with:
git rm -r --cached -- 'docs/specs/it'\''s/tasks.md' 'sub/.review/x.json'
EOF2
  report_lines "$WORK/rep-quote.log" > "$WORK/rep-quote.got"
  check "tracked report: quoted path and nested .review/ named, ' escaped" cmp -s "$WORK/rep-quote.got" "$WORK/rep-quote.exp"
  (cd "$p" && eval "$(sed -n 2p "$WORK/rep-quote.got")") >/dev/null 2>&1; rc=$?
  check "tracked report: quoted command exits 0" bash -c 'test "$1" -eq 0 && test -s "$2"' _ "$rc" "$WORK/rep-quote.got"
  check "tracked report: quoted command untracks both, files stay on disk" \
    bash -c 'test -z "$(git -C "$1" ls-files)" && test -f "$1/docs/specs/it'\''s/tasks.md" && test -f "$1/sub/.review/x.json"' _ "$p"

  # Nothing tracked: no count line, no command.
  p="$(new_project rep-none)"; mkdir -p "$p/docs/specs/a"; printf 'x\n' > "$p/docs/specs/a/tasks.md"
  "$install" "$p" > "$WORK/rep-none.log" 2>&1
  check "tracked report: nothing tracked prints no still-tracked line" \
    bash -c '! grep -q "still tracked" "$1" && ! grep -q "^git rm" "$1"' _ "$WORK/rep-none.log"

  # Directory pattern .claude/sdd/upstream/ is anchored at the target: root match only.
  p="$(new_project rep-upstream)"; mkdir -p "$p/.claude/sdd/upstream" "$p/sub/.claude/sdd/upstream"
  printf 'x\n' > "$p/.claude/sdd/upstream/x.md"; printf 'x\n' > "$p/sub/.claude/sdd/upstream/y.md"
  commit_fixture "$p"
  "$install" "$p" > "$WORK/rep-upstream.log" 2>&1
  report_lines "$WORK/rep-upstream.log" > "$WORK/rep-upstream.got"
  printf '%s\n' "1 short-lived file(s) are still tracked; untrack them with:" \
    "git rm -r --cached -- '.claude/sdd/upstream/x.md'" > "$WORK/rep-upstream.exp"
  check "tracked report: .claude/sdd/upstream/ is anchored at the target" cmp -s "$WORK/rep-upstream.got" "$WORK/rep-upstream.exp"

  # Subdirectory target: paths are relative to pkg/, files outside pkg/ are not named.
  p="$(new_project rep-sub)"; mkdir -p "$p/pkg/docs/specs/a" "$p/docs/specs/root"
  printf 'x\n' > "$p/pkg/docs/specs/a/tasks.md"; printf 'x\n' > "$p/docs/specs/root/tasks.md"
  commit_fixture "$p"
  "$install" "$p/pkg" > "$WORK/rep-sub.log" 2>&1
  report_lines "$WORK/rep-sub.log" > "$WORK/rep-sub.got"
  printf '%s\n' "1 short-lived file(s) are still tracked; untrack them with:" \
    "git rm -r --cached -- 'docs/specs/a/tasks.md'" > "$WORK/rep-sub.exp"
  check "tracked report: subdirectory target names paths relative to pkg/" cmp -s "$WORK/rep-sub.got" "$WORK/rep-sub.exp"
  (cd "$p/pkg" && eval "$(sed -n 2p "$WORK/rep-sub.got")") >/dev/null 2>&1
  check "tracked report: subdirectory command untracks only pkg's file" \
    bash -c 'test -z "$(git -C "$1/pkg" ls-files)" && test "$(git -C "$1" ls-files)" = docs/specs/root/tasks.md' _ "$p"

  # Not a git repository: no tracked output, exit 0.
  p="$WORK/rep-plain"; mkdir -p "$p/docs/specs/a"; printf 'x\n' > "$p/docs/specs/a/tasks.md"
  "$install" "$p" > "$WORK/rep-plain.log" 2>&1; rc=$?
  check "tracked report: non-git target prints no tracked output" \
    bash -c '! grep -q "still tracked" "$1"' _ "$WORK/rep-plain.log"
  check "tracked report: non-git target exits 0" test "$rc" -eq 0
}

# ── vendor───────────────────────────────────────────────────────────────────
test_vendor() {
  echo "== vendor"
  local p; p="$(new_project demo)"
  if ! "$ROOT/scripts/vendor.sh" "$p" >"$WORK/vendor.log" 2>&1; then
    fail "vendor.sh exits 0"; sed 's/^/        /' "$WORK/vendor.log"; return
  fi
  pass "vendor.sh exits 0"
  check "settings enable sdd@demo" grep -q '"sdd@demo"' "$p/.claude/settings.json"
  check "vendored marketplace is named demo" \
    python3 -c "import json,sys; sys.exit(json.load(open('$p/.claude/vendors/demo/.claude-plugin/marketplace.json'))['name'] != 'demo')"

  local d; d="$(new_project dry-vendor)"
  "$ROOT/scripts/vendor.sh" --dry-run "$d" >/dev/null 2>&1
  check "--dry-run writes nothing" test ! -e "$d/.claude"

  isolated_claude vendor || return
  (cd "$p" && claude plugin marketplace add ./.claude/vendors/demo >/dev/null 2>&1 \
           && claude plugin install sdd@demo --scope project >"$WORK/vendor-install.log" 2>&1) \
    && pass "install sdd@demo from the vendored marketplace" \
    || { fail "install sdd@demo from the vendored marketplace"; sed 's/^/        /' "$WORK/vendor-install.log"; return; }
  got="$(cd "$p" && claude plugin details sdd@demo 2>/dev/null | head -1)"
  [ "$got" = "sdd $SDD_VERSION" ] && pass "sdd@demo resolves to $SDD_VERSION" || fail "sdd@demo resolves to '$got'"
}

# ── marketplace ──────────────────────────────────────────────────────────────
test_marketplace() {
  echo "== marketplace"
  isolated_claude marketplace || return
  check "claude plugin validate --strict" claude plugin validate "$ROOT" --strict
  (cd "$WORK" && claude plugin marketplace add "$ROOT" >"$WORK/mp.log" 2>&1) \
    && pass "marketplace add" || { fail "marketplace add"; sed 's/^/        /' "$WORK/mp.log"; return; }

  while IFS=$'\t' read -r name version; do
    local p; p="$(new_project "mp-$name")"
    if (cd "$p" && claude plugin install "$name@$MP_NAME" --scope project >"$WORK/mp-$name.log" 2>&1); then
      pass "install $name@$MP_NAME"
      got="$(cd "$p" && claude plugin details "$name@$MP_NAME" 2>/dev/null | head -1)"
      [ "$got" = "$name $version" ] && pass "$name resolves to $version" || fail "$name resolves to '$got', expected '$name $version'"
    else
      fail "install $name@$MP_NAME"; sed 's/^/        /' "$WORK/mp-$name.log"
    fi
  done < <(mp 'print("\n".join(p["name"]+"\t"+p["version"] for p in m["plugins"]))')
}

SUITES=("$@"); [ ${#SUITES[@]} -eq 0 ] && SUITES=(flat vendor marketplace)
for s in "${SUITES[@]}"; do "test_$s"; done

echo
[ "$SKIPS" -gt 0 ] && echo "$SKIPS check group(s) skipped (see 'skip' lines above)."
if [ "$FAILS" -eq 0 ]; then echo "All install paths verified."; else echo "$FAILS check(s) failed."; fi
exit $((FAILS > 0))
