# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Non-invasive Win32 global hotkeys (F6/F7/Ctrl+F6) for the Music Auto-Player."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading
from typing import Callable


_MOD_CONTROL = 0x0002
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012

_VK_F6 = 0x75
_VK_F7 = 0x76

_HK_PLAY_PAUSE = 0x7201
_HK_STOP = 0x7202
_HK_TOGGLE_WIN = 0x7203

# Carefully chosen to avoid PEP-HUD's F8, F9, Ctrl+F8, Ctrl+F9 bindings.
HOTKEY_PLAY_PAUSE = "F6"
HOTKEY_STOP = "F7"
HOTKEY_TOGGLE_WINDOW = "Ctrl+F6"


class GlobalMusicHotkeyManager:
    """Listens for F6, F7, and Ctrl+F6 without installing any keyboard hook."""

    def __init__(
        self,
        *,
        on_play_pause: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
        on_toggle_window: Callable[[], None] | None = None,
        dispatch: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._actions: dict[int, Callable[[], None] | None] = {
            _HK_PLAY_PAUSE: on_play_pause,
            _HK_STOP: on_stop,
            _HK_TOGGLE_WIN: on_toggle_window,
        }
        self._dispatch = dispatch
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._running = False
        self.registered_hotkeys: list[str] = []

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> bool:
        if sys.platform != "win32":
            return False
        if self._running:
            return True
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="petit-music-hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return self._running

    def stop(self) -> None:
        if not self._running and self._thread is None:
            return
        tid = self._thread_id
        self._running = False
        if sys.platform == "win32" and tid:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.PostThreadMessageW(wintypes.DWORD(tid), _WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = 0

    def _invoke(self, action: Callable[[], None] | None) -> None:
        if action is None:
            return
        if self._dispatch is not None:
            self._dispatch(action)
        else:
            action()

    def _run(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.UnregisterHotKey.restype = wintypes.BOOL
        self._thread_id = int(kernel32.GetCurrentThreadId())

        bindings = (
            (_HK_PLAY_PAUSE, _MOD_NOREPEAT, _VK_F6, HOTKEY_PLAY_PAUSE),
            (_HK_STOP, _MOD_NOREPEAT, _VK_F7, HOTKEY_STOP),
            (_HK_TOGGLE_WIN, _MOD_CONTROL | _MOD_NOREPEAT, _VK_F6, HOTKEY_TOGGLE_WINDOW),
        )
        active_ids: list[int] = []
        self.registered_hotkeys = []
        for hk_id, mods, vk, label in bindings:
            if user32.RegisterHotKey(None, hk_id, mods, vk):
                active_ids.append(hk_id)
                self.registered_hotkeys.append(label)

        self._running = True
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while self._running:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == _WM_HOTKEY:
                    self._invoke(self._actions.get(int(msg.wParam)))
        finally:
            for hk_id in active_ids:
                try:
                    user32.UnregisterHotKey(None, hk_id)
                except Exception:
                    pass
            self._running = False
