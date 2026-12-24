# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comprehensive end-to-end verification suite for upgraded PEP HUD."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fishing_intelligence.activity import ActivityBannerRecognizer, ActivityEvent, ActivityLedger, activity_action
from fishing_intelligence.app_main import main as app_main_entry, run_self_check
from fishing_intelligence.assets import resolve_asset_root, resolve_font_asset
from fishing_intelligence.catch_panel import CatchPanelRecognizer, PanelOwnership
from fishing_intelligence.database import BUNDLED_CATALOG, LocalDatabase
from fishing_intelligence.hardware_profile import detect_hardware_profile, get_hardware_profile
from fishing_intelligence.hud_render import render_activity_layered_image, render_status_bar_image
from fishing_intelligence.i18n import LOCALE_REGISTRY
from fishing_intelligence.live import (
    FarmHudAdapter,
    LiveCatchPanelAdapter,
    LiveUidAdapter,
    RegionOfInterest,
    STATUS_DOCK_ABOVE_FARM,
    STATUS_DOCK_ABOVE_SHARE,
    STATUS_DOCK_DEFAULT,
    _REWARD_LEAD,
    _ribbon_row_rect,
    _uses_reward_ribbon,
    default_catch_panel_rois,
)
from fishing_intelligence.observer import CaptureFrame, FixtureCaptureProvider, OcrResult
from fishing_intelligence.ocr import (
    HsvStaminaOcr,
    OnnxOcrProvider,
    resolve_ocr_language_for_manifest,
)
from fishing_intelligence.overlay import OverlayLayout, Rect
from fishing_intelligence.overlay_settings import OverlaySettings, default_status_bar_settings
from fishing_intelligence.process_session import WindowsProcess
from fishing_intelligence.roi_layout import (
    compute_compact_panel_size,
    is_aspect_16_10,
    ribbon_subrect_for_row,
    stacked_banner_spec,
    stamina_candidate_rects,
    supports_reward_ribbon,
    uid_rect_for_frame,
)
from fishing_intelligence.ui_theme import resolve_theme
from fishing_intelligence.updater import (
    ChecksumMismatchError,
    ReleaseAsset,
    UnsafeArchiveError,
    UpdateCheckResult,
    UpdaterError,
    _HttpsOnlyRedirectHandler,
    _validate_https_url,
    apply_staged_update_files,
    download_and_verify_update,
    extract_zip_safely,
    write_update_helper_script,
)


def _bgra_from_rgb_image(img: Image.Image) -> bytes:
    rgba = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    bgra = rgba[:, :, [2, 1, 0, 3]]
    return np.ascontiguousarray(bgra).tobytes()


def _make_frame(img: Image.Image, *, frame_id: str = "test-f1", mono: float = 10.0) -> CaptureFrame:
    return CaptureFrame(
        frame_id=frame_id,
        captured_at=datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc),
        width=img.width,
        height=img.height,
        payload=_bgra_from_rgb_image(img),
        pixel_format="BGRA32",
        stride=img.width * 4,
        captured_monotonic=mono,
    )


