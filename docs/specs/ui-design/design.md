# ui-design: one DESIGN.md that every screen follows — Design

**Status:** Approved
**Last Updated:** 2026-12-27

## Architecture

### Component / Hook Design

1. **`plugins/ui-design/`**, version 0.1.0, listed in `marketplace.json`. Three skills, `system`, `icons` and `look`, each with
   `evaluations/baseline-evals.json`. No agents, no standards file, no config file.
2. **`skills/system/scripts/ui_design.py`** (Python 3.9, standard library):

   | Command | Does | Exit |
   |---|---|---|
   | `lint [FILE]` | runs `npx -y -p @google/design.md@0.5.0 designmd lint FILE`, default `DESIGN.md`, 120 s limit, reads its JSON | 0, 1, 2, 3 of Story 4 |
   | `drift [--design FILE] [--json] [PATH...]` | colours in the code that the file does not hold | 0, 1, 2 of Story 5 |
   | `svg FILE... [--sheet OUT.html]` | icon rules, then one HTML page with every icon at 16, 24 and 48 px on light and dark | 0; 1 a rule is broken; 2 no file or unreadable |

   - **lint.** The linter prints a finding with rule `token-summary` only when it read tokens; without one the exit is 2 and the
     linter's own message is shown. A `contrast-ratio` warning counts as a failure. Pairs are counted from the `components:` YAML
     (front matter or `yaml` blocks, block or flow style): entries with both `backgroundColor` and `textColor`, each a CSS
     colour or a `{colors.…}` reference. The linter skips other pairs; they are printed as `not checked: components.<name>` and
     do not change the exit. Exit 3 covers no `npx`, a timeout,
     and output that is not the linter's JSON (its last lines are shown).
   - **drift.** Colours are compared as RGB, opacity ignored. In `DESIGN.md` every hex, `rgb()` and `hsl()` in the whole text counts, tables and prose
     included. In code, style sheets and `<style>` blocks (cut out of html, vue, svelte and astro files, after `<!-- -->` is removed)
     lose their `/* */`, `<!-- -->` and `//` comments outside quoted strings. The rest of a file loses only a block comment whose
     `/*` is first on its line, a `//` to the line's end at a line start or after a space, and `<!-- -->` in those four kinds of
     file; strings are not tracked, so no regex or template hides a colour, and a trailing `/* was #f00 */` is reported. A line
     that says `design-ok` is skipped. A see-through black or white (shadows, overlays) is not reported. In style sheets and
     `<style>` blocks a selector (`#fade {`) is not a value; a hex in the prelude of an at-rule (`@include button(#f00) {`) is one,
     except after `@at-root`, `@scope`, `@supports` and `@nest`. Symlinks are not followed
     unless given by hand. Elsewhere a hex counts after a space, quote, backtick, `[`, `(`, `,` or `:`, so `"1px solid #ccc"` is found. It does not count
     after `href=`, `to=` or `url(`, as the quoted selector of `querySelector(`, `querySelectorAll(`, `closest(`, `matches(` or `$(`, nor when it is 3 or 4 digits without a letter after an ordinary word and a space (`issue #123`); after a size, a comma, a colon or a border style (`1px solid #333`) it does. Files over 1 MB are skipped and named. Test files are paths with a
     `test`, `tests`, `__tests__`, `spec` or `e2e` folder, or `.test.` / `.spec.` in the name; minified is `.min.`, and `node_modules`, `vendor`, `dist` and `build` folders are skipped. Output per colour: hex, count and every place,
     then the line `not checked: named colours, oklch(), Tailwind classes, see-through black and white`. A path given by hand is read even when git ignores it.
   - **svg.** Rules: well-formed XML, `viewBox="0 0 24 24"`, no `script`, `foreignObject`, `text`, `image`, `style` element, `on*` attribute or outside link,
     no colour other than `currentColor` or `none`, the SVG `xmlns` on the root (without it the file does not show as an image), a `fill` on the root element (without one a shape is
     black), and one `stroke-width` across all files (a drawn stroked shape with none of its own or inherited counts as 1). Animation elements (`set`, `animate`, `animateTransform`, `animateMotion`) are unsafe. XML with a
     DOCTYPE is refused. The sheet carries `<meta name="ui-design-sheet">`.
