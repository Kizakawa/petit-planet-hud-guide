# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure-logic guide for Neighbors (gifts/birthdays), Gift Codes, Starsea Map & Star Drops."""

from __future__ import annotations

from typing import Any, Sequence

from .models import CreatureGuideItem, GiftCodeEntry, NeighborProfile, StarseaZoneGuide
from .repository import GuideRepository, normalize_search_text


class CommunityGuideEngine:
    """Provides offline neighbor gift lookup, gift code catalog, Starsea zones, and star drops."""

    def __init__(self, repo: GuideRepository) -> None:
        self.repo = repo
        self._live_codes: list[GiftCodeEntry] = []

    def list_regions(self) -> list[str]:
        vals = sorted({n.region for n in self.repo.neighbors if n.region})
        return ["Tất cả", *vals]

    def search_neighbors(self, query: str = "", *, region: str = "Tất cả") -> list[NeighborProfile]:
        tokens = normalize_search_text(query).split()
        out: list[NeighborProfile] = []
        for nb in self.repo.neighbors:
            if region != "Tất cả" and nb.region != region:
                continue
            if tokens:
                blob = normalize_search_text(
                    " ".join([
                        nb.name, nb.nickname, nb.region, nb.planet, nb.birthday,
                        nb.role_vi, nb.signature_dish, nb.preferred_tag,
                        " ".join(nb.traits), " ".join(nb.favorite_items),
                    ])
                )
                if not all(tok in blob for tok in tokens):
                    continue
            out.append(nb)
        return out

    def redeem_steps(self) -> tuple[str, ...]:
        return self.repo.redeem_steps_vi

    def set_live_codes(self, codes: Sequence[GiftCodeEntry]) -> None:
        self._live_codes = list(codes)

    def list_codes(self, *, include_expired: bool = False) -> list[GiftCodeEntry]:
        merged: dict[str, GiftCodeEntry] = {}
        # Live codes take precedence when present.
        for c in (*self._live_codes, *self.repo.active_codes):
            key = c.code.upper().strip()
            if key and key not in merged:
                merged[key] = c
        out = list(merged.values())
        if include_expired:
            for c in self.repo.expired_codes:
                key = c.code.upper().strip()
                if key and key not in merged:
                    out.append(c)
        return out

    def list_starsea_zones(self) -> list[StarseaZoneGuide]:
        return list(self.repo.starsea_zones)

    def creatures_in_zone(self, zone_code: str) -> list[CreatureGuideItem]:
        zc = str(zone_code or "").strip().upper()
        return [cr for cr in self.repo.creatures if zc in cr.zones]

    def get_star_drop_tables(self) -> list[dict[str, Any]]:
        return list(self.repo.star_drop_tables)
