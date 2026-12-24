# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aspect-ratio-aware ROI mapping for 16:10, 16:9 (incl. 1366x768), and widescreen HUDs.

Petit Planet renders identical HUD elements across 16:10 (e.g. 2560x1600),
16:9 (1366x768, 1280x720, 1600x900, 1920x1080, 2560x1440), and wider displays.
This module centralizes aspect-ratio detection, reward-ribbon sub-region
slicing, right-edge-anchored stamina/UID ROI fallbacks, and compact-screen
overlay card sizing while remaining 100% pixel-identical on calibrated 16:10
captures.
"""

from __future__ import annotations

from typing import Any


RIBBON_MIN_ASPECT = 1.50
RIBBON_MAX_ASPECT = 2.45

STACKED_BANNER_ROWS_16_10: tuple[tuple[int, int, int, int], ...] = (
    (0, 854, 667, 100),
    (0, 954, 667, 100),
)
STACKED_BANNER_ROWS_16_9: tuple[tuple[int, int, int, int], ...] = (
    (0, 576, 500, 68),
    (0, 644, 500, 68),
)


def viewport_rect(frame: Any) -> tuple[int, int, int, int]:
    """Return ``(vx, vy, vw, vh)`` of the active game viewport inside ``frame``."""
    scene = getattr(frame, "scene_rect", None)
    if scene is not None and len(scene) == 4:
        return int(scene[0]), int(scene[1]), int(scene[2]), int(scene[3])
    return 0, 0, int(frame.width), int(frame.height)


def is_aspect_16_10(width: int, height: int) -> bool:
    """Return True when ``width x height`` matches a 16:10 viewport (e.g. 2560x1600)."""
    if width < 320 or height < 200:
        return False
    tol = max(2, round(height * 0.015))
    return abs(width - height * 1.6) <= tol


def supports_reward_ribbon(width: int, height: int) -> bool:
    """Return True for any supported widescreen gameplay viewport (16:10, 16:9, 1366x768, 21:9)."""
    if width < 320 or height < 200:
        return False
    aspect = float(width) / float(height)
    return RIBBON_MIN_ASPECT <= aspect <= RIBBON_MAX_ASPECT


def stacked_banner_spec(
    width: int,
    height: int,
) -> tuple[tuple[tuple[int, int, int, int], ...], tuple[int, int]]:
    """Return ``(row_rects, reference_size)`` matched to the viewport's aspect ratio."""
    if is_aspect_16_10(width, height):
        return STACKED_BANNER_ROWS_16_10, (2560, 1600)
    return STACKED_BANNER_ROWS_16_9, (1920, 1080)


def clamp_rect(
    x: int,
    y: int,
    width: int,
    height: int,
    frame_width: int,
    frame_height: int,
) -> tuple[int, int, int, int] | None:
    """Clamp ``(x, y, width, height)`` safely into ``frame_width x frame_height``."""
    x0 = min(max(0, int(x)), frame_width)
    y0 = min(max(0, int(y)), frame_height)
    w = min(int(width), frame_width - x0)
    h = min(int(height), frame_height - y0)
    if w <= 0 or h <= 0:
        return None
    return x0, y0, w, h


def ribbon_subrect_for_row(
    row_rect: tuple[int, int, int, int],
    key: str,
) -> tuple[int, int, int, int]:
    """Slice ``icon``, ``name``, or ``glyphs`` proportionally inside any ribbon row.

    On a native 2560x1600 row ``(0, 854, 667, 100)`` this reproduces the exact
    calibrated coordinates ``icon=(0, 866, 96, 75)``, ``name=(96, 854, 571, 100)``,
    and ``glyphs=(98, 875, 420, 60)`` while scaling cleanly onto 16:9 rows such
    as 1366x768 ``(0, 410, 356, 48)`` and 1920x1080 ``(0, 576, 500, 68)``.
    """
    rx, ry, rw, rh = row_rect
    if rw <= 0 or rh <= 0:
        raise ValueError(f"invalid ribbon row {row_rect!r}")
    # Circular reward medallion scales with row height (~0.96*rh) and stays
    # capped at 0.144*rw so wide 16:9/21:9 rows never clip leading letters.
    icon_w = max(1, min(rw - 1, round(min(rw * (96.0 / 667.0), rh * 0.96))))
    if key == "panel":
        return rx, ry, rw, rh
    if key == "icon":
        iy = ry + round(rh * 0.12)
        ih = max(1, min(rh - (iy - ry), round(rh * 0.75)))
        return rx, iy, icon_w, ih
    if key == "name":
        nw = rw - icon_w
        if nw <= 0:
            raise ValueError(f"ribbon sub-region 'name' outside row {row_rect!r}")
        return rx + icon_w, ry, nw, rh
    if key == "glyphs":
        gap = max(1, round(rh * 0.02))
        gx = rx + icon_w + gap
        gy = ry + round(rh * 0.21)
        gw = min(rw - (gx - rx), max(1, round(rw * (420.0 / 667.0))))
        gh = max(1, min(rh - (gy - ry), round(rh * 0.60)))
        if gw <= 0 or gh <= 0:
            raise ValueError(f"ribbon sub-region 'glyphs' outside row {row_rect!r}")
        return gx, gy, gw, gh
    raise KeyError(f"unsupported ribbon sub-region: {key!r}")


