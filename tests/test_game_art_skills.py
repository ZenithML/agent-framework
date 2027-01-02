"""The game-art skills for worlds, levels, pixel characters and looks (docs/specs/game-art, Architecture 6 to 11,
Stories 9 and 13 to 20).

These read the skill files: they check the behaviour the design names, not the exact sentences. No test
needs Node.js, Blender, uv, agy or the network. The scripts behind the commands are tested in
tests/test_game_art.py and tests/test_pixel_character.py.
"""
import importlib.util
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugins/game-art/skills"
SCRIPT_LINE = 'S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"'
NEW_SKILLS = ("level", "pixel-character", "scene-look")
SKILL_LINE_LIMIT = 140
ROUTES = {"model-3d", "draw-2d", "dcg", "level", "pixel-character", "scene-look"}
ASSET_HEADER = ["name", "kind", "route", "platform", "status"]
KINDS = ("hero character", "creature", "weapon", "prop", "environment kit", "animation set", "texture",
         "icon", "UI frame")
WORLDS = ("3D", "2D", "pixel characters in a 3D world")
STATUSES = ("planned", "concept", "built", "checked", "approved")


def read(path):
    return path.read_text(encoding="utf-8")


def skill(name):
    return read(SKILLS / name / "SKILL.md")


def flat(text):
    """One line, lower case, so that a statement may be wrapped anywhere."""
    return " ".join(text.split()).lower()


def bash_blocks(text):
    return re.findall(r"(?ms)^```bash\n(.*?)^```", text)


def json_blocks(text):
    return [json.loads(block) for block in re.findall(r"(?ms)^```json\n(.*?)^```", text)]


def table_rows(text, header):
    """The cells of each row below the markdown table whose header cells are `header`."""
    rows, inside = [], False
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            inside = False
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not inside:
            inside = [cell.lower() for cell in cells] == header
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append([cell.strip("`") for cell in cells])
    return rows


def art_md_block(text):
    """The markdown block of director Step 3 that is the skeleton of ART.md."""
    after = text.split("`ART.md`:", 1)[1]
    return re.search(r"(?ms)^```markdown\n(.*?)^```", after).group(1)


def standard_block(text):
    """The one markdown block of game-art-init Step 8, with its indent removed."""
    after = text.split("## Step 8", 1)[1]
    indent, body = re.findall(r"(?ms)^( *)```markdown\n(.*?)^\1```", after)[0]
    return "\n".join(line[len(indent):] for line in body.splitlines())


class SkillFileTests(unittest.TestCase):
    def test_each_new_skill_has_its_frontmatter_usage_and_boundary(self):
        for name in NEW_SKILLS:
            with self.subTest(skill=name):
                text = skill(name)
                self.assertRegex(text, r"\A---\nname: %s\ndescription: " % re.escape(name))
                self.assertIn("Does not trigger for", text)
                self.assertIn("**Usage:** `/game-art:%s " % name, text)

    def test_every_block_that_runs_the_script_sets_the_script_first(self):
        for name in ("director", "draw-2d") + NEW_SKILLS:
            for block in bash_blocks(skill(name)):
                if "$S" in block:
                    with self.subTest(skill=name):
                        self.assertEqual(block.strip().splitlines()[0], SCRIPT_LINE)

    def test_a_block_with_the_upstream_root_sets_it_too(self):
        for name in NEW_SKILLS:
            for block in bash_blocks(skill(name)):
                if "$NB3" in block:
                    self.assertIn("NB3=", block)

    def test_each_new_skill_fits_the_line_limit(self):
        for name in NEW_SKILLS:
            with self.subTest(skill=name):
                self.assertLessEqual(len(skill(name).splitlines()), SKILL_LINE_LIMIT)

    def test_each_new_skill_has_three_baseline_scenarios(self):
        for name in NEW_SKILLS:
            with self.subTest(skill=name):
                data = json.loads(read(SKILLS / name / "evaluations/baseline-evals.json"))
                self.assertEqual(data["skill"], name)
                ids = [scenario["id"] for scenario in data["scenarios"]]
                self.assertEqual(len(ids), 3)
                for scenario_id, suffix in zip(ids, ("-001-happy-path", "-002-gate", "-003-")):
                    self.assertTrue(scenario_id.startswith(name) and suffix in scenario_id, scenario_id)
                for scenario in data["scenarios"]:
                    self.assertTrue(scenario["query"] and scenario["expected_behavior"])

    def test_no_new_skill_names_the_sdd_pipeline(self):
        for name in NEW_SKILLS:
            self.assertNotRegex(skill(name), r"(?i)\.claude/sdd|/sdd:|\bsdd\b")