def _draw_synthetic_1366x768_banner(
    line1: str,
    *,
    line2: str | None = None,
    uid_text: str | None = None,
) -> Image.Image:
    """Render a realistic 1366x768 (16:9) gameplay frame with a left reward ribbon."""
    w, h = 1366, 768
    img = Image.new("RGB", (w, h), (38, 62, 74))
    draw = ImageDraw.Draw(img)

    # 1. Draw valid main HUD keycaps (Esc + Q/C/Enter) so GameplaySurfaceGate passes.
    font_path = resolve_font_asset()
    small_font = ImageFont.truetype(str(font_path), 11) if font_path else ImageFont.load_default()
    for rx, ry, rw, rh, txt in (
        (46, 12, 60, 36, "Esc"),
        (63, 1521, 41, 32, "Q"),
        (180, 1521, 40, 32, "C"),
        (272, 1521, 89, 32, "Enter"),
    ):
        x = round(rx * w / 2560)
        y = round(ry * h / 1600)
        bw = max(14, round(rw * w / 2560))
        bh = max(12, round(rh * h / 1600))
        draw.rectangle((x, y, x + bw, y + bh), fill=(72, 62, 56))
        draw.text((x + 3, y + 1), txt, fill=(240, 232, 210), font=small_font)

    # 2. Draw Slot 1 reward ribbon at 16:9 row 1 (0, 576, 500, 68) on 1920x1080 -> (0, 410, 356, 48)
    row_x = 0
    row_y = round(576 * h / 1080)
    row_w = round(500 * w / 1920)
    row_h = round(68 * h / 1080)
    draw.rectangle((row_x, row_y, row_x + row_w, row_y + row_h), fill=(42, 48, 56))
    # Circular medallion icon on the left with high-contrast edges
    icon_d = min(row_h - 8, 38)
    draw.ellipse((6, row_y + 4, 6 + icon_d, row_y + 4 + icon_d), fill=(248, 244, 232), outline=(90, 140, 190), width=2)
    draw.ellipse((14, row_y + 12, 14 + icon_d - 16, row_y + 12 + icon_d - 16), fill=(235, 130, 55))

    if line2 is None:
        # Local 1-line centered banner (vertical center ~ 50-65% of row height)
        banner_font = ImageFont.truetype(str(font_path), 19) if font_path else ImageFont.load_default()
        draw.text((54, row_y + 13), line1, fill=(248, 248, 248), font=banner_font)
    else:
        # Guest 2-line banner: Line 1 in upper half + Line 2 guest name strictly below
        l1_font = ImageFont.truetype(str(font_path), 14) if font_path else ImageFont.load_default()
        l2_font = ImageFont.truetype(str(font_path), 12) if font_path else ImageFont.load_default()
        draw.text((54, row_y + 4), line1, fill=(246, 246, 246), font=l1_font)
        draw.text((54, row_y + 26), line2, fill=(195, 200, 208), font=l2_font)

    # 3. Optional bottom-right UID watermark
    if uid_text:
        uid_font = ImageFont.truetype(str(font_path), 12) if font_path else ImageFont.load_default()
        draw.rectangle((w - 190, h - 22, w, h), fill=(32, 36, 42))
        draw.text((w - 172, h - 19), uid_text, fill=(238, 238, 238), font=uid_font)

    return img


class TestHardwareProfile(unittest.TestCase):
    def test_auto_profile_for_i5_7200u_1366x768(self) -> None:
        hw = detect_hardware_profile(
            perf_mode="auto",
            logical_cpus=4,
            total_ram_gb=15.9,
            screen_size=(1366, 768),
            dpi=96,
        )
        self.assertEqual(hw.tier, "eco")
        self.assertTrue(hw.compact_ui)
        self.assertEqual(hw.poll_ms, 150)
        self.assertEqual(hw.wgc_active_interval_ms, 120)
        self.assertAlmostEqual(hw.wgc_idle_copy_interval_s, 0.16)
        self.assertEqual(hw.frame_ring_size, 12)
        self.assertEqual(hw.ocr_det_limit_side_len, 768)
        self.assertEqual(hw.ocr_intra_threads, 1)

    def test_auto_profile_balanced_and_performance(self) -> None:
        bal = detect_hardware_profile(perf_mode="auto", logical_cpus=8, total_ram_gb=16.0, screen_size=(1920, 1080))
        self.assertEqual(bal.tier, "balanced")
        self.assertFalse(bal.compact_ui)
        self.assertEqual(bal.ocr_det_limit_side_len, 1024)

        perf = detect_hardware_profile(perf_mode="auto", logical_cpus=16, total_ram_gb=32.0, screen_size=(2560, 1600))
        self.assertEqual(perf.tier, "performance")
        self.assertEqual(perf.ocr_intra_threads, 2)

    def test_live_host_profile_detects_cleanly(self) -> None:
        live_hw = get_hardware_profile(refresh=True)
        self.assertIn(live_hw.tier, ("eco", "balanced", "performance"))
        self.assertGreaterEqual(live_hw.screen_width, 320)
        self.assertGreaterEqual(live_hw.screen_height, 200)


