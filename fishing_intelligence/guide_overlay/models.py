# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Immutable data models for the read-only PEP-HUD Guide Overlay."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class FlowerVariant:
    entity_id: int
    species_key: str
    species_name_vi: str
    name_vi: str
    name_en: str
    color_label_vi: str
    rarity_code: str  # "base" | "q-blue" | "q-purple" | "q-gold"
    quality_label: str
    game_item_id: int | None
    icon_path: Path | None
    dye_tags: tuple[tuple[str, str], ...] = ()  # ((name_vi, hex), ...)
    lab_color: tuple[float, float, float] | None = None
    hsv_color: tuple[float, float, float] | None = None


@dataclass(frozen=True, slots=True)
class FlowerBreedingRule:
    rule_id: int
    species_key: str
    species_name_vi: str
    parent_a_id: int | None
    parent_b_id: int | None
    child_id: int | None
    parent_a_name_vi: str
    parent_b_name_vi: str
    child_name_vi: str
    child_rarity: str

    @property
    def is_self_cross(self) -> bool:
        return self.parent_a_name_vi == self.parent_b_name_vi


@dataclass(frozen=True, slots=True)
class BreedingPathNode:
    flower_name_vi: str
    flower_id: int | None
    rarity_code: str
    is_base: bool
    parents: tuple["BreedingPathNode", ...] = ()
    rule: FlowerBreedingRule | None = None


@dataclass(frozen=True, slots=True)
class FlowerLayoutPlan:
    target: FlowerVariant
    layout_kind: str  # "base" | "checkerboard_2x2" | "isolated_pairs" | "self_cross_2x2"
    layout_title_vi: str
    layout_note_vi: str
    grid: tuple[tuple[str | None, ...], ...]  # Legend tokens: "A", "B", or None (empty)
    legend: dict[str, FlowerVariant]
    primary_rule: FlowerBreedingRule | None
    ancestry_tree: BreedingPathNode
    downstream_rules: tuple[FlowerBreedingRule, ...]
    warnings: tuple[str, ...]
    hair_dyes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OffspringChance:
    flower_id: int | None
    flower_name_vi: str
    rarity_code: str
    is_clone: bool
    probability: float  # 0.0 .. 1.0
    source_pairs: int


@dataclass(frozen=True, slots=True)
class GridCellPrediction:
    row: int
    col: int
    chances: tuple[OffspringChance, ...]
    is_orthogonal_to_parent: bool

    @property
    def total_spawn_probability(self) -> float:
        return min(1.0, sum(c.probability for c in self.chances))


@dataclass(frozen=True, slots=True)
class GridSimulationResult:
    species_key: str
    rows: int
    cols: int
    empty_predictions: tuple[GridCellPrediction, ...]
    aggregate_chances: tuple[OffspringChance, ...]
    blocked_cells: tuple[tuple[int, int], ...]
    warnings: tuple[str, ...]
    active_pair_count: int
    friend_waters: int


@dataclass(frozen=True, slots=True)
class RecipeIngredient:
    name_vi: str
    quantity: float
    is_wildcard: bool = False


@dataclass(frozen=True, slots=True)
class RecipeDetail:
    recipe_id: int
    name_vi: str
    name_en: str
    category: str
    cookware: str
    buff: str | None
    sell_value: float | None
    ingredients: tuple[RecipeIngredient, ...]
    icon_path: Path | None
    notes: str = ""


@dataclass(frozen=True, slots=True)
class PantryFilterResult:
    ready: tuple[RecipeDetail, ...]
    missing_one: tuple[tuple[RecipeDetail, tuple[str, ...]], ...]


@dataclass(frozen=True, slots=True)
class CropVariantItem:
    entity_id: int
    family_key: str
    name_vi: str
    variant_code: str  # "stunted" | "normal" | "odd" | "lush" | "dream_king" | "chromatic_king"
    variant_label_vi: str
    game_item_id: int | None
    icon_path: Path | None


@dataclass(frozen=True, slots=True)
class CropFamilyGuide:
    family_key: str
    name_vi: str
    name_en: str
    base_icon_path: Path | None
    variants: tuple[CropVariantItem, ...]


@dataclass(frozen=True, slots=True)
class CropSimulationResult:
    family_key: str
    achievable_tiers: tuple[str, ...]
    recommended_next_vi: str
    chromatic_guaranteed: bool
    warnings: tuple[str, ...]
    counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TreeGuideItem:
    entity_id: int
    name_vi: str
    name_en: str
    group: str
    region: str
    drops: tuple[tuple[str, str], ...]  # ((drop_kind, drop_name_vi), ...)
    icon_path: Path | None