class LevelSkillTests(unittest.TestCase):
    def setUp(self):
        self.text = skill("level")
        self.plain = flat(self.text)

    def test_a_start_step_looks_first_and_keeps_the_files_that_exist(self):
        start = flat(self.text.split("## Step 1:", 1)[0])
        self.assertIn("## step 0: look first", start)
        for phrase in ("when `art/levels/<name>/` exists", "never overwrite `world.json`, `routes.json` or the sketches",
                       "`lv_<name>_grey`", "is `approved`", "`approved` folder", "go to step 8",
                       "go on at the check (step 5)", "a finished-level task starts at step 8"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, start)
        self.assertNotIn("approved/", start)

    def test_the_steps_run_in_order_and_models_wait_for_the_yes(self):
        order = ["level check", "level preview", "stop for the yes", "approved/", "(x, -z, y)", "level finished",
                 "level walk", "assets.md"]
        positions = [self.plain.index(phrase) for phrase in order]
        self.assertEqual(positions, sorted(positions))

    def test_the_verbs_used_are_the_ones_the_levels_command_has(self):
        verbs = set()
        for block in bash_blocks(self.text):
            verbs.update(re.findall(r'"\$S" level (\w+)', block))
        self.assertEqual(verbs, {"check", "preview", "views", "finished", "walk"})

    def test_the_map_format_is_stated_in_metres_with_x_z_y(self):
        for phrase in ("metres", "x` right", "z` south", "y` up", "[x,z,y]", "`false`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_the_example_map_is_well_formed_and_has_a_blocked_route(self):
        world, routes = json_blocks(self.text)[:2]
        self.assertEqual(world["version"], 1)
        for floor in world["floors"]:
            self.assertLess(floor["x"], floor["X"])
            self.assertLess(floor["z"], floor["Z"])
        self.assertTrue(world["spots"] and len(world["spots"][0]) == 4)
        self.assertTrue(any(len(route[-1]) == 4 and route[-1][3] is False for route in routes))
        for route in routes:
            self.assertGreaterEqual(len(route), 2)
            for point in route[:-1]:
                self.assertEqual(len(point), 3)

    def test_the_preview_keys_are_explained(self):
        for key in ("WASD", "Shift", "Space", "drag", "wheel", "R"):
            self.assertIn(key, self.text)
        self.assertIn("in the user's language", self.plain)

    def test_the_preview_and_the_views_are_not_vr_and_the_walk_check_may_be_missing(self):
        for phrase in ("not in vr", "not a headset", "walk check was not done", "installed blender"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_a_level_is_a_grey_row_and_a_finished_row_and_a_prop(self):
        for phrase in ("LV_", "_Grey", "grey level", "--scene", "--profile vr", "ASSETS.md"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_the_level_is_checked_as_a_scene_only_for_a_vr_version(self):
        commands = "\n".join(bash_blocks(self.text))
        self.assertIn("glb --scene assets/LV_Harbour.glb --profile vr", commands)
        self.assertNotIn("--kind prop", commands)
        for phrase in ("a game with a vr version only", "pc profile has no scene limit",
                       "frame rate is judged in the game", "each part placed in the level is checked in model-3d"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_it_copies_both_files_after_the_yes_and_never_edits_approved(self):
        self.assertIn("approved/", self.text)
        self.assertIn("routes.json", self.text)
        self.assertIn("never edit", self.plain)


class PixelCharacterSkillTests(unittest.TestCase):
    def setUp(self):
        self.text = skill("pixel-character")
        self.plain = flat(self.text)

    def test_the_bodies_have_the_cell_and_the_ground_line_of_the_pinned_tool(self):
        rows = table_rows(self.text, ["body", "cell", "footy", "view"])
        found = {row[0]: (row[1], row[2]) for row in rows}
        self.assertEqual(found, {"chibi_32": ("32", "27"), "cozy_48": ("48", "40"),
                                 "studio_64": ("64", "58"), "heroic_128": ("128", "110"),
                                 "side_chibi_64": ("64", "59"), "quad_pet_64": ("64", "51")})

    def test_each_view_goes_with_its_bodies(self):
        bodies = {}
        for row in table_rows(self.text, ["body", "cell", "footy", "view"]):
            for view in row[3].split(", "):
                bodies.setdefault(view, set()).add(row[0])
        self.assertEqual(bodies["side"], {"side_chibi_64"})
        self.assertEqual(bodies["animal"], {"quad_pet_64"})
        four = {"chibi_32", "cozy_48", "studio_64", "heroic_128"}
        self.assertEqual(bodies["top"], four)
        self.assertEqual(bodies["angle"], four)

    def test_the_sheet_sizes_are_eight_or_four_columns_by_the_rows_of_each_view(self):
        rows = table_rows(self.text, ["body", "cell", "top", "angle or animal", "side"])
        self.assertEqual(len(rows), 6)
        for body, cell, top, angle, side in rows:
            cell = int(cell)
            if top != "-":
                self.assertEqual(top, "%dx%d" % (8 * cell, 4 * cell), body)
            if angle != "-":
                self.assertEqual(angle, "%dx%d" % (8 * cell, 8 * cell), body)
            if side != "-":
                self.assertEqual(side, "%dx%d" % (4 * cell, 2 * cell), body)

    def test_the_counts_of_images_are_stated(self):
        for phrase in ("1 for the character", "1 for side", "3 for top", "5 for angle and animal",
                       "double for heroic_128", "two images", "three for the 128 px body"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_it_stops_after_the_first_direction_for_the_yes(self):
        after = self.plain.split("first direction", 1)[1]
        self.assertIn("stop for the yes", after)

    def test_the_commands_cut_sheet_and_check_with_the_expected_flags(self):
        blocks = "\n".join(bash_blocks(self.text))
        for phrase in ("character cut", "character sheet", "--body", "--out", "--strips", "--name",
                       "--view", "check", "--expect-size", "--require-alpha", "paint", "--ref"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, blocks)
        self.assertIn("never `--transparent`", self.text)
        self.assertIn("magenta", self.plain)

    def test_the_enlarge_command_pins_pillow_like_the_script(self):
        blocks = [block for block in bash_blocks(self.text) if "pillow" in block]
        self.assertEqual(len(blocks), 1)
        self.assertIn("--with pillow==13.0.0", blocks[0])
        self.assertNotRegex(blocks[0], r"--with pillow(?!==13\.0\.0)")

    def test_the_prompt_ids_and_the_upstream_folder_are_named(self):
        for prompt in ("A1", "B0", "C", "S1", "S2", "Q1", "Q2"):
            self.assertIn(prompt, self.text)
        self.assertIn("upstream nb3-pixel-craft", self.text)
        self.assertIn("references/prompt-templates.md", self.text)

    def test_the_engine_values_are_the_ones_the_guide_gives(self):
        for phrase in ("Nearest", "Hframes", "Vframes", "footY", "engine-import-guide.md"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_without_agy_the_pictures_stay_and_nothing_paid_runs(self):
        for phrase in ("Gemini app", "blocked", "keeps the pictures", "never use a service that needs a key"):
            phrase = phrase.lower()
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_the_by_hand_route_hands_over_every_picture_of_the_step_and_its_ratio(self):
        """B3: with the pose card alone, the Gemini app cannot paint this character, and `cut` refuses a wrong ratio."""
        section = flat(self.text.split("## Without agy, or when the quota runs out", 1)[1].split("\n## ", 1)[0])
        for phrase in ("every `--ref` picture of that step, in the same order", "the aspect ratio",
                       "the filled prompt", "the path"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, section)

    def test_a_3d_world_puts_the_sheet_on_a_flat_card(self):
        self.assertIn("flat card", self.plain)

    def test_the_row_goes_in_assets_md_and_the_user_writes_approved(self):
        self.assertIn("ASSETS.md", self.text)
        self.assertIn("Only the user writes `approved`", self.text)

    def test_a_start_step_looks_first_and_keeps_what_exists(self):
        start = flat(self.text.split("## Step 1:", 1)[0])
        self.assertIn("## step 0: look first", start)
        for phrase in ("brief", "`pixel/char.png`", "strips and sheets that exist are kept",
                       "a new movement uses the approved `char.png` and paints only the missing directions",
                       "never repaint an approved character unless the user asks",
                       "s for top and angle, r for side, se for animal",
                       "no starter card for a species", "nearest starter card for the style",
                       "the species' pose picture for the body"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, start)

    def test_the_sheet_example_has_a_lower_case_file_name_and_keeps_the_strip_prefix(self):
        blocks = "\n".join(bash_blocks(self.text))
        self.assertIn("assets/knight-walk.png", blocks)
        self.assertIn("check assets/knight-walk.png", blocks)
        self.assertIn("--name Knight_walk", blocks)
        self.assertNotIn("assets/Knight_walk.png", self.text)
        self.assertIn("knight-walk.meta.json", self.text)


class PixelEvalTests(unittest.TestCase):
    def test_no_scenario_cuts_the_character_picture(self):
        data = json.loads(read(SKILLS / "pixel-character/evaluations/baseline-evals.json"))
        lines = [line.lower() for scenario in data["scenarios"] for line in scenario["expected_behavior"]]
        self.assertFalse(any("cuts both" in line for line in lines))
        cuts = [line for line in lines if "character cut" in line]
        self.assertTrue(cuts)
        for line in cuts:
            self.assertIn("never char.png", line)


class DirectorWorldTests(unittest.TestCase):
    def setUp(self):
        self.text = skill("director")
        self.plain = flat(self.text)

    def test_the_world_is_the_first_section_inside_the_art_md_block(self):
        block = art_md_block(self.text)
        self.assertEqual(re.findall(r"(?m)^## (.+)$", block)[0], "World")
        self.assertRegex(block, r"(?m)^## World\n<3D, 2D or pixel characters in a 3D world>$")
        for phrase in ("`## World`", "one line", "ask for the world first"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), self.plain)
        self.assertIn("`pixel characters in a 3d world`", self.plain)

    def test_steps_one_and_two_tell_the_agent_what_to_do(self):
        for phrase in ("ask for the world first", "propose the world that"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)
        self.assertNotIn("step 2 asks", self.plain)

    def test_an_old_art_md_gets_only_the_world_section_after_a_yes(self):
        for phrase in ("without that section", "propose the world that", "only that section", "model-3d",
                       "pixel-character", "ask without a proposal"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_a_2d_world_with_vr_is_refused_and_the_mixed_world_is_offered(self):
        self.assertIn("not supported", self.plain)
        self.assertIn("mixed world", self.plain)

    def test_the_worlds_table_names_what_is_planned_and_left_out(self):
        rows = table_rows(self.text, ["world", "planned", "left out"])
        self.assertEqual([row[0] for row in rows], list(WORLDS))
        two_d = rows[1]
        for phrase in ("models", "levels", "triangle budgets", "VR"):
            self.assertIn(phrase, two_d[2])

    def test_the_asset_table_shows_the_3d_world_with_its_levels_and_every_kind(self):
        rows = table_rows(self.text, ASSET_HEADER)
        self.assertEqual([kind for kind in KINDS if kind not in {row[1] for row in rows}], [])
        for row in rows:
            self.assertIn(row[2], ROUTES, row)
            self.assertTrue(row[4] in STATUSES or row[4].startswith("blocked: "), row)
        grey = [row for row in rows if row[1] == "grey level"]
        finished = [row for row in rows if row[1] == "level"]
        self.assertEqual(len(grey), 1)
        self.assertEqual(len(finished), 1)
        self.assertEqual(grey[0][0], "LV_Harbour_Grey")
        self.assertEqual(finished[0][0], "LV_Harbour")
        self.assertEqual(finished[0][4], "blocked: needs a yes on LV_Harbour_Grey")

    def test_the_other_two_worlds_say_what_changes_in_the_table(self):
        for phrase in ("2D world", "pixel-character", "## Scale", "px", "platforms and budgets", "left out",
                       "pixel characters in a 3d world"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), self.plain)

    def test_a_headset_yes_precedes_the_second_pixel_character(self):
        self.assertIn("headset", self.plain)
        self.assertIn("no headset", self.plain)

    def test_the_director_routes_to_the_new_skills_and_keeps_the_stop(self):
        for phrase in ("/game-art:level", "/game-art:pixel-character", "one finished asset of each kind"):
            self.assertIn(phrase, self.plain)

    def test_the_grey_level_waits_for_its_yes_in_the_level_skill(self):
        self.assertIn("grey", self.plain)
        self.assertIn("/game-art:level", self.text)

    def test_the_example_list_puts_the_grey_level_second(self):
        rows = table_rows(self.text, ASSET_HEADER)
        self.assertEqual(rows[1][0], "LV_Harbour_Grey")

    def test_the_order_is_hero_then_the_first_grey_level_then_the_other_kinds(self):
        self.assertIn("hero first (it fixes scale, skeleton and style), then the first grey level when there is one, "
                      "then one of each other kind, then the rest", self.plain)

    def test_a_skills_stop_ends_only_its_row_and_the_director_shows_everything_at_its_own_stop(self):
        step = flat(step_text(self.text, 4))
        for phrase in ("a skill's stop ends the work on that row, not the director's run",
                       "the director goes on with the other kinds",
                       "shows everything made at its own stop"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, step)

    def test_a_standing_humanoid_of_a_mixed_world_is_a_pixel_character_with_idle(self):
        self.assertIn("in a mixed world a standing humanoid is a pixel character with the idle movement", self.plain)

    def test_under_32_px_is_frame_by_frame_in_both_worlds(self):
        self.assertIn("a figure under 32 px is a sprite drawn frame-by-frame in both worlds", self.plain)

    def test_other_creatures_are_models_in_mixed_and_draw_2d_in_2d(self):
        self.assertIn("other creatures are models in a mixed world and draw-2d sprites in a 2d world", self.plain)

    def test_a_world_without_humanoid_models_has_no_shared_skeleton_line(self):
        self.assertIn("no humanoid model", self.plain)
        self.assertIn("leave out the shared skeleton line", self.plain)

    def test_the_baseline_scenarios_name_the_world(self):
        data = json.loads(read(SKILLS / "director/evaluations/baseline-evals.json"))
        behaviour = " ".join(" ".join(s["expected_behavior"]) for s in data["scenarios"])
        self.assertIn("## World", behaviour)
        self.assertIn("2D", behaviour)


class StandardTests(unittest.TestCase):
    def setUp(self):
        self.text = skill("game-art-init")
        self.standard = standard_block(self.text)
        self.plain = flat(self.standard)

    def test_the_spec_rule_reads_the_kinds_from_the_world(self):
        spec = self.plain.split("- **plan**", 1)[0]
        for phrase in ("## world", "pixel character", "grey level", "finished level", "must first approve one example"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, spec)

    def test_the_plan_rule_names_the_level_and_the_pixel_character_routes_with_their_checks(self):
        plan = self.plain.split("- **plan**", 1)[1].split("- **publish**", 1)[0]
        for phrase in ("skills/level/skill.md", "level check", "level finished", "skills/pixel-character/skill.md",
                       "--expect-size", "--require-alpha"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, plan)

    def test_the_level_line_checks_the_finished_level_and_no_per_asset_limit(self):
        plan = self.plain.split("- **plan**", 1)[1].split("- **publish**", 1)[0]
        level = plan.split("- level:", 1)[1].split("- pixel character:", 1)[0]
        for phrase in ("level check", "level finished", "glb --scene", "--profile vr", "for a vr version"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, level)
        self.assertNotIn("--kind", level)
        self.assertNotIn("3d check of its glb", level)

    def test_a_grey_level_needs_no_approved_example_and_the_finished_one_waits(self):
        self.assertIn("a grey level needs no approved example: it always gets a task", self.plain)
        self.assertIn("the finished level and its models get tasks only when the grey row is `approved`", self.plain)

    def test_the_names_of_the_new_skills_are_listed_for_a_plugin_install(self):
        step = " ".join(skill("game-art-init").split("## Step 8", 1)[1].split())
        self.assertIn("`level`", step)
        self.assertIn("`pixel-character`", step)

    def test_draw_2d_and_model_3d_each_point_to_their_new_route_once(self):
        self.assertEqual(skill("draw-2d").count("/game-art:pixel-character"), 1)
        self.assertEqual(skill("model-3d").count("/game-art:level"), 1)


def step_text(text, number):
    """The text of one `## Step N:` section, up to the next section."""
    after = text.split(f"## Step {number}:", 1)[1]
    return after.split("\n## ", 1)[0]


def paragraph_with(text, phrase):
    """The paragraph (blocks are separated by blank lines) that holds `phrase`."""
    found = [block for block in re.split(r"\n\s*\n", text) if phrase in block]
    assert found, phrase
    return found[0]


class StandardKindsTests(unittest.TestCase):
    """F1: the kinds and routes of the Spec and Plan rules follow `## World`."""

    def setUp(self):
        self.plain = flat(standard_block(skill("game-art-init")))

    def test_a_2d_world_sends_no_humanoid_or_animal_to_models_or_levels(self):
        spec = self.plain.split("- **plan**", 1)[0]
        for phrase in ("in a 2d world nothing goes to", "nothing goes to model-3d, level or scene-look", "32 to 128 px",
                       "route draw-2d", "sprite", "under 32 px", "bird", "slime"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, spec)

    def test_a_figure_under_32_px_is_a_frame_by_frame_sprite_in_both_worlds(self):
        spec = self.plain.split("- **plan**", 1)[0]
        self.assertIn("in both worlds a figure under 32 px is a frame-by-frame `sprite`, route draw-2d", spec)

    def test_the_mixed_world_keeps_creatures_as_models(self):
        spec = self.plain.split("- **plan**", 1)[0]
        self.assertIn("in the mixed world", spec)
        self.assertIn("other creatures are models", spec)

    def test_the_mixed_world_never_makes_a_model_of_a_standing_humanoid(self):
        """B2: a merchant who stands at a stall is not a "moving" figure, and no humanoid is a model there."""
        spec = self.plain.split("- **plan**", 1)[0]
        mixed = spec.split("in the mixed world", 1)[1].split("a new level is two rows", 1)[0]
        self.assertIn("a standing one too", mixed)
        self.assertIn("never a model", mixed)


class PixelDrawTests(unittest.TestCase):
    """F3 and F4: draw-2d points to pixel-character with its size limit, and pixel-character has its own prompt."""

    def test_the_draw_2d_pointer_carries_the_32_to_128_px_limit(self):
        pointer = [line for line in skill("draw-2d").splitlines() if "/game-art:pixel-character" in line]
        self.assertEqual(len(pointer), 1)
        self.assertIn("32 to 128 px", pointer[0])

    def test_draw_2d_makes_frame_sprites_and_painted_backgrounds(self):
        plain = flat(skill("draw-2d"))
        for phrase in ("frame by frame", "several frame", "birds", "slimes", "under 32 px", "backgrounds",
                       "painted"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, plain)

    def test_the_director_names_draw_2d_for_the_sprites_and_backgrounds_of_a_2d_world(self):
        text = skill("director")
        block = paragraph_with(text, "frame-by-frame")
        self.assertIn("route `draw-2d`", block)
        self.assertIn("backgrounds", block)

    def test_draw_2d_gives_each_figure_of_each_world_its_route(self):
        plain = flat(skill("draw-2d"))
        for phrase in ("in a mixed world a standing humanoid is a pixel character with the idle movement",
                       "a figure under 32 px is a sprite drawn frame-by-frame in both worlds",
                       "other creatures are models in a mixed world and draw-2d sprites in a 2d world"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, plain)

    def test_the_side_picture_starts_from_the_pose_picture_not_a_starter_card(self):
        plain = flat(skill("pixel-character"))
        self.assertIn("starts from the pose picture, not from a starter card", plain)

    def test_the_side_character_picture_has_its_own_full_prompt(self):
        blocks = re.findall(r"(?ms)^```text\n(.*?)^```", skill("pixel-character"))
        side = [block for block in blocks if "side-scroller" in block]
        self.assertEqual(len(side), 1)
        for phrase in ("Image 1", "#FF00FF", "#000000", "outline", "shadow", "text"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, side[0])

    def test_the_cut_states_the_frames_of_each_picture_and_refuses_another_ratio(self):
        plain = flat(skill("pixel-character"))
        for phrase in ("4 frames", "8 frames", "16:9", "4:3", "cut refuses"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, plain)

    def test_a_sheet_names_every_missing_strip(self):
        self.assertIn("names every missing strip", flat(skill("pixel-character")))


class LevelStopTests(unittest.TestCase):
    """F2, F7, F12, F13, F14: the grey level stops, the camera and guides are named, the example is the bridge,
    the check needs a route that must work, and a GLB that cannot be read exits 2."""

    def setUp(self):
        self.text = skill("level")
        self.plain = flat(self.text)

    def test_the_grey_level_stops_at_step_seven_and_the_finished_one_waits(self):
        seven = flat(step_text(self.text, 7))
        for phrase in ("grey row `checked`", "stop", "end the work", "`approved`", "approved/", "`planned`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, seven)
        self.assertLess(seven.index("end the work"), seven.index("approved/"))

    def test_step_eight_runs_only_when_the_grey_row_is_approved(self):
        eight = flat(step_text(self.text, 8))
        self.assertIn("only when the grey row is `approved`", eight)
        self.assertIn("the finished row is what the user asked for", eight)

    def test_the_camera_fields_and_the_guides_are_named(self):
        for phrase in ("camera", "pitch", "distance", "fov", "lift", "ahead", "world.schema.json",
                       "view-checks.md", "docs/en", "upstream hd2d-world-builder"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_the_example_is_a_bridge_that_is_walked_over_and_under(self):
        world, routes = json_blocks(self.text)[:2]
        bridge = next(floor for floor in world["floors"] if floor.get("type") == "bridge")
        ramp = next(floor for floor in world["floors"] if floor["name"] == "RampEast")
        quay = next(floor for floor in world["floors"] if floor["name"] == "Quay")
        under = next(spot for spot in world["spots"] if spot[0] == "Under")
        self.assertGreaterEqual(bridge["y"] - under[3], world["player"]["height"] + 0.5)
        under_route = routes[1]
        self.assertFalse(bridge["z"] <= under_route[0][1] <= bridge["Z"], "the under route comes in from the side")
        self.assertGreater(quay["X"], ramp["X"])
        self.assertEqual(len(routes[0][-1]), 3)

    def test_the_example_rule_is_explained(self):
        for phrase in ("from the side", "player's height plus 0.5 m", "past the ramp's end", "climbs it"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_the_check_needs_a_route_that_must_work(self):
        self.assertIn("at least one route that must work", self.plain)

    def test_an_unreadable_glb_in_finished_exits_2(self):
        self.assertIn("exits 2 when the glb is unreadable", self.plain)
        self.assertNotRegex(self.plain, r"exits 1 when the glb is unreadable")


class DirectorStopTests(unittest.TestCase):
    """F2 and F8, F16: the level stops at its yes, a half-made art direction keeps its file, the 2D changes."""

    def setUp(self):
        self.text = skill("director")
        self.plain = flat(self.text)

    def test_following_a_level_skill_stops_at_its_stop(self):
        self.assertIn("follow its skill up to its stop", self.plain)
        self.assertNotIn("follow its skill to the end", self.plain)

    def test_the_mixed_list_keeps_weapons_props_and_kits(self):
        """B1: the paragraph under the example table named only creatures, levels and 2D art as staying."""
        mixed = flat(self.text.split("The other two worlds change this list.", 1)[1].split("Order the rows", 1)[0])
        mixed = mixed.split("in a `pixel characters in a 3d world`", 1)[1]
        for phrase in ("weapons", "props", "environment kits", "other creatures", "levels", "2d art"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, mixed)

    def test_a_half_made_art_direction_gets_only_the_missing_file(self):
        self.assertIn("write only the missing one and never replace the existing one", self.plain)

    def test_the_2d_world_changes_each_section_of_the_art_md_skeleton(self):
        block = art_md_block(self.text)
        tail = self.text.split(block, 1)[1].split("`## World` is the first section", 1)[0]
        tail = flat(tail)
        for phrase in ("in a `2d` world", "scale in px", "hero height", "tile size", "screen size",
                       "side, top or angle", "visible area", "painted light direction", "materials: left out",
                       "animation: frames per movement"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, tail)


class LanguageTests(unittest.TestCase):
    def test_the_package_holds_no_chinese_text(self):
        for path in sorted((ROOT / "plugins/game-art").rglob("*")):
            if path.suffix in (".md", ".json", ".py", ".mjs", ".js", ".html"):
                with self.subTest(path=str(path.relative_to(ROOT))):
                    self.assertNotRegex(read(path), "[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]")

    def test_the_skills_on_chinese_tools_do_not_copy_their_language(self):
        for name in ("level", "pixel-character"):  # scene-look runs no upstream tool
            with self.subTest(skill=name):
                self.assertRegex(flat(skill(name)), r"never copy (its|their) chinese")


class EvalFileTests(unittest.TestCase):
    def test_game_art_init_has_a_scenario_for_the_world_rules(self):
        data = json.loads(read(SKILLS / "game-art-init/evaluations/baseline-evals.json"))
        behaviour = " ".join(" ".join(s["expected_behavior"]) for s in data["scenarios"])
        for phrase in ("## World", "pixel character", "grey level"):
            self.assertIn(phrase, behaviour)


class SceneLookSkillTests(unittest.TestCase):
    """Stories 18 to 20: material sets, a look to approve, baked light for VR."""

    def setUp(self):
        self.text = skill("scene-look")
        self.plain = flat(self.text)
        self.commands = "\n".join(bash_blocks(self.text))

    def assert_says(self, text, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_a_2d_world_stops_and_the_lighting_section_names_the_default_look(self):
        self.assert_says(self.plain, "in a `2d` world stop: no look, no material set and no bake", "## lighting",
                         "`look: art/looks/approved/<name>.json`", "once `lv_<name>_grey` is `approved`")

    def test_the_steps_run_in_order_and_the_bake_waits_for_the_yes(self):
        order = ["material fetch", "material make", "material check", "material put", "look check", "look shot",
                 '"$s" sheet', "stop for the yes", "look bake", "glb --scene", "assets.md"]
        positions = [self.plain.index(phrase) for phrase in order]
        self.assertEqual(positions, sorted(positions))

    def test_the_commands_are_the_ones_of_the_design(self):
        self.assertEqual(set(re.findall(r'"\$S" material (\w+)', self.commands)), {"fetch", "make", "check", "put"})
        self.assertEqual(set(re.findall(r'"\$S" look (\w+)', self.commands)), {"check", "shot", "bake"})
        options = set()
        for line in self.commands.splitlines():
            if re.search(r'"\$S" (material|look) ', line):
                options.update(re.findall(r" (--[a-z]+)", line))
        self.assertLessEqual(options, {"--out", "--size", "--metres", "--roughness", "--metal", "--depth", "--name",
                                       "--author", "--licence", "--profile", "--detail"})

    def test_the_bake_reads_the_approved_copy_and_is_checked_as_a_vr_scene(self):
        self.assertRegex(self.commands, r"look bake art/looks/approved/\S+\.json assets/LV_Harbour\.glb "
                                        r"--out assets/LV_Harbour_VR\.glb")
        self.assertIn("glb --scene assets/LV_Harbour_VR.glb --profile vr", self.commands)

    def test_it_stops_for_the_yes_then_copies_to_approved_and_never_edits_it(self):
        five = flat(step_text(self.text, 5))
        self.assert_says(five, "stop here and end the work", "after the user's yes", "art/looks/approved",
                         "never edit `approved/` by hand")
        self.assertLess(five.index("end the work"), five.index("art/looks/approved"))

    def test_looks_share_their_views_and_two_colours_are_printed(self):
        self.assert_says(self.plain, "two or three", "copy the same `views` into each", "two colours per look")

    def test_the_example_look_is_complete_and_within_its_limits(self):
        _, look = json_blocks(self.text)
        self.assertEqual(set(look), {"version", "name", "sun", "sky", "fog", "lamps", "views"})
        self.assertEqual(look["version"], 1)
        fields = {"sun": {"azimuth", "height", "color", "strength", "softness"}, "sky": {"color", "strength"},
                  "fog": {"color", "start", "density"}}
        for part, names in fields.items():
            self.assertEqual(set(look[part]), names)
        self.assertTrue(0 <= look["sun"]["azimuth"] <= 360 and 0 < look["sun"]["height"] <= 90)
        self.assertTrue(0 <= look["sun"]["strength"] <= 20 and 0 <= look["sun"]["softness"] <= 20)
        self.assertTrue(0 <= look["sky"]["strength"] <= 5)
        for lamp in look["lamps"]:
            self.assertEqual(set(lamp), {"name", "at", "color", "strength", "radius"})
            self.assertTrue(len(lamp["at"]) == 3 and 0 <= lamp["strength"] <= 5000 and 0 <= lamp["radius"] <= 2)
        self.assertTrue(look["views"])
        for view in look["views"]:
            self.assertEqual(set(view), {"name", "eye", "look_at", "fov"})
            self.assertTrue(len(view["eye"]) == len(view["look_at"]) == 3 and 8 <= view["fov"] <= 100)
        for item in look["lamps"] + look["views"]:
            self.assertRegex(item["name"], r"\A[A-Za-z0-9_-]+\Z")
        for part in [look["sun"], look["sky"], look["fog"], *look["lamps"]]:
            self.assertRegex(part["color"], r"\A#[0-9A-Fa-f]{6}\Z")

    def test_sets_are_put_on_by_the_command_with_an_example_of_its_file(self):
        self.assertNotIn("```python", self.text)
        sets, _ = json_blocks(self.text)
        self.assertTrue(sets)
        for folder, names in sets.items():
            self.assertRegex(folder, r"\Aart/materials/\w+\Z")
            self.assertTrue(names and all(isinstance(name, str) for name in names))
        self.assertRegex(self.commands, r"material put art/levels/Harbour/preview-\d/blockout\.glb \S+\.json "
                                        r"--out art/levels/Harbour/Harbour_surfaced\.glb")
        self.assertRegex(self.commands, r"material put art/levels/Harbour/Harbour\.blend \S+\.json "
                                        r"--out assets/LV_Harbour\.glb")

    def test_a_grey_level_is_shown_with_its_sets_on(self):
        shots = re.findall(r"look shot (\S+) (\S+) ", self.commands)
        self.assertEqual({scene for _, scene in shots}, {"art/levels/Harbour/Harbour_surfaced.glb",
                                                         "assets/LV_Harbour.glb"})

    def test_a_finished_level_gets_its_sets_also_with_an_approved_look(self):
        one = flat(step_text(self.text, 1))
        self.assert_says(one, "**grey level:**", "**finished level:**", "steps 2 and 3 again",
                         "also when its look is already approved")
        self.assertNotIn("go to step 6", one)
        self.assertRegex(self.commands, r"look shot art/looks/approved/\S+ assets/LV_Harbour\.glb ")
        self.assert_says(self.plain, "a game without vr ends with")

    def test_the_engine_notes_give_the_test_square_the_fog_and_what_the_engine_draws(self):
        self.assert_says(self.plain, "`#e7e7e7`", "roughness 1", "no specular", "nearer than `fog.start`",
                         "1 - exp(-density x max(0, distance from the camera - start))",
                         "the engine draws itself:** live shadows, fog, glow", "units differ per engine",
                         "match by the two colours, not by copying")

    def test_the_sheet_is_large_enough_and_the_hints_from_the_first_users_are_there(self):
        for line in re.findall(r'"\$S" sheet .*', self.commands):
            self.assertIn("--columns 2 --cell-size 760", line)
        self.assert_says(self.plain, "`fov` is the vertical angle", "light is cut", "long timeout",
                         "next to the lantern", "changed `views` only", "docs/art/assets.md",
                         "`assets.md` next to the assets")
        self.assertLessEqual(len(self.text.splitlines()), 140)

    def test_moving_things_stay_out_and_pixel_characters_are_tinted(self):
        self.assert_says(self.plain, "things that move (characters, doors) stay out of the bake", "blob shadow",
                         "tint the sprite with the sun colour")

    def test_the_records_name_author_licence_and_the_visible_credit(self):
        self.assert_says(self.text, "`material set`", "`look`", "LK_Harbour_Dusk", "author and licence",
                         '"Textures from Poly Haven"', "estimated from the colour")


class LookInTheOtherSkillsTests(unittest.TestCase):
    def test_the_director_plans_both_kinds_after_the_grey_level(self):
        text = skill("director")
        rows = table_rows(text, ASSET_HEADER)
        names = [row[0] for row in rows]
        for kind in ("material set", "look"):
            with self.subTest(kind=kind):
                row, = [row for row in rows if row[1] == kind]
                self.assertEqual(row[2], "scene-look")
                self.assertGreater(names.index(row[0]), names.index("LV_Harbour_Grey"))
        look, = [row for row in rows if row[1] == "look"]
        self.assertEqual(look[0], "LK_Harbour_Dusk")
        self.assertEqual(look[4], "blocked: needs a yes on LV_Harbour_Grey")
        self.assertRegex(art_md_block(text), r"(?ms)^## Lighting\n.*?^Look: .*art/looks/approved/<Name>\.json.*?^## Sil")

    def test_the_director_plans_no_look_in_a_2d_world(self):
        text = skill("director")
        planned = {row[0]: row[1:] for row in table_rows(text, ["world", "planned", "left out"])}
        for world in ("3D", "pixel characters in a 3D world"):
            self.assertIn("material sets and looks", planned[world][0])
        self.assertNotIn("look", planned["2D"][0])
        self.assertIn("material sets and looks", planned["2D"][1])
        self.assertIn("there is no model, animation set, level, material set, look or vr row", flat(text))

    def test_the_connection_standard_has_both_routes_with_their_checks(self):
        plain = flat(standard_block(skill("game-art-init")))
        spec, plan = plain.split("- **plan**", 1)
        self.assertIn("nothing goes to model-3d, level or scene-look", spec)
        self.assertIn("route scene-look", spec)
        for phrase in ("skills/scene-look/skill.md", "material check <folder> [--profile vr]",
                       "look check <look.json>", "look bake <approved look.json>", "glb --scene <lv_name_vr.glb> --profile vr",
                       "a look gets a task only when the grey row is `approved`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, plan)
        self.assertIn("`scene-look`", skill("game-art-init").split("## Step 8", 1)[1].split("under `## Stage rules`")[0])

    def test_the_level_skill_points_to_the_look_before_it_records(self):
        eight = step_text(skill("level"), 8)
        self.assertIn("/game-art:scene-look", eight)
        self.assertIn("LV_Harbour_VR.glb", eight)

    def test_the_standard_credits_the_ideas_and_poly_haven(self):
        text = read(ROOT / "plugins/game-art/standards/art.md")
        row, = [line for line in text.splitlines() if line.startswith("| [hd2d-world-builder]")]
        self.assertIn("`lighting.md`", row)
        self.assertIn("`materials.md`", row)
        row, = [line for line in text.splitlines() if line.startswith("| [Poly Haven]")]
        for phrase in ("material fetch", "https://github.com/Poly-Haven/Public-API/blob/master/ToS.md",
                       "2027-01-01", '"Textures from Poly Haven"', "CC0"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, row)
        self.assertIn("`/game-art:scene-look`", text)



ART_TERMS = SKILLS.parent / "standards/art-terms.md"
ART_STANDARD = SKILLS.parent / "standards/art.md"
REVIEW_SCRIPT = SKILLS / "director/scripts/game_art.py"
TERM_AREAS = ("Shape", "Composition", "Surfaces", "Light", "Effects", "Camera", "Animation", "2D and pixel art")
TERM_HEADER = ["sounds like", "term", "change", "who", "vr"]
WHO = ("model", "surface", "look", "layout", "picture", "animation", "engine")
SOURCES = "Sources checked"
SOURCE_URLS = ("https://dev.epicgames.com/documentation/en-us/unreal-engine/xr-best-practices-in-unreal-engine",
               "https://developers.meta.com/horizon/blog/pc-rendering-techniques-to-avoid-when-developing-for-mobile-vr/",
               "https://docs.godotengine.org/en/latest/tutorials/rendering/renderers.html",
               "https://groups.csail.mit.edu/graphics/pubs/wet_materials_egwr99.pdf")
ROUTE_TABLE = ["area", "seen where", "term", "change", "who"]
ART_STANDARD_UPSTREAM = ["project", "author", "licence", "commit", "commit date", "added", "use", "what we use"]
ART_STANDARD_IDEAS = ["source", "author", "page date", "read", "what we took"]


def term_tables(text):
    """Each `## ` section of the terms file, with the rows of its table."""
    tables = {}
    for block in re.split(r"\n(?=## )", text)[1:]:
        tables[block.split("\n", 1)[0][3:].strip()] = table_rows(block, TERM_HEADER)
    return tables


def review_body(text):
    """The skill text after its frontmatter."""
    return text.split("\n---\n", 1)[1]


class ArtTermsTests(unittest.TestCase):
    """Story 21 and Architecture 12: the terms table, its columns, its facts and the names it uses."""

    def setUp(self):
        self.text = read(ART_TERMS)
        self.tables = term_tables(self.text)
        self.rows = [row for name in TERM_AREAS for row in self.tables.get(name, [])]
        self.by_term = {row[1]: row for row in self.rows}

    def test_eight_tables_one_per_area_and_none_is_empty(self):
        self.assertEqual([name for name in self.tables if name != SOURCES], list(TERM_AREAS))
        for name in TERM_AREAS:
            with self.subTest(area=name):
                self.assertGreaterEqual(len(self.tables[name]), 6)

    def test_about_sixty_terms_and_no_term_twice(self):
        self.assertTrue(55 <= len(self.rows) <= 70, len(self.rows))
        terms = [row[1].lower() for row in self.rows]
        self.assertEqual(len(terms), len(set(terms)))

    def test_every_cell_is_filled_and_who_and_vr_come_from_their_lists(self):
        for row in self.rows:
            with self.subTest(term=row[1]):
                self.assertEqual(len(row), 5)
                self.assertTrue(all(row))
                self.assertIn(row[3], WHO)
                self.assertRegex(row[4], r"\A(same|same, through look bake|avoid|instead: \S.*)\Z")

    def test_the_rows_that_change_the_light_are_same_through_look_bake(self):
        self.assertIn("same, through look bake", flat(self.text))
        self.assertIn("keeps only colour", flat(self.text))
        for term in LOOK_TERMS:
            with self.subTest(term=term):
                self.assertEqual(self.by_term[term][4], "same, through look bake")

    def test_blur_depth_of_field_shake_follow_and_tracking_cameras_are_avoid_in_vr(self):
        for term in ("Depth of field", "Motion blur", "Camera shake", "Follow camera", "Tracking shot"):
            with self.subTest(term=term):
                self.assertEqual(self.by_term[term][4], "avoid")

    def test_the_terms_file_has_the_wording_of_the_trial_and_no_aside_on_the_kind(self):
        self.assertIn("In a trial", self.text)
        self.assertNotIn("In the trial", self.text)
        self.assertNotIn("check its kind", self.text)

    def test_the_terms_name_only_commands_and_skills_that_exist(self):
        for name in set(re.findall(r"/game-art:([\w-]+)", self.text)):
            with self.subTest(skill=name):
                self.assertTrue((SKILLS / name / "SKILL.md").is_file())
        usage = subprocess.run([sys.executable, "-I", str(REVIEW_SCRIPT), "--help"], capture_output=True,
                               text=True).stdout
        verbs = set(re.findall(r"(?m)^  (\w+)\s{2,}", usage))
        for verb in set(re.findall(r"game_art\.py (\w+)", self.text)):
            with self.subTest(verb=verb):
                self.assertIn(verb, verbs)

    def test_the_table_rule_is_stated_and_no_sounds_like_names_its_own_term(self):
        self.assertIn("is a complaint or a wish of a person who looks at the picture", flat(self.text))
        self.assertIn("never a description of the term", flat(self.text))
        for row in self.rows:
            with self.subTest(term=row[1]):
                self.assertNotIn(row[1].lower(), row[0].lower())

    def test_the_rows_the_review_needs_say_what_a_person_sees_and_what_to_change(self):
        expected = {
            "Silhouette": ["make the big shapes differ", "## silhouettes", "blockout"],
            "Primary, secondary and tertiary forms": ["a mush of small bits, nothing big to read"],
            "Wear and edge wear": ["worn edges", "own texture", "## materials"],
            "Surface detail": ["one flat colour, like paper", "material fetch", "material put"],
            "Roughness variation": ["some objects"],
            "Repetition": ["some objects"],
            "Focal point": ["the eye goes to the strongest contrast", "lamps[]", "only frames it"],
            "Value contrast": ["## palette", "second and third panel"],
            "Framing": ["## camera", "views[]"],
            "Landmark": ["tower", "world.json"],
            "Depth layers": ["near, middle and far", "views[]"],
            "Low or high angle": ["down on everything like a bird", "big and strong", "overview", "views[]"],
            "Field of view": ["## camera", "views[]"],
            "Three-quarter view": ["game camera", "## camera", "draw-2d"],
            "Rim light": ["lamps[]", "name"],
            "Key light": ["light from everywhere", "sun.strength", "sky.strength", "sun.azimuth",
                          "scene-look step 4", "sine", "3.2", "height of 15"],
            "Unlit": ["flat colours without any shade", "unlit materials"],
            "Bounced light": ["the shade is dead grey", "look bake", "sky.color"],
            "Fog depth": ["near the horizon", "sky.color", "fog.start", "fog.density"],
            "Crushed blacks, blown whites": ["black blobs", "white roof glares", "sky.strength", "sun.strength"],
            "Emissive": ["does not look lit", "emission colour and strength", "look bake"],
            "Subsurface (skin, leaves)": ["hard and dead", "cardboard"],
            "Clear coat": ["lacquer or car paint"],
            "Wetness": ["after the rain"],
            "Decal": ["too clean", "cracks", "puddles"],
            "Particles": ["flies off when it breaks"],
            "Trail": ["cannot follow the sword"],
            "Flipbook": ["the fire or smoke should move", "frame", "draw-2d", "slice-sheet", "engine plays them"],
            "Hit flash": ["turns white or bright", "a few frames"],
            "Timing": ["the blast has no punch", "build-up", "fade"],
            "Ambient life": ["small moving things added by the engine"],
            "Glow (bloom)": ["does not feel hot", "threshold"],
            "Reflections": ["the wet floor mirrors nothing", "reflection probes"],
            "Sun beams": ["rays of light", "cone"],
            "Depth of field": ["like a film"],
            "Camera shake": ["the hit has no force", "switch"],
            "Follow camera": ["lags", "a little ahead"],
            "Tracking shot": ["show me the street as we walk past"],
            "Weight": ["a slower start", "dip on landing"],
            "Arcs": ["several poses"],
            "Foot sliding": ["game_art.py motion", "speed"],
            "Selective outline": ["darker tone", "## style", "harsh"],
            "Dithering": ["screen door", "rough material", "middle colour"],
            "Pillow shading": ["like a pillow", "palette keys"],
            "Mixed pixel sizes": ["finer than the rest", "check --expect-size 16x16"],
            "Banding": ["do not line up", "16"],
            "Hue shift": ["blue or violet", "yellow", "PALETTE"],
            "Icon readability": ["one large shape", "fewer details", "squint"],
        }
        for term, phrases in expected.items():
            with self.subTest(term=term):
                self.assertIn(term, self.by_term)
                text = " ".join(self.by_term[term][:3]).lower()
                for phrase in phrases:
                    self.assertIn(phrase.lower(), text)

    def test_the_rows_that_differ_in_vr_say_so(self):
        expected_vr = {
            "Surface detail": "instead: paint the detail into the colour tile, real geometry for large bumps; "
                              "a baked level keeps only colour",
            "Roughness variation": "instead: light and dark patches in the colour tile",
            "Metal or not": "instead: on a baked level, paint it into the colour tile",
            "Wetness": "instead: only the darker colour survives the bake",
            "Clear coat": "instead: a painted highlight in the colour tile",
            "Reflections": "instead: a painted or mesh fake on a baked level; reflection probes only for things "
                           "that stay lit",
            "Follow camera": "avoid",
            "Glow (bloom)": "instead: a sprite glow (Meta: no real bloom on a standalone headset)",
            "Wear and edge wear": "instead: real geometry for a chip near the eye",
        }
        for term, vr in expected_vr.items():
            with self.subTest(term=term):
                self.assertEqual(self.by_term[term][4], vr)
        self.assertTrue(self.by_term["Sun beams"][4].startswith("instead: one or two see-through cone meshes"))

    def test_the_owners_of_the_changed_rows_are_right(self):
        who = {"Emissive": "model", "Wear and edge wear": "model", "Field of view": "engine",
               "Three-quarter view": "engine", "Ambient life": "engine", "Low or high angle": "engine",
               "Framing": "engine", "Flipbook": "picture", "Arcs": "animation", "Foot sliding": "animation"}
        for term, owner in who.items():
            with self.subTest(term=term):
                self.assertEqual(self.by_term[term][3], owner)

    def test_the_cluster_row_does_not_mention_the_colour_count(self):
        self.assertNotIn("max-colors", self.by_term["Cluster"][2])

    def test_the_terms_say_what_the_tools_act_on_not_only_what_an_engine_does(self):
        self.assertIn("`sun.softness`", self.text)
        self.assertIn("`fog.density`", self.text)
        self.assertIn("`material make --roughness`", self.text)
        self.assertIn("`views[].fov`", self.text)

    def test_the_sources_are_cited_with_the_date_they_were_read(self):
        section = self.text.split(f"## {SOURCES}", 1)[1]
        for url in SOURCE_URLS:
            with self.subTest(url=url):
                line = next(line for line in section.splitlines() if url in line)
                self.assertIn("2027-01-01", line)
        self.assertIn("2019-11-19", section)


class ArtReviewSkillTests(unittest.TestCase):
    """Story 21: the review reads the style and the terms, squints, answers in a table and waits for the pick."""

    def setUp(self):
        self.text = skill("art-review")
        self.body = flat(review_body(self.text))
        self.commands = "\n".join(bash_blocks(self.text))

    def assert_says(self, text, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_it_has_frontmatter_usage_and_the_boundary_with_frames_and_tune(self):
        self.assertRegex(self.text, r"\A---\nname: art-review\ndescription: .+\n---\n")
        self.assertIn("Does not trigger for", self.text)
        self.assertIn("**Usage:** `/game-art:art-review ", self.text)
        self.assert_says(self.body, "`frames`", "`tune`")

    def test_it_fits_under_ninety_lines(self):
        self.assertLess(len(self.text.splitlines()), 90)

    def test_it_has_no_stray_blank_lines(self):
        self.assertNotIn("\n\n\n", self.text)

    def test_it_reads_the_style_and_the_terms_before_it_judges_the_picture(self):
        order = ["`art.md`", "art-terms.md", '"$s" squint', "open the picture", "stop for the user's pick"]
        positions = [self.body.index(phrase.lower()) for phrase in order]
        self.assertEqual(positions, sorted(positions))

    def test_the_style_comes_from_art_md_and_design_md_or_the_users_words(self):
        self.assert_says(self.body, "`design.md` for ui and icons", "without either",
                         "take the style from the user's words", "say so", "do not write the file",
                         "never goes against", "is never a fault")

    def test_step_one_asks_without_a_path_and_names_the_look_shot_command(self):
        step = flat(step_text(self.text, 1))
        self.assert_says(step, "without a path and without an asset list, ask for the picture",
                         "`game_art.py look shot look.json file.glb out_dir`", "its own skill")

    def test_squint_runs_with_the_command_of_the_design(self):
        self.assertIn(SCRIPT_LINE, self.commands)
        self.assertRegex(self.commands, r'"\$S" squint art/\S+\.png --out art/review/\S+\.png')

    def test_squint_messages_stop_for_a_bad_picture_and_go_on_by_eye_for_any_other_failure(self):
        step = flat(step_text(self.text, 3))
        self.assert_says(step, "starts with the picture's path", "stop and show it", "any other failure",
                         "`uv` missing", "packages cannot be fetched", "go on by eye",
                         "the brightness was not measured", "the command makes the folder of file")
        stop = flat(self.body.split("## when to stop", 1)[1])
        self.assert_says(stop, "starts with the picture's path", "stop and show it", "go on by eye")

    def test_an_svg_is_screenshotted_to_png_or_judged_by_eye_and_a_sheet_gives_only_its_panels(self):
        step = flat(step_text(self.text, 3))
        self.assert_says(step, "svg", "png screenshot", "real size", "take the numbers from the asset's own file",
                         "of a sheet use only the three panels")

    def test_no_prose_line_is_longer_than_120_characters(self):
        for number, line in enumerate(self.text.splitlines(), 1):
            if line.startswith(("|", "description:")):
                continue
            with self.subTest(line=number):
                self.assertLessEqual(len(line), 120)

    def test_each_area_is_pass_fail_or_not_shown_or_not_applicable(self):
        self.assertIn("pass, fail, or not shown / not applicable", self.body)

    def test_the_answer_is_a_table_of_at_most_three_changes_then_lines(self):
        self.assert_says(self.body, "at most three changes", "best help for the work first",
                         "one line per failing area not in the table", "one line for the passes",
                         "one line for the rest")
        rows = table_rows(self.text, ROUTE_TABLE)
        self.assertTrue(1 <= len(rows) <= 3, rows)
        for row in rows:
            self.assertIn(row[4], WHO)
            self.assertTrue(all(row))

    def test_the_example_covers_all_eight_areas_with_exact_values(self):
        example = self.text.split("Example for", 1)[1].split("## Step 6", 1)[0]
        for area in TERM_AREAS:
            with self.subTest(area=area):
                self.assertIn(area, example)
        self.assertIn("`sun.strength` 0.5 to 3.2", example)
        self.assertIn("starting points", flat(example))

    def test_a_fine_picture_gets_no_table_and_nothing_to_pick(self):
        self.assert_says(self.body, "a fine picture", "say so", "give no table", "pick nothing")

    def test_the_squint_numbers_are_not_faults_by_themselves(self):
        self.assert_says(self.body, "not faults by themselves", "a white icon, a night scene or fog is right at an edge")

    def test_in_vr_blur_depth_of_field_shake_and_self_moving_cameras_are_never_proposed(self):
        self.assert_says(self.body, "never proposed for vr")

    def test_a_word_outside_the_table_is_checked_in_the_documentation(self):
        self.assert_says(self.body, "may use other terms", "check the documentation for a setting you are not sure of")

    def test_it_stops_for_the_pick_and_changes_no_file_in_step_six(self):
        six = flat(step_text(self.text, 6))
        self.assert_says(six, "stop for the user's pick", "no file is changed")

    def test_step_seven_limits_the_round_to_the_callers_own_work(self):
        seven = flat(step_text(self.text, 7))
        self.assert_says(seven, "used by another skill", "step 6 does not apply here",
                         "each change inside that skill's own work", "only named", "once per asset",
                         "no further painted image in this round; such a change is left open",
                         "run the checks again", "drop a worse version")
        self.assertNotIn("`edit`", seven)
        self.assertNotIn("limit", seven)

class ArtReviewEvalTests(unittest.TestCase):
    def test_three_scenarios_in_the_format_of_the_neighbours(self):
        data = json.loads(read(SKILLS / "art-review/evaluations/baseline-evals.json"))
        neighbour = json.loads(read(SKILLS / "scene-look/evaluations/baseline-evals.json"))
        self.assertEqual(set(data), set(neighbour))
        self.assertEqual(data["skill"], "art-review")
        self.assertEqual(data["skill_version_at_eval_creation"], "0.8.0")
        self.assertEqual(len(data["scenarios"]), 3)
        for scenario in data["scenarios"]:
            with self.subTest(scenario=scenario["id"]):
                self.assertEqual(set(scenario), set(neighbour["scenarios"][0]))
                self.assertTrue(scenario["query"] and scenario["expected_behavior"])
        behaviour = " ".join(" ".join(s["expected_behavior"]) for s in data["scenarios"])
        for phrase in ("squint", "at most three changes", "no file is changed", "is fine", "depth of field"):
            self.assertIn(phrase, behaviour)


class ReviewLineTests(unittest.TestCase):
    """Architecture 12: one review line in each named step, and the director's batch once."""

    def review(self, name, number):
        return flat(paragraph_with(step_text(skill(name), number), "**Review.**"))

    def test_the_four_skills_have_one_review_line_in_the_named_step(self):
        for name, number in (("model-3d", 5), ("scene-look", 4), ("draw-2d", 5), ("pixel-character", 6)):
            with self.subTest(skill=name):
                line = self.review(name, number)
                self.assert_review(line, "run `/game-art:art-review` once on", "not for concept images or compare sheets",
                                   "only name the others", "run the checks again", "drop a worse version")
                self.assertEqual(skill(name).count("/game-art:art-review"), 1)

    def assert_review(self, line, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, line)

    def test_the_model_line_does_not_mention_a_look(self):
        self.assertNotIn("look", self.review("model-3d", 5))

    def test_scene_look_changes_are_a_new_look_file_or_set_with_new_pictures(self):
        self.assertIn("a change is a new look file or set, with new pictures", self.review("scene-look", 4))

    def test_draw_2d_and_pixel_character_make_no_further_painted_image(self):
        for name, number in (("draw-2d", 5), ("pixel-character", 6)):
            with self.subTest(skill=name):
                self.assertIn("no further painted image in this round; such a change is left open",
                              self.review(name, number))

    def test_draw_2d_without_a_real_screen_uses_the_contact_sheet_of_step_4_or_a_png_of_an_svg(self):
        line = self.review("draw-2d", 5)
        self.assertIn("without a real screen yet", line)
        self.assertIn("contact sheet of step 4", line)
        self.assertIn("svg", line)
        self.assertIn("png screenshot", line)
        self.assertIn("squint the asset file", line)

    def test_scene_look_makes_the_sheet_again_from_the_shown_looks_only(self):
        step = flat(step_text(skill("scene-look"), 4))
        for phrase in ("make the sheet again", "only from the looks that are shown", "name the files",
                       "not the wildcard"):
            self.assertIn(phrase, step)

    def test_a_grey_level_is_not_reviewed_for_surfaces_or_light(self):
        self.assertIn("a grey level is not reviewed for surfaces or light", flat(step_text(skill("scene-look"), 4)))

    def test_the_director_reviews_a_batch_once_on_its_contact_sheet_as_a_report(self):
        step = flat(step_text(skill("director"), 5))
        self.assertIn("a batch of one kind is reviewed once, on its contact sheet, as a report only", step)
        self.assertIn("use the panels only", step)
        self.assertIn("`/game-art:art-review`", step)

    def test_the_stage_rules_list_the_review_skill(self):
        line, = [line for line in skill("game-art-init").splitlines() if "`scene-look`) and `game_art.py` instead" in line]
        self.assertIn("`art-review`", line)


class CommandsAgreeTests(unittest.TestCase):
    """The commands, options and look fields named in the review and the terms agree with the scripts."""

    def setUp(self):
        self.texts = {"art-review": skill("art-review"), "art-terms": read(ART_TERMS)}
        self.source = "\n".join(read(path) for path in sorted((ROOT / "plugins/game-art").rglob("*.py")))
        spec = importlib.util.spec_from_file_location("game_art_under_test", REVIEW_SCRIPT)
        self.game_art = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.game_art)
        material = re.search(r"def material\(tokens, dry_run\):.*?not in \(([^)]*)\)", self.source, re.S)
        self.material_verbs = set(re.findall(r'"(\w+)"', material.group(1)))

    def test_bare_verbs_and_their_subverbs_are_the_scripts(self):
        for name, text in self.texts.items():
            for item in re.findall(r"`([^`\n]+)`", text):
                words = item.replace("game_art.py ", "").split()
                if not words or words[0] not in GAME_VERBS:
                    continue
                with self.subTest(file=name, item=item):
                    self.assertIn(words[0], self.game_art.COMMANDS)
                    if len(words) > 1 and re.fullmatch(r"[a-z][a-z-]*", words[1]):
                        if words[0] == "material":
                            self.assertIn(words[1], self.material_verbs)
                        elif words[0] == "look":
                            self.assertIn(words[1], self.game_art.LOOK_HELP)
                        else:
                            self.assertIn(f'"{words[1]}"', self.source)

    def test_bash_blocks_run_known_verbs(self):
        for line in bash_blocks(self.texts["art-review"]):
            for verb in re.findall(r'"\$S" (\w+)', line):
                with self.subTest(verb=verb):
                    self.assertIn(verb, self.game_art.COMMANDS)

    def test_options_named_in_the_review_and_the_terms_exist_in_the_scripts(self):
        for name, text in self.texts.items():
            for option in set(re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", text)):
                with self.subTest(file=name, option=option):
                    self.assertIn(option, self.source)

    def test_look_fields_named_in_backticks_are_fields_of_the_look(self):
        ranges = self.game_art.LOOK_RANGES
        allowed = {"sun": set(ranges["sun"]) | {"color"}, "sky": set(ranges["sky"]) | {"color"},
                   "fog": set(ranges["fog"]) | {"color"}, "lamps": set(ranges["lamps"]) | {"name", "at", "color"},
                   "views": set(ranges["views"]) | {"name", "eye", "look_at"},
                   "camera": {"pitch", "distance", "fov", "lift", "ahead"}}
        for name, text in self.texts.items():
            for part, field in re.findall(r"`(sun|sky|fog|lamps|views|camera)(?:\[\])?\.(\w+)`", text):
                with self.subTest(file=name, field=f"{part}.{field}"):
                    self.assertIn(field, allowed[part])


GAME_VERBS = {"material", "look", "level", "character", "edit", "glb", "check", "sheet", "squint", "doctor",
              "pixel", "paint", "blend", "upstream"}
LOOK_TERMS = ("Key light", "Fill light", "Rim light", "Warm against cool", "Focal point", "Value contrast",
              "Crushed blacks, blown whites")



class ArtReviewDocsTests(unittest.TestCase):
    def test_the_plugins_page_has_the_row_of_the_review(self):
        self.assertIn("| `/game-art:art-review` |", read(ROOT / "docs/plugins.md"))

    def test_the_index_and_the_readme_name_the_review_and_version(self):
        self.assertIn("art review (game-art 0.8.0)", read(ROOT / "docs/INDEX.md"))
        row, = [line for line in read(ROOT / "README.md").splitlines() if line.startswith("| **`game-art`**")]
        self.assertIn("a review of a picture that names what is missing", row)

    def test_the_manifest_and_the_listing_are_0_9_0(self):
        manifest = json.loads(read(ROOT / "plugins/game-art/.claude-plugin/plugin.json"))
        listing = json.loads(read(ROOT / ".claude-plugin/marketplace.json"))
        entry, = [item for item in listing["plugins"] if item["name"] == "game-art"]
        self.assertEqual(manifest["version"], "0.9.0")
        self.assertEqual(entry["version"], "0.9.0")


class ArtStandardTests(unittest.TestCase):
    """art.md: who uses it, the Checks list, and the credits for ideas only."""

    def setUp(self):
        self.text = read(ART_STANDARD)

    def test_the_header_names_the_review_as_a_user_of_the_standard(self):
        self.assertIn("`/game-art:art-review`", self.text.split("## Where a fact lives", 1)[0])

    def test_the_checks_list_names_the_squint_and_the_review(self):
        checks = self.text.split("## Checks", 1)[1].split("\n## ", 1)[0]
        self.assertIn("game_art.py squint", checks)
        self.assertIn("art-review", checks)

    def test_the_three_credits_are_idea_rows_with_their_pinned_commits(self):
        rows = table_rows(self.text, ART_STANDARD_UPSTREAM)
        credits = {"agent-prompts": ("8dadc2efed08520e2ac2015c48f717ed3e9dd99a", "2027-01-01", "MIT"),
                   "game-polish-skill": ("7665f4e356791e21c1c9373c227ff9691d5c86b9", "2026-12-28", "MIT"),
                   "vibedgames": ("75f669c3d2849fe228c6866a620bdcd7ec1ecb43", "2027-01-01", "MIT")}
        for name, (commit, commit_date, licence) in credits.items():
            with self.subTest(project=name):
                row, = [row for row in rows if row[0].startswith(f"[{name}](https://github.com/")]
                self.assertEqual(row[2], licence)
                self.assertEqual(row[3], commit)
                self.assertEqual(row[4], commit_date)
                self.assertEqual(row[5], "2027-01-01")
                self.assertEqual(row[6], "idea")

    def test_the_credits_say_only_what_was_taken(self):
        rows = {row[0].split("]")[0][1:]: row for row in table_rows(self.text, ART_STANDARD_UPSTREAM)}
        self.assertIn("check which areas and terms", rows["agent-prompts"][7])
        self.assertIn("pass or fail", rows["vibedgames"][7])
        self.assertNotIn("tone curve", rows["vibedgames"][7])

    def test_the_checks_say_when_the_review_changes_nothing(self):
        checks = self.text.split("## Checks", 1)[1].split("\n## ", 1)[0]
        self.assert_says(flat(checks), "changes nothing before the user's pick",
                         "only that skill's own unapproved work")

    def assert_says(self, text, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_the_facebook_post_is_an_idea_row_and_its_link_is_not_known(self):
        rows = table_rows(self.text, ART_STANDARD_IDEAS)
        row, = [row for row in rows if row[1] == "AI Zhi Ban Suo"]
        self.assertEqual(row[0], "[Facebook post](https://www.facebook.com)")
        self.assertEqual(row[2], "undated")
        self.assertEqual(row[3], "2027-01-01")
        self.assertIn("not known", row[4])


if __name__ == "__main__":
    unittest.main()
