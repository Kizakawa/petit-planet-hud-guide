# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure-logic flower breeding planner (reverse ancestry + forward grid simulation)."""

from __future__ import annotations

from collections import defaultdict
from typing import Sequence

from .models import (
    BreedingPathNode,
    FlowerBreedingRule,
    FlowerLayoutPlan,
    FlowerVariant,
    GridCellPrediction,
    GridSimulationResult,
    HairDyeRecipe,
    OffspringChance,
)
from .repository import GuideRepository, normalize_search_text


_ORTHO_DIRS = ((-1, 0), (1, 0), (0, -1), (0, 1))
_DIAG_DIRS = ((-1, -1), (-1, 1), (1, -1), (1, 1))
_ALL_DIRS = _ORTHO_DIRS + _DIAG_DIRS


class FlowerBreedingEngine:
    """Computes optimal breeding layouts and forward spawn predictions."""

    def __init__(self, repo: GuideRepository) -> None:
        self.repo = repo
        mech = repo.rules.get("flower_breeding_mechanics") or {}
        rates = mech.get("per_neighbor_rates_full_water") or {}
        self.rate_new = float(rates.get("new_color", 0.0213))
        self.rate_clone = float(rates.get("clone_parent", 0.0528))
        self.water_mult: dict[int, float] = {
            int(k): float(v)
            for k, v in (mech.get("water_multiplier_by_friends") or {"0": 0.35, "4": 1.0}).items()
        }
        self.layout_meta: dict[str, dict[str, str]] = mech.get("layouts") or {}
        self.mechanics_rules: tuple[str, ...] = tuple(mech.get("rules_vi") or ())

    def list_species(self) -> list[tuple[str, str]]:
        """Return ``(species_key, species_name_vi)`` sorted alphabetically."""
        items = [(k, v) for k, v in self.repo.species_names_vi.items() if self.repo.flowers_by_species.get(k)]
        items.sort(key=lambda pair: pair[1])
        return items

    def list_species_flowers(self, species_key: str, query: str = "") -> list[FlowerVariant]:
        flowers = list(self.repo.flowers_by_species.get(species_key, ()))
        q = normalize_search_text(query)
        if not q:
            return flowers
        return [
            f
            for f in flowers
            if q in normalize_search_text(f.name_vi)
            or q in normalize_search_text(f.name_en)
            or q in normalize_search_text(f.color_label_vi)
        ]

    def get_flower(self, flower_id: int) -> FlowerVariant | None:
        return self.repo.flowers_by_id.get(flower_id)

    def _find_rules_for_pair(self, species_key: str, id_a: int, id_b: int) -> list[FlowerBreedingRule]:
        pair = frozenset((id_a, id_b))
        matched: list[FlowerBreedingRule] = []
        for rule in self.repo.rules_by_species.get(species_key, ()):
            if rule.parent_a_id is not None and rule.parent_b_id is not None:
                if frozenset((rule.parent_a_id, rule.parent_b_id)) == pair:
                    matched.append(rule)
        return matched

    def _build_ancestry(self, flower: FlowerVariant, seen: frozenset[int]) -> BreedingPathNode:
        rules = self.repo.rules_by_child_id.get(flower.entity_id, [])
        if not rules or flower.entity_id in seen:
            return BreedingPathNode(
                flower_name_vi=flower.name_vi,
                flower_id=flower.entity_id,
                rarity_code=flower.rarity_code,
                is_base=not rules,
            )
        rule = rules[0]
        next_seen = seen | {flower.entity_id}
        parent_nodes: list[BreedingPathNode] = []
        for pid, pname in (
            ((rule.parent_a_id, rule.parent_a_name_vi),)
            if rule.is_self_cross
            else ((rule.parent_a_id, rule.parent_a_name_vi), (rule.parent_b_id, rule.parent_b_name_vi))
        ):
            pflower = self.repo.flowers_by_id.get(pid) if pid is not None else None
            if pflower is not None:
                parent_nodes.append(self._build_ancestry(pflower, next_seen))
            else:
                parent_nodes.append(
                    BreedingPathNode(
                        flower_name_vi=pname,
                        flower_id=pid,
                        rarity_code="base",
                        is_base=True,
                    )
                )
        return BreedingPathNode(
            flower_name_vi=flower.name_vi,
            flower_id=flower.entity_id,
            rarity_code=flower.rarity_code,
            is_base=False,
            parents=tuple(parent_nodes),
            rule=rule,
        )

    def _hair_dyes_for_flower(self, flower: FlowerVariant) -> tuple[str, ...]:
        dyes: list[str] = []
        for tag_name, _hex in flower.dye_tags:
            for d in self.repo.hair_dyes_by_color.get(normalize_search_text(tag_name), ()):
                if d not in dyes:
                    dyes.append(d)
        for d in self.repo.hair_dyes_by_color.get(normalize_search_text(flower.color_label_vi), ()):
            if d not in dyes:
                dyes.append(d)
        return tuple(dyes[:6])

    def build_breeding_plan(self, flower_id: int) -> FlowerLayoutPlan | None:
        """Return reverse breeding tree, optimal planting grid, and warnings for ``flower_id``."""
        target = self.repo.flowers_by_id.get(flower_id)
        if target is None:
            return None

        rules = self.repo.rules_by_child_id.get(flower_id, [])
        primary = rules[0] if rules else None
        downstream = tuple(self.repo.rules_by_parent_id.get(flower_id, ()))
        ancestry = self._build_ancestry(target, frozenset())
        dyes = self._hair_dyes_for_flower(target)
        warnings: list[str] = []

        if primary is None:
            grid = (
                (None, None, None, None),
                (None, "A", "A", None),
                (None, "A", "A", None),
                (None, None, None, None),
            )
            return FlowerLayoutPlan(
                target=target,
                layout_kind="base",
                layout_title_vi="Hoa cơ bản (mua hạt hoặc tự nhân bản)",
                layout_note_vi="Đây là màu hoa nền tảng — có thể trồng trực tiếp hoặc xếp cụm 2×2 tưới nước để nhân bản thêm.",
                grid=grid,
                legend={"A": target},
                primary_rule=None,
                ancestry_tree=ancestry,
                downstream_rules=downstream,
                warnings=tuple(warnings),
                hair_dyes=dyes,
            )

        parent_a = self.repo.flowers_by_id.get(primary.parent_a_id) if primary.parent_a_id is not None else None
        parent_b = self.repo.flowers_by_id.get(primary.parent_b_id) if primary.parent_b_id is not None else None
        if parent_a is None:
            parent_a = target
        if parent_b is None:
            parent_b = parent_a

        if primary.is_self_cross or parent_a.entity_id == parent_b.entity_id:
            meta = self.layout_meta.get("self_cross_2x2") or {}
            grid = (
                (None, None, None, None),
                (None, "A", "A", None),
                (None, "A", "A", None),
                (None, None, None, None),
            )
            legend = {"A": parent_a}
            kind = "self_cross_2x2"
            title = meta.get("title_vi", "Tự lai 2×2 (A + A)")
            note = meta.get("description_vi", "Đặt các cây cùng màu kề nhau giữa vùng đất trống.")
        else:
            # Check if A+A or B+B produces unwanted secondary colors.
            self_a_rules = self._find_rules_for_pair(target.species_key, parent_a.entity_id, parent_a.entity_id)
            self_b_rules = self._find_rules_for_pair(target.species_key, parent_b.entity_id, parent_b.entity_id)
            side_outputs = [
                r.child_name_vi
                for r in (*self_a_rules, *self_b_rules)
                if r.child_id != target.entity_id
            ]
            if side_outputs:
                meta = self.layout_meta.get("isolated_pairs") or {}
                grid = (
                    (None, None, None, None),
                    (None, "A", "B", None),
                    (None, None, None, None),
                    (None, "B", "A", None),
                )
                kind = "isolated_pairs"
                title = meta.get("title_vi", "Tách cặp đôi (chống lai tạp màu)")
                note = meta.get("description_vi", "Đặt từng cặp A–B rời nhau để tránh tự lai màu phụ.")
                warnings.append(
                    f"⚠ Chú ý lai tạp: nếu A tự kề A hoặc B tự kề B có thể sinh ra {', '.join(dict.fromkeys(side_outputs))}."
                )
            else:
                meta = self.layout_meta.get("checkerboard_2x2") or {}
                grid = (
                    (None, None, None, None),
                    (None, "A", "B", None),
                    (None, "B", "A", None),
                    (None, None, None, None),
                )
                kind = "checkerboard_2x2"
                title = meta.get("title_vi", "Lưới 2×2 so le (tối ưu số cặp)")
                note = meta.get("description_vi", "Đặt xen kẽ [A, B / B, A] giữa vùng đất trống.")
            legend = {"A": parent_a, "B": parent_b}

        if len(rules) > 1:
            alt = ", ".join(f"{r.parent_a_name_vi} + {r.parent_b_name_vi}" for r in rules[1:])
            warnings.append(f"ℹ Còn cách lai khác: {alt}")

        return FlowerLayoutPlan(
            target=target,
            layout_kind=kind,
            layout_title_vi=title,
            layout_note_vi=note,
            grid=grid,
            legend=legend,
            primary_rule=primary,
            ancestry_tree=ancestry,
            downstream_rules=downstream,
            warnings=tuple(warnings),
            hair_dyes=dyes,
        )

    def simulate_grid(
        self,
        species_key: str,
        grid: Sequence[Sequence[int | None]],
        *,
        allow_diagonal: bool = True,
        friend_waters: int = 4,
    ) -> GridSimulationResult:
        """Forward-predict offspring flowers and daily probabilities for an N×M plot."""
        rows = len(grid)
        cols = len(grid[0]) if rows else 0
        waters = max(0, min(4, int(friend_waters)))
        mult = self.water_mult.get(waters, 1.0)
        p_new_pair = self.rate_new * mult
        p_clone_pair = self.rate_clone * mult
        partner_dirs = _ALL_DIRS if allow_diagonal else _ORTHO_DIRS

        def _in_bounds(r: int, c: int) -> bool:
            return 0 <= r < rows and 0 <= c < cols

        def _spawn_slots(r: int, c: int) -> tuple[list[tuple[int, int]], bool]:
            ortho = [(r + dr, c + dc) for dr, dc in _ORTHO_DIRS if _in_bounds(r + dr, c + dc) and grid[r + dr][c + dc] is None]
            if ortho:
                return ortho, True
            diag = [(r + dr, c + dc) for dr, dc in _DIAG_DIRS if _in_bounds(r + dr, c + dc) and grid[r + dr][c + dc] is None]
            return diag, False

        warnings: list[str] = []
        cross_species_seen = False
        blocked_cells: list[tuple[int, int]] = []
        # Map empty (r,c) -> flower_key -> {"name", "rarity", "is_clone", "fail_prob", "pairs", "id", "ortho"}
        cell_bucket: dict[tuple[int, int], dict[tuple[int | None, bool], dict[str, object]]] = defaultdict(dict)
        cell_is_ortho: dict[tuple[int, int], bool] = {}
        seen_pairs: set[frozenset[tuple[int, int]]] = set()
        agg_fail_prob: dict[tuple[int | None, bool], float] = defaultdict(lambda: 1.0)
        agg_meta: dict[tuple[int | None, bool], dict[str, object]] = {}
        agg_pairs: dict[tuple[int | None, bool], int] = defaultdict(int)

        def _record_outcome(
            target_pos: tuple[int, int],
            fid: int | None,
            fname: str,
            rarity: str,
            is_clone: bool,
            prob: float,
            is_ortho: bool,
        ) -> None:
            key = (fid, is_clone)
            slot = cell_bucket[target_pos].get(key)
            if slot is None:
                slot = {
                    "id": fid,
                    "name": fname,
                    "rarity": rarity,
                    "is_clone": is_clone,
                    "fail_prob": 1.0,
                    "pairs": 0,
                }
                cell_bucket[target_pos][key] = slot
            slot["fail_prob"] = float(slot["fail_prob"]) * max(0.0, 1.0 - prob)
            slot["pairs"] = int(slot["pairs"]) + 1
            if is_ortho:
                cell_is_ortho[target_pos] = True
            agg_fail_prob[key] *= max(0.0, 1.0 - prob)
            agg_meta[key] = {"id": fid, "name": fname, "rarity": rarity, "is_clone": is_clone}
            agg_pairs[key] += 1

        for r in range(rows):
            for c in range(cols):
                fid_a = grid[r][c]
                if fid_a is None:
                    continue
                fl_a = self.repo.flowers_by_id.get(fid_a)
                if fl_a is None:
                    continue
                if fl_a.species_key != species_key:
                    cross_species_seen = True
                    continue

                slots, is_ortho = _spawn_slots(r, c)
                if not slots:
                    blocked_cells.append((r, c))
                    continue

                for dr, dc in partner_dirs:
                    nr, nc = r + dr, c + dc
                    if not _in_bounds(nr, nc):
                        continue
                    fid_b = grid[nr][nc]
                    if fid_b is None:
                        continue
                    fl_b = self.repo.flowers_by_id.get(fid_b)
                    if fl_b is None or fl_b.species_key != species_key:
                        continue
                    pair_key = frozenset(((r, c), (nr, nc)))
                    if pair_key in seen_pairs:
                        continue
                    seen_pairs.add(pair_key)

                    matched_rules = self._find_rules_for_pair(species_key, fid_a, fid_b)
                    # Determine combined valid empty targets around this pair (preferring orthogonal).
                    pair_slots: list[tuple[int, int]] = list(slots)
                    other_slots, other_ortho = _spawn_slots(nr, nc)
                    for pos in other_slots:
                        if pos not in pair_slots:
                            pair_slots.append(pos)
                    pair_is_ortho = is_ortho or other_ortho
                    if not pair_slots:
                        continue
                    split = float(len(pair_slots))

                    if matched_rules:
                        per_rule_new = p_new_pair / len(matched_rules)
                        for rule in matched_rules:
                            ch_fl = self.repo.flowers_by_id.get(rule.child_id) if rule.child_id is not None else None
                            cname = ch_fl.name_vi if ch_fl else rule.child_name_vi
                            crarity = ch_fl.rarity_code if ch_fl else rule.child_rarity
                            for pos in pair_slots:
                                _record_outcome(pos, rule.child_id, cname, crarity, False, per_rule_new / split, pair_is_ortho)

                    # Parent cloning contribution
                    clone_parents = [fl_a] if fid_a == fid_b else [fl_a, fl_b]
                    per_clone = p_clone_pair / len(clone_parents)
                    for pfl in clone_parents:
                        for pos in pair_slots:
                            _record_outcome(pos, pfl.entity_id, pfl.name_vi, pfl.rarity_code, True, per_clone / split, pair_is_ortho)

        empty_predictions: list[GridCellPrediction] = []
        for (er, ec), bucket in sorted(cell_bucket.items()):
            chances = [
                OffspringChance(
                    flower_id=info["id"],  # type: ignore[arg-type]
                    flower_name_vi=str(info["name"]),
                    rarity_code=str(info["rarity"]),
                    is_clone=bool(info["is_clone"]),
                    probability=round(1.0 - float(info["fail_prob"]), 4),
                    source_pairs=int(info["pairs"]),
                )
                for info in bucket.values()
            ]
            chances.sort(key=lambda ch: (1 if ch.is_clone else 0, -ch.probability, ch.flower_name_vi))
            empty_predictions.append(
                GridCellPrediction(
                    row=er,
                    col=ec,
                    chances=tuple(chances),
                    is_orthogonal_to_parent=cell_is_ortho.get((er, ec), False),
                )
            )

        agg_chances = [
            OffspringChance(
                flower_id=agg_meta[key]["id"],  # type: ignore[arg-type]
                flower_name_vi=str(agg_meta[key]["name"]),
                rarity_code=str(agg_meta[key]["rarity"]),
                is_clone=bool(agg_meta[key]["is_clone"]),
                probability=round(1.0 - fail_p, 4),
                source_pairs=agg_pairs[key],
            )
            for key, fail_p in agg_fail_prob.items()
        ]
        agg_chances.sort(key=lambda ch: (1 if ch.is_clone else 0, -ch.probability, ch.flower_name_vi))

        new_outcomes = [c for c in agg_chances if not c.is_clone]
        if cross_species_seen:
            warnings.append("⚠ Có hoa khác loài trên sa bàn — hoa khác loài KHÔNG thể lai với nhau.")
        if blocked_cells:
            coords = ", ".join(f"({r+1},{c+1})" for r, c in blocked_cells[:4])
            warnings.append(f"⚠ {len(blocked_cells)} ô hoa bị vây kín không còn ô trống mọc con: {coords}.")
        if len(new_outcomes) > 1:
            names = ", ".join(c.flower_name_vi for c in new_outcomes)
            warnings.append(f"ℹ Lưới này có thể sinh đồng thời nhiều màu mới: {names}.")
        if not seen_pairs and any(cell is not None for row in grid for cell in row):
            warnings.append("ℹ Hãy đặt ít nhất 2 bông hoa cùng loài cạnh nhau để bắt đầu lai tạo.")

        return GridSimulationResult(
            species_key=species_key,
            rows=rows,
            cols=cols,
            empty_predictions=tuple(empty_predictions),
            aggregate_chances=tuple(agg_chances),
            blocked_cells=tuple(blocked_cells),
            warnings=tuple(warnings),
            active_pair_count=len(seen_pairs),
            friend_waters=waters,
        )

    # ── Hair Dye Mixer (45 combinations × 6 shades from Gameta) ──────────────

    def list_hair_dye_colors(self) -> list[tuple[str, str, tuple[str, ...]]]:
        """Return unique target hair colors as ``(dye_color_vi, dye_hex, shades)``."""
        seen: dict[str, tuple[str, str, tuple[str, ...]]] = {}
        for rec in self.repo.hair_dye_recipes:
            seen.setdefault(rec.dye_color_vi, (rec.dye_color_vi, rec.dye_hex, rec.shades))
        return list(seen.values())

    def list_hair_dye_flower_colors(self) -> list[str]:
        """Return all 10 base flower color categories used in hair dye mixing."""
        colors: set[str] = set()
        for rec in self.repo.hair_dye_recipes:
            colors.add(rec.flower_color_a_vi)
            colors.add(rec.flower_color_b_vi)
        return sorted(colors)

    def find_dyes_by_target(self, dye_color_vi: str) -> list[HairDyeRecipe]:
        norm = normalize_search_text(dye_color_vi)
        return [r for r in self.repo.hair_dye_recipes if normalize_search_text(r.dye_color_vi) == norm]

    def mix_flower_colors_for_dye(self, color_a_vi: str, color_b_vi: str) -> HairDyeRecipe | None:
        pair = frozenset((normalize_search_text(color_a_vi), normalize_search_text(color_b_vi)))
        for rec in self.repo.hair_dye_recipes:
            if frozenset((normalize_search_text(rec.flower_color_a_vi), normalize_search_text(rec.flower_color_b_vi))) == pair:
                return rec
        return None