3. **`skills/look/scripts/shoot.mjs`** (Node 18 or later): `shoot.mjs TARGET... [--out DIR] [--dark-class NAME | --dark-attr NAME=VALUE] [--wait MS] [--timeout MS]`.
   - Finds Playwright from the project (`playwright`, `@playwright/test`, `playwright-core`), then the global folder (`npm root -g`), then
     `require` as Node resolves it. Browser: Playwright's own Chromium, else installed Chrome. Neither: exit 3 with `npm i -D playwright && npx playwright install chromium`.
   - Each picture has a fresh context (so no sign-in or storage), `reducedMotion: reduce`, load limit 30 s (`--timeout`), then up to 5 s for the network to go quiet. The page is then scrolled down screen by screen and back to the top, so
     lazy images and reveal-on-scroll content are in the picture, with up to 5 s for the images, then `--wait`.
     Reading and picturing the page have the same limit, so a page that blocks its main thread fails its pictures; a browser that
     does not close is killed.
   - A reused `--out` first loses the PNGs named in its `report.json`, and that report; nothing else is deleted. A `report.json`
     without `"tool": "ui-design/shoot"` is left alone and the run exits 2. The report is written at the start and after each page.
   - A page with `<meta name="ui-design-sheet">` gets no `same picture` note; for other pages the printed note adds
     `(set the theme with --dark-class or --dark-attr)`.
   - Files are `01-<slug>-<width>-<scheme>.png`. A page over 10,000 px is cut there and marked `cut`. A checkbox or radio button whose label is 24 by 24 px or more is not a small target. `report.json` also has the final
     URL, so a redirect to a sign-in page shows. Bad arguments (`--wait` or `--timeout` above 600000 too) or a missing file: exit 2.
4. **Skills.** `system`: look for `DESIGN.md`, read the theme sources or ask, write the file, `lint`, `drift`, show, and offer one line for
   `AGENTS.md` ("Before UI work, read `DESIGN.md`"), written after a yes. `icons`: style from `DESIGN.md`, draw, `svg --sheet`, `shoot.mjs` on the sheet, look.
   `look`: `shoot.mjs`, open every picture, report by picture and rule, and say what a full-page picture cannot show (fixed bars, panels that scroll). Each script path uses `${CLAUDE_PLUGIN_ROOT}`; `icons` uses the script of `system` and of `look`.
5. **Install.** `install-skills.sh` and `dev.sh` get `--with-ui-design`; it combines with `--with-game-art`. Flat names, the invocation rewrite
   (`/ui-design:<skill>`), `--status` detection, the suggested update command and removal work as for `game-art`. A bare `/look` or `/system` in other text is not
   rewritten: ui-design skills are rewritten only in the `/ui-design:` form. Docs: README, `docs/plugins.md`, `docs/installation.md`, `docs/INDEX.md`. sdd goes to 0.37.0 because the installer ships with its release.

### Data Flow

App code -> `system` -> `DESIGN.md` -> any agent that builds UI -> `drift` (numbers) and `look` (pictures) -> fixes.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Validator | our own; Google's CLI | Google's CLI, pinned, wrapped | it owns the format; the wrapper stops a file with no tokens from passing |
| 2 | Existing `DESIGN.md` in another format | convert; leave | leave, propose a diff | the owner wrote it on purpose; `drift` still works on it |
| 3 | Screen checks | move `frames`; new `look` | new `look` | `frames` needs a scaffold with a frozen clock; a page needs a URL |
| 4 | Dark theme | browser scheme only; class or attribute too | both, and report identical pictures | many apps store the theme, and a silent light picture misleads |
| 5 | Painted icons | include; leave to `game-art` | leave | they need another sign-in and a small quota |
| 6 | Skill names | `design-md`, `design-system`; `system` | `system`, `icons`, `look` | flat names read well: `/ui-design-system` |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | npm registry unreachable or slow | exit 3 within 120 s, says what is missing, never "valid" | lint without a network |
| Transport/Network | a page never finishes loading | that picture is marked failed, the others are still taken, exit 1 | a page that does not answer |
| Concurrency/State | two runs of shoot without `--out` | each has its own temporary folder | two runs do not mix |
| Boundary & Payloads | `DESIGN.md` without tokens, empty or broken YAML | exit 2, nothing was checked | a file the linter cannot read |
| Boundary & Payloads | no source file read, or `DESIGN.md` has no colour | exit 2 and says so | drift with nothing to read |
| Boundary & Payloads | an SVG with a script, DOCTYPE or outside link | exit 1 (2 when it cannot be parsed) and names it; the sheet leaves it out | an unsafe icon |
| Boundary & Payloads | a very tall page | cut at 10,000 px and marked | a tall page is cut |

## Test Scenarios

### Unit Tests

- each colour notation maps to the same RGB; selectors, comments, `href="#add"` and `design-ok` lines are not colours
- pairs are counted in front matter and in `yaml` blocks

### BDD Scenarios

