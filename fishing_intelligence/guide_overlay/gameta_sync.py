# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Explicit on-demand read-only gift code sync from gameta.gg/petit-planet/vi/codes/.

Zero automatic network calls occur on import, startup, or unit tests.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .models import GiftCodeEntry


GAMETA_CODES_URL = "https://gameta.gg/petit-planet/vi/codes/"
_ALLOWED_HOST = "gameta.gg"
_CODE_RE = re.compile(r"^[A-Z0-9]{8,16}$")


def parse_gameta_codes_html(html_text: str) -> list[GiftCodeEntry]:
    """Extract active gift codes from Gameta's Vietnamese ``/codes/`` HTML."""
    match = re.search(r"<main[^>]*>(.*?)</main>", html_text, flags=re.S | re.I)
    chunk = match.group(1) if match else html_text
    chunk = re.sub(r"<script[^>]*>.*?</script>", " ", chunk, flags=re.S | re.I)
    chunk = re.sub(r"<style[^>]*>.*?</style>", " ", chunk, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", "\n", chunk)
    lines = [" ".join(ln.split()) for ln in text.splitlines() if ln.strip()]

    # Stop at the expired section header so expired codes are never mixed in.
    active_lines: list[str] = []
    for ln in lines:
        low = ln.casefold()
        if "mã đã hết hạn" in low or "cách đổi mã" in low:
            break
        active_lines.append(ln)

    codes: list[GiftCodeEntry] = []
    seen: set[str] = set()
    i = 0
    while i < len(active_lines):
        token = active_lines[i].strip().upper()
        if _CODE_RE.match(token) and token not in seen and any(ch.isalpha() for ch in token):
            seen.add(token)
            is_new = False
            rewards: list[str] = []
            expires = "Chưa công bố"
            j = i + 1
            while j < len(active_lines):
                nxt = active_lines[j]
                nxt_up = nxt.strip().upper()
                if nxt.strip().casefold() == "sao chép":
                    j += 1
                    break
                if _CODE_RE.match(nxt_up) and any(ch.isalpha() for ch in nxt_up):
                    break
                if nxt.strip().casefold() in ("mới", "new"):
                    is_new = True
                elif "thêm ngày" in nxt.casefold():
                    break
                elif "chưa công bố" in nxt.casefold() or "utc" in nxt.casefold() or re.search(r"\d+\s*th\d+", nxt.casefold()):
                    expires = nxt
                else:
                    rewards.append(nxt)
                j += 1
            codes.append(
                GiftCodeEntry(
                    code=token,
                    rewards_vi=", ".join(rewards) if rewards else "Xem chi tiết trong game",
                    expires_vi=expires,
                    is_new=is_new,
                    expired=False,
                )
            )
            i = j
            continue
        i += 1
    return codes


def fetch_live_gameta_codes(
    *,
    cache_path: Path | None = None,
    timeout: float = 10.0,
) -> tuple[list[GiftCodeEntry], str]:
    """Fetch fresh active gift codes strictly from ``gameta.gg`` on explicit user click."""
    parsed = urlsplit(GAMETA_CODES_URL)
    if parsed.scheme != "https" or parsed.hostname != _ALLOWED_HOST:
        raise ValueError("Blocked unexpected Gameta sync host")

    req = Request(
        GAMETA_CODES_URL,
        headers={
            "User-Agent": "PEP-HUD/1.0.0",
            "Accept-Language": "vi,en;q=0.9",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    codes = parse_gameta_codes_html(html)
    if not codes:
        return [], "Không đọc được mã quà mới từ Gameta — giữ danh sách ngoại tuyến."

    if cache_path is not None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload = [
                {
                    "code": c.code,
                    "rewards_vi": c.rewards_vi,
                    "expires_vi": c.expires_vi,
                    "is_new": c.is_new,
                }
                for c in codes
            ]
            cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    return codes, f"Đã cập nhật {len(codes)} mã quà còn dùng được từ Gameta."


def load_cached_gameta_codes(cache_path: Path | None) -> list[GiftCodeEntry]:
    if cache_path is None or not cache_path.is_file():
        return []
    try:
        rows = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            return []
        return [
            GiftCodeEntry(
                code=str(r["code"]).strip().upper(),
                rewards_vi=str(r.get("rewards_vi") or ""),
                expires_vi=str(r.get("expires_vi") or "Chưa công bố"),
                is_new=bool(r.get("is_new")),
                expired=False,
            )
            for r in rows
            if isinstance(r, dict) and r.get("code")
        ]
    except Exception:
        return []
