# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hybrid AI + Free Asia Translator with Gameta 8-language glossary and Gen Z slang decoding.

Zero network calls happen on import, startup, or unit tests.
"""

from __future__ import annotations

from collections import OrderedDict
import json
from pathlib import Path
import re
from typing import Any, Callable, Sequence
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .models import (
    DetectedTextBlock,
    GlossaryTermEntry,
    QuickPhraseItem,
    SlangMatch,
    TranslatedBubble,
    TranslationResult,
)
from .rag_retriever import (
    RAG_FEW_SHOT_THRESHOLD,
    RAG_INSTANT_THRESHOLD,
    AsiaRagRetriever,
    RagMatch,
)
from .repository import ASIA_LANG_CODES, GuideRepository, normalize_search_text


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_FALLBACK_GEMINI_MODELS: tuple[str, ...] = ("gemini-3-flash-preview", "gemini-flash-lite-latest")
_GEMINI_HOST = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_GTX_URL = "https://translate.googleapis.com/translate_a/single"
_MYMEMORY_URL = "https://api.mymemory.translated.net/get"
_BATCH_SEP = "\n<<<PEP_SEP_9182>>>\n"

_HANGUL_RE = re.compile(r"[\uAC00-\uD7AF\u1100-\u11FF\u3130-\u318F]")
_KANA_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")
_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_HAN_RE = re.compile(r"[\u4E00-\u9FFF]")
_VI_DIACRITICS_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯàáạảãầấậẩẫằắặẳẵèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]",
    re.I,
)
_ID_MARKERS = frozenset({
    "aku", "kamu", "yang", "dan", "nggak", "bisa", "makasih", "banget", "yuk",
    "mabar", "siram", "dong", "lagi", "pulaumu", "pulauku", "gaskeun", "nih",
    "udah", "belum", "bentar", "wkwk", "wkwkwk", "mampir", "aja", "tidak",
})
_EN_MARKERS = frozenset({
    "the", "you", "your", "please", "thanks", "thank", "can", "could", "help",
    "water", "flower", "flowers", "island", "want", "come", "have", "what",
    "how", "hello", "hi", "hey", "nice", "good", "yes", "sorry", "with", "for",
    "tysm", "ty", "pls", "plz", "brb", "omw", "ngl", "tbh", "fr", "idk",
})
_TRAD_ONLY_CHARS = frozenset("謝謝來這說個時為對學開關發體圖國點線網花貓魚鳥龍紅藍綠黃愛快樂買賣讓給問東")
_SIMP_ONLY_CHARS = frozenset("谢谢来这说个时为对学开关发体图国点线网花猫鱼鸟龙红蓝绿黄爱快乐买卖让给问东")

LANG_FLAGS: dict[str, str] = {
    "vi": "🇻🇳",
    "zh-CN": "🇨🇳",
    "zh-TW": "🇹🇼",
    "ja": "🇯🇵",
    "ko": "🇰🇷",
    "th": "🇹🇭",
    "id": "🇮🇩",
    "en": "🇬🇧",
}
LANG_LABELS: dict[str, str] = {
    "vi": "Tiếng Việt",
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "ja": "日本語",
    "ko": "한국어",
    "th": "ภาษาไทย",
    "id": "Bahasa Indonesia",
    "en": "English",
}


def detect_text_language(text: str) -> str:
    """Fast heuristic language detector across the 8 Asia languages."""
    s = str(text or "").strip()
    if not s:
        return "unknown"
    hangul = len(_HANGUL_RE.findall(s))
    kana = len(_KANA_RE.findall(s))
    thai = len(_THAI_RE.findall(s))
    han = len(_HAN_RE.findall(s))

    if hangul >= 1 and hangul >= max(kana, thai):
        return "ko"
    if thai >= 1 and thai >= max(kana, hangul):
        return "th"
    if kana >= 1:
        return "ja"
    if han >= 1:
        trad_hits = sum(1 for ch in s if ch in _TRAD_ONLY_CHARS)
        simp_hits = sum(1 for ch in s if ch in _SIMP_ONLY_CHARS)
        if trad_hits > simp_hits:
            return "zh-TW"
        return "zh-CN"

    if _VI_DIACRITICS_RE.search(s):
        return "vi"

    words = re.findall(r"[a-zA-Z0-9]+", s.casefold())
    if not words:
        return "unknown"
    id_score = sum(1 for w in words if w in _ID_MARKERS)
    en_score = sum(1 for w in words if w in _EN_MARKERS)
    if id_score > en_score and id_score >= 1:
        return "id"
    if en_score >= 1:
        return "en"
    # Short Latin abbreviations/slang default to English when letters exist
    if any(ch.isalpha() for ch in s):
        return "en"
    return "unknown"


def _is_noise_only(text: str) -> bool:
    """Return True for numbers, punctuation, clock times, or 1-char UI badges."""
    s = str(text or "").strip()
    if not s:
        return True
    # Preserve famous numeric gaming slang like 666 / 555 / 88 / 886
    digits = re.sub(r"\s+", "", s)
    if digits in {"666", "6666", "555", "5555", "88", "886"}:
        return False
    if re.fullmatch(r"[\d\s.,:/+\-×%()\[\]{}|•·★☆◆◇!?;~_'\"=<>@#$^&*]+", s):
        return True
    if re.fullmatch(r"(?:lv\.?\s*\d+|\d+\s*[smh]|fps\s*\d+|ping\s*\d+)", s, flags=re.I):
        return True
    alpha_chars = [ch for ch in s if ch.isalpha() or _HAN_RE.match(ch) or _KANA_RE.match(ch) or _HANGUL_RE.match(ch) or _THAI_RE.match(ch)]
    if not alpha_chars:
        return True
    # Single Latin character is usually a hotkey/icon noise
    if len(alpha_chars) == 1 and ord(alpha_chars[0]) < 128:
        return True
    return False


def should_skip_for_target(text: str, target_lang: str) -> bool:
    """Return True if ``text`` should NOT spawn a translation bubble for ``target_lang``."""
    compact = re.sub(r"\s+", "", str(text or ""))
    if compact in {"666", "6666", "88", "886"}:
        return target_lang in ("zh-CN", "zh-TW")
    if compact in {"555", "5555"}:
        return target_lang == "th"
    if _is_noise_only(text):
        return True
    detected = detect_text_language(text)
    if detected == "unknown":
        return True
    tgt = str(target_lang or "vi")
    if detected == tgt:
        return True
    # Don't spam bubbles when target is Simplified Chinese and text is generic Han matching it
    if tgt == "zh-CN" and detected == "zh-TW":
        return False
    return False


class TranslatorSettingsStore:
    """Persists optional Gemini API key & language preferences locally inside ``./data/``."""

    def __init__(self, path: Path | None) -> None:
        self.path = path

    def load(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "gemini_api_key": "",
            "gemini_model": DEFAULT_GEMINI_MODEL,
            "target_lang": "vi",
            "reply_lang": "zh-CN",
            "ocr_preset": "cjk",
            "bubble_auto_hide_s": 0,
            "tone": "cozy",
        }
        if self.path is None or not self.path.is_file():
            return defaults
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults.update(raw)
        except Exception:
            pass
        return defaults

    def save(self, data: dict[str, Any]) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass


class TranslationCache:
    """Bounded LRU disk cache for translated phrases (avoids repeated API/network calls)."""

    def __init__(self, path: Path | None, *, max_entries: int = 1000) -> None:
        self.path = path
        self.max_entries = max(50, int(max_entries))
        self._data: OrderedDict[str, dict[str, str]] = OrderedDict()
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in list(raw.items())[-self.max_entries :]:
                    if isinstance(v, dict) and v.get("translated_text"):
                        self._data[str(k)] = {
                            "translated_text": str(v["translated_text"]),
                            "source_lang": str(v.get("source_lang") or "auto"),
                            "provider": str(v.get("provider") or "cache"),
                            "ai_note": str(v.get("ai_note") or ""),
                        }
        except Exception:
            pass

    @staticmethod
    def _key(text: str, target_lang: str, mode: str) -> str:
        return f"{mode}|{target_lang}|{' '.join(text.split())}"

    def get(self, text: str, target_lang: str, mode: str = "read") -> dict[str, str] | None:
        k = self._key(text, target_lang, mode)
        hit = self._data.get(k)
        if hit is not None:
            self._data.move_to_end(k)
            return dict(hit)
        return None

    def put(self, text: str, target_lang: str, value: dict[str, str], mode: str = "read") -> None:
        k = self._key(text, target_lang, mode)
        self._data[k] = dict(value)
        self._data.move_to_end(k)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)

    def flush(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(dict(self._data), ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def _default_gemini_batch(
    texts: Sequence[str],
    *,
    target_lang: str,
    api_key: str,
    model: str,
    glossary_hints: dict[str, str],
    slang_hints: list[str],
    rag_examples: list[tuple[str, str]] | None = None,
    tone: str = "cozy",
    timeout: float = 12.0,
) -> list[tuple[str, str, str]]:
    """Translate a batch of strings via Gemini REST API in 1 JSON request.

    Returns list of ``(translated_text, detected_lang, optional_slang_note)``.
    """
    target_name = LANG_LABELS.get(target_lang, target_lang)
    tone_desc = "thân thiện, cozy đúng chất game Petit Planet" if tone == "cozy" else "lịch sự, rõ ràng"
    gloss_lines = [f"- {src} => {dst}" for src, dst in list(glossary_hints.items())[:25]]
    slang_lines = slang_hints[:20]
    rag_lines = [f"- {src} => {dst}" for src, dst in (rag_examples or ())[:6]]

    prompt_payload: dict[str, Any] = {
        "task": (
            f"Translate each game chat/UI item into natural {target_name} ({tone_desc}). "
            "Decode gaming abbreviations, Gen Z slang, internet shorthand, and typos accurately "
            "(e.g., yyds, 666, xswl, awsl, 互浇, 草/www, ㅋㅋㅋ, ㄱㅅ, 555, wkwk, mabar, ty, tysm, fr, ngl). "
            "MUST use the exact official Petit Planet game terms from `official_glossary` when present. "
            "Follow the natural cozy phrasing style shown in `rag_few_shot_examples` when relevant. "
            "Respond strictly as a JSON array of objects with keys: "
            '{"t": "<translation>", "lang": "<source ISO code: zh-CN|zh-TW|ja|ko|th|id|en|vi>", "note": "<brief <=45 char slang/abbrev note or empty string>"}.'
        ),
        "official_glossary": gloss_lines,
        "slang_hints": slang_lines,
        "items": list(texts),
    }
    if rag_lines:
        prompt_payload["rag_few_shot_examples"] = rag_lines

    body = json.dumps({
        "contents": [{"parts": [{"text": json.dumps(prompt_payload, ensure_ascii=False)}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }).encode("utf-8")

    last_err: Exception | None = None
    candidates: list[str] = []
    for m in (model or DEFAULT_GEMINI_MODEL, *_FALLBACK_GEMINI_MODELS):
        if m and m not in candidates:
            candidates.append(m)
    for candidate_model in candidates:
        url = _GEMINI_HOST.format(model=candidate_model)
        req = Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(txt)
            if isinstance(parsed, list) and len(parsed) == len(texts):
                out: list[tuple[str, str, str]] = []
                for row in parsed:
                    if isinstance(row, dict):
                        out.append((
                            str(row.get("t") or "").strip(),
                            str(row.get("lang") or "auto").strip(),
                            str(row.get("note") or "").strip()[:60],
                        ))
                    else:
                        out.append((str(row).strip(), "auto", ""))
                return out
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Gemini batch failed: {last_err}")


def _default_google_gtx_translate(text: str, target_lang: str, source_lang: str = "auto", timeout: float = 8.0) -> tuple[str, str]:
    """Free zero-key Google Translate GTX endpoint."""
    params = urlencode({
        "client": "gtx",
        "sl": source_lang or "auto",
        "tl": target_lang,
        "dt": "t",
        "q": text,
    })
    req = Request(f"{_GTX_URL}?{params}", headers={"User-Agent": "Mozilla/5.0 PEP-HUD/1.0.0"})
    with urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    chunks = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else []
    translated = "".join(str(part[0]) for part in chunks if isinstance(part, list) and part and part[0])
    detected = str(data[2]) if isinstance(data, list) and len(data) > 2 and isinstance(data[2], str) else "auto"
    return translated.strip(), detected


def _default_mymemory_translate(text: str, target_lang: str, source_lang: str, timeout: float = 8.0) -> str:
    sl = source_lang if source_lang not in ("", "auto", "unknown") else "en"
    params = urlencode({"q": text, "langpair": f"{sl}|{target_lang}"})
    req = Request(f"{_MYMEMORY_URL}?{params}", headers={"User-Agent": "PEP-HUD/1.0.0"})
    with urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return str((data.get("responseData") or {}).get("translatedText") or "").strip()


class AsiaTranslationEngine:
    """Hybrid AI (Gemini Batch) + Free (Google GTX / MyMemory) + Offline 8-Lang Glossary."""

    def __init__(
        self,
        repo: GuideRepository,
        *,
        settings_path: Path | None = None,
        cache_path: Path | None = None,
        rag_memory_path: Path | None = None,
        enable_rag: bool = True,
        gemini_fn: Callable[..., list[tuple[str, str, str]]] | None = None,
        gtx_fn: Callable[[str, str, str], tuple[str, str]] | None = None,
        mymemory_fn: Callable[[str, str, str], str] | None = None,
    ) -> None:
        self.repo = repo
        self.settings_store = TranslatorSettingsStore(settings_path)
        self.settings: dict[str, Any] = self.settings_store.load()
        self.cache = TranslationCache(cache_path)
        self.enable_rag = bool(enable_rag)
        self.rag = AsiaRagRetriever(
            repo.rag_entries,
            quick_phrases=repo.quick_phrases,
            memory_path=rag_memory_path,
        )
        self._gemini_fn = gemini_fn or _default_gemini_batch
        self._gtx_fn = gtx_fn or _default_google_gtx_translate
        self._mymemory_fn = mymemory_fn or _default_mymemory_translate

        # Index glossary terms for fast O(1)-prefiltered multi-language lookup (longest surface first)
        self._term_pairs: list[tuple[str, GlossaryTermEntry, str]] = []
        self._cjk_term_pairs: list[tuple[str, GlossaryTermEntry]] = []
        self._latin_term_pairs: list[tuple[str, str, str, GlossaryTermEntry]] = []  # (surface_low, first_tok, raw_surface, entry)
        self._term_search_blob: list[tuple[str, GlossaryTermEntry]] = []
        for entry in repo.glossary_terms:
            blob_parts = [normalize_search_text(v) for v in entry.names.values()] + [v.casefold() for v in entry.names.values()]
            self._term_search_blob.append((" ".join(blob_parts), entry))
            for lang_code, val in entry.names.items():
                if len(val) >= 2:
                    self._term_pairs.append((val, entry, lang_code))
                    if lang_code in ("zh-CN", "zh-TW", "ja", "ko", "th"):
                        self._cjk_term_pairs.append((val, entry))
                    elif len(val) >= 4:
                        low_val = val.casefold()
                        toks = re.findall(r"\w+", low_val)
                        if toks:
                            self._latin_term_pairs.append((low_val, toks[0], val, entry))
        # Prefer longer official item names so specific variants match before base words
        self._term_pairs.sort(key=lambda item: len(item[0]), reverse=True)
        self._cjk_term_pairs.sort(key=lambda item: len(item[0]), reverse=True)
        self._latin_term_pairs.sort(key=lambda item: len(item[0]), reverse=True)

        # Sort slang longest first
        self._slang_sorted: list[SlangMatch] = sorted(
            repo.slang_entries,
            key=lambda s: len(s.term),
            reverse=True,
        )

    @property
    def has_gemini_key(self) -> bool:
        return bool(str(self.settings.get("gemini_api_key") or "").strip())

    def update_settings(self, **updates: Any) -> dict[str, Any]:
        self.settings.update(updates)
        self.settings_store.save(self.settings)
        return dict(self.settings)

    def list_languages(self) -> list[dict[str, str]]:
        if self.repo.asia_languages:
            return list(self.repo.asia_languages)
        return [{"code": c, "label": LANG_LABELS.get(c, c), "short": c.upper(), "flag": LANG_FLAGS.get(c, "🌐")} for c in ASIA_LANG_CODES]

    def list_quick_phrase_categories(self) -> list[str]:
        return self.rag.list_categories()

    def list_quick_phrases(self, category: str = "Tất cả") -> list[QuickPhraseItem]:
        return self.rag.search_phrases("", category=category, limit=200)

    def list_featured_phrases(self, *, limit: int = 6) -> list[QuickPhraseItem]:
        return self.rag.list_featured_phrases(limit=limit)

    def search_quick_phrases(self, query: str = "", *, category: str = "Tất cả", limit: int = 40) -> list[QuickPhraseItem]:
        return self.rag.search_phrases(query, category=category, limit=limit)

    def search_glossary(self, query: str = "", *, limit: int = 60) -> list[GlossaryTermEntry]:
        q_raw = str(query or "").strip().casefold()
        q_norm = normalize_search_text(query)
        if not q_raw:
            # Show verified items/neighbors/zones first
            return list(self.repo.glossary_terms[:limit])
        tokens = q_norm.split()
        out: list[GlossaryTermEntry] = []
        for blob, entry in self._term_search_blob:
            matched = False
            if any(q_raw in val.casefold() for val in entry.names.values()):
                matched = True
            elif tokens and all(tok in blob for tok in tokens):
                matched = True
            if matched:
                out.append(entry)
                if len(out) >= limit:
                    break
        return out

    def extract_game_terms(self, text: str, *, max_terms: int = 6) -> list[GlossaryTermEntry]:
        """Find official Petit Planet terms appearing in ``text`` across any Asia script (<3ms)."""
        s = str(text or "")
        if not s:
            return []
        found: list[GlossaryTermEntry] = []
        seen_ids: set[str] = set()

        # Fast path 1: CJK/Thai substring scan only when script characters exist
        if _HAN_RE.search(s) or _KANA_RE.search(s) or _HANGUL_RE.search(s) or _THAI_RE.search(s):
            for surface, entry in self._cjk_term_pairs:
                if entry.term_id in seen_ids:
                    continue
                if surface in s:
                    seen_ids.add(entry.term_id)
                    found.append(entry)
                    if len(found) >= max_terms:
                        return found

        # Fast path 2: Latin terms gated by O(1) token set membership before boundary regex
        low = s.casefold()
        words = set(re.findall(r"\w+", low))
        if words:
            for low_surface, first_tok, _raw_s, entry in self._latin_term_pairs:
                if entry.term_id in seen_ids:
                    continue
                if first_tok not in words or low_surface not in low:
                    continue
                pat = rf"(?<!\w){re.escape(low_surface)}(?!\w)"
                if re.search(pat, low):
                    seen_ids.add(entry.term_id)
                    found.append(entry)
                    if len(found) >= max_terms:
                        return found
        return found

    def extract_slang(self, text: str, *, lang_hint: str | None = None, max_items: int = 5) -> list[SlangMatch]:
        """Detect Gen Z abbreviations and gaming slang in ``text``."""
        s = str(text or "")
        low = s.casefold()
        found: list[SlangMatch] = []
        seen: set[str] = set()
        for entry in self._slang_sorted:
            t_low = entry.term.casefold()
            if t_low in seen:
                continue
            if lang_hint and lang_hint != "unknown" and entry.lang != lang_hint and entry.lang != "en":
                # Still allow numeric slang like 666/555 across chat
                if not entry.term.isdigit():
                    continue
            is_ascii = all(ord(ch) < 128 for ch in entry.term)
            matched = False
            if is_ascii:
                pat = rf"(?<![a-z0-9]){re.escape(t_low)}(?![a-z0-9])"
                if re.search(pat, low):
                    matched = True
            else:
                if entry.term in s:
                    matched = True
            if matched:
                seen.add(t_low)
                found.append(entry)
                if len(found) >= max_items:
                    break
        return found

    def _build_glossary_hint_map(
        self,
        texts: Sequence[str],
        target_lang: str,
    ) -> tuple[dict[str, str], dict[str, GlossaryTermEntry], list[GlossaryTermEntry]]:
        hint_map: dict[str, str] = {}
        entry_map: dict[str, GlossaryTermEntry] = {}
        all_entries: list[GlossaryTermEntry] = []
        seen: set[str] = set()
        for txt in texts:
            for entry in self.extract_game_terms(txt, max_terms=6):
                target_name = entry.names.get(target_lang) or entry.names.get("vi") or entry.names.get("en")
                if not target_name:
                    continue
                if entry.term_id not in seen:
                    seen.add(entry.term_id)
                    all_entries.append(entry)
                for src_val in entry.names.values():
                    if src_val and src_val != target_name and src_val in txt:
                        hint_map[src_val] = target_name
                        entry_map[src_val] = entry
        return hint_map, entry_map, all_entries

    def _protect_terms(self, text: str, hint_map: dict[str, str]) -> tuple[str, dict[str, str]]:
        """Replace known Petit Planet terms with stable placeholders before machine translation."""
        protected = text
        restore: dict[str, str] = {}
        for idx, (src, dst) in enumerate(sorted(hint_map.items(), key=lambda kv: len(kv[0]), reverse=True)):
            if src in protected:
                token = f"__PPT{idx}__"
                protected = protected.replace(src, token)
                restore[token] = dst
        return protected, restore

    @staticmethod
    def _restore_terms(text: str, restore: dict[str, str]) -> str:
        out = text
        for token, dst in restore.items():
            out = re.sub(re.escape(token), dst, out, flags=re.I)
        return out

    def _offline_fallback(
        self,
        text: str,
        source_lang: str,
        target_lang: str,
        matched_terms: Sequence[GlossaryTermEntry],
        slang_hits: Sequence[SlangMatch],
    ) -> str:
        parts: list[str] = []
        for entry in matched_terms:
            tname = entry.names.get(target_lang) or entry.names.get("vi") or entry.names.get("en")
            if tname:
                parts.append(f"[{tname}]")
        for sh in slang_hits:
            mean = sh.meaning_vi if target_lang == "vi" else sh.meaning_en
            if mean:
                parts.append(f"{sh.term}={mean}")
        if parts:
            return " · ".join(parts)
        return text

    def translate_batch(
        self,
        texts: Sequence[str],
        *,
        target_lang: str = "vi",
        source_lang: str = "auto",
        mode: str = "read",
        tone: str | None = None,
    ) -> list[TranslationResult]:
        """Translate multiple texts in 1 batched AI/GTX call with cache + glossary + slang."""
        if not texts:
            return []
        use_tone = str(tone or self.settings.get("tone") or "cozy")
        results: list[TranslationResult | None] = [None] * len(texts)
        misses_idx: list[int] = []
        misses_txt: list[str] = []
        slang_per_idx: list[tuple[SlangMatch, ...]] = []
        terms_per_idx: list[tuple[GlossaryTermEntry, ...]] = []

        for i, raw in enumerate(texts):
            clean = " ".join(str(raw or "").split())
            det = detect_text_language(clean) if source_lang == "auto" else source_lang
            slang_hits = tuple(self.extract_slang(clean, lang_hint=det))
            term_hits = tuple(self.extract_game_terms(clean))
            slang_per_idx.append(slang_hits)
            terms_per_idx.append(term_hits)
            cached = self.cache.get(clean, target_lang, mode=mode)
            if cached is not None:
                results[i] = TranslationResult(
                    source_text=clean,
                    translated_text=cached["translated_text"],
                    source_lang=cached["source_lang"],
                    target_lang=target_lang,
                    provider="cache",
                    slang_notes=slang_hits,
                    matched_terms=term_hits,
                    ai_note=cached.get("ai_note", ""),
                )
            else:
                # Tier 0.5: Offline RAG Fast-Path (<3ms, 0 network calls)
                rag_hit: RagMatch | None = None
                if self.enable_rag and clean:
                    gl_pairs = [
                        (src_val, entry.names.get(target_lang) or entry.names.get("vi") or entry.names.get("en") or "")
                        for entry in term_hits
                        for src_val in entry.names.values()
                        if src_val and src_val in clean and (entry.names.get(target_lang) or entry.names.get("vi") or entry.names.get("en"))
                    ]
                    gl_pairs.sort(key=lambda kv: len(kv[0]), reverse=True)
                    rag_matches = self.rag.retrieve(
                        clean,
                        target_lang=target_lang,
                        source_lang=det,
                        glossary_pairs=gl_pairs,
                        top_k=3,
                    )
                    if rag_matches and rag_matches[0].score >= RAG_INSTANT_THRESHOLD:
                        rag_hit = rag_matches[0]
                if rag_hit is not None:
                    note_txt = f"RAG {int(round(rag_hit.score * 100))}%"
                    results[i] = TranslationResult(
                        source_text=clean,
                        translated_text=rag_hit.translated_text,
                        source_lang=det if rag_hit.matched_lang in ("alias", "auto", "unknown") else rag_hit.matched_lang,
                        target_lang=target_lang,
                        provider="rag-instant",
                        slang_notes=slang_hits,
                        matched_terms=term_hits,
                        back_translation=rag_hit.back_text,
                        ai_note=note_txt,
                    )
                else:
                    misses_idx.append(i)
                    misses_txt.append(clean)

        if not misses_txt:
            return [r for r in results if r is not None]

        hint_map, _entry_map, _all_entries = self._build_glossary_hint_map(misses_txt, target_lang)
        slang_hint_strs = [
            f"{sh.term} = {sh.meaning_vi if target_lang == 'vi' else sh.meaning_en}"
            for i in misses_idx
            for sh in slang_per_idx[i]
        ]

        # Collect top RAG few-shot examples (0.45 <= score < 0.85) for Gemini augmentation
        rag_examples: list[tuple[str, str]] = []
        if self.enable_rag:
            seen_ex: set[str] = set()
            for m_pos, mtxt in zip(misses_idx, misses_txt):
                det_m = detect_text_language(mtxt) if source_lang == "auto" else source_lang
                gl_pairs_m = [
                    (src_val, entry.names.get(target_lang) or entry.names.get("vi") or entry.names.get("en") or "")
                    for entry in terms_per_idx[m_pos]
                    for src_val in entry.names.values()
                    if src_val and src_val in mtxt
                ]
                for rm in self.rag.retrieve(mtxt, target_lang=target_lang, source_lang=det_m, glossary_pairs=gl_pairs_m, top_k=3):
                    if rm.score >= RAG_FEW_SHOT_THRESHOLD and rm.matched_text not in seen_ex:
                        seen_ex.add(rm.matched_text)
                        rag_examples.append((rm.matched_text, rm.translated_text))
                        if len(rag_examples) >= 6:
                            break
                if len(rag_examples) >= 6:
                    break

        # Tier 1: RAG-Augmented Gemini AI Batch (primary when API key is configured)
        api_key = str(self.settings.get("gemini_api_key") or "").strip()
        resolved_batch: list[tuple[str, str, str, str]] | None = None
        if api_key:
            try:
                ai_rows = self._gemini_fn(
                    misses_txt,
                    target_lang=target_lang,
                    api_key=api_key,
                    model=str(self.settings.get("gemini_model") or DEFAULT_GEMINI_MODEL),
                    glossary_hints=hint_map,
                    slang_hints=slang_hint_strs,
                    rag_examples=rag_examples,
                    tone=use_tone,
                )
                if len(ai_rows) == len(misses_txt) and all(r[0] for r in ai_rows):
                    resolved_batch = [(t, lg, "gemini", note) for t, lg, note in ai_rows]
            except Exception:
                resolved_batch = None

        # Tier 2: Free Zero-Key Google Translate GTX (batched in 1 request)
        if resolved_batch is None:
            protected_list: list[str] = []
            restores: list[dict[str, str]] = []
            for mtxt in misses_txt:
                p_txt, rest = self._protect_terms(mtxt, hint_map)
                protected_list.append(p_txt)
                restores.append(rest)
            try:
                joined = _BATCH_SEP.join(protected_list)
                tr_joined, det_lang = self._gtx_fn(joined, target_lang, source_lang or "auto")
                parts = [p.strip() for p in tr_joined.split(_BATCH_SEP.strip())]
                if len(parts) == len(misses_txt):
                    resolved_batch = []
                    for m_i, (mtxt, part, rest) in enumerate(zip(misses_txt, parts, restores)):
                        final_txt = self._restore_terms(part, rest)
                        s_lang = detect_text_language(mtxt) if det_lang in ("", "auto") else det_lang
                        resolved_batch.append((final_txt, s_lang, "google-gtx", ""))
                else:
                    # Single-item fallback if separator altered by GTX
                    resolved_batch = []
                    for mtxt, p_txt, rest in zip(misses_txt, protected_list, restores):
                        one_tr, one_det = self._gtx_fn(p_txt, target_lang, source_lang or "auto")
                        final_txt = self._restore_terms(one_tr, rest)
                        s_lang = detect_text_language(mtxt) if one_det in ("", "auto") else one_det
                        resolved_batch.append((final_txt, s_lang, "google-gtx", ""))
            except Exception:
                resolved_batch = None

        # Tier 3: MyMemory fallback -> Offline Glossary + Slang fallback
        if resolved_batch is None:
            resolved_batch = []
            for m_pos, mtxt in zip(misses_idx, misses_txt):
                det = detect_text_language(mtxt) if source_lang == "auto" else source_lang
                try:
                    p_txt, rest = self._protect_terms(mtxt, hint_map)
                    mm_txt = self._mymemory_fn(p_txt, target_lang, det)
                    if mm_txt:
                        resolved_batch.append((self._restore_terms(mm_txt, rest), det, "mymemory", ""))
                        continue
                except Exception:
                    pass
                off_txt = self._offline_fallback(mtxt, det, target_lang, terms_per_idx[m_pos], slang_per_idx[m_pos])
                resolved_batch.append((off_txt, det, "offline-glossary", ""))

        dirty_cache = False
        dirty_rag = False
        for m_pos, mtxt, (tr_txt, det_lg, provider, ai_note) in zip(misses_idx, misses_txt, resolved_batch):
            res = TranslationResult(
                source_text=mtxt,
                translated_text=tr_txt,
                source_lang=det_lg,
                target_lang=target_lang,
                provider=provider,
                slang_notes=slang_per_idx[m_pos],
                matched_terms=terms_per_idx[m_pos],
                ai_note=ai_note,
            )
            results[m_pos] = res
            if provider in ("gemini", "google-gtx", "mymemory") and tr_txt:
                self.cache.put(
                    mtxt,
                    target_lang,
                    {"translated_text": tr_txt, "source_lang": det_lg, "provider": provider, "ai_note": ai_note},
                    mode=mode,
                )
                dirty_cache = True
                if self.enable_rag and provider in ("gemini", "google-gtx"):
                    eff_src = det_lg if det_lg not in ("", "auto", "unknown") else detect_text_language(mtxt)
                    if self.rag.learn(mtxt, tr_txt, source_lang=eff_src, target_lang=target_lang, persist=False):
                        dirty_rag = True

        if dirty_cache:
            self.cache.flush()
        if dirty_rag:
            self.rag.flush_memory()
        return [r for r in results if r is not None]

    def translate_blocks(
        self,
        blocks: Sequence[DetectedTextBlock],
        *,
        target_lang: str = "vi",
    ) -> list[TranslatedBubble]:
        if not blocks:
            return []
        tr_list = self.translate_batch([b.text for b in blocks], target_lang=target_lang, source_lang="auto", mode="read")
        return [TranslatedBubble(block=blk, result=res) for blk, res in zip(blocks, tr_list)]

    def translate_reply_with_backcheck(
        self,
        text: str,
        *,
        source_lang: str = "vi",
        reply_lang: str = "zh-CN",
        tone: str = "cozy",
    ) -> TranslationResult:
        """Translate user's outgoing message AND back-translate to ``source_lang`` to verify meaning."""
        clean = " ".join(str(text or "").split())
        if not clean:
            return TranslationResult("", "", source_lang, reply_lang, "offline-glossary")
        fwd = self.translate_batch(
            [clean],
            target_lang=reply_lang,
            source_lang=source_lang,
            mode=f"reply-{tone}",
            tone=tone,
        )[0]
        back_txt = fwd.back_translation
        if not back_txt and fwd.translated_text and fwd.provider != "offline-glossary" and reply_lang != source_lang:
            try:
                back = self.translate_batch(
                    [fwd.translated_text],
                    target_lang=source_lang,
                    source_lang=reply_lang,
                    mode="backcheck",
                    tone="polite",
                )[0]
                back_txt = back.translated_text
            except Exception:
                back_txt = ""
        return TranslationResult(
            source_text=fwd.source_text,
            translated_text=fwd.translated_text,
            source_lang=fwd.source_lang,
            target_lang=fwd.target_lang,
            provider=fwd.provider,
            slang_notes=fwd.slang_notes,
            matched_terms=fwd.matched_terms,
            back_translation=back_txt,
            ai_note=fwd.ai_note,
        )
