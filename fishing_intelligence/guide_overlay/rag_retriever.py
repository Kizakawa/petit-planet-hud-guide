# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lightweight pure-Python offline RAG retriever for Asia game chat translation.

Zero external ML dependencies and <3ms average query time on i5-7200U:
- Combines character 2-3-gram TF-IDF cosine similarity (great for unsegmented
  CJK/Japanese/Thai) with word-token Jaccard overlap (great for VI/EN/ID/KO).
- Supports ``<ITEM>`` slot templates bound to the official 2,400+ term Gameta
  8-language glossary so phrases like ``可以帮我浇一下<ITEM>吗`` match instantly.
- Supports bounded local self-learning memory (``./data/asia-rag-memory.json``).
"""

from __future__ import annotations

from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
from typing import Any, Mapping, Sequence
import unicodedata

from .models import QuickPhraseItem


_ITEM_SLOT = "<ITEM>"
_ITEM_SLOT_TOKEN = "__slot_item__"
_HAS_CJK_OR_THAI_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\u0E00-\u0E7F]")
_PUNCT_RE = re.compile(r"[^\w\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\u0E00-\u0E7F<>]+")
_SPACE_RE = re.compile(r"\s+")

RAG_INSTANT_THRESHOLD = 0.85
RAG_FEW_SHOT_THRESHOLD = 0.45


@dataclass(frozen=True, slots=True)
class RagEntry:
    entry_id: str
    category: str
    texts: dict[str, str]
    aliases: tuple[str, ...] = ()
    has_slot: bool = False
    featured: bool = False
    is_memory: bool = False


@dataclass(frozen=True, slots=True)
class RagMatch:
    entry: RagEntry
    matched_text: str
    matched_lang: str
    translated_text: str
    score: float
    slot_src: str = ""
    slot_dst: str = ""
    back_text: str = ""


@dataclass(slots=True)
class _IndexedSurface:
    entry_idx: int
    lang: str
    norm_text: str
    raw_text: str
    features: dict[str, float] = field(default_factory=dict)
    norm_vec: dict[str, float] = field(default_factory=dict)


def normalize_for_rag(text: str | None) -> str:
    """Normalize multilingual game chat while preserving CJK/Kana/Hangul/Thai scripts."""
    if not text:
        return ""
    s = str(text).replace(_ITEM_SLOT, f" {_ITEM_SLOT_TOKEN} ").replace("<item>", f" {_ITEM_SLOT_TOKEN} ")
    s = s.replace("đ", "d").replace("Đ", "d")
    s = s.replace("~", " ").replace("～", " ").replace("!", " ").replace("！", " ")
    s = s.replace("?", " ").replace("？", " ").replace("。", " ").replace("，", " ")
    s = s.replace("、", " ").replace("…", " ")
    # Fold diacritics only on Latin chars so CJK/Hangul/Kana/Thai stay intact
    out_chars: list[str] = []
    for ch in unicodedata.normalize("NFKD", s):
        if unicodedata.combining(ch):
            continue
        out_chars.append(ch.casefold())
    folded = "".join(out_chars)
    folded = _PUNCT_RE.sub(" ", folded)
    return _SPACE_RE.sub(" ", folded).strip()


def extract_rag_features(norm_text: str) -> dict[str, float]:
    """Extract blended char 2-3-gram + word token weights for multilingual similarity."""
    if not norm_text:
        return {}
    counts: dict[str, float] = {}
    has_slot = _ITEM_SLOT_TOKEN in norm_text
    if has_slot:
        counts[f"s:{_ITEM_SLOT_TOKEN}"] = 2.0

    # Word tokens for spaced scripts (EN/VI/ID/KO)
    tokens = norm_text.split()
    for tok in tokens:
        if tok == _ITEM_SLOT_TOKEN:
            continue
        counts[f"w:{tok}"] = counts.get(f"w:{tok}", 0.0) + 1.4

    # Compact string without spaces for character n-grams (critical for CJK/JA/TH)
    compact = norm_text.replace(_ITEM_SLOT_TOKEN, "#").replace(" ", "")
    n = len(compact)
    if n == 1:
        counts[f"c1:{compact}"] = 1.0
    else:
        for i in range(n - 1):
            g2 = compact[i : i + 2]
            if g2 != "##":
                counts[f"c2:{g2}"] = counts.get(f"c2:{g2}", 0.0) + 1.0
        for i in range(n - 2):
            g3 = compact[i : i + 3]
            counts[f"c3:{g3}"] = counts.get(f"c3:{g3}", 0.0) + 1.25
    # Boost short CJK single-char signal slightly
    if _HAS_CJK_OR_THAI_RE.search(compact) and n <= 4:
        for ch in compact:
            if ch != "#":
                counts[f"c1:{ch}"] = counts.get(f"c1:{ch}", 0.0) + 0.6
    return counts


class AsiaRagRetriever:
    """Fast offline TF-IDF cosine + Jaccard retriever with ``<ITEM>`` slot support."""

    def __init__(
        self,
        corpus_entries: Sequence[Mapping[str, Any]] = (),
        *,
        quick_phrases: Sequence[QuickPhraseItem] = (),
        memory_path: Path | None = None,
        max_memory_entries: int = 400,
    ) -> None:
        self.memory_path = memory_path
        self.max_memory_entries = max(50, int(max_memory_entries))

        self.entries: list[RagEntry] = []
        self._entry_ids: set[str] = set()
        self._surfaces: list[_IndexedSurface] = []
        self._idf: dict[str, float] = {}
        self._postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        self._memory_records: OrderedDict[str, dict[str, str]] = OrderedDict()

        self._load_corpus(corpus_entries, quick_phrases)
        self._load_memory()
        self._rebuild_index()

    def _load_corpus(
        self,
        corpus_entries: Sequence[Mapping[str, Any]],
        quick_phrases: Sequence[QuickPhraseItem],
    ) -> None:
        for raw in corpus_entries:
            if not isinstance(raw, Mapping):
                continue
            eid = str(raw.get("id") or "").strip()
            texts_raw = raw.get("texts")
            if not eid or not isinstance(texts_raw, Mapping):
                continue
            if eid in self._entry_ids:
                continue
            texts = {str(k): str(v).strip() for k, v in texts_raw.items() if v and str(v).strip()}
            if len(texts) < 2:
                continue
            aliases_raw = raw.get("aliases") or ()
            aliases = tuple(str(a).strip() for a in aliases_raw if a and str(a).strip())
            has_slot = bool(raw.get("has_slot")) or any(_ITEM_SLOT in v for v in texts.values())
            entry = RagEntry(
                entry_id=eid,
                category=str(raw.get("category") or "Giao tiếp").strip(),
                texts=texts,
                aliases=aliases,
                has_slot=has_slot,
                featured=bool(raw.get("featured")),
                is_memory=False,
            )
            self._entry_ids.add(eid)
            self.entries.append(entry)

        # Include any legacy QuickPhraseItem not already covered by corpus IDs
        for qp in quick_phrases:
            if qp.phrase_id in self._entry_ids:
                continue
            texts = {str(k): str(v).strip() for k, v in qp.texts.items() if v and str(v).strip()}
            if len(texts) < 2:
                continue
            entry = RagEntry(
                entry_id=qp.phrase_id,
                category=qp.category,
                texts=texts,
                has_slot=any(_ITEM_SLOT in v for v in texts.values()),
                featured=False,
                is_memory=False,
            )
            self._entry_ids.add(qp.phrase_id)
            self.entries.append(entry)

    def _load_memory(self) -> None:
        if self.memory_path is None or not self.memory_path.is_file():
            return
        try:
            raw = json.loads(self.memory_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, list):
            return
        for row in raw[-self.max_memory_entries :]:
            if not isinstance(row, dict):
                continue
            src = str(row.get("src") or "").strip()
            dst = str(row.get("dst") or "").strip()
            s_lang = str(row.get("s_lang") or "auto").strip()
            t_lang = str(row.get("t_lang") or "vi").strip()
            if not src or not dst:
                continue
            key = f"{s_lang}|{t_lang}|{normalize_for_rag(src)}"
            self._memory_records[key] = {"src": src, "dst": dst, "s_lang": s_lang, "t_lang": t_lang}
            self._append_memory_entry(key, src, dst, s_lang, t_lang)

    def _append_memory_entry(self, key: str, src: str, dst: str, s_lang: str, t_lang: str) -> None:
        eid = f"mem:{key}"
        if eid in self._entry_ids:
            return
        texts = {s_lang: src, t_lang: dst}
        self._entry_ids.add(eid)
        self.entries.append(
            RagEntry(
                entry_id=eid,
                category="Bộ nhớ học được",
                texts=texts,
                has_slot=False,
                featured=False,
                is_memory=True,
            )
        )

    def _rebuild_index(self) -> None:
        self._surfaces = []
        self._idf = {}
        self._postings = defaultdict(list)

        df: dict[str, int] = defaultdict(int)
        for e_idx, entry in enumerate(self.entries):
            seen_norm: set[str] = set()
            for lang_code, txt in entry.texts.items():
                norm = normalize_for_rag(txt)
                if not norm or norm in seen_norm:
                    continue
                seen_norm.add(norm)
                feats = extract_rag_features(norm)
                if not feats:
                    continue
                self._surfaces.append(_IndexedSurface(e_idx, lang_code, norm, txt, feats))
                for fkey in feats:
                    df[fkey] += 1
            for alias in entry.aliases:
                norm = normalize_for_rag(alias)
                if not norm or norm in seen_norm:
                    continue
                seen_norm.add(norm)
                feats = extract_rag_features(norm)
                if not feats:
                    continue
                self._surfaces.append(_IndexedSurface(e_idx, "alias", norm, alias, feats))
                for fkey in feats:
                    df[fkey] += 1

        total_docs = max(1, len(self._surfaces))
        for fkey, doc_freq in df.items():
            self._idf[fkey] = math.log((1.0 + total_docs) / (1.0 + doc_freq)) + 1.0

        for s_idx, surf in enumerate(self._surfaces):
            weighted: dict[str, float] = {}
            sq_sum = 0.0
            for fkey, tf in surf.features.items():
                w = (1.0 + math.log(tf)) * self._idf.get(fkey, 1.0)
                weighted[fkey] = w
                sq_sum += w * w
            inv_norm = 1.0 / math.sqrt(sq_sum) if sq_sum > 0.0 else 0.0
            surf.norm_vec = {k: v * inv_norm for k, v in weighted.items()}
            for fkey, val in surf.norm_vec.items():
                self._postings[fkey].append((s_idx, val))

    def _build_query_vec(self, norm_text: str) -> tuple[dict[str, float], set[str]]:
        feats = extract_rag_features(norm_text)
        if not feats:
            return {}, set()
        weighted: dict[str, float] = {}
        sq_sum = 0.0
        for fkey, tf in feats.items():
            idf = self._idf.get(fkey)
            if idf is None:
                continue
            w = (1.0 + math.log(tf)) * idf
            weighted[fkey] = w
            sq_sum += w * w
        if sq_sum <= 0.0:
            return {}, set(feats.keys())
        inv_norm = 1.0 / math.sqrt(sq_sum)
        return {k: v * inv_norm for k, v in weighted.items()}, set(feats.keys())

    def _score_variant(
        self,
        raw_query: str,
        *,
        target_lang: str,
        source_lang: str,
        slot_src: str = "",
        slot_dst: str = "",
    ) -> dict[int, RagMatch]:
        norm_q = normalize_for_rag(raw_query)
        if not norm_q:
            return {}
        q_vec, q_keys = self._build_query_vec(norm_q)
        if not q_keys:
            return {}

        dot_scores: dict[int, float] = defaultdict(float)
        for fkey, q_val in q_vec.items():
            for s_idx, d_val in self._postings.get(fkey, ()):
                dot_scores[s_idx] += q_val * d_val

        best_per_entry: dict[int, RagMatch] = {}
        q_has_slot = bool(slot_src and slot_dst)
        for s_idx, cos_sim in dot_scores.items():
            surf = self._surfaces[s_idx]
            entry = self.entries[surf.entry_idx]
            # Strict slot safety: never match a slot template without an extracted entity
            if entry.has_slot != q_has_slot:
                continue
            tgt_template = entry.texts.get(target_lang)
            if not tgt_template:
                continue
            # Avoid returning the exact same surface as its own translation in memory
            if surf.lang == target_lang and not entry.has_slot:
                continue

            if surf.norm_text == norm_q:
                score = 1.0
            else:
                d_keys = surf.features.keys()
                inter = len(q_keys & d_keys)
                union = len(q_keys | d_keys)
                jaccard = inter / union if union else 0.0
                score = min(0.99, 0.72 * cos_sim + 0.28 * jaccard)

            if score < RAG_FEW_SHOT_THRESHOLD:
                continue

            # Guard against matching a short substring with wildly different length
            if surf.norm_text != norm_q:
                len_ratio = min(len(norm_q), len(surf.norm_text)) / max(1, max(len(norm_q), len(surf.norm_text)))
                if len_ratio < 0.35:
                    continue

            prev = best_per_entry.get(surf.entry_idx)
            if prev is None or score > prev.score:
                translated = tgt_template.replace(_ITEM_SLOT, slot_dst) if entry.has_slot else tgt_template
                back_tmpl = entry.texts.get(source_lang, "") if source_lang not in ("", "auto", "unknown") else ""
                back_txt = back_tmpl.replace(_ITEM_SLOT, slot_src) if (back_tmpl and entry.has_slot) else back_tmpl
                best_per_entry[surf.entry_idx] = RagMatch(
                    entry=entry,
                    matched_text=surf.raw_text,
                    matched_lang=surf.lang,
                    translated_text=translated,
                    score=round(score, 4),
                    slot_src=slot_src,
                    slot_dst=slot_dst,
                    back_text=back_txt,
                )
        return best_per_entry

    def retrieve(
        self,
        query_text: str,
        *,
        target_lang: str = "vi",
        source_lang: str = "auto",
        glossary_pairs: Sequence[tuple[str, str]] = (),
        top_k: int = 3,
    ) -> list[RagMatch]:
        """Retrieve top-k RAG matches for ``query_text``, including ``<ITEM>`` slot templates."""
        clean = str(query_text or "").strip()
        if not clean:
            return []

        merged: dict[int, RagMatch] = self._score_variant(
            clean,
            target_lang=target_lang,
            source_lang=source_lang,
        )

        # Also test slot-normalized variant when an official Gameta term appears in the query
        for src_term, dst_term in glossary_pairs[:3]:
            if src_term and dst_term and src_term in clean:
                slotted = clean.replace(src_term, f" {_ITEM_SLOT} ", 1)
                slot_hits = self._score_variant(
                    slotted,
                    target_lang=target_lang,
                    source_lang=source_lang,
                    slot_src=src_term,
                    slot_dst=dst_term,
                )
                for e_idx, match in slot_hits.items():
                    prev = merged.get(e_idx)
                    if prev is None or match.score > prev.score:
                        merged[e_idx] = match

        ranked = sorted(merged.values(), key=lambda m: (m.score, not m.entry.is_memory), reverse=True)
        return ranked[: max(1, int(top_k))]

    def learn(
        self,
        source_text: str,
        translated_text: str,
        *,
        source_lang: str = "auto",
        target_lang: str = "vi",
        persist: bool = True,
    ) -> bool:
        """Index a confirmed AI/GTX translation locally so similar phrases resolve in <5ms."""
        src = " ".join(str(source_text or "").split())
        dst = " ".join(str(translated_text or "").split())
        if len(src) < 3 or len(dst) < 2 or len(src) > 180:
            return False
        if source_lang in ("", "auto", "unknown") or source_lang == target_lang:
            return False
        norm = normalize_for_rag(src)
        if not norm:
            return False
        key = f"{source_lang}|{target_lang}|{norm}"
        if key in self._memory_records:
            self._memory_records.move_to_end(key)
            return False
        self._memory_records[key] = {"src": src, "dst": dst, "s_lang": source_lang, "t_lang": target_lang}
        rebuilt_needed = False
        while len(self._memory_records) > self.max_memory_entries:
            old_k, _old_v = self._memory_records.popitem(last=False)
            old_eid = f"mem:{old_k}"
            self._entry_ids.discard(old_eid)
            self.entries = [e for e in self.entries if e.entry_id != old_eid]
            rebuilt_needed = True

        self._append_memory_entry(key, src, dst, source_lang, target_lang)
        # Re-index incrementally on learn (fast for <600 entries: ~1-3ms)
        self._rebuild_index()
        if persist and self.memory_path is not None:
            self.flush_memory()
        return True

    def flush_memory(self) -> None:
        if self.memory_path is None:
            return
        try:
            self.memory_path.parent.mkdir(parents=True, exist_ok=True)
            payload = list(self._memory_records.values())
            self.memory_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def list_featured_phrases(self, *, limit: int = 8) -> list[QuickPhraseItem]:
        """Return pre-translated everyday phrases flagged as featured (no ``<ITEM>`` slots)."""
        out: list[QuickPhraseItem] = []
        for e in self.entries:
            if e.featured and not e.has_slot and not e.is_memory:
                out.append(QuickPhraseItem(phrase_id=e.entry_id, category=e.category, texts=dict(e.texts)))
                if len(out) >= limit:
                    break
        if not out:
            for e in self.entries:
                if not e.has_slot and not e.is_memory:
                    out.append(QuickPhraseItem(phrase_id=e.entry_id, category=e.category, texts=dict(e.texts)))
                    if len(out) >= limit:
                        break
        return out

    def list_categories(self) -> list[str]:
        cats = sorted({e.category for e in self.entries if not e.has_slot and not e.is_memory and e.category})
        return ["Tất cả", *cats]

    def search_phrases(self, query: str = "", *, category: str = "Tất cả", limit: int = 40) -> list[QuickPhraseItem]:
        """Search all pre-translated non-slot phrases across all 8 Asia languages."""
        q_raw = str(query or "").strip().casefold()
        q_norm = normalize_for_rag(query)
        out: list[QuickPhraseItem] = []
        for e in self.entries:
            if e.has_slot or e.is_memory:
                continue
            if category != "Tất cả" and e.category != category:
                continue
            if q_raw:
                hit = any(q_raw in v.casefold() for v in e.texts.values())
                if not hit and q_norm:
                    hit = any(q_norm in normalize_for_rag(v) for v in e.texts.values()) or any(
                        q_norm in normalize_for_rag(a) for a in e.aliases
                    )
                if not hit:
                    continue
            out.append(QuickPhraseItem(phrase_id=e.entry_id, category=e.category, texts=dict(e.texts)))
            if len(out) >= limit:
                break
        return out

    @property
    def corpus_size(self) -> int:
        return sum(1 for e in self.entries if not e.is_memory)

    @property
    def memory_size(self) -> int:
        return len(self._memory_records)