def stamina_candidate_rects(
    frame: Any,
) -> tuple[tuple[str, tuple[int, int, int, int]], ...]:
    """Return ordered, deduplicated stamina digit ROIs across 16:10 & 16:9 screens.

    On 16:10, returns the exact two calibrated proportional ROIs.
    On 16:9 / 1366x768 / ultrawide, probes BOTH proportional and right-edge
    height-scaled Unity CanvasScaler positions so ``HsvStaminaOcr`` (<0.6ms)
    locks reliably without falling back to neural OCR.
    """
    vx, vy, vw, vh = viewport_rect(frame)
    fw, fh = int(frame.width), int(frame.height)
    candidates: list[tuple[str, tuple[int, int, int, int]]] = []
    seen: set[tuple[int, int, int, int]] = set()

    def _add(label: str, x: int, y: int, w: int, h: int) -> None:
        rect = clamp_rect(x, y, w, h, fw, fh)
        if rect is not None and rect not in seen:
            seen.add(rect)
            candidates.append((label, rect))

    # 1. Standard proportional mapping from 2560x1600 reference space.
    for label, (rx, ry, rw, rh) in (
        ("stamina_digits", (2008, 1276, 82, 54)),
        ("stamina_digits_shifted", (2136, 1276, 100, 54)),
    ):
        _add(
            label,
            vx + round(rx * vw / 2560.0),
            vy + round(ry * vh / 1600.0),
            max(10, round(rw * vw / 2560.0)),
            max(10, round(rh * vh / 1600.0)),
        )

    # 2. On non-16:10 viewports (e.g. 1366x768, 1920x1080, 21:9), Unity
    #    Match-Height CanvasScaler anchors bottom-right wheel widgets by
    #    height-scaled distance from the right edge.
    if not is_aspect_16_10(vw, vh):
        scale_h = vh / 1600.0
        for label, right_dist, rw, ry, rh in (
            ("stamina_digits_right", 552.0, 92.0, 1276.0, 56.0),
            ("stamina_digits_shifted_right", 424.0, 108.0, 1276.0, 56.0),
        ):
            w_px = max(12, round(rw * scale_h))
            h_px = max(12, round(rh * scale_h))
            x_px = vx + vw - round(right_dist * scale_h)
            y_px = vy + round(ry * scale_h)
            _add(label, x_px, y_px, w_px, h_px)

    return tuple(candidates)


def uid_rect_for_frame(frame: Any) -> tuple[int, int, int, int]:
    """Return a safe bottom-right ``UID: <digits>`` ROI for 16:10, 16:9, or 1366x768."""
    vx, vy, vw, vh = viewport_rect(frame)
    fw, fh = int(frame.width), int(frame.height)
    if is_aspect_16_10(vw, vh):
        rect = clamp_rect(
            vx + round(2250 * vw / 2560.0),
            vy + round(1564 * vh / 1600.0),
            max(16, round(310 * vw / 2560.0)),
            max(12, round(36 * vh / 1600.0)),
            fw,
            fh,
        )
        if rect is not None:
            return rect
    # Non-16:10 (e.g. 1366x768 / 1920x1080): anchor flush to bottom-right with
    # generous horizontal & vertical room so 6-12 digit UIDs never clip "UID:".
    scale_h = vh / 1600.0
    w_px = max(200, round(max(360.0 * vw / 2560.0, 400.0 * scale_h)))
    h_px = max(24, round(46.0 * scale_h))
    x_px = vx + vw - w_px
    y_px = vy + vh - h_px
    rect = clamp_rect(x_px, y_px, w_px, h_px, fw, fh)
    if rect is None:
        raise ValueError("UID ROI is outside the captured frame")
    return rect


def compute_compact_panel_size(
    client_width: int,
    client_height: int,
    scale: float,
    desired_width: int,
    desired_height: int,
    max_width: int,
    max_height: int,
) -> tuple[int, int]:
    """Size the Activity Card without crowding compact 1366x768 / 1280x720 screens."""
    if client_width <= 1500 or client_height <= 850:
        compact_target_w = max(280, min(360, round(client_width * 0.255)))
        panel_w = min(max_width, max(240, min(compact_target_w, round(max(desired_width, 280) * scale))))
        panel_h = min(max_height, round(desired_height * scale), round(154 * scale))
        return panel_w, panel_h
    panel_w = min(max_width, round(max(desired_width, 460) * scale))
    panel_h = min(max_height, round(desired_height * scale), round(180 * scale))
    return panel_w, panel_h


__all__ = [
    "RIBBON_MAX_ASPECT",
    "RIBBON_MIN_ASPECT",
    "STACKED_BANNER_ROWS_16_10",
    "STACKED_BANNER_ROWS_16_9",
    "clamp_rect",
    "compute_compact_panel_size",
    "is_aspect_16_10",
    "ribbon_subrect_for_row",
    "stacked_banner_spec",
    "stamina_candidate_rects",
    "supports_reward_ribbon",
    "uid_rect_for_frame",
    "viewport_rect",
]
