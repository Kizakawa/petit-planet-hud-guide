# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only offline catalog & farming-rules repository for PEP-HUD Guide Overlay."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
import unicodedata

from ..assets import resolve_asset_root
from ..database import BUNDLED_CATALOG
from .models import (
    CreatureGuideItem,
    CropFamilyGuide,
    CropVariantItem,
    FlowerBreedingRule,
    FlowerVariant,
    GiftCodeEntry,
    GlossaryTermEntry,
    HairDyeRecipe,
    LucaFruitItem,
    NeighborProfile,
    QuickPhraseItem,
    RecipeDetail,
    RecipeIngredient,
    SlangMatch,
    StarseaZoneGuide,
    TreeGuideItem,
)


DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "guide_data" / "farming_rules.json"
DEFAULT_WIKI_PATH = Path(__file__).resolve().parent.parent / "guide_data" / "gameta_wiki_data.json"
DEFAULT_GAMETA_TERMS_PATH = Path(__file__).resolve().parent.parent / "guide_data" / "asia_gameta_terms.json"
DEFAULT_SLANG_PATH = Path(__file__).resolve().parent.parent / "guide_data" / "asia_slang_glossary.json"
DEFAULT_RAG_CORPUS_PATH = Path(__file__).resolve().parent.parent / "guide_data" / "asia_rag_corpus.json"

ASIA_LANG_CODES: tuple[str, ...] = ("vi", "zh-CN", "zh-TW", "ja", "ko", "th", "id", "en")

_RARITY_ORDER = {"base": 0, "q-blue": 1, "q-purple": 2, "q-gold": 3}
_RARITY_LABELS_VI = {
    "base": "Cơ bản",
    "q-blue": "Lam",
    "q-purple": "Tím",
    "q-gold": "Vàng",
}
_WILDCARD_TERMS = (
    "hoa",
    "trai cay",
    "rau",
    "cu",
    "ca",
    "hai san",
    "bat ky",
    "dac biet",
    "nam",
    "thit",
    "ngu coc",
    "gia vi",
    "hoac",
)
# Canonical base crop families mapped to their exact Vietnamese naming aliases.
_CROP_FAMILY_ALIASES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("lua-mi", "Lúa Mì", ("Lúa Mì",)),
    ("ca-chua", "Cà Chua", ("Cà Chua",)),
    ("chanh-day", "Chanh Dây", ("Chanh Dây",)),
    ("dua-luoi", "Dưa Lưới", ("Dưa Lưới",)),
    ("lua-gao", "Lúa Gạo", ("Lúa Gạo", "Lúa Nước")),
    ("khoai-tay", "Khoai Tây", ("Khoai Tây",)),
    ("dua", "Dứa", ("Dứa",)),
    ("bap-cai", "Bắp Cải", ("Bắp Cải",)),
    ("ot", "Ớt", ("Ớt",)),
    ("ngo", "Ngô", ("Ngô",)),
    ("dau-tay", "Dâu Tây", ("Dâu Tây",)),
    ("dua-chuot", "Dưa Chuột", ("Dưa Chuột",)),
    ("ca-rot", "Cà Rốt", ("Cà Rốt",)),
    ("ca-tim", "Cà Tím", ("Cà Tím",)),
    ("toi", "Tỏi", ("Tỏi",)),
    ("thanh-long", "Thanh Long", ("Thanh Long",)),
    ("viet-quat", "Việt Quất", ("Việt Quất",)),
)


def normalize_search_text(text: str | None) -> str:
    """Fold Vietnamese diacritics, case, and whitespace for fast fuzzy lookup."""
    if not text:
        return ""
    value = str(text).replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-zA-Z0-9\s]+", " ", stripped).casefold()
    return " ".join(cleaned.split())


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())


def _is_wildcard_ingredient(name_vi: str) -> bool:
    norm = normalize_search_text(name_vi)
    if norm in {"hoa", "trai cay", "rau cu", "ca", "hai san", "nam"}:
        return True
    return any(term in norm for term in ("hoac", "bat ky", "dac biet", "ngau nhien"))


