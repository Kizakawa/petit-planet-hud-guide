# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comprehensive tests for the 100% read-only PEP-HUD Guide Overlay."""

from __future__ import annotations

import sys
import tkinter as tk
import unittest

import numpy as np
from PIL import Image, ImageDraw

from fishing_intelligence.guide_overlay import (
    CommunityGuideEngine,
    CreatureGuideEngine,
    CropTreeGuideEngine,
    FlowerBreedingEngine,
    FlowerGridVisionScanner,
    GuideOverlayController,
    GuideRepository,
    RecipeLookupEngine,
    TooltipOcrScanner,
    get_default_repository,
)
from fishing_intelligence.guide_overlay.gameta_sync import parse_gameta_codes_html
from fishing_intelligence.guide_overlay.views.window import compute_drawer_geometry


class GuideOverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo: GuideRepository = get_default_repository()
        cls.flower_engine = FlowerBreedingEngine(cls.repo)
        cls.recipe_engine = RecipeLookupEngine(cls.repo)
        cls.crop_engine = CropTreeGuideEngine(cls.repo)
        cls.creature_engine = CreatureGuideEngine(cls.repo)
        cls.community_engine = CommunityGuideEngine(cls.repo)

    def test_repository_catalog_integrity(self) -> None:
        species = self.flower_engine.list_species()
        self.assertEqual(len(species), 13)
        self.assertEqual(len(self.repo.breeding_rules), 49)
        for rule in self.repo.breeding_rules:
            self.assertIsNotNone(rule.child_id, f"missing child_id for {rule.child_name_vi}")
            fl = self.repo.flowers_by_id.get(rule.child_id)
            self.assertIsNotNone(fl, f"child flower missing from flowers_by_id: {rule.child_name_vi}")
            self.assertIsNotNone(fl.icon_path, f"icon missing for {rule.child_name_vi}")
            self.assertTrue(fl.icon_path.is_file())

        self.assertGreaterEqual(len(self.repo.recipes), 160)
        self.assertEqual(len(self.repo.crop_families), 17)
        for fam in self.repo.crop_families:
            self.assertEqual(len(fam.variants), 9, f"{fam.name_vi} expected 9 variants")
        self.assertGreaterEqual(len(self.repo.trees), 100)
        self.assertGreaterEqual(len(self.repo.luca_fruits), 20)

    def test_flower_reverse_breeding_tree_and_layout(self) -> None:
        # Nguyệt Quý Nhung Đen <- Nguyệt Quý Mây Tím + Mây Tím <- Lam + Hồng
        target = next(
            f for f in self.flower_engine.list_species_flowers("mooncycle-rose") if "Nhung Đen" in f.name_vi
        )
        plan = self.flower_engine.build_breeding_plan(target.entity_id)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.layout_kind, "self_cross_2x2")
        self.assertFalse(plan.ancestry_tree.is_base)
        self.assertGreaterEqual(len(plan.ancestry_tree.parents), 1)
        mid = plan.ancestry_tree.parents[0]
        self.assertIn("Mây Tím", mid.flower_name_vi)
        self.assertFalse(mid.is_base)
        self.assertEqual(len(mid.parents), 2)

    def test_flower_cross_layout_detects_contamination_risk(self) -> None:
        checked = 0
        for rule in self.repo.breeding_rules:
            if not rule.is_self_cross and rule.child_id is not None:
                plan = self.flower_engine.build_breeding_plan(rule.child_id)
                self.assertIsNotNone(plan)
                self.assertEqual(len(plan.grid), 4)
                self.assertEqual(len(plan.grid[0]), 4)
                if plan.primary_rule is not None and not plan.primary_rule.is_self_cross:
                    self.assertIn(plan.layout_kind, ("checkerboard_2x2", "isolated_pairs"))
                    checked += 1
        self.assertGreater(checked, 20)

    def test_flower_forward_grid_simulation_and_blocked_warning(self) -> None:
        rose_flowers = self.flower_engine.list_species_flowers("mooncycle-rose")
        by_name = {f.name_vi: f.entity_id for f in rose_flowers}
        lam = by_name["Nguyệt Quý Lam"]
        hong = by_name["Nguyệt Quý Hồng"]
        grid = [
            [None, None, None],
            [lam, hong, None],
            [None, None, None],
        ]
        sim = self.flower_engine.simulate_grid("mooncycle-rose", grid, friend_waters=4)
        self.assertGreaterEqual(sim.active_pair_count, 1)
        new_names = {c.flower_name_vi for c in sim.aggregate_chances if not c.is_clone}
        self.assertIn("Nguyệt Quý Mây Tím", new_names)
        for ch in sim.aggregate_chances:
            self.assertGreater(ch.probability, 0.0)
            self.assertLessEqual(ch.probability, 1.0)

        # Fully filled 3x3 grid must report blocked cells
        full_grid = [[lam] * 3 for _ in range(3)]
        full_sim = self.flower_engine.simulate_grid("mooncycle-rose", full_grid)
        self.assertTrue(len(full_sim.blocked_cells) >= 1)
        self.assertTrue(any("vây kín" in w for w in full_sim.warnings))

    def test_recipe_search_pantry_and_ocr_match(self) -> None:
        # Diacritic-insensitive search
        found = self.recipe_engine.search_recipes("tra dua luoi")
        self.assertTrue(any("Dưa Lưới" in r.name_vi for r in found))

        # No stray newlines in normalized cookware
        for cw in self.recipe_engine.list_cookware():
            self.assertNotIn("\n", cw)

        pantry = self.recipe_engine.filter_by_pantry(["Hoa", "Trái Cây"])
        self.assertTrue(any("Trà Hoa" in r.name_vi for r in pantry.ready))

        match = self.recipe_engine.match_ocr_lines(["Nồi", "Trà Dưa Lưới Sắc Hoa", "123"])
        self.assertIsNotNone(match)
        self.assertEqual(match.domain, "recipe")
        self.assertIn("Dưa Lưới", match.name_vi)
        self.assertIsNone(self.recipe_engine.match_ocr_lines(["zzzzqqq"]))

    def test_crop_tree_mutation_and_pity_logic(self) -> None:
        dream_grid = [
            ["TT", "TH", "KD"],
            ["TH", "VU", "TH"],
            [".", ".", "."],
        ]
        low_lv = self.crop_engine.simulate_crop_plot("ca-chua", dream_grid, farming_level=3)
        self.assertTrue(any("Lv.6" in w for w in low_lv.warnings))

        ok_lv = self.crop_engine.simulate_crop_plot(
            "ca-chua", dream_grid, farming_level=6, speed_fertilizer_on_mother=True
        )
        self.assertIn("Vua Mộng Ảo (Quả Vương)", ok_lv.achievable_tiers)
        self.assertTrue(any("KHÔNG bón phân tăng tốc" in w for w in ok_lv.warnings))

        chroma_grid = [
            ["CL", "TT", "CL"],
            ["CL", "VU", "CL"],
            ["CL", "KD", "CL"],
        ]
        pity = self.crop_engine.simulate_crop_plot("ca-chua", chroma_grid, farming_level=12, pity_count=4)
        self.assertTrue(pity.chromatic_guaranteed)
        self.assertIn("Vua Hoán Thải (Đổi Màu)", pity.achievable_tiers)
        self.assertTrue(len(self.crop_engine.list_npk_presets(12)) >= 4)
        self.assertTrue(any("Táo" in t.name_vi for t in self.crop_engine.search_trees("tao")))

    def test_tooltip_ocr_scanner_with_mock_lines(self) -> None:
        scanner = TooltipOcrScanner(
            self.repo,
            self.recipe_engine,
            self.flower_engine,
            self.crop_engine,
            ocr_lines_fn=lambda _img: ["Nguyệt Quý Mây Tím"],
        )
        dummy = Image.new("RGB", (200, 80), (40, 35, 30))
        res = scanner.scan_image(dummy)
        self.assertIsNotNone(res)
        self.assertEqual(res.domain, "flower")
        self.assertIn("Mây Tím", res.name_vi)

    def test_flower_grid_vision_scanner_day_and_night(self) -> None:
        scanner = FlowerGridVisionScanner(self.repo)
        roses = {f.name_vi: f for f in self.flower_engine.list_species_flowers("mooncycle-rose")}
        pink = roses["Nguyệt Quý Hồng"]
        blue = roses["Nguyệt Quý Lam"]
        pink_lab, _ = self.repo.get_flower_color_signature(pink.entity_id)
        blue_lab, _ = self.repo.get_flower_color_signature(blue.entity_id)
        self.assertIsNotNone(pink_lab)
        self.assertIsNotNone(blue_lab)

        import cv2

        def _lab_to_rgb(lab_tuple: tuple[float, float, float], dim: float = 1.0) -> tuple[int, int, int]:
            arr = np.asarray([[lab_tuple]], dtype=np.float32)
            arr[0, 0, 0] = np.clip(arr[0, 0, 0] * dim, 0, 255)
            rgb = cv2.cvtColor(arr.astype(np.uint8), cv2.COLOR_LAB2RGB)[0, 0]
            return int(rgb[0]), int(rgb[1]), int(rgb[2])

        for label, bg_rgb, dim in (("day", (110, 82, 58), 1.0), ("night", (52, 40, 32), 0.72)):
            img = Image.new("RGB", (300, 300), bg_rgb)
            draw = ImageDraw.Draw(img)
            # (0,0) pink, (1,1) blue, rest empty soil
            draw.ellipse((24, 24, 76, 76), fill=_lab_to_rgb(pink_lab, dim))
            draw.ellipse((124, 124, 176, 176), fill=_lab_to_rgb(blue_lab, dim))
            res = scanner.classify_grid_image(img, "mooncycle-rose", rows=3, cols=3)
            self.assertEqual(res.cells[0][0].flower_id, pink.entity_id, f"{label}: (0,0) should detect pink")
            self.assertEqual(res.cells[1][1].flower_id, blue.entity_id, f"{label}: (1,1) should detect blue")
            self.assertIsNone(res.cells[0][2].flower_id, f"{label}: (0,2) should be empty")
            self.assertIsNone(res.cells[2][2].flower_id, f"{label}: (2,2) should be empty")

    def test_drawer_geometry_fits_1366x768(self) -> None:
        w, h, x, y = compute_drawer_geometry((0, 0, 1366, 728))
        self.assertLessEqual(w, 460)
        self.assertLessEqual(h, 688)
        self.assertGreaterEqual(x, 0)
        self.assertLessEqual(x + w, 1366)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(y + h, 728)

    def test_overlay_controller_state_transitions_and_no_webview(self) -> None:
        root = tk.Tk()
        root.withdraw()
        try:
            ctrl = GuideOverlayController(root, theme="dark", enable_hotkeys=False, repo=self.repo)
            try:
                self.assertEqual(ctrl.state, "hidden")
                ctrl.show_drawer()
                self.assertEqual(ctrl.state, "drawer")
                ctrl.switch_tab("recipes")
                ctrl.switch_tab("crops")
                ctrl.switch_tab("creatures")
                ctrl.switch_tab("community")
                ctrl.switch_tab("flowers")
                ctrl.toggle_pin()
                self.assertEqual(ctrl.state, "pin")
                self.assertTrue(ctrl.pin_card.visible)
                ctrl.toggle_pin()
                self.assertEqual(ctrl.state, "drawer")
                ctrl.start_grid_scan("mooncycle-rose", 3, 3)
                self.assertEqual(ctrl.state, "reticle")
                ctrl.hide()
                self.assertEqual(ctrl.state, "hidden")
                ctrl.set_theme("light")
                self.assertNotIn("webview", sys.modules)
            finally:
                ctrl.destroy()
        finally:
            root.destroy()

    def test_hair_dye_mixer_45_combos(self) -> None:
        self.assertEqual(len(self.repo.hair_dye_recipes), 45)
        mix = self.flower_engine.mix_flower_colors_for_dye("Đỏ", "Xanh Cổ Vịt")
        self.assertIsNotNone(mix)
        self.assertEqual(mix.dye_color_vi, "Trắng")
        self.assertEqual(len(mix.shades), 6)
        rev = self.flower_engine.find_dyes_by_target("Trắng")
        self.assertGreaterEqual(len(rev), 1)
        self.assertEqual(len(self.flower_engine.list_hair_dye_flower_colors()), 10)

    def test_creatures_active_now_and_filters(self) -> None:
        self.assertEqual(len(self.repo.creatures), 317)
        day_list = self.creature_engine.search_creatures(active_now=True, current_hour=12)
        night_list = self.creature_engine.search_creatures(active_now=True, current_hour=22)
        self.assertTrue(day_list and night_list)
        # Day-only creature must not appear at 22:00
        self.assertFalse(any(c.time_reference == "Ban Ngày" for c in night_list))
        self.assertFalse(any(c.time_reference == "Ban Đêm" for c in day_list))
        h84 = self.creature_engine.search_creatures(zone="H84")
        self.assertGreater(len(h84), 0)
        fish = self.creature_engine.search_creatures(category="fish")
        self.assertEqual(len(fish), 139)

    def test_neighbors_gifts_and_reverse_search(self) -> None:
        self.assertEqual(len(self.repo.neighbors), 16)
        for nb in self.repo.neighbors:
            self.assertIsNotNone(nb.icon_path, f"Missing avatar for {nb.name}")
            self.assertTrue(nb.icon_path.is_file())
        apple_fans = self.community_engine.search_neighbors("Táo")
        self.assertTrue(any(nb.slug == "yunguo" for nb in apple_fans))
        beetle_fans = self.community_engine.search_neighbors("Bọ Kabuto")
        self.assertTrue(any(nb.slug == "isaki" for nb in beetle_fans))

    def test_gift_codes_and_offline_html_parser(self) -> None:
        codes = self.community_engine.list_codes()
        self.assertGreaterEqual(len(codes), 16)
        self.assertTrue(any(c.code == "PEPXMAS1225" and c.is_new for c in codes))

        sample_html = """
        <main>
          <div>Mã còn dùng được</div>
          <div>NEWGIFT2027</div>
          <div>Mới</div>
          <div>Mầm Luca ×30</div>
          <div>31 Th1 2027, 23:59 (UTC+8)</div>
          <div>Sao chép</div>
          <div>Mã đã hết hạn</div>
          <div>OLDCODE1234</div>
          <div>Xu ×50</div>
        </main>
        """
        parsed = parse_gameta_codes_html(sample_html)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].code, "NEWGIFT2027")
        self.assertTrue(parsed[0].is_new)
        self.assertIn("Mầm Luca", parsed[0].rewards_vi)

    def test_starsea_zones_and_star_drop_tables(self) -> None:
        zones = self.community_engine.list_starsea_zones()
        self.assertEqual(len(zones), 3)
        self.assertEqual(sum(len(z.islands) for z in zones), 36)
        drops = self.community_engine.get_star_drop_tables()
        self.assertEqual(len(drops), 2)


if __name__ == "__main__":
    unittest.main()
