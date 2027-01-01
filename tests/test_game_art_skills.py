"""The game-art skills for worlds, levels and pixel characters (docs/specs/game-art, Architecture 6 to 10,
Stories 9 and 13 to 17).

These read the skill files: they check the behaviour the design names, not the exact sentences. No test
needs Node.js, Blender, uv, agy or the network. The scripts behind the commands are tested in
tests/test_game_art.py and tests/test_pixel_character.py.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugins/game-art/skills"
SCRIPT_LINE = 'S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"'
NEW_SKILLS = ("level", "pixel-character")
SKILL_LINE_LIMIT = 140
ROUTES = {"model-3d", "draw-2d", "dcg", "level", "pixel-character"}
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
        for phrase in ("in a 2d world nothing goes to", "nothing goes to model-3d or level", "32 to 128 px",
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
        for name in NEW_SKILLS:
            with self.subTest(skill=name):
                self.assertRegex(flat(skill(name)), r"never copy (its|their) chinese")


class EvalFileTests(unittest.TestCase):
    def test_game_art_init_has_a_scenario_for_the_world_rules(self):
        data = json.loads(read(SKILLS / "game-art-init/evaluations/baseline-evals.json"))
        behaviour = " ".join(" ".join(s["expected_behavior"]) for s in data["scenarios"])
        for phrase in ("## World", "pixel character", "grey level"):
            self.assertIn(phrase, behaviour)


if __name__ == "__main__":
    unittest.main()
