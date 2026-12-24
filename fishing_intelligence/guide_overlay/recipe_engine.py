# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure-logic recipe lookup, pantry reverse filtering, and OCR dish matching."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Iterable, Sequence

from .models import OcrMatchResult, PantryFilterResult, RecipeDetail
from .repository import GuideRepository, normalize_search_text


# Maps common specific ingredients to category wildcards used in recipe_ingredients.
_INGREDIENT_CATEGORIES: dict[str, tuple[str, ...]] = {
    "hoa": ("hoa", "bach hop", "nguyet quy", "cuc dai", "huong duong", "thao duong", "chuoi hoa", "violet"),
    "trai cay": (
        "trai cay", "tao", "man", "dau tay", "viet quat", "dua", "dua luoi",
        "chanh day", "thanh long", "chuoi", "cam", "nho",
    ),
    "rau": ("rau", "bap cai", "ca chua", "ca rot", "ca tim", "dua chuot", "khoai tay", "ot", "toi", "ngo", "mang tre"),
    "ca": ("ca", "tom", "cua", "muc", "so", "hai san", "oc", "lobster"),
    "hai san": ("hai san", "tom", "cua", "muc", "so", "oc", "ngao", "hen", "nhim bien"),
}


class RecipeLookupEngine:
    """Fast VI/EN recipe search, ingredient reverse-lookup, and OCR matcher."""

    def __init__(self, repo: GuideRepository) -> None:
        self.repo = repo
        self._search_blob: dict[int, str] = {}
        self._all_ingredients: list[str] = []
        seen_ing: set[str] = set()
        for rec in repo.recipes:
            ings = " ".join(i.name_vi for i in rec.ingredients)
            self._search_blob[rec.recipe_id] = normalize_search_text(
                f"{rec.name_vi} {rec.name_en} {rec.cookware} {rec.category} {rec.buff or ''} {ings}"
            )
            for ing in rec.ingredients:
                if ing.name_vi and ing.name_vi not in seen_ing:
                    seen_ing.add(ing.name_vi)
                    self._all_ingredients.append(ing.name_vi)
        self._all_ingredients.sort()

    def list_cookware(self) -> list[str]:
        items = sorted({r.cookware for r in self.repo.recipes if r.cookware})
        return ["Tất cả", *items]

    def list_categories(self) -> list[str]:
        items = sorted({r.category for r in self.repo.recipes if r.category})
        return ["Tất cả", *items]

    def list_common_ingredients(self) -> list[str]:
        return list(self._all_ingredients)

    def get_recipe(self, recipe_id: int) -> RecipeDetail | None:
        return self.repo.recipes_by_id.get(recipe_id)

    def search_recipes(
        self,
        query: str = "",
        *,
        cookware: str = "Tất cả",
        category: str = "Tất cả",
        buff_only: bool = False,
    ) -> list[RecipeDetail]:
        tokens = normalize_search_text(query).split()
        out: list[RecipeDetail] = []
        for rec in self.repo.recipes:
            if cookware and cookware != "Tất cả" and rec.cookware != cookware:
                continue
            if category and category != "Tất cả" and rec.category != category:
                continue
            if buff_only and not rec.buff:
                continue
            if tokens:
                blob = self._search_blob[rec.recipe_id]
                if not all(tok in blob for tok in tokens):
                    continue
            out.append(rec)
        return out

    def _ingredient_satisfied(self, required_name: str, owned_norms: set[str]) -> bool:
        req = normalize_search_text(required_name)
        if not req:
            return True
        if req in owned_norms:
            return True
        # Handle "A hoặc B" alternatives.
        if " hoac " in req:
            parts = [p.strip() for p in req.split(" hoac ") if p.strip()]
            if any(self._ingredient_satisfied(p, owned_norms) for p in parts):
                return True
        # Match category wildcard (e.g., owned "Dâu Tây" satisfies "Trái Cây").
        for cat_key, members in _INGREDIENT_CATEGORIES.items():
            if cat_key in req:
                if any(any(m in own for m in members) for own in owned_norms):
                    return True
        # Partial exact token match (e.g., "Hoa (Đặc Biệt)" matches "Hoa").
        return any(own == req or (len(own) >= 3 and own in req) for own in owned_norms)

    def filter_by_pantry(self, owned_ingredients: Iterable[str]) -> PantryFilterResult:
        owned_norms = {normalize_search_text(x) for x in owned_ingredients if normalize_search_text(x)}
        if not owned_norms:
            return PantryFilterResult(ready=(), missing_one=())

        ready: list[RecipeDetail] = []
        missing_one: list[tuple[RecipeDetail, tuple[str, ...]]] = []
        for rec in self.repo.recipes:
            if not rec.ingredients:
                continue
            missing = [
                ing.name_vi
                for ing in rec.ingredients
                if not self._ingredient_satisfied(ing.name_vi, owned_norms)
            ]
            if not missing:
                ready.append(rec)
            elif len(missing) == 1:
                missing_one.append((rec, (missing[0],)))
        return PantryFilterResult(ready=tuple(ready), missing_one=tuple(missing_one))

    def related_recipes(self, recipe_id: int, limit: int = 5) -> list[RecipeDetail]:
        base = self.repo.recipes_by_id.get(recipe_id)
        if base is None:
            return []
        base_ings = {normalize_search_text(i.name_vi) for i in base.ingredients}
        scored: list[tuple[int, RecipeDetail]] = []
        for rec in self.repo.recipes:
            if rec.recipe_id == recipe_id:
                continue
            overlap = sum(1 for i in rec.ingredients if normalize_search_text(i.name_vi) in base_ings)
            if overlap > 0:
                scored.append((overlap, rec))
        scored.sort(key=lambda pair: (-pair[0], pair[1].name_vi))
        return [r for _s, r in scored[:limit]]

    def match_ocr_lines(self, lines: Sequence[str], *, min_confidence: float = 0.68) -> OcrMatchResult | None:
        """Fuzzy-match recognized VI/EN OCR lines against bundled recipes."""
        best: OcrMatchResult | None = None
        candidates = [
            (rec, normalize_search_text(rec.name_vi), normalize_search_text(rec.name_en))
            for rec in self.repo.recipes
        ]
        for raw in lines:
            norm = normalize_search_text(raw)
            if len(norm) < 3:
                continue
            for rec, n_vi, n_en in candidates:
                score = 0.0
                for target in (n_vi, n_en):
                    if not target:
                        continue
                    if norm == target:
                        score = 1.0
                        break
                    if len(target) >= 5 and target in norm:
                        score = max(score, 0.94)
                    elif len(norm) >= 5 and norm in target:
                        score = max(score, 0.80 * (len(norm) / len(target)) + 0.14)
                    else:
                        score = max(score, SequenceMatcher(None, norm, target).ratio())
                if score >= min_confidence and (best is None or score > best.confidence):
                    best = OcrMatchResult(
                        domain="recipe",
                        item_id=rec.recipe_id,
                        name_vi=rec.name_vi,
                        name_en=rec.name_en,
                        confidence=round(score, 3),
                        raw_text=raw.strip(),
                    )
        return best
