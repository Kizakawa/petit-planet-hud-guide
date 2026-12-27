<div align="center">

<img src="assets/branding/pep-hud-logo.png" alt="PEP HUD" width="140" />

# petit-planet-hud-guide (PEP HUD · Kizakawa Edition)

[Tiếng Việt](README.md) · **English**

Ultra-lightweight **100% read-only** native HUD overlay, **Floating Guide & Sandbox Overlay** (Flowers / Recipes / Special Crops & King Fruits / Creatures / Neighbors, Gift Codes & Starsea / 1-Shot Screen Scan), and session tracker for **Petit Planet** (Windows).

> **Origin & License (AGPL-3.0-or-later):** Extended by **Kizakawa** from [**LongLeo287/PEP-HUD**](https://github.com/LongLeo287/PEP-HUD) (`Copyright (c) 2026 LongLeo`, GNU **AGPL-3.0-or-later** — keeping [`LICENSE`](LICENSE) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) intact).

[![Origin](https://img.shields.io/badge/Fork%20of-LongLeo287%2FPEP--HUD-2f7d57)](https://github.com/LongLeo287/PEP-HUD)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-237483)](https://github.com/Kizakawa/petit-planet-hud-guide)
[![Tests](https://img.shields.io/badge/Unit%20Tests-47%20Passed-4a9f76)](tests/)
[![License](https://img.shields.io/badge/License-AGPL--3.0--or--later-54665e)](LICENSE)

Pure-native Windows companion (zero Electron, zero WebView2) using read-only Windows Graphics Capture (WGC) and offline CPU OCR — automatically tracking catches, insects, shore creatures, gathering, stamina, coins, and per-UID session history across 15 languages, **with a built-in floating Guide & Sandbox Overlay**.

## ✨ New in `petit-planet-hud-guide` (Kizakawa Edition)

- **🌸 Floating Guide & Sandbox Overlay (`fishing_intelligence/guide_overlay/`):**
  - **2-Way Flower Breeding & Sandbox:** 13 species / 49 breeding rules / 87 variants — reverse ancestry tree + `4×4` anti-contamination layouts + interactive `3×3`/`4×4` forward prediction sandbox scaled by friend watering (`0/4 → 4/4`).
  - **🎨 Hair Dye Mixer (45 combos × 6 shades):** Mix any 2 flower colors to preview the resulting hair dye & 6 hex shades at Nimue's Magic Hair Salon, or reverse-lookup flower combos for any target dye.
  - **🍳 Smart Recipe Lookup:** 162 recipes (VI/EN diacritic-insensitive search), cookware & buff filters, **ingredient reverse-filter** (*Ready Now* / *Missing 1*), and OCR dish matching.
  - **🌱 Special Crops, King Fruits & N-P-K Compost:** 17 crop families × 9 variants (`153` total), 5 preset formations (`2×3`, `3×3`, `2×2`) for **Lush → Odd → Dream King (Lv.6) → Chromatic King (Lv.12)**, `4→5` pity rule, speed-fertilizer warnings, **112 trees**, **23 Luca fruits**, and 5 **N-P-K compost** recipes (`50/50`).
  - **🐟 Creatures Encyclopedia (`317` species):** Fish (`139`), Insects (`96`), and Shore Creatures (`82`) synced from [gameta.gg/petit-planet/vi/](https://gameta.gg/petit-planet/vi/) with live Day/Night **"Active Now"** filter, Weather, Starsea Zone (`H83`/`H84`/`T31`), shadow size, and sell-value sorting.
  - **🤝 Community (16 Neighbors · Gift Codes · Starsea & Star Drops):** Neighbor birthdays, signature dishes, favorite gifts (reverse-searchable), **17 active gift codes** (incl. **`QB6TGE3Q4R4V`** & **`PEPXMAS1225`**) with 1-click Copy & explicit on-demand Gameta refresh, **3 Starsea zones × 12 islands = 36 islands**, and Shooting/Drifting Star drop tables.
  - **🌐 Asia Spatial AI Translator (`Ctrl+F9`):** 1-shot local PP-OCRv5 screen text scan across 7 foreign Asia languages (Simplified/Traditional Chinese, Japanese, Korean, Thai, Indonesian, English) rendering **click-through side-by-side translation bubbles** next to each foreign text block; Gen Z/gaming slang decoding (`yyds`, `666`, `xswl`, `互浇`, `草/www`, `ㅋㅋㅋ`, `ㄱㅅ`, `555`, `wkwk`, `mabar`, `tysm`...) powered by **Gemini AI Batch (optional API key)** + **free Google Translate GTX fallback** + **2,400+ official Gameta 8-language terms**; includes **2-way reply composer with back-translation**, **28 offline Co-op quick phrases**, and **8-language term lookup**.
  - **Global Hotkeys & Click-Through Pin Card:** **`F8`** toggle drawer · **`F9`** compact click-through pin card · **`Ctrl+F8`** flower grid / OCR item scan · **`Ctrl+F9`** side-by-side screen translation bubbles toggle.
- **⚡ `Eco` Hardware Profile (`hardware_profile.py`) & Universal ROI (`roi_layout.py`):** Auto-tuned for modest laptops (Intel Core i5-7200U / HD 620 / `1366×768` 16:9 / 16:10 / 21:9), **0% background CPU** when hidden.
- **🚀 1-Click Launchers & 47 Unit Tests:** `Start-PEP-HUD.bat`, `Start-Guide-Overlay.bat`, `PEP-HUD-SelfCheck.bat`, and **47/47 automated tests** in `tests/`.

[Original PEP-HUD Website](https://pep-hud.vercel.app) · [Preview](#preview) · [Features](#features) · [Quick Start](#quick-start) · [Changelog](CHANGELOG.md) · [Support](#support) · [License & DMCA](#license)

</div>

---

## 100% Read-Only Safety Guarantee

PEP HUD is strictly **100% read-only** by design to keep your account safe:

- **NEVER** injects DLLs, **NEVER** hooks processes, and **NEVER** reads or writes game memory.
- **NEVER** modifies Petit Planet game files or assets.
- **NEVER** sends synthetic mouse/keyboard input and **NEVER** automates gameplay.
- Strictly observes visible pixels via **Windows Graphics Capture (WGC)** and runs offline ONNX OCR locally on your CPU.

---

## Download & Editions

Download the **Portable `.zip`** matching your Petit Planet in-game language from [GitHub Releases](https://github.com/LongLeo287/PEP-HUD/releases) (verify integrity with `SHA256SUMS.txt`). Just unzip and run — no installer required.

| Edition | Download Archive | Supported In-Game Languages | Bundled PP-OCRv5 ONNX Models (Apache-2.0) |
| --- | --- | --- | --- |
| **Standard** *(Latin Languages)* | `PEP-HUD-v1.0.0-win64-latin-portable.zip` | **9 languages:** Tiếng Việt · English · Español · Français · Deutsch · Português · Bahasa Indonesia · Türkçe · Italiano | `ch_PP-OCRv5_det_mobile.onnx` + `latin_PP-OCRv5_rec_mobile.onnx` |
| **Extended** *(CJK & Non-Latin)* | `PEP-HUD-v1.0.0-win64-cjk-portable.zip` | **6 languages:** 简体中文 · 繁體中文 · 日本語 · 한국어 · ภาษาไทย · Русский | `ch_PP-OCRv5_det_mobile.onnx` + `ch`, `korean`, `eslav`, `th` recognizers |

> **100% Portable Storage (`./data/`):** All session history, UID profiles, and settings live cleanly inside **`./data/`** right beside `PEP-HUD.exe` (never polluting `%LOCALAPPDATA%`). Updating PEP HUD keeps `./data/` completely intact, and you can relocate it anytime from **Settings → Data Folder**.

---

<a id="preview"></a>

## Visual Preview

*Preview images below are rendered from synthetic demo data using bundled open-source fonts (zero real player UIDs).*

<details open>
<summary>🌙 Full Overlay — Cozy Dark Theme</summary>

![PEP HUD — Full Overlay Cozy Dark](assets/previews/combined-dark.png)

</details>

<details>
<summary>☀️ Full Overlay — Cozy Light Theme</summary>

![PEP HUD — Full Overlay Cozy Light](assets/previews/combined-light.png)

</details>

<details>
<summary>📊 3-Row Adaptive Status Bar</summary>

![PEP HUD — 3-Row Status Bar](assets/previews/status-dark.png)

</details>

<details>
<summary>✨ Gold-Tier Activity Overlay Card</summary>

![PEP HUD — Gold-Tier Activity Card](assets/previews/activity-dark.png)

</details>

---

<a id="features"></a>

## Key Features

- 🪶 **Pure-Native & Lightweight**: Zero Electron, zero WebView2, 0% GPU overhead — click-through alpha-blended overlays with minimal RAM and CPU footprint.
- 📊 **3-Row Adaptive Status Bar**:
  - **Row 1**: Clock, playtime, current stamina & stamina spent today (`<1ms` fast-path), and coins earned.
  - **Row 2**: Fauna counters (**Fish**, **Shellfish**, **Insects**) with separate **Purple** & **Gold** rarity highlights.
  - **Row 3**: **10 toggleable Gather categories** (**Wood**, **Sap**, **Ore**, **Fruit**, **Flower**, **Shell**, **Coral**, **Mushroom**, **Weed**, **Crop**).
- 🎴 **Activity Overlay Card**: Displays verified catches and gathers with habitat, exclusive regions, season, time/weather, tier styling (White / Purple / Gold), and **1,774 offline 64×64 icons**. Foreign or guest-owned banners fail closed and never pollute your counters.
- 🖥️ **3-Tab Management Window & System Tray**: Clean **Profiles**, **History**, and **Settings** tabs, single-instance guard, Cozy Dark & Light modes, and optional Windows startup (`HKCU`, no admin rights needed).
- 🪪 **Multi-Account UID Tracking & `06:00` Server Reset**: Automatically detects your bottom-right UID read-only, isolates history per account, and resets daily stats accurately at **`06:00` server time** (`Asia`, `America`, `Europe`, `TW / HK / MO`).
- 🔄 **1-Click Auto-Updater**: Checks GitHub Releases (SemVer 2.0.0), downloads the matching Standard/Extended edition, enforces mandatory SHA-256 verification before updating, and preserves `./data/`.
- 🌍 **15-Language Support & Bundled Open-Source Fonts**: Offline catalog of **1,979 Gameta-synced entities** across 15 locales (with automatic verified English fallback for the 21 additional gather items lacking non-VI/non-EN translations — zero machine translation). Bundles **Be Vietnam Pro** and **Noto Sans / Noto Sans CJK** (SIL OFL 1.1) — never reads fonts from your game directory.

<details>
<summary>🌐 View full 15-language coverage table</summary>

| Code | Language | Edition | HUD Entity Coverage | Fallback Policy |
| --- | --- | --- | --- | --- |
| `vi` | Tiếng Việt | Standard | 618 / 618 (100%) | Verified complete |
| `en` | English | Standard | 618 / 618 (100%) | Verified complete |
| `es` | Español | Standard | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `id` | Bahasa Indonesia | Standard | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `fr` | Français | Standard | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `de` | Deutsch | Standard | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `pt` | Português | Standard | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `tr` | Türkçe | Standard | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `it` | Italiano | Standard | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `zh-CN` | 简体中文 | Extended | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `zh-TW` | 繁體中文 | Extended | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `ja` | 日本語 | Extended | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `ko` | 한국어 | Extended | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `ru` | Русский | Extended | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |
| `th` | ภาษาไทย | Extended | 597 / 618 (96.6%) | Auto `en` fallback for 21 additional gather items |

</details>

---

<a id="quick-start"></a>

## Quick Start

1. Download `PEP-HUD-v1.0.0-win64-latin-portable.zip` *(or `-cjk-portable.zip`)* from [Releases](https://github.com/LongLeo287/PEP-HUD/releases).
2. Extract to any writable folder (e.g. `D:\Games\PEP-HUD\`).
3. Double-click **`PEP-HUD.exe`** — the Management Window and System Tray icon open immediately.
4. Click **Start Overlay**, pick your language & server if needed, and launch **Petit Planet**.

> Closing the Management Window keeps your running Overlay alive in the System Tray without interrupting your session.

<details>
<summary>⌨️ Optional CLI Flags</summary>

```powershell
.\PEP-HUD.exe --version       # Print version & edition
.\PEP-HUD.exe --self-check    # Verify catalog, OCR models, font, branding & portable ./data/
.\PEP-HUD.exe --minimized     # Start minimized to System Tray
```

</details>

---

<a id="support"></a>

## Support

PEP HUD is **100% free and open-source (`AGPL-3.0`)** — no ads, no paywalled features. If it makes your Petit Planet sessions more enjoyable, consider leaving a [⭐ Star](https://github.com/LongLeo287/PEP-HUD) or offering completely **voluntary** support via the QR codes below:

<div align="center">
  <table>
    <tr>
      <td align="center"><strong>MB Bank (VietQR)</strong><br /><img src="assets/branding/donate-mb-bank-qr.png" alt="MB Bank Support QR" width="220" /></td>
      <td align="center"><strong>MoMo (VietQR)</strong><br /><img src="assets/branding/donate-momo-qr.png" alt="MoMo Support QR" width="220" /></td>
    </tr>
  </table>
</div>

---

## Acknowledgements

- **[Gameta](https://gameta.gg/petit-planet/)**: Primary 15-language community reference and gameplay icons for the offline catalog.
- **[MaaPetit](https://github.com/architect9331/MaaPetit)**: Inspiration for clean player-focused Petit Planet community tooling.
- **[MaaFramework](https://github.com/MaaXYZ/MaaFramework)**: Inspiration from the open-source companion ecosystem.
- **[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)**: Apache-2.0 PP-OCRv5 text recognition models (ONNX packages via [RapidOCR](https://github.com/RapidAI/RapidOCR)).

---

## Contributors

Thanks to everyone who contributes code, bug reports, and feedback to improve PEP HUD!

<a href="https://github.com/LongLeo287/PEP-HUD/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=LongLeo287/PEP-HUD" alt="Contributors" />
</a>

---

## Star History

<a href="https://www.star-history.com/#LongLeo287/PEP-HUD&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=LongLeo287/PEP-HUD&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=LongLeo287/PEP-HUD&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=LongLeo287/PEP-HUD&type=Date" />
  </picture>
</a>

---

## Build from Source (Developers)

Requires **Windows 10/11 (x64)** and **Python 3.11+**:

```powershell
# 1. Provision local venv, dependencies & SHA-256 verified PP-OCRv5 ONNX models
.\setup_ocr.ps1 -IncludeCjk

# 2. Run privacy gate, offline catalog checks & release verification
.\verify_release.ps1

# 3. Build both Portable ZIP editions (Standard & Extended) + SHA256SUMS.txt
.\tools\build_portable.ps1 -Edition latin
.\tools\build_portable.ps1 -Edition cjk
.\tools\build_portable.ps1 -WriteChecksumsOnly
```

---

<a id="license"></a>

## License, Third-Party Notices & DMCA

- **Author:** **LongLeo** ([https://github.com/LongLeo287/PEP-HUD](https://github.com/LongLeo287/PEP-HUD))
- **License:** [GNU Affero General Public License v3.0 or later (`AGPL-3.0-or-later`)](LICENSE)
- **Third-Party Notices:** See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full notices covering bundled libraries, OCR models, and SIL OFL 1.1 fonts.
- **Disclaimer & DMCA:** PEP HUD is an independent, non-commercial fan-made companion project and is **not** affiliated with, endorsed by, or sponsored by HoYoverse / Cognosphere. *Petit Planet* and all associated trademarks and original assets remain the property of their respective owners. Rights holders requesting removal of any referenced community asset may open a [GitHub Issue](https://github.com/LongLeo287/PEP-HUD/issues) for prompt review and takedown.