@dataclass(frozen=True, slots=True)
class LucaFruitItem:
    entity_id: int
    name_vi: str
    name_en: str
    game_item_id: int | None
    icon_path: Path | None


@dataclass(frozen=True, slots=True)
class OcrMatchResult:
    domain: str  # "recipe" | "flower" | "crop" | "tree" | "luca_fruit"
    item_id: Any
    name_vi: str
    name_en: str
    confidence: float
    raw_text: str


@dataclass(frozen=True, slots=True)
class GridScanCell:
    row: int
    col: int
    flower_id: int | None
    flower_name_vi: str | None
    confidence: float
    uncertain: bool
    petal_ratio: float
    sampled_rgb: tuple[int, int, int] | None = None


@dataclass(frozen=True, slots=True)
class GridScanResult:
    species_key: str
    rows: int
    cols: int
    cells: tuple[tuple[GridScanCell, ...], ...]
    warnings: tuple[str, ...]
    background_rgb: tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class HairDyeRecipe:
    dye_id: int
    dye_color_vi: str
    dye_hex: str
    shades: tuple[str, ...]
    flower_color_a_vi: str
    flower_color_b_vi: str


@dataclass(frozen=True, slots=True)
class CreatureGuideItem:
    entity_id: int
    category: str  # "fish" | "insects" | "shore_creatures"
    name_vi: str
    name_en: str
    habitat: str
    time_reference: str
    weather: str
    season: str
    shadow_size: str
    rarity: str
    sell_value: float | None
    zones: tuple[str, ...]
    icon_path: Path | None


@dataclass(frozen=True, slots=True)
class NeighborProfile:
    slug: str
    name: str
    nickname: str
    region: str
    planet: str
    birthday: str
    traits: tuple[str, ...]
    lv4_unlock: str
    signature_dish: str
    preferred_tag: str
    favorite_items: tuple[str, ...]
    role_vi: str
    icon_path: Path | None


@dataclass(frozen=True, slots=True)
class GiftCodeEntry:
    code: str
    rewards_vi: str
    expires_vi: str
    added_vi: str = ""
    is_new: bool = False
    expired: bool = False


@dataclass(frozen=True, slots=True)
class StarseaZoneGuide:
    zone_code: str
    name_vi: str
    encounters: tuple[str, ...]
    islands: tuple[str, ...]
    exclusive_creature_count: int = 0


# ── Asia Spatial AI Translator Models ───────────────────────────────────────


@dataclass(frozen=True, slots=True)
class GlossaryTermEntry:
    term_id: str
    category: str
    names: dict[str, str]  # {"vi": ..., "zh-CN": ..., "zh-TW": ..., "ja": ..., "ko": ..., "th": ..., "id": ..., "en": ...}
    entity_id: int | None = None
    domain_tab: str = ""  # optional jump tab: "flowers" | "recipes" | "crops" | "creatures" | "community"


@dataclass(frozen=True, slots=True)
class SlangMatch:
    term: str
    lang: str
    meaning_vi: str
    meaning_en: str


@dataclass(frozen=True, slots=True)
class QuickPhraseItem:
    phrase_id: str
    category: str
    texts: dict[str, str]


@dataclass(frozen=True, slots=True)
class DetectedTextBlock:
    text: str
    bbox: tuple[int, int, int, int]  # (x0, y0, x1, y1) in screen pixels
    confidence: float
    detected_lang: str


@dataclass(frozen=True, slots=True)
class TranslationResult:
    source_text: str
    translated_text: str
    source_lang: str
    target_lang: str
    provider: str  # "cache" | "gemini" | "google-gtx" | "mymemory" | "offline-glossary"
    slang_notes: tuple[SlangMatch, ...] = ()
    matched_terms: tuple[GlossaryTermEntry, ...] = ()
    back_translation: str = ""
    ai_note: str = ""


@dataclass(frozen=True, slots=True)
class TranslatedBubble:
    block: DetectedTextBlock
    result: TranslationResult


@dataclass(frozen=True, slots=True)
class BubblePlacement:
    bubble: TranslatedBubble
    rect: tuple[int, int, int, int]  # (x0, y0, x1, y1) on overlay screen
    anchor_side: str  # "right" | "left" | "below" | "above"
    connector: tuple[int, int, int, int]  # (sx, sy, tx, ty) line connecting source box -> bubble