class TestUniversalRoiLayout(unittest.TestCase):
    def test_aspect_support_across_resolutions(self) -> None:
        for w, h in ((1366, 768), (1280, 720), (1600, 900), (1920, 1080), (2560, 1440), (2560, 1600), (3440, 1440)):
            self.assertTrue(supports_reward_ribbon(w, h), f"should support {w}x{h}")
        self.assertFalse(supports_reward_ribbon(800, 600))
        self.assertTrue(is_aspect_16_10(2560, 1600))
        self.assertFalse(is_aspect_16_10(1366, 768))
        self.assertFalse(is_aspect_16_10(1920, 1080))

    def test_exact_16_10_pixel_parity_and_1366x768_slicing(self) -> None:
        row_16_10 = (0, 854, 667, 100)
        self.assertEqual(ribbon_subrect_for_row(row_16_10, "icon"), (0, 866, 96, 75))
        self.assertEqual(ribbon_subrect_for_row(row_16_10, "name"), (96, 854, 571, 100))
        self.assertEqual(ribbon_subrect_for_row(row_16_10, "glyphs"), (98, 875, 420, 60))

        rows_768, ref_768 = stacked_banner_spec(1366, 768)
        self.assertEqual(ref_768, (1920, 1080))
        frame_768 = CaptureFrame("f768", datetime.now(timezone.utc), 1366, 768)
        self.assertTrue(_uses_reward_ribbon(frame_768))
        r1 = RegionOfInterest("row1", rows_768[0], ref_768).for_frame(frame_768)
        icon = _ribbon_row_rect(frame_768, r1, "icon")
        name = _ribbon_row_rect(frame_768, r1, "name")
        glyphs = _ribbon_row_rect(frame_768, r1, "glyphs")
        self.assertGreater(icon[2], 30)
        self.assertGreater(name[2], 250)
        self.assertEqual(icon[2] + name[2], r1[2])
        self.assertGreater(glyphs[3], 20)

    def test_stamina_and_uid_rois_in_bounds_on_1366x768(self) -> None:
        for w, h, expected_min in ((2560, 1600, 2), (1920, 1080, 4), (1366, 768, 4)):
            frame = CaptureFrame(f"f-{w}x{h}", datetime.now(timezone.utc), w, h)
            cands = stamina_candidate_rects(frame)
            self.assertGreaterEqual(len(cands), expected_min)
            for _label, (x, y, rw, rh) in cands:
                self.assertTrue(0 <= x < x + rw <= w)
                self.assertTrue(0 <= y < y + rh <= h)
            ux, uy, uw, uh = uid_rect_for_frame(frame)
            self.assertTrue(0 <= ux < ux + uw <= w)
            self.assertTrue(0 <= uy < uy + uh <= h)
            self.assertGreaterEqual(uh, 20)


