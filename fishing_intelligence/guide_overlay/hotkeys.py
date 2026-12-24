# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Non-invasive Win32 global hotkeys (RegisterHotKey) for the Guide Overlay."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys
import threading
from typing import Callable


_LOG = logging.getLogger(__name__)

_MOD_ALT = 0x0001
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012

_HK_TOGGLE_DRAWER = 0x7101
_HK_TOGGLE_PIN = 0x7102
_HK_TRIGGER_SCAN = 0x7103


class GlobalHotkeyManager:
    """Listens for Alt+G, Alt+P, and Alt+S without hooking keyboard input."""

    def __init__(
        self,
        *,
        on_toggle_drawer: Callable[[], None] | None = None,
        on_toggle_pin: Callable[[], None] | None = None,
        on_trigger_scan: Callable[[], None] | None = None,
        dispatch: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._actions: dict[int, Callable[[], None] | None] = {
            _HK_TOGGLE_DRAWER: on_toggle_drawer,
            _HK_TOGGLE_PIN: on_toggle_pin,
            _HK_TRIGGER_SCAN: on_trigger_scan,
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
        self._thread = threading.Thread(target=self._run, name="pep-hud-guide-hotkeys", daemon=True)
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
        self._thread_id = int(kernel32.GetCurrentThreadId())

        bindings = (
            (_HK_TOGGLE_DRAWER, ord("G"), "Alt+G"),
            (_HK_TOGGLE_PIN, ord("P"), "Alt+P"),
            (_HK_TRIGGER_SCAN, ord("S"), "Alt+S"),
        )
        active_ids: list[int] = []
        self.registered_hotkeys = []
        for hk_id, vk, label in bindings:
            if user32.RegisterHotKey(None, hk_id, _MOD_ALT | _MOD_NOREPEAT, vk):
                active_ids.append(hk_id)
                self.registered_hotkeys.append(label)
            else:
                _LOG.debug("Guide hotkey %s already in use or unavailable", label)

        self._running = True
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while self._running:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == _WM_HOTKEY:
                    action = self._actions.get(int(msg.wParam))
                    self._invoke(action)
        finally:
            for hk_id in active_ids:
                try:
                    user32.UnregisterHotKey(None, hk_id)
                except Exception:
                    pass
            self._running = False