def _extract_icon_lab_hsv(
    icon_path: Path | None,
    *,
    allow_green_petals: bool = False,
) -> tuple[tuple[float, float, float] | None, tuple[float, float, float] | None]:
    """Compute dominant petal CIE-Lab & HSV color from a flower's bundled PNG icon."""
    if icon_path is None or not icon_path.is_file():
        return None, None
    try:
        import cv2
        import numpy as np
        from PIL import Image

        with Image.open(icon_path) as img:
            rgba = np.asarray(img.convert("RGBA").resize((48, 48), Image.Resampling.BILINEAR))
    except Exception:
        return None, None

    alpha = rgba[:, :, 3]
    rgb = rgba[:, :, :3]
    # Favor upper 72% of the icon where petals live (avoid pot/stem/leaves below).
    h, w, _ = rgba.shape
    mask = np.zeros((h, w), dtype=bool)
    mask[: int(h * 0.74), :] = alpha[: int(h * 0.74), :] > 180
    if int(mask.sum()) < 20:
        mask = alpha > 160
    if int(mask.sum()) < 10:
        return None, None

    pixels = rgb[mask]
    hsv = cv2.cvtColor(pixels.reshape(-1, 1, 3), cv2.COLOR_RGB2HSV).reshape(-1, 3)
    lab = cv2.cvtColor(pixels.reshape(-1, 1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)

    # Filter out dark outlines/shadows and pure stem/leaf greens unless species truly has green petals.
    bright = hsv[:, 2] >= 48
    if not allow_green_petals:
        is_leaf = (hsv[:, 0] >= 36) & (hsv[:, 0] <= 84) & (hsv[:, 1] >= 70) & (hsv[:, 2] < 205)
        petal_mask = bright & (~is_leaf)
    else:
        petal_mask = bright
    if int(petal_mask.sum()) < 12:
        petal_mask = bright if int(bright.sum()) >= 8 else np.ones(len(pixels), dtype=bool)

    lab_sel = lab[petal_mask]
    hsv_sel = hsv[petal_mask].astype(np.float32)
    # Prefer saturated petal pixels when present, so white highlight glints do not dominate colored flowers.
    sat_mask = hsv_sel[:, 1] >= 55
    if int(sat_mask.sum()) >= max(10, int(len(hsv_sel) * 0.25)):
        lab_sel = lab_sel[sat_mask]
        hsv_sel = hsv_sel[sat_mask]

    med_lab = np.median(lab_sel, axis=0)
    med_hsv = np.median(hsv_sel, axis=0)
    return (
        (float(med_lab[0]), float(med_lab[1]), float(med_lab[2])),
        (float(med_hsv[0]), float(med_hsv[1]), float(med_hsv[2])),
    )


def _classify_crop_variant(name_vi: str, base_names: tuple[str, ...]) -> tuple[str, str]:
    norm = normalize_search_text(name_vi)
    if norm.startswith("vua "):
        if "mong ao" in norm:
            return "dream_king", "Vua Mộng Ảo"
        return "chromatic_king", "Vua Hoán Thải"
    if "nho com" in norm:
        return "stunted", "Nhỏ Còm"
    if "tuoi tot" in norm:
        return "lush", "Tươi Tốt"
    if "ky di" in norm:
        return "odd", "Kỳ Dị"
    if any(normalize_search_text(b) == norm for b in base_names):
        return "normal", "Thường"
    return "normal", "Thường"


class GuideRepository:
    """Read-only, O(1)-indexed data store for Flowers, Recipes, Crops, and Trees."""

    def __init__(
        self,
        *,
        catalog_path: Path | None = None,
        rules_path: Path | None = None,
        wiki_path: Path | None = None,
        gameta_terms_path: Path | None = None,
        slang_path: Path | None = None,
        rag_corpus_path: Path | None = None,
        asset_root: Path | None = None,
    ) -> None:
        self.catalog_path = Path(catalog_path or BUNDLED_CATALOG).resolve()
        self.rules_path = Path(rules_path or DEFAULT_RULES_PATH).resolve()
        self.wiki_path = Path(wiki_path or DEFAULT_WIKI_PATH).resolve()
        self.gameta_terms_path = Path(gameta_terms_path or DEFAULT_GAMETA_TERMS_PATH).resolve()
        self.slang_path = Path(slang_path or DEFAULT_SLANG_PATH).resolve()
        self.rag_corpus_path = Path(rag_corpus_path or DEFAULT_RAG_CORPUS_PATH).resolve()
        self.asset_root = resolve_asset_root() if asset_root is None else Path(asset_root).resolve()

        self.rules: dict[str, Any] = json.loads(self.rules_path.read_text(encoding="utf-8"))
        self.wiki_data: dict[str, Any] = (
            json.loads(self.wiki_path.read_text(encoding="utf-8")) if self.wiki_path.is_file() else {}
        )
        self.gameta_terms_data: dict[str, Any] = (
            json.loads(self.gameta_terms_path.read_text(encoding="utf-8")) if self.gameta_terms_path.is_file() else {}
        )
        self.slang_data: dict[str, Any] = (
            json.loads(self.slang_path.read_text(encoding="utf-8")) if self.slang_path.is_file() else {}
        )
        self.rag_corpus_data: dict[str, Any] = (
            json.loads(self.rag_corpus_path.read_text(encoding="utf-8")) if self.rag_corpus_path.is_file() else {}
        )
        self._signature_cache: dict[int, tuple[tuple[float, float, float] | None, tuple[float, float, float] | None]] = {}

        self.flowers_by_id: dict[int, FlowerVariant] = {}
        self.flowers_by_species: dict[str, list[FlowerVariant]] = {}
        self.species_names_vi: dict[str, str] = {}
        self.breeding_rules: list[FlowerBreedingRule] = []
        self.rules_by_child_id: dict[int, list[FlowerBreedingRule]] = {}
        self.rules_by_child_name: dict[str, list[FlowerBreedingRule]] = {}
        self.rules_by_parent_id: dict[int, list[FlowerBreedingRule]] = {}
        self.rules_by_species: dict[str, list[FlowerBreedingRule]] = {}
        self.hair_dyes_by_color: dict[str, list[str]] = {}
        self.hair_dye_recipes: list[HairDyeRecipe] = []

        self.recipes: list[RecipeDetail] = []
        self.recipes_by_id: dict[int, RecipeDetail] = {}

        self.crop_families: list[CropFamilyGuide] = []
        self.crop_families_by_key: dict[str, CropFamilyGuide] = {}
        self.crop_variants_by_id: dict[int, CropVariantItem] = {}

        self.trees: list[TreeGuideItem] = []
        self.luca_fruits: list[LucaFruitItem] = []

        self.creatures: list[CreatureGuideItem] = []
        self.creatures_by_id: dict[int, CreatureGuideItem] = {}
        self.neighbors: list[NeighborProfile] = []
        self.active_codes: list[GiftCodeEntry] = []
        self.expired_codes: list[GiftCodeEntry] = []
        self.redeem_steps_vi: tuple[str, ...] = ()
        self.starsea_zones: list[StarseaZoneGuide] = []
        self.star_drop_tables: list[dict[str, Any]] = []

        # Asia Translator offline bundles
        self.asia_languages: list[dict[str, str]] = []
        self.glossary_terms: list[GlossaryTermEntry] = []
        self.slang_entries: list[SlangMatch] = []
        self.quick_phrases: list[QuickPhraseItem] = []
        self.rag_entries: list[dict[str, Any]] = []

        self._load_all()

    def _icon_path(self, subdir: str, game_item_id: int | None) -> Path | None:
        if self.asset_root is None or game_item_id is None:
            return None
        candidate = self.asset_root / "icons" / subdir / f"{game_item_id}.png"
        return candidate if candidate.is_file() else None

    def _connect_readonly(self) -> sqlite3.Connection:
        uri = f"file:{self.catalog_path.as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, check_same_thread=False)
        con.row_factory = sqlite3.Row
        return con

    def _load_all(self) -> None:
        with self._connect_readonly() as con:
            i18n_en: dict[int, str] = {
                int(row["entity_id"]): _clean_text(row["name"])
                for row in con.execute("SELECT entity_id, name FROM entity_i18n WHERE lang='en'").fetchall()
            }
            i18n_vi: dict[int, str] = {
                int(row["entity_id"]): _clean_text(row["name"])
                for row in con.execute("SELECT entity_id, name FROM entity_i18n WHERE lang='vi'").fetchall()
            }
            entity_gid_by_name: dict[str, int] = {}
            entity_gid_by_cid: dict[str, int] = {}
            entity_id_by_cid: dict[str, int] = {}
            for row in con.execute(
                "SELECT id, canonical_id, canonical_name, game_item_id FROM catalog_entities"
            ).fetchall():
                eid = int(row["id"])
                cid = str(row["canonical_id"] or "")
                cname = _clean_text(row["canonical_name"])
                gid = int(row["game_item_id"]) if row["game_item_id"] is not None else None
                if cid:
                    entity_id_by_cid[cid] = eid
                if gid is not None:
                    if cname:
                        entity_gid_by_name.setdefault(normalize_search_text(cname), gid)
                    if cid:
                        entity_gid_by_cid[cid] = gid

            self._load_flowers(con, i18n_vi, i18n_en)
            self._load_recipes(con, i18n_en, entity_gid_by_name, entity_gid_by_cid, entity_id_by_cid)
            self._load_crops(con, i18n_en)
            self._load_trees_and_luca(con, i18n_en)
            self._load_creatures(con, i18n_en)
            self._load_asia_glossary(con)
        self._load_gameta_wiki_bundle()
        self._load_asia_slang_bundle()

    def _load_flowers(
        self,
        con: sqlite3.Connection,
        i18n_vi: dict[int, str],
        i18n_en: dict[int, str],
    ) -> None:
        raw_rules = con.execute(
            """
            SELECT id, species_key, species_name_vi, parent_a_name_vi, parent_b_name_vi,
                   child_name_vi, parent_a_entity_id, parent_b_entity_id, child_entity_id, child_rarity
            FROM catalog_flower_breeding
            ORDER BY species_key, id
            """
        ).fetchall()

        entity_ids_in_breeding: set[int] = set()
        child_rarity_by_id: dict[int, str] = {}
        for r in raw_rules:
            sp_key = str(r["species_key"])
            sp_name = _clean_text(r["species_name_vi"])
            self.species_names_vi[sp_key] = sp_name
            pa_id = int(r["parent_a_entity_id"]) if r["parent_a_entity_id"] is not None else None
            pb_id = int(r["parent_b_entity_id"]) if r["parent_b_entity_id"] is not None else None
            ch_id = int(r["child_entity_id"]) if r["child_entity_id"] is not None else None
            rarity = str(r["child_rarity"] or "q-blue")
            for eid in (pa_id, pb_id, ch_id):
                if eid is not None:
                    entity_ids_in_breeding.add(eid)
            if ch_id is not None:
                child_rarity_by_id[ch_id] = rarity

            rule = FlowerBreedingRule(
                rule_id=int(r["id"]),
                species_key=sp_key,
                species_name_vi=sp_name,
                parent_a_id=pa_id,
                parent_b_id=pb_id,
                child_id=ch_id,
                parent_a_name_vi=_clean_text(r["parent_a_name_vi"]),
                parent_b_name_vi=_clean_text(r["parent_b_name_vi"]),
                child_name_vi=_clean_text(r["child_name_vi"]),
                child_rarity=rarity,
            )
            self.breeding_rules.append(rule)
            self.rules_by_species.setdefault(sp_key, []).append(rule)
            if ch_id is not None:
                self.rules_by_child_id.setdefault(ch_id, []).append(rule)
            self.rules_by_child_name.setdefault(normalize_search_text(rule.child_name_vi), []).append(rule)
            for pid in {p for p in (pa_id, pb_id) if p is not None}:
                self.rules_by_parent_id.setdefault(pid, []).append(rule)

        # Load every flower entity that belongs to a breeding species and has a species_key (prioritizing icon-bearing rows).
        rows = con.execute(
            """
            SELECT id, canonical_name, game_item_id, quality_label, item_color, source_payload_json
            FROM catalog_entities
            WHERE category='flowers'
            ORDER BY id
            """
        ).fetchall()
        for row in rows:
            eid = int(row["id"])
            payload: dict[str, Any] = {}
            if row["source_payload_json"]:
                try:
                    payload = json.loads(row["source_payload_json"])
                except Exception:
                    payload = {}
            sp_key = str(payload.get("species_key") or "").strip()
            if not sp_key or sp_key not in self.species_names_vi:
                if eid not in entity_ids_in_breeding:
                    continue
            gid = int(row["game_item_id"]) if row["game_item_id"] is not None else None
            icon = self._icon_path("flowers", gid)
            # Skip duplicate text-only rows that have no icon and are not referenced in breeding rules.
            if icon is None and eid not in entity_ids_in_breeding:
                continue
            sp_name = self.species_names_vi.get(sp_key, sp_key)
            name_vi = _clean_text(i18n_vi.get(eid) or row["canonical_name"])
            name_en = _clean_text(i18n_en.get(eid) or "")
            color_vi = _clean_text(row["item_color"] or name_vi.replace(sp_name, "").strip() or name_vi)
            rarity_code = child_rarity_by_id.get(eid, "base")
            qlabel = _RARITY_LABELS_VI.get(rarity_code, _clean_text(row["quality_label"] or "Cơ bản"))
            dye_tags_raw = payload.get("hair_dye_tags") or []
            dye_tags = tuple(
                (_clean_text(d.get("name")), str(d.get("dot") or "#cccccc"))
                for d in dye_tags_raw
                if isinstance(d, dict) and d.get("name")
            )
            variant = FlowerVariant(
                entity_id=eid,
                species_key=sp_key,
                species_name_vi=sp_name,
                name_vi=name_vi,
                name_en=name_en,
                color_label_vi=color_vi,
                rarity_code=rarity_code,
                quality_label=qlabel,
                game_item_id=gid,
                icon_path=icon,
                dye_tags=dye_tags,
            )
            self.flowers_by_id[eid] = variant
            self.flowers_by_species.setdefault(sp_key, []).append(variant)

        for sp_key, items in self.flowers_by_species.items():
            items.sort(key=lambda f: (_RARITY_ORDER.get(f.rarity_code, 9), f.name_vi))

        # Hair dyes lookup by flower color name + full 45-combo recipe table.
        for r in con.execute(
            "SELECT id, dye_color_vi, dye_hex, shades_json, flower_color_a_vi, flower_color_b_vi FROM catalog_flower_hair_dyes ORDER BY id"
        ).fetchall():
            dye = _clean_text(r["dye_color_vi"])
            col_a = _clean_text(r["flower_color_a_vi"])
            col_b = _clean_text(r["flower_color_b_vi"])
            try:
                raw_shades = json.loads(r["shades_json"] or "[]")
                shades = tuple(str(s) for s in raw_shades if isinstance(s, str))
            except Exception:
                shades = ()
            self.hair_dye_recipes.append(
                HairDyeRecipe(
                    dye_id=int(r["id"]),
                    dye_color_vi=dye,
                    dye_hex=str(r["dye_hex"] or (shades[0] if shades else "#cccccc")),
                    shades=shades,
                    flower_color_a_vi=col_a,
                    flower_color_b_vi=col_b,
                )
            )
            for col_name in (col_a, col_b):
                key = normalize_search_text(col_name)
                if key:
                    lst = self.hair_dyes_by_color.setdefault(key, [])
                    if dye not in lst:
                        lst.append(dye)

    def get_flower_color_signature(
        self, flower_id: int
    ) -> tuple[tuple[float, float, float] | None, tuple[float, float, float] | None]:
        """Lazily compute and cache CIE-Lab & HSV dominant petal color for ``flower_id``."""
        if flower_id in self._signature_cache:
            return self._signature_cache[flower_id]
        variant = self.flowers_by_id.get(flower_id)
        if variant is None:
            return None, None
        norm = normalize_search_text(variant.name_vi)
        allow_green = any(tok in norm for tok in ("luc", "xanh la", "he xanh"))
        sig = _extract_icon_lab_hsv(variant.icon_path, allow_green_petals=allow_green)
        self._signature_cache[flower_id] = sig
        return sig

    def _load_recipes(
        self,
        con: sqlite3.Connection,
        i18n_en: dict[int, str],
        entity_gid_by_name: dict[str, int],
        entity_gid_by_cid: dict[str, int],
        entity_id_by_cid: dict[str, int],
    ) -> None:
        ings_by_recipe: dict[int, list[RecipeIngredient]] = {}
        for r in con.execute(
            "SELECT recipe_id, ingredient_name, quantity FROM recipe_ingredients ORDER BY recipe_id, ingredient_name"
        ).fetchall():
            name = _clean_text(r["ingredient_name"])
            qty = float(r["quantity"]) if r["quantity"] is not None else 1.0
            ings_by_recipe.setdefault(int(r["recipe_id"]), []).append(
                RecipeIngredient(name_vi=name, quantity=qty, is_wildcard=_is_wildcard_ingredient(name))
            )

        for r in con.execute(
            "SELECT id, canonical_name, notes FROM recipes WHERE active=1 ORDER BY canonical_name"
        ).fetchall():
            rid = int(r["id"])
            name_vi = _clean_text(r["canonical_name"])
            meta: dict[str, Any] = {}
            if r["notes"]:
                try:
                    meta = json.loads(r["notes"])
                except Exception:
                    meta = {}
            cid = str(meta.get("canonical_id") or "")
            cookware = _clean_text(meta.get("cookware") or "Nồi") or "Khác"
            category = _clean_text(meta.get("category") or "Khác")
            buff = _clean_text(meta.get("buff")) or None
            sell_raw = meta.get("sell_value")
            sell_value = float(sell_raw) if isinstance(sell_raw, (int, float)) else None
            gid = entity_gid_by_cid.get(cid) or entity_gid_by_name.get(normalize_search_text(name_vi))
            eid = entity_id_by_cid.get(cid)
            name_en = _clean_text(i18n_en.get(eid) if eid is not None else "")
            if not name_en and meta.get("slug"):
                name_en = re.sub(r"-\d+$", "", str(meta["slug"])).replace("-", " ").title()
            detail = RecipeDetail(
                recipe_id=rid,
                name_vi=name_vi,
                name_en=name_en,
                category=category,
                cookware=cookware,
                buff=buff,
                sell_value=sell_value,
                ingredients=tuple(ings_by_recipe.get(rid, ())),
                icon_path=self._icon_path("recipes", gid),
            )
            self.recipes.append(detail)
            self.recipes_by_id[rid] = detail

    def _load_crops(self, con: sqlite3.Connection, i18n_en: dict[int, str]) -> None:
        # Match every icon-bearing Vietnamese crop entity to one of the 17 base families.
        rows = con.execute(
            """
            SELECT id, canonical_name, game_item_id
            FROM catalog_entities
            WHERE category='crops' AND game_item_id IS NOT NULL
            ORDER BY game_item_id
            """
        ).fetchall()

        grouped: dict[str, list[CropVariantItem]] = {key: [] for key, _, _ in _CROP_FAMILY_ALIASES}
        en_by_family: dict[str, str] = {}
        variant_order = {"stunted": 0, "normal": 1, "lush": 2, "odd": 3, "dream_king": 4, "chromatic_king": 5}

        for row in rows:
            eid = int(row["id"])
            name_vi = _clean_text(row["canonical_name"])
            gid = int(row["game_item_id"])
            lowered_vi = name_vi.casefold()
            matched_key: str | None = None
            matched_aliases: tuple[str, ...] = ()
            # Match diacritic-preserving whole words (longest alias first) so e.g.
            # "ớt" never collides with "tươi tốt" / "cà rốt" / "dưa chuột" and "dứa" != "dưa".
            for fam_key, _fam_name, aliases in sorted(
                _CROP_FAMILY_ALIASES,
                key=lambda item: max(len(a) for a in item[2]),
                reverse=True,
            ):
                for alias in aliases:
                    pat = rf"(?<!\w){re.escape(alias.casefold())}(?!\w)"
                    if re.search(pat, lowered_vi):
                        matched_key = fam_key
                        matched_aliases = aliases
                        break
                if matched_key is not None:
                    break
            if matched_key is None:
                continue
            v_code, v_label = _classify_crop_variant(name_vi, matched_aliases)
            if v_code == "normal" and eid in i18n_en:
                en_by_family[matched_key] = i18n_en[eid]
            item = CropVariantItem(
                entity_id=eid,
                family_key=matched_key,
                name_vi=name_vi,
                variant_code=v_code,
                variant_label_vi=v_label,
                game_item_id=gid,
                icon_path=self._icon_path("crops", gid),
            )
            grouped[matched_key].append(item)
            self.crop_variants_by_id[eid] = item

        for fam_key, fam_name, _aliases in _CROP_FAMILY_ALIASES:
            variants = sorted(grouped[fam_key], key=lambda v: (variant_order.get(v.variant_code, 9), v.name_vi))
            base_item = next((v for v in variants if v.variant_code == "normal"), variants[0] if variants else None)
            guide = CropFamilyGuide(
                family_key=fam_key,
                name_vi=fam_name,
                name_en=en_by_family.get(fam_key, ""),
                base_icon_path=base_item.icon_path if base_item else None,
                variants=tuple(variants),
            )
            self.crop_families.append(guide)
            self.crop_families_by_key[fam_key] = guide

    def _load_trees_and_luca(self, con: sqlite3.Connection, i18n_en: dict[int, str]) -> None:
        drops_by_tree: dict[int, list[tuple[str, str]]] = {}
        for r in con.execute(
            "SELECT tree_entity_id, drop_kind, drop_name_vi FROM catalog_tree_drops ORDER BY tree_entity_id, drop_kind"
        ).fetchall():
            drops_by_tree.setdefault(int(r["tree_entity_id"]), []).append(
                (str(r["drop_kind"]), _clean_text(r["drop_name_vi"]))
            )

        for row in con.execute(
            """
            SELECT id, canonical_name, game_item_id, region, source_payload_json
            FROM catalog_entities
            WHERE category='trees'
            ORDER BY canonical_name
            """
        ).fetchall():
            eid = int(row["id"])
            gid = int(row["game_item_id"]) if row["game_item_id"] is not None else None
            region = _clean_text(row["region"])
            group = "tree"
            if row["source_payload_json"]:
                try:
                    tmeta = json.loads(row["source_payload_json"]).get("gameta_tree") or {}
                    region = region or _clean_text(tmeta.get("region"))
                    group = _clean_text(tmeta.get("group") or "tree")
                except Exception:
                    pass
            self.trees.append(
                TreeGuideItem(
                    entity_id=eid,
                    name_vi=_clean_text(row["canonical_name"]),
                    name_en=_clean_text(i18n_en.get(eid, "")),
                    group=group,
                    region=region or "Đảo Sao",
                    drops=tuple(drops_by_tree.get(eid, ())),
                    icon_path=self._icon_path("trees", gid),
                )
            )

        for row in con.execute(
            """
            SELECT id, canonical_name, game_item_id
            FROM catalog_entities
            WHERE category='luca_fruits'
            ORDER BY canonical_name
            """
        ).fetchall():
            eid = int(row["id"])
            gid = int(row["game_item_id"]) if row["game_item_id"] is not None else None
            self.luca_fruits.append(
                LucaFruitItem(
                    entity_id=eid,
                    name_vi=_clean_text(row["canonical_name"]),
                    name_en=_clean_text(i18n_en.get(eid, "")),
                    game_item_id=gid,
                    icon_path=self._icon_path("fruits", gid),
                )
            )

    def _load_creatures(self, con: sqlite3.Connection, i18n_en: dict[int, str]) -> None:
        zones_by_eid: dict[int, list[str]] = {}
        for r in con.execute(
            "SELECT catalog_entity_id, zone_code FROM catalog_entity_availability ORDER BY catalog_entity_id, zone_code"
        ).fetchall():
            eid = int(r["catalog_entity_id"])
            zc = str(r["zone_code"] or "").strip()
            if zc:
                lst = zones_by_eid.setdefault(eid, [])
                if zc not in lst:
                    lst.append(zc)

        rows = con.execute(
            """
            SELECT id, category, canonical_name, game_item_id, habitat, time_reference,
                   weather, season, shadow_size, rarity, sell_value
            FROM catalog_entities
            WHERE category IN ('fish', 'insects', 'shore_creatures')
              AND habitat IS NOT NULL AND habitat != ''
            ORDER BY COALESCE(sell_value, 0) DESC, canonical_name
            """
        ).fetchall()
        for row in rows:
            eid = int(row["id"])
            cat = str(row["category"])
            gid = int(row["game_item_id"]) if row["game_item_id"] is not None else None
            sell_raw = row["sell_value"]
            item = CreatureGuideItem(
                entity_id=eid,
                category=cat,
                name_vi=_clean_text(row["canonical_name"]),
                name_en=_clean_text(i18n_en.get(eid, "")),
                habitat=_clean_text(row["habitat"]),
                time_reference=_clean_text(row["time_reference"]) or "Cả Ngày",
                weather=_clean_text(row["weather"]) or "Thời Tiết Bất Kỳ",
                season=_clean_text(row["season"]) or "Quanh năm",
                shadow_size=_clean_text(row["shadow_size"]),
                rarity=str(row["rarity"] or "q-grey"),
                sell_value=float(sell_raw) if isinstance(sell_raw, (int, float)) else None,
                zones=tuple(zones_by_eid.get(eid, ())),
                icon_path=self._icon_path(cat, gid),
            )
            self.creatures.append(item)
            self.creatures_by_id[eid] = item

    def _load_gameta_wiki_bundle(self) -> None:
        w = self.wiki_data or {}
        self.redeem_steps_vi = tuple(str(s) for s in (w.get("redeem_steps_vi") or ()))
        for row in (w.get("active_codes") or ()):
            self.active_codes.append(
                GiftCodeEntry(
                    code=str(row.get("code") or "").strip().upper(),
                    rewards_vi=_clean_text(row.get("rewards_vi")),
                    expires_vi=_clean_text(row.get("expires_vi")) or "Chưa công bố",
                    added_vi=_clean_text(row.get("added_vi")),
                    is_new=bool(row.get("is_new")),
                    expired=False,
                )
            )
        for row in (w.get("expired_codes") or ()):
            self.expired_codes.append(
                GiftCodeEntry(
                    code=str(row.get("code") or "").strip().upper(),
                    rewards_vi=_clean_text(row.get("rewards_vi")),
                    expires_vi=_clean_text(row.get("expires_vi")),
                    added_vi=_clean_text(row.get("added_vi")),
                    is_new=False,
                    expired=True,
                )
            )
        for row in (w.get("neighbors") or ()):
            icon_id = row.get("icon_id")
            icon_path = self._icon_path("neighbors", int(icon_id)) if isinstance(icon_id, int) else None
            self.neighbors.append(
                NeighborProfile(
                    slug=str(row.get("slug") or ""),
                    name=_clean_text(row.get("name")),
                    nickname=_clean_text(row.get("nickname")),
                    region=_clean_text(row.get("region")),
                    planet=_clean_text(row.get("planet")),
                    birthday=_clean_text(row.get("birthday")),
                    traits=tuple(_clean_text(t) for t in (row.get("traits") or ()) if _clean_text(t)),
                    lv4_unlock=_clean_text(row.get("lv4_unlock")),
                    signature_dish=_clean_text(row.get("signature_dish")),
                    preferred_tag=_clean_text(row.get("preferred_tag")),
                    favorite_items=tuple(_clean_text(f) for f in (row.get("favorite_items") or ()) if _clean_text(f)),
                    role_vi=_clean_text(row.get("role_vi")),
                    icon_path=icon_path,
                )
            )
        for row in (w.get("starsea_zones") or ()):
            zc = str(row.get("zone_code") or "").strip().upper()
            cnt = sum(1 for cr in self.creatures if zc in cr.zones)
            self.starsea_zones.append(
                StarseaZoneGuide(
                    zone_code=zc,
                    name_vi=_clean_text(row.get("name_vi")),
                    encounters=tuple(_clean_text(e) for e in (row.get("encounters") or ()) if _clean_text(e)),
                    islands=tuple(_clean_text(i) for i in (row.get("islands") or ()) if _clean_text(i)),
                    exclusive_creature_count=cnt,
                )
            )
        self.star_drop_tables = list(w.get("star_drop_tables") or ())

    def _load_asia_glossary(self, con: sqlite3.Connection) -> None:
        cat_to_tab = {
            "flowers": "flowers",
            "recipes": "recipes",
            "crops": "crops",
            "trees": "crops",
            "luca_fruits": "crops",
            "fish": "creatures",
            "insects": "creatures",
            "shore_creatures": "creatures",
        }
        entity_cats: dict[int, str] = {
            int(row["id"]): str(row["category"] or "")
            for row in con.execute("SELECT id, category FROM catalog_entities").fetchall()
        }
        names_by_eid: dict[int, dict[str, str]] = {}
        placeholders = ",".join("?" for _ in ASIA_LANG_CODES)
        for row in con.execute(
            f"SELECT entity_id, lang, name FROM entity_i18n WHERE lang IN ({placeholders})",
            ASIA_LANG_CODES,
        ).fetchall():
            eid = int(row["entity_id"])
            lang = str(row["lang"])
            name = _clean_text(row["name"])
            if name:
                names_by_eid.setdefault(eid, {})[lang] = name

        seen_vi: set[str] = set()
        for eid in sorted(names_by_eid):
            nms = names_by_eid[eid]
            if not nms.get("vi") or len(nms) < 2:
                continue
            cat = entity_cats.get(eid, "item")
            seen_vi.add(normalize_search_text(nms["vi"]))
            self.glossary_terms.append(
                GlossaryTermEntry(
                    term_id=f"ent:{eid}",
                    category=cat,
                    names=nms,
                    entity_id=eid,
                    domain_tab=cat_to_tab.get(cat, ""),
                )
            )

        gdata = self.gameta_terms_data or {}
        for nb in (gdata.get("neighbors") or ()):
            nms = {str(k): _clean_text(v) for k, v in (nb.get("names") or {}).items() if _clean_text(v)}
            if nms.get("vi"):
                self.glossary_terms.append(
                    GlossaryTermEntry(
                        term_id=f"nb:{nb.get('slug', '')}",
                        category="neighbors",
                        names=nms,
                        domain_tab="community",
                    )
                )
        for zn in (gdata.get("starsea_zones") or ()):
            nms = {str(k): _clean_text(v) for k, v in (zn.get("names") or {}).items() if _clean_text(v)}
            if nms.get("vi"):
                self.glossary_terms.append(
                    GlossaryTermEntry(
                        term_id=f"zone:{zn.get('zone_code', '')}",
                        category="starsea",
                        names=nms,
                        domain_tab="community",
                    )
                )
        for gt in (gdata.get("game_terms") or ()):
            nms = {str(k): _clean_text(v) for k, v in (gt.get("names") or {}).items() if _clean_text(v)}
            vi_name = nms.get("vi", "")
            if not vi_name or normalize_search_text(vi_name) in seen_vi:
                continue
            seen_vi.add(normalize_search_text(vi_name))
            self.glossary_terms.append(
                GlossaryTermEntry(
                    term_id=f"ui:{gt.get('key', '')}",
                    category=str(gt.get("category") or "ui"),
                    names=nms,
                )
            )

    def _load_asia_slang_bundle(self) -> None:
        sd = self.slang_data or {}
        self.asia_languages = [
            {str(k): str(v) for k, v in row.items()}
            for row in (sd.get("languages") or ())
            if isinstance(row, dict) and row.get("code")
        ]
        for row in (sd.get("slang_entries") or ()):
            if isinstance(row, dict) and row.get("term"):
                self.slang_entries.append(
                    SlangMatch(
                        term=str(row["term"]).strip(),
                        lang=str(row.get("lang") or "en"),
                        meaning_vi=_clean_text(row.get("meaning_vi")),
                        meaning_en=_clean_text(row.get("meaning_en")),
                    )
                )
        for row in (sd.get("quick_phrases") or ()):
            if isinstance(row, dict) and row.get("id") and isinstance(row.get("texts"), dict):
                self.quick_phrases.append(
                    QuickPhraseItem(
                        phrase_id=str(row["id"]),
                        category=_clean_text(row.get("category") or "Khác"),
                        texts={str(k): str(v) for k, v in row["texts"].items() if v},
                    )
                )
        existing_phrase_ids = {qp.phrase_id for qp in self.quick_phrases}
        rag_doc = self.rag_corpus_data or {}
        for row in (rag_doc.get("entries") or ()):
            if not isinstance(row, dict) or not row.get("id") or not isinstance(row.get("texts"), dict):
                continue
            self.rag_entries.append(dict(row))
            pid = str(row["id"])
            if not bool(row.get("has_slot")) and pid not in existing_phrase_ids:
                existing_phrase_ids.add(pid)
                self.quick_phrases.append(
                    QuickPhraseItem(
                        phrase_id=pid,
                        category=_clean_text(row.get("category") or "Giao tiếp"),
                        texts={str(k): str(v) for k, v in row["texts"].items() if v},
                    )
                )


@lru_cache(maxsize=1)
def get_default_repository() -> GuideRepository:
    """Return a lazily-initialized singleton repository bound to bundled read-only data."""
    return GuideRepository()
