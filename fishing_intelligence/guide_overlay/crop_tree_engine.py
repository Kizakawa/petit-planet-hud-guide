# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure-logic guide for crop mutations (Lush / Odd / Dream King / Chromatic), N-P-K, and trees."""

from __future__ import annotations

from typing import Any, Sequence

from .models import CropFamilyGuide, CropSimulationResult, LucaFruitItem, TreeGuideItem
from .repository import GuideRepository, normalize_search_text


class CropTreeGuideEngine:
    """Provides offline mutation rules, 3x3 King-Fruit sandbox, N-P-K recipes, and tree lookup."""

    def __init__(self, repo: GuideRepository) -> None:
        self.repo = repo
        self.mutation_tiers: tuple[dict[str, Any], ...] = tuple(repo.rules.get("crop_mutation_tiers") or ())
        self.formations: tuple[dict[str, Any], ...] = tuple(repo.rules.get("crop_formations") or ())
        self.formation_legend: dict[str, dict[str, str]] = repo.rules.get("formation_legend") or {}
        self.pitfalls_vi: tuple[str, ...] = tuple(repo.rules.get("crop_pitfalls_vi") or ())
        self.pity_rule: dict[str, Any] = repo.rules.get("crop_pity_rule") or {}
        self.chromatic_tags: tuple[dict[str, str], ...] = tuple(repo.rules.get("chromatic_color_tags") or ())
        self.farming_levels: tuple[dict[str, Any], ...] = tuple(repo.rules.get("farming_levels") or ())
        self.npk_recipes: tuple[dict[str, Any], ...] = tuple(repo.rules.get("npk_fertilizer_recipes") or ())
        self.special_tree_tips: tuple[str, ...] = tuple(repo.rules.get("special_tree_tips") or ())

    def list_crop_families(self, query: str = "") -> list[CropFamilyGuide]:
        q = normalize_search_text(query)
        if not q:
            return list(self.repo.crop_families)
        return [
            fam
            for fam in self.repo.crop_families
            if q in normalize_search_text(fam.name_vi)
            or q in normalize_search_text(fam.name_en)
            or any(q in normalize_search_text(v.name_vi) for v in fam.variants)
        ]

    def get_crop_family(self, family_key: str) -> CropFamilyGuide | None:
        return self.repo.crop_families_by_key.get(family_key)

    def list_formations(self) -> list[dict[str, Any]]:
        return list(self.formations)

    def list_npk_presets(self, farming_level: int = 12) -> list[dict[str, Any]]:
        lv = max(1, int(farming_level))
        return [item for item in self.npk_recipes if int(item.get("min_level", 1)) <= lv]

    def simulate_crop_plot(
        self,
        family_key: str,
        grid_3x3: Sequence[Sequence[str]],
        *,
        farming_level: int = 6,
        pity_count: int = 0,
        speed_fertilizer_on_mother: bool = False,
    ) -> CropSimulationResult:
        """Analyze a 3×3 plot encoded with legend tokens (`.`, `TH`, `KH`, `TT`, `KD`, `VU`, `CL`)."""
        counts: dict[str, int] = {"TH": 0, "KH": 0, "TT": 0, "KD": 0, "VU": 0, "CL": 0}
        for row in grid_3x3:
            for token in row:
                tok = str(token or ".").strip().upper()
                if tok in counts:
                    counts[tok] += 1

        lv = max(1, min(12, int(farming_level)))
        pity = max(0, min(4, int(pity_count)))
        guarantee_n = int(self.pity_rule.get("normal_kings_before_guarantee", 4))
        chromatic_guaranteed = pity >= guarantee_n and lv >= 12

        achievable: list[str] = ["Thường"]
        warnings: list[str] = []

        same_count = counts["TH"] + counts["VU"]
        if same_count >= 4 and counts["KH"] == 0:
            achievable.append("Tươi Tốt (Phong Thạc)")
        elif same_count >= 2 and counts["KH"] >= 1:
            achievable.append("Kỳ Dị (Dị Hình)")
        elif same_count >= 2 and counts["KH"] >= 0 and counts["TH"] >= 2:
            achievable.append("Tươi Tốt (nhẹ)")

        has_dream_pair = counts["TT"] >= 1 and counts["KD"] >= 1 and same_count >= 1
        if has_dream_pair:
            if lv >= 6:
                achievable.append("Vua Mộng Ảo (Quả Vương)")
            else:
                warnings.append("⚠ Đã đủ cây mẹ Tươi Tốt + Kỳ Dị, nhưng cần Trồng Trọt Lv.6 mới kết được Vua Mộng Ảo.")

        if has_dream_pair and counts["CL"] >= 2:
            if lv >= 12:
                achievable.append("Vua Hoán Thải (Đổi Màu)")
            else:
                warnings.append("⚠ Cần đạt Trồng Trọt Lv.12 để mở khóa Vua Hoán Thải (68 biến thể màu hiếm).")

        if speed_fertilizer_on_mother:
            warnings.append("⚠ NGUY HIỂM: KHÔNG bón phân tăng tốc lên cây mẹ Tươi Tốt / Kỳ Dị khi đang kích Quả Vương!")

        if chromatic_guaranteed and has_dream_pair:
            recommended = "Bảo hiểm ĐẠT 4/4: lần kết Quả Vương tiếp theo CHẮC CHẮN ra Vua Hoán Thải!"
        elif has_dream_pair and lv >= 12 and counts["CL"] >= 2:
            recommended = f"Sẵn sàng kích Vua Hoán Thải ({counts['CL']} ô màu xung quanh; bảo hiểm {pity}/{guarantee_n})."
        elif has_dream_pair and lv >= 6:
            recommended = "Đội hình hợp lệ cho Vua Mộng Ảo! Tưới đủ mỗi ngày lúc 06:00."
        elif counts["TT"] == 0 and same_count >= 4:
            recommended = "Đang hướng tới Tươi Tốt — giữ cây cùng loài liền khối và tưới nước mỗi ngày."
        elif counts["KD"] == 0 and counts["KH"] >= 2:
            recommended = "Đang hướng tới Kỳ Dị — giữ các loài cây xen kẽ kề cạnh nhau."
        else:
            recommended = "Chọn 1 đội hình mẫu phía trên để xếp tối ưu Tươi Tốt → Kỳ Dị → Vua Mộng Ảo → Hoán Thải."

        return CropSimulationResult(
            family_key=family_key,
            achievable_tiers=tuple(achievable),
            recommended_next_vi=recommended,
            chromatic_guaranteed=chromatic_guaranteed,
            warnings=tuple(warnings),
            counts=counts,
        )

    def search_trees(self, query: str = "", drop_kind: str = "Tất cả") -> list[TreeGuideItem]:
        q = normalize_search_text(query)
        out: list[TreeGuideItem] = []
        for tree in self.repo.trees:
            if drop_kind != "Tất cả":
                if not any(dk == drop_kind for dk, _dn in tree.drops):
                    continue
            if q:
                blob = normalize_search_text(
                    f"{tree.name_vi} {tree.name_en} {tree.region} {' '.join(dn for _, dn in tree.drops)}"
                )
                if q not in blob:
                    continue
            out.append(tree)
        return out

    def list_luca_fruits(self, query: str = "") -> list[LucaFruitItem]:
        q = normalize_search_text(query)
        if not q:
            return list(self.repo.luca_fruits)
        return [
            item
            for item in self.repo.luca_fruits
            if q in normalize_search_text(item.name_vi) or q in normalize_search_text(item.name_en)
        ]
