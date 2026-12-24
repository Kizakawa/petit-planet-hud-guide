# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure-logic encyclopedia & "Active Now" filter for Fish, Insects, and Shore Creatures."""

from __future__ import annotations

from datetime import datetime

from .models import CreatureGuideItem
from .repository import GuideRepository, normalize_search_text


def current_time_bucket(hour: int | None = None) -> str:
    """Return ``'Ban Ngày'`` (06:00–17:59) or ``'Ban Đêm'`` (18:00–05:59)."""
    hr = datetime.now().hour if hour is None else int(hour) % 24
    return "Ban Ngày" if 6 <= hr < 18 else "Ban Đêm"


def is_active_at_hour(time_reference: str, hour: int | None = None) -> bool:
    norm = normalize_search_text(time_reference)
    if not norm or "ca ngay" in norm or "bat ky" in norm:
        return True
    bucket = current_time_bucket(hour)
    if bucket == "Ban Ngày":
        return "ban ngay" in norm
    return "ban dem" in norm


class CreatureGuideEngine:
    """Filters all 317 rich Gameta creatures by Active Now, Weather, Zone, Rarity, and Value."""

    def __init__(self, repo: GuideRepository) -> None:
        self.repo = repo
        self._blob: dict[int, str] = {
            cr.entity_id: normalize_search_text(
                f"{cr.name_vi} {cr.name_en} {cr.habitat} {cr.weather} {cr.season} {cr.shadow_size} {' '.join(cr.zones)}"
            )
            for cr in repo.creatures
        }

    def get_creature(self, entity_id: int) -> CreatureGuideItem | None:
        return self.repo.creatures_by_id.get(entity_id)

    def list_weathers(self) -> list[str]:
        vals = sorted({cr.weather for cr in self.repo.creatures if cr.weather})
        return ["Tất cả", *vals]

    def list_zones(self) -> list[str]:
        vals = sorted({z for cr in self.repo.creatures for z in cr.zones if z})
        return ["Tất cả", *vals]

    def list_habitats(self, category: str = "Tất cả") -> list[str]:
        vals = sorted({
            cr.habitat
            for cr in self.repo.creatures
            if cr.habitat and (category == "Tất cả" or cr.category == category)
        })
        return ["Tất cả", *vals]

    def search_creatures(
        self,
        query: str = "",
        *,
        category: str = "Tất cả",
        active_now: bool = False,
        current_hour: int | None = None,
        weather: str = "Tất cả",
        habitat: str = "Tất cả",
        zone: str = "Tất cả",
        rarity: str = "Tất cả",
        sort_by: str = "value_desc",
    ) -> list[CreatureGuideItem]:
        tokens = normalize_search_text(query).split()
        out: list[CreatureGuideItem] = []
        for cr in self.repo.creatures:
            if category != "Tất cả" and cr.category != category:
                continue
            if active_now and not is_active_at_hour(cr.time_reference, current_hour):
                continue
            if weather != "Tất cả" and cr.weather != weather:
                continue
            if habitat != "Tất cả" and cr.habitat != habitat:
                continue
            if zone != "Tất cả" and zone not in cr.zones:
                continue
            if rarity != "Tất cả" and cr.rarity != rarity:
                continue
            if tokens:
                blob = self._blob.get(cr.entity_id, "")
                if not all(tok in blob for tok in tokens):
                    continue
            out.append(cr)

        if sort_by == "name":
            out.sort(key=lambda c: c.name_vi)
        else:
            out.sort(key=lambda c: (-(c.sell_value or 0.0), c.name_vi))
        return out