- **Scenario:** a valid file — Given tokens and passing pairs When lint runs Then exit 0 with the number of pairs
- **Scenario:** a weak text pair — Given a pair below 4.5:1 or a broken reference When lint runs Then exit 1 and names it
- **Scenario:** no pair to check — Given tokens and no components When lint runs Then it says `contrast: no pair to check`
- **Scenario:** a file the linter cannot read — Given a missing file, tables only, or broken YAML When lint runs Then exit 2 and "nothing was checked"
- **Scenario:** lint without a network — Given npx fails, is missing or hangs When lint runs Then exit 3
- **Scenario:** drift finds and groups — Given `#fff`, `#FFFFFF` and `rgb(255,255,255)` in code and not in the file When drift runs Then one colour with count 3 and exit 1
- **Scenario:** drift is clean — Given only defined colours, or `design-ok` When drift runs Then exit 0
- **Scenario:** drift with nothing to read — Given no source file or no colour in the file When drift runs Then exit 2
- **Scenario:** drift reads any DESIGN.md — Given colours only in a Markdown table When drift runs Then they count as defined
- **Scenario:** what drift finds in code — Given `"1px solid #ccc"`, `"1px solid #333"`, `color: #000;` in a template string, a `<style>` block, a backtick string, a comment, a link, `issue #123` and an 8-digit hex When drift runs Then only real values are listed, opacity ignored, and the last line names what is not checked
- **Scenario:** what drift skips — Given a test file, a minified file and a git-ignored file with new colours When drift runs Then none is listed
- **Scenario:** drift outside git — Given a plain folder When drift runs Then its files are read and `node_modules` is not
- **Scenario:** pictures of a page — Given an HTML file When shoot runs Then four PNGs and a report with overflow, small targets and console errors
- **Scenario:** a theme set by class — Given a page that ignores the browser scheme When shoot runs Then dark is reported as the same picture, and with `--dark-class` or `--dark-attr` it differs
- **Scenario:** a page that does not answer — Given a 404, a dead port and a server that accepts and never answers, beside a good page When shoot runs (load limit shortened by `--timeout`) Then exit 1 and the good page has its pictures
- **Scenario:** a tall page is cut — Given a 20,000 px page When shoot runs Then the picture is 10,000 px and marked `cut`
- **Scenario:** two runs do not mix — Given no `--out` When shoot runs twice Then the folders differ
- **Scenario:** no browser — Given no Playwright When shoot runs Then exit 3 with the install command
- **Scenario:** an icon set — Given icons that follow the rules When svg runs with `--sheet` Then exit 0 and a page with each icon six times
- **Scenario:** an unsafe icon — Given a script, a DOCTYPE, a fixed colour, no `fill` on the root, or two stroke widths When svg runs Then non-zero and names file and rule
- **Scenario:** what the skills say — Given the three skills When read Then they hold the rules of Stories 1, 2, 3, 6 and 7
- **Scenario:** install ui-design — Given `--with-ui-design`, alone or with game-art When installed Then the flat names exist, `--status` sees them, an install without the flag has none, and a re-run without it removes unedited files and keeps edited ones; `dev.sh --with-ui-design` loads the plugin
- **Scenario:** the plugins stay apart — Given ui-design, game-art and sdd When read Then none names a skill or settings file of another one that it did not name before

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| a valid file; a weak text pair; no pair to check; a file the linter cannot read; lint without a network | `ui_design.py lint` | Story 4 |
| drift finds and groups; drift is clean; drift with nothing to read; drift outside git; drift reads any DESIGN.md; what drift finds in code; what drift skips | `ui_design.py drift` | Story 5 |
| pictures of a page; a theme set by class; a page that does not answer; a tall page is cut; two runs do not mix; no browser | `shoot.mjs` | Story 6 |
| an icon set; an unsafe icon | `ui_design.py svg` | Story 7 |
| what the skills say | the three `SKILL.md` | Stories 1, 2, 3, 6, 7 |
| install ui-design; the plugins stay apart | installer, `dev.sh`, marketplace | Story 8, Goals |

### QA Scenarios

#### A good and a bad DESIGN.md

Lint a file with `light` and `dark` groups and passing pairs: exit 0 and the pair count. Make one text colour grey: exit 1 and the pair is
named. Lint a file that keeps its colours in Markdown tables: exit 2 and "nothing was checked".

#### Colours that drifted

In a small app with one undefined colour written three ways, `drift` prints one colour with count 3 and its places. Add it to `DESIGN.md`: exit 0.

#### Pictures of a real page

Shoot a page with sideways overflow, a 16 px button and a dark theme set by class, first without and then with `--dark-class`. Open the pictures: four per
run; the report names the overflow, the button, and `dark: same picture as light` in the first run only.

#### An icon set on a sheet

Check three icons with `--sheet`, shoot the sheet, and see each icon at three sizes on light and dark. Add a `<script>` to one: exit 1 and its name.

#### A DESIGN.md from an app

Follow the `system` skill in a small app whose CSS has a light and a dark theme and one grey text below 4.5:1. `DESIGN.md` has both groups with the app's
values, `drift` exits 0, `lint` exits 1 for the grey pair, and the app's files are unchanged. Follow it again: the file is not rewritten. Follow it in an empty folder with
three answers (a recipe app, calm, a paper cookbook): `lint` exits 0 with pairs for both themes.

#### Install the plugin flat

Install with `--with-ui-design` into a new repository: `/ui-design-system`, `/ui-design-icons` and `/ui-design-look` exist, their script paths work there, and `--status` says in sync.

## Edge Cases & Error Handling

- One missing PATH for `drift` exits 2 and names it. A file that is not UTF-8 is read with replacement characters.
- `lint` prints the linter's warnings that are not failures. For an app, unused tokens and a missing `primary` are expected; `system`
  invents no pair or colour to silence them.