class TestHsvStaminaOcrOn768p(unittest.TestCase):
    def test_768p_stamina_digits_white_and_low_orange(self) -> None:
        reader = HsvStaminaOcr()
        font_path = resolve_font_asset()
        self.assertIsNotNone(font_path)
        font = ImageFont.truetype(str(font_path), 16)

        # Typical 1366x768 stamina crop dimensions: 44x26 px
        cases = [
            ("1", (245, 245, 245)),
            ("0", (235, 92, 42)),
            ("5", (235, 96, 44)),
            ("42", (248, 248, 248)),
            ("120", (246, 246, 246)),
        ]
        for expected, color in cases:
            crop = Image.new("RGB", (44, 26), (40, 48, 58))
            draw = ImageDraw.Draw(crop)
            bbox = draw.textbbox((0, 0), expected, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.text(((44 - tw) // 2 - bbox[0], (26 - th) // 2 - bbox[1]), expected, fill=color, font=font)
            t0 = time.perf_counter()
            text, conf, info = reader.read_rgb(np.asarray(crop, dtype=np.uint8))
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertEqual(text, expected, f"768p HSV failed for {expected!r}: got={text!r} ({info})")
            self.assertGreaterEqual(conf, 0.85)
            self.assertLess(elapsed_ms, 50.0)


class TestRealOnnxOcr1366x768Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db = LocalDatabase.open_catalog()
        cls.catch_rec = CatchPanelRecognizer(cls.db)
        cls.act_rec = ActivityBannerRecognizer(cls.db)
        cls.ocr = OnnxOcrProvider("vi-VN", det_limit_side_len=768, intra_op_num_threads=1)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.db.close()

    def test_1366x768_local_fish_and_gather_and_guest_rejection(self) -> None:
        # 1. Local Vietnamese Fish catch on 1366x768 (proves Issue #1 fixed!)
        fish_img = _draw_synthetic_1366x768_banner("Cá Hề", uid_text="UID: 123456789")
        fish_frame = _make_frame(fish_img, frame_id="fish-768-1", mono=10.0)
        adapter = LiveCatchPanelAdapter(
            FixtureCaptureProvider([fish_frame], repeat_last=True),
            default_catch_panel_rois(),
            ocr=self.ocr,
            identity_resolver=self.catch_rec.resolve_catalog_id,
            activity_identity_resolver=self.act_rec.resolve_catalog_id,
            overlay_sampling=True,
            local_name=None,
            foreign_names=(),
        )
        panels = adapter.observe_many(fish_frame, gameplay_hud_verified=True)
        local_panels = [p for p in panels if p.panel_visible and p.ownership == PanelOwnership.LOCAL_PLAYER]
        self.assertTrue(local_panels, f"Expected LOCAL_PLAYER panel on 1366x768; got: {panels}")
        event = self.catch_rec.recognize(local_panels[0], debounce=False)
        self.assertIsNotNone(event)
        self.assertEqual(event.observation_status, "recognized")
        self.assertIn("clownfish", (event.canonical_id or "").casefold())

        # 2. Local Gather item with explicit quantity on 1366x768
        wood_img = _draw_synthetic_1366x768_banner("Gỗ Ngân Hạnh ×2")
        wood_frame = _make_frame(wood_img, frame_id="wood-768-1", mono=14.0)
        adapter.reset_capture_evidence()
        wood_panels = adapter.observe_many(wood_frame, gameplay_hud_verified=True)
        wood_local = [p for p in wood_panels if p.panel_visible and p.ownership == PanelOwnership.LOCAL_PLAYER]
        self.assertTrue(wood_local, f"Expected LOCAL_PLAYER gather panel on 1366x768; got: {wood_panels}")
        act_event = self.act_rec.recognize(wood_local[0])
        self.assertIsNotNone(act_event, f"Gather event rejected: {wood_local[0]}")
        self.assertEqual(act_event.event_type, "gather")
        self.assertEqual(act_event.category, "wood")
        self.assertEqual(act_event.quantity, 2)

        # 3. English catch banner with prefix on 1366x768
        en_img = _draw_synthetic_1366x768_banner("Obtained Clownfish")
        en_frame = _make_frame(en_img, frame_id="en-768-1", mono=18.0)
        adapter.reset_capture_evidence()
        en_panels = adapter.observe_many(en_frame, gameplay_hud_verified=True)
        en_local = [p for p in en_panels if p.panel_visible and p.ownership == PanelOwnership.LOCAL_PLAYER]
        self.assertTrue(en_local, f"Expected English LOCAL_PLAYER panel on 1366x768; got: {en_panels}")
        en_event = self.catch_rec.recognize(en_local[0], debounce=False)
        self.assertIsNotNone(en_event)
        self.assertEqual(en_event.observation_status, "recognized")

        # 4. Guest 2-line banner on 1366x768 MUST be rejected (fail-closed!)
        guest_img = _draw_synthetic_1366x768_banner("Cá Hề", line2="Visitor99")
        guest_frame = _make_frame(guest_img, frame_id="guest-768-1", mono=22.0)
        adapter.reset_capture_evidence()
        guest_panels = adapter.observe_many(guest_frame, gameplay_hud_verified=True)
        accepted_guest = [p for p in guest_panels if p.panel_visible and p.ownership == PanelOwnership.LOCAL_PLAYER]
        self.assertEqual(accepted_guest, [], f"Guest 2-line banner must NEVER become LOCAL_PLAYER: {guest_panels}")

        # 5. UID OCR on 1366x768
        uid_adapter = LiveUidAdapter(self.ocr, confirm_frames=1, unlocked_poll_seconds=0.0)
        uid_obs = uid_adapter.observe(fish_frame, force=True, now=10.0)
        self.assertEqual(uid_obs.uid, "123456789")
        self.assertTrue(uid_obs.locked)


class TestMultilingualI18nAndCjkManifest(unittest.TestCase):
    def test_entity_i18n_indexed_in_recognizers(self) -> None:
        with LocalDatabase.open_catalog() as db:
            catch_rec = CatchPanelRecognizer(db)
            act_rec = ActivityBannerRecognizer(db)
            # Sample verified multilingual names directly from bundled entity_i18n
            sample_fish = db.connection.execute(
                """SELECT i.lang, i.name, e.canonical_id
                     FROM entity_i18n i
                     JOIN catalog_entities e ON e.id = i.entity_id
                    WHERE e.domain = 'fish' AND i.lang IN ('en', 'vi', 'ja', 'zh-CN', 'ko', 'es', 'fr', 'de', 'ru', 'th')
                    GROUP BY i.lang"""
            ).fetchall()
            self.assertGreaterEqual(len(sample_fish), 8)
            resolved_count = 0
            for lang, name, expected_cid in sample_fish:
                cid = catch_rec.resolve_catalog_id(name)
                if cid == expected_cid:
                    resolved_count += 1
            self.assertGreaterEqual(resolved_count, 8, f"Expected multilingual fish resolution; sample={sample_fish}")

            # Verify gather items resolve across multiple locales via entity_i18n
            sample_gather = db.connection.execute(
                """SELECT i.lang, i.name, e.canonical_id
                     FROM entity_i18n i
                     JOIN catalog_entities e ON e.id = i.entity_id
                    WHERE e.domain IN ('wood', 'fruits', 'flowers', 'shells', 'crops')
                      AND i.lang IN ('en', 'vi', 'ja', 'zh-CN', 'ko', 'fr')
                    GROUP BY i.lang"""
            ).fetchall()
            self.assertGreaterEqual(len(sample_gather), 5)
            gather_hits = 0
            for lang, name, expected_cid in sample_gather:
                if act_rec.resolve_catalog_id(name) == expected_cid:
                    gather_hits += 1
            self.assertGreaterEqual(gather_hits, 4, f"Gather i18n lookup too low: {sample_gather}")

    def test_cjk_manifest_fallback_and_multilingual_helpers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp)
            (mdir / "manifest.json").write_text(
                json.dumps({"languages": ["zh-CN", "zh-TW", "ja", "ko", "ru", "th"]}),
                encoding="utf-8",
            )
            self.assertEqual(resolve_ocr_language_for_manifest("vi-VN", mdir), "zh-CN")
            self.assertEqual(resolve_ocr_language_for_manifest("ja", mdir), "ja")
            self.assertEqual(resolve_ocr_language_for_manifest("ko-KR", mdir), "ko")

        self.assertTrue(FarmHudAdapter._title_matches("Trồng Trọt Chính Xác"))
        self.assertTrue(FarmHudAdapter._title_matches("Precision Farming"))
        self.assertEqual(_REWARD_LEAD.sub("", "Obtained Clownfish", count=1), "Clownfish")
        self.assertEqual(activity_action("Picked up wood"), "gather")
        self.assertEqual(LOCALE_REGISTRY["zh-TW"].ocr_model, "ch_PP-OCRv5")
        self.assertEqual(LOCALE_REGISTRY["ru"].ocr_model, "eslav_PP-OCRv5")


class TestProcessWatcherAndUpdaterSecurity(unittest.TestCase):
    def test_frozen_process_watcher_command_and_cli_routing(self) -> None:
        dummy = WindowsProcess.__new__(WindowsProcess)
        dummy.handle = 12345
        with patch.object(sys, "frozen", True, create=True):
            cmd = dummy._watcher_command(Path("overlay-history.sqlite3"), "sess-1")
        self.assertIn("--watch-process-exit", cmd)
        self.assertNotIn("-m", cmd)
        self.assertEqual(app_main_entry(["--watch-process-exit", "--help"]), 0)

    def test_updater_streaming_host_guard_redirect_and_zipslip(self) -> None:
        with self.assertRaises(UpdaterError):
            _validate_https_url("http://github.com/a/b", enforce_host=True)
        with self.assertRaises(UpdaterError):
            _validate_https_url("https://evil.example.com/a.zip", enforce_host=True)
        _validate_https_url("https://github.com/LongLeo287/PEP-HUD/releases/download/v1.0.1/a.zip", enforce_host=True)

        handler = _HttpsOnlyRedirectHandler()
        with self.assertRaises(UpdaterError):
            handler.redirect_request(None, None, 302, "Found", {}, "http://downgrade.example.com/file.zip")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Streaming download & SHA-256 verification
            payload = b"PEP-HUD-STREAM-PAYLOAD-" * 10000
            digest = hashlib.sha256(payload).hexdigest()
            sums_bytes = f"{digest}  PEP-HUD-v1.0.1-win64-latin-portable.zip\n".encode("utf-8")

            def fake_opener(req):
                if req.full_url.endswith("SHA256SUMS.txt"):
                    return io.BytesIO(sums_bytes)
                return io.BytesIO(payload)

            res = UpdateCheckResult(
                status="update_available",
                current_version="1.0.0",
                edition="latin",
                update_available=True,
                latest_version="1.0.1",
                asset=ReleaseAsset("PEP-HUD-v1.0.1-win64-latin-portable.zip", "https://github.com/x/a.zip"),
                checksum_asset=ReleaseAsset("SHA256SUMS.txt", "https://github.com/x/SHA256SUMS.txt"),
            )
            dl_path = download_and_verify_update(res, root / "dl", opener=fake_opener)
            self.assertTrue(dl_path.is_file())
            self.assertEqual(dl_path.read_bytes(), payload)

            # 2. Tampered checksum fails closed
            def bad_opener(req):
                if req.full_url.endswith("SHA256SUMS.txt"):
                    return io.BytesIO(sums_bytes)
                return io.BytesIO(b"CORRUPTED")

            with self.assertRaises(ChecksumMismatchError):
                download_and_verify_update(res, root / "dl_bad", opener=bad_opener)

            # 3. Zip-slip blocked
            evil_zip = root / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../outside.txt", "pwn")
            with self.assertRaises(UnsafeArchiveError):
                extract_zip_safely(evil_zip, root / "stage")

            # 4. Data preservation during apply
            staged = root / "staged"
            (staged / "data").mkdir(parents=True)
            (staged / "data" / "overlay-history.sqlite3").write_text("overwrite-attempt", encoding="utf-8")
            (staged / "PEP-HUD.exe").write_text("new-binary", encoding="utf-8")
            app_dir = root / "app"
            (app_dir / "data").mkdir(parents=True)
            (app_dir / "data" / "overlay-history.sqlite3").write_text("user-history-safe", encoding="utf-8")
            apply_staged_update_files(staged, app_dir)
            self.assertEqual((app_dir / "data" / "overlay-history.sqlite3").read_text(encoding="utf-8"), "user-history-safe")
            self.assertEqual((app_dir / "PEP-HUD.exe").read_text(encoding="utf-8"), "new-binary")

            # 5. Helper script path generation
            ps1 = write_update_helper_script(staged, app_dir, current_pid=999999)
            self.assertTrue(ps1.is_file())


class TestCompact1366x768UiAndRendering(unittest.TestCase):
    def test_overlay_layout_1366x768_all_dock_tiers(self) -> None:
        client = Rect(0, 0, 1366, 768)
        work = Rect(0, 0, 1366, 768)
        panel_cfg = OverlaySettings()
        status_cfg = default_status_bar_settings()
        for tier in (STATUS_DOCK_DEFAULT, STATUS_DOCK_ABOVE_SHARE, STATUS_DOCK_ABOVE_FARM):
            layout = OverlayLayout.fit_window(client, work, 96.0, panel_cfg, status_cfg, status_dock_tier=tier)
            self.assertGreater(layout.panel.width, 240)
            self.assertLessEqual(layout.panel.width, 360, f"Card too wide on 1366x768 ({tier}): {layout.panel}")
            self.assertLessEqual(layout.panel.height, 154)
            self.assertIsNotNone(layout.status_bar)
            self.assertGreater(layout.status_bar.width, 500, f"Status bar too narrow ({tier}): {layout.status_bar}")
            self.assertGreater(layout.status_bar.height, 80, f"Status bar cramped ({tier}): {layout.status_bar}")
            self.assertFalse(layout.panel.intersects(layout.status_bar), f"Card overlaps status bar ({tier})")

    def test_hud_render_2x_supersampled_images(self) -> None:
        asset_root = resolve_asset_root()
        tokens = resolve_theme("dark")
        act_img, pad = render_activity_layered_image(
            348, 86, tokens,
            title="Cá Hề",
            meta_lines=("Đại dương · Quanh năm", "Xu +320"),
            title_px=15,
            detail_px=11,
            header_left=74,
            icon_tile=(6, 6, 62, 62),
            scale=1.0,
            asset_root=asset_root,
            locale="vi",
            tier="gold",
        )
        self.assertIsNotNone(act_img)
        self.assertGreater(act_img.width, 340)
        self.assertGreater(act_img.height, 80)

        bar_img = render_status_bar_image(680, 96, (), tokens, scale=1.0, asset_root=asset_root)
        self.assertIsNotNone(bar_img)
        self.assertEqual(bar_img.size, (680, 96))

    def test_manager_window_1366x768_headless_smoke_and_overlay_args(self) -> None:
        from fishing_intelligence.manager_window import PepHudManagerWindow

        with tempfile.TemporaryDirectory() as tmp:
            captured_args: list[list[str]] = []

            class _DummyProc:
                pid = 42424

            def fake_popen(args, **_kwargs):
                captured_args.append(list(args))
                return _DummyProc()

            mgr = PepHudManagerWindow(
                data_dir=Path(tmp),
                app_root=ROOT,
                enable_tray=False,
                auto_check_on_startup=False,
                game_running_fn=lambda: False,
                overlay_running_fn=lambda: False,
                startup_getter=lambda: False,
            )
            try:
                mgr.window.withdraw()
                mgr.window.update_idletasks()
                self.assertLessEqual(mgr._init_w, 1366)
                self.assertLessEqual(mgr._init_h, 728)
                with patch("fishing_intelligence.manager_window.subprocess.Popen", side_effect=fake_popen):
                    pid = mgr.start_overlay()
                self.assertEqual(pid, 42424)
                self.assertEqual(len(captured_args), 1)
                self.assertIn("--ocr-language", captured_args[0])
                self.assertIn("--server-region", captured_args[0])
                # Verify theme toggle works cleanly
                new_theme = mgr.toggle_theme()
                self.assertIn(new_theme, ("light", "dark"))
            finally:
                mgr.exit_application(stop_running_overlay=False)


class TestSelfCheckAndPrivacyGate(unittest.TestCase):
    def test_self_check_verify_runtime(self) -> None:
        check_parent = ROOT / ".build-check"
        check_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=check_parent) as tmp:
            report = run_self_check(data_dir=Path(tmp), verify_runtime=True)
        self.assertTrue(report["ok"], f"Self-check failed: {json.dumps(report, indent=2)}")
        self.assertIn("hardware_profile", report)
        self.assertTrue(report["runtime_checks"]["ok"])

    def test_privacy_audit_clean(self) -> None:
        from tools.privacy_audit import scan_workspace

        findings = scan_workspace(ROOT)
        self.assertEqual(findings, [], f"Privacy findings: {findings}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
