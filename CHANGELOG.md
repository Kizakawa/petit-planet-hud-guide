# Changelog

All notable changes to **PEP HUD** are documented in this file.
Versioning follows [Semantic Versioning 2.0.0](https://semver.org/).

## [1.0.0] - 2026-12-24

### Added
- **Asia Spatial AI Translator (`translator_engine.py`, `screen_text_scanner.py`, `views/spatial_bubbles.py`, `views/translator_view.py`)**:
  - Harvested **429 curated UI/game terms + 16 official neighbor names + 3 Starsea zone labels** across all 8 Asia locales (`vi`, `zh-CN`, `zh-TW`, `ja`, `ko`, `th`, `id`, `en`) from `gameta.gg/petit-planet/` into `guide_data/asia_gameta_terms.json` (merged with 1,979 catalog entities → **2,400+ verified terms**).
  - Created `guide_data/asia_slang_glossary.json` with **150+ Asia gaming/Gen Z abbreviations & slang** and **28 offline Co-op quick phrases × 8 Asia languages**.
  - Added hybrid **Gemini AI Batch + free Google Translate GTX + MyMemory + Offline Glossary** engine with local LRU cache, official term protection, and 2-way **reply composer with automatic back-translation**.
  - Added **`Ctrl+F9`** 1-shot PP-OCRv5 screen text scanner & click-through **side-by-side spatial translation bubbles** (`SpatialBubbleOverlay`) with anti-overlap layout.
  - Added new active gift code `QB6TGE3Q4R4V` (`Mầm Luca ×40`) to `guide_data/gameta_wiki_data.json`.
- **Gameta.gg VI Deep Integration (`guide_overlay/` & `guide_data/gameta_wiki_data.json`)**:
  - **Hair Dye Mixer** (45 combinations × 6 hex shades) inside Flowers tab.
  - **Creatures Tab (`317` species)**: Fish (`139`), Insects (`96`), Shore Creatures (`82`) with live Day/Night `"Đang xuất hiện"` filter, Weather, Starsea Zone, shadow size, sell-value sort, and OCR lookup.
  - **Community Tab**: 16 Neighbors with avatars/birthdays/gifts/reverse search, 16 active Gift Codes (`PEPXMAS1225`, etc.) with 1-click Copy & explicit on-demand Gameta live refresh (`gameta_sync.py`), 3 Starsea zones × 12 islands (`36` islands), and Shooting/Drifting Star drop tables.
- **Read-Only Floating Guide Overlay (`guide_overlay/`)**: Pure-native Tkinter/PIL/Win32 always-on-top guide (`F8` drawer, `F9` click-through pin card, `Ctrl+F8` single-shot screen scan) covering 13-species flower breeding (reverse ancestry + 3×3/4×4 forward sandbox + CIE-Lab grid scanner), 162 recipes (with ingredient reverse-filter & OCR matching), and 17×9 crop mutations / Dream & Chromatic King Fruits / N-P-K compost / 112 trees & 23 Luca fruits — 100% read-only, zero automation.
- **Pure-Native Management Window & Win32 System Tray** (`PEP-HUD.exe`): 3 focused tabs (`Profiles`, `History`, `Settings`), single-instance Win32 mutex guard, Cozy Dark & Light modes, live overlay controls, optional `HKCU` Windows startup toggle, and zero WebView2/Electron overhead.
- **Two Official Portable Windows x64 Editions**:
  - **Latin Edition** (`PEP-HUD-v1.0.0-win64-latin-portable.zip`) for 9 Latin languages (`vi, en, es, id, fr, de, pt, tr, it`).
  - **CJK / Non-Latin Edition** (`PEP-HUD-v1.0.0-win64-cjk-portable.zip`) for 6 Non-Latin languages (`zh-CN, zh-TW, ja, ko, ru, th`) with per-script Apache-2.0 PP-OCRv5 ONNX models (`ch`, `korean`, `eslav`, `th`).
- **100% Portable `./data/` Storage**: Keeps all SQLite histories, profiles, settings, and rotating logs directly inside `./data/` beside `PEP-HUD.exe`, with folder relocation via `pep-hud-bootstrap.json` and safe fallback to `Documents\PEP HUD\data`.
- **15-Language i18n with Automatic English (`en`) Fallback**: Bundled `catalog.sqlite3` with 1,979 Gameta-synced entities × 15 locales, 15 complete `locales/*.json` UI packs, edition-filtered Settings language selector, and zero-fabrication English fallback for the 21 non-Gameta gather items.
- **3-Row Adaptive Read-Only Status Bar & Activity Overlay**: `<1ms` HSV stamina fast-path, fauna (`Fish` / `Shellfish` / `Insects`) + `Purple`/`Gold` tier counters, 10 toggleable Gather categories, 1,774 verified 64×64 offline icons, multi-account UID isolation, and server reset awareness (`Asia`, `America`, `Europe`, `TW/HK/MO`).
- **SemVer 2.0.0 GitHub Releases Auto-Updater**: Read-only HTTPS release check against `LongLeo287/PEP-HUD`, edition-matched asset selection, fail-closed `SHA256SUMS.txt` verification, zip-slip guard, and strict preservation of `./data/`.
- **Brand Identity & Open-Source AGPL-3.0 Compliance**: Original PEP HUD cozy emblem (`pep-hud-logo.png`, multi-resolution `pep-hud.ico`), Windows PE metadata (`1.0.0.0` / `LongLeo`), SIL OFL 1.1 `Be Vietnam Pro` bundled font with read-only local game font auto-detection, verbatim GNU `AGPL-3.0` `LICENSE`, `THIRD_PARTY_NOTICES.md`, and GitHub Actions release workflow.

### Removed
- Removed legacy unused `desktop_launcher` and `web_panel` (HTTP/WebView2/`pywebview`) modules and entry points in favor of the pure-native Management Window and System Tray.
