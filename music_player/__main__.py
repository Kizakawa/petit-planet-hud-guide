# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""CLI entry point for ``python -m music_player``."""

from __future__ import annotations

import argparse
import sys
import tkinter as tk
from typing import Sequence

from .app import MusicPlayerApp


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="music_player",
        description="Petit Planet Music Auto-Player (Win32 ScanCode SendInput + Notation + MIDI)",
    )
    parser.add_argument("--theme", choices=("dark", "light"), default=None, help="override UI theme")
    parser.add_argument("--no-hotkeys", action="store_true", help="disable F6/F7/Ctrl+F6 global hotkeys")
    parser.add_argument("--dry-run", action="store_true", help="use MockKeySender (never emit real keypresses)")
    parser.add_argument("--smoke-seconds", type=float, default=0.0, help="auto-exit after N seconds (for tests)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    root = tk.Tk()
    app = MusicPlayerApp(
        root,
        theme=args.theme,
        enable_hotkeys=not args.no_hotkeys,
        dry_run=args.dry_run,
    )
    if args.smoke_seconds > 0:
        ms = max(200, int(args.smoke_seconds * 1000))
        root.after(max(80, ms // 4), lambda: app.switch_tab("editor"))
        root.after(max(120, ms // 2), lambda: app.switch_tab("settings"))
        root.after(max(160, (ms * 3) // 4), lambda: app.toggle_mini_mode())
        root.after(ms, app.destroy)
    try:
        root.mainloop()
    finally:
        app.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
