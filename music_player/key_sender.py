# PEP HUD — Copyright (c) 2026 Kizakawa (extension of LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""64-bit-safe Win32 SendInput keyboard sender (ScanCode / VirtualKey) & window helpers."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading
import time
from typing import Protocol, Sequence


# Win32 SendInput constants
_INPUT_KEYBOARD = 1
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008
_MAPVK_VK_TO_VSC = 0
_SW_RESTORE = 9

# Pointer-sized unsigned integer (8 bytes on x64, 4 bytes on x86)
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


# Complete US-keyboard VK mapping for game instruments & rebinding
KEY_NAME_TO_VK: dict[str, int] = {
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{chr(c): c for c in range(ord("0"), ord("9") + 1)},
    ";": 0xBA,
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "SHIFT": 0x10,
    "LSHIFT": 0xA0,
    "RSHIFT": 0xA1,
    "CTRL": 0x11,
    "CONTROL": 0x11,
    "LCTRL": 0xA2,
    "RCTRL": 0xA3,
    "ALT": 0x12,
    "LALT": 0xA4,
    "RALT": 0xA5,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "INS": 0x2D,
    "INSERT": 0x2D,
    "DEL": 0x2E,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PGDN": 0x22,
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
}

EXTENDED_KEYS: frozenset[str] = frozenset({
    "LEFT", "UP", "RIGHT", "DOWN",
    "INS", "INSERT", "DEL", "DELETE",
    "HOME", "END", "PGUP", "PGDN",
    "RCTRL", "RALT",
})

# Friendly alias normalization for Tk keysyms / user input
_KEY_ALIASES: dict[str, str] = {
    "SPACEBAR": "SPACE",
    "SEMICOLON": ";",
    "COMMA": ",",
    "PERIOD": ".",
    "SLASH": "/",
    "BACKSLASH": "\\",
    "BRACKETLEFT": "[",
    "BRACKETRIGHT": "]",
    "MINUS": "-",
    "EQUAL": "=",
    "APOSTROPHE": "'",
    "QUOTERIGHT": "'",
    "GRAVE": "`",
    "SHIFT_L": "LSHIFT",
    "SHIFT_R": "RSHIFT",
    "CONTROL_L": "LCTRL",
    "CONTROL_R": "RCTRL",
    "ALT_L": "LALT",
    "ALT_R": "RALT",
    "PRIOR": "PGUP",
    "NEXT": "PGDN",
}


def normalize_key_name(key: str) -> str:
    """Normalize a key label or Tk keysym to a canonical ``KEY_NAME_TO_VK`` key."""
    raw = str(key or "").strip().upper()
    if raw in _KEY_ALIASES:
        return _KEY_ALIASES[raw]
    if raw == " ":
        return "SPACE"
    return raw


def get_vk_code(key: str) -> int:
    norm = normalize_key_name(key)
    return int(KEY_NAME_TO_VK.get(norm, 0))


def get_scan_code(key: str) -> int:
    """Resolve the hardware scan code for ``key`` using ``MapVirtualKeyW``."""
    vk = get_vk_code(key)
    if vk == 0 or sys.platform != "win32":
        return 0
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
        user32.MapVirtualKeyW.restype = wintypes.UINT
        return int(user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC))
    except Exception:
        return 0


class KeySenderProtocol(Protocol):
    def key_down(self, key: str) -> bool: ...
    def key_up(self, key: str) -> bool: ...
    def release_all(self) -> None: ...
    def tap(self, key: str, hold_s: float = 0.08) -> bool: ...
    def set_input_mode(self, mode: str) -> None: ...


class Win32KeySender:
    """Low-latency thread-safe Win32 SendInput keyboard sender."""

    def __init__(self, input_mode: str = "scancode") -> None:
        self._lock = threading.Lock()
        self._pressed: set[str] = set()
        self._input_mode = "vk" if str(input_mode).lower() == "vk" else "scancode"
        self._user32 = None
        if sys.platform == "win32":
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
            user32.SendInput.restype = wintypes.UINT
            user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
            user32.MapVirtualKeyW.restype = wintypes.UINT
            self._user32 = user32

    @property
    def input_mode(self) -> str:
        return self._input_mode

    def set_input_mode(self, mode: str) -> None:
        norm = str(mode or "").strip().lower()
        with self._lock:
            self._input_mode = "vk" if norm == "vk" else "scancode"

    def _send_single(self, key: str, *, is_up: bool) -> bool:
        if self._user32 is None:
            return False
        norm = normalize_key_name(key)
        vk = KEY_NAME_TO_VK.get(norm, 0)
        if vk == 0:
            return False
        scan = int(self._user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC))
        ext_flag = _KEYEVENTF_EXTENDEDKEY if norm in EXTENDED_KEYS else 0
        up_flag = _KEYEVENTF_KEYUP if is_up else 0

        if self._input_mode == "scancode" and scan > 0:
            ki = KEYBDINPUT(
                wVk=0,
                wScan=scan,
                dwFlags=_KEYEVENTF_SCANCODE | ext_flag | up_flag,
                time=0,
                dwExtraInfo=0,
            )
        else:
            ki = KEYBDINPUT(
                wVk=vk,
                wScan=scan,
                dwFlags=ext_flag | up_flag,
                time=0,
                dwExtraInfo=0,
            )

        inp = INPUT(type=_INPUT_KEYBOARD, ki=ki)
        sent = int(self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)))
        return sent == 1

    def key_down(self, key: str) -> bool:
        norm = normalize_key_name(key)
        if not norm:
            return False
        with self._lock:
            ok = self._send_single(norm, is_up=False)
            if ok:
                self._pressed.add(norm)
            return ok

    def key_up(self, key: str) -> bool:
        norm = normalize_key_name(key)
        if not norm:
            return False
        with self._lock:
            ok = self._send_single(norm, is_up=True)
            self._pressed.discard(norm)
            return ok

    def release_all(self) -> None:
        with self._lock:
            to_release = list(self._pressed)
            self._pressed.clear()
            for key in to_release:
                try:
                    self._send_single(key, is_up=True)
                except Exception:
                    pass

    def tap(self, key: str, hold_s: float = 0.08) -> bool:
        ok = self.key_down(key)
        if ok:
            try:
                time.sleep(max(0.02, float(hold_s)))
            finally:
                self.key_up(key)
        return ok


class MockKeySender:
    """In-memory fake key sender for unit tests and dry-run previews."""

    def __init__(self, input_mode: str = "scancode") -> None:
        self._lock = threading.Lock()
        self.input_mode = input_mode
        self.events: list[tuple[float, str, str]] = []
        self.pressed: set[str] = set()

    def set_input_mode(self, mode: str) -> None:
        with self._lock:
            self.input_mode = "vk" if str(mode).lower() == "vk" else "scancode"

    def key_down(self, key: str) -> bool:
        norm = normalize_key_name(key)
        if not norm:
            return False
        with self._lock:
            self.events.append((time.perf_counter(), "down", norm))
            self.pressed.add(norm)
            return True

    def key_up(self, key: str) -> bool:
        norm = normalize_key_name(key)
        if not norm:
            return False
        with self._lock:
            self.events.append((time.perf_counter(), "up", norm))
            self.pressed.discard(norm)
            return True

    def release_all(self) -> None:
        with self._lock:
            now = time.perf_counter()
            for key in sorted(self.pressed):
                self.events.append((now, "up", key))
            self.pressed.clear()

    def tap(self, key: str, hold_s: float = 0.08) -> bool:
        self.key_down(key)
        time.sleep(max(0.0, min(0.05, float(hold_s))))
        self.key_up(key)
        return True

    def clear(self) -> None:
        with self._lock:
            self.events.clear()
            self.pressed.clear()


def is_process_elevated() -> bool:
    """Return True if the current Windows process is running as Administrator."""
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin() != 0)
    except Exception:
        return False


def relaunch_as_admin(args: Sequence[str] | None = None) -> bool:
    """Request UAC elevation to relaunch this music player process."""
    if sys.platform != "win32":
        return False
    try:
        exe = sys.executable
        cli = list(args) if args is not None else ["-X", "utf8", "-m", "music_player"]
        params = " ".join(f'"{a}"' if " " in a else a for a in cli)
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return int(ret) > 32
    except Exception:
        return False


def get_foreground_window_info() -> tuple[int, str]:
    """Return ``(hwnd, title)`` of the current foreground window."""
    if sys.platform != "win32":
        return (0, "")
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.argtypes = ()
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user32.GetWindowTextW.restype = ctypes.c_int

        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return (0, "")
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return (int(hwnd), "")
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return (int(hwnd), buf.value.strip())
    except Exception:
        return (0, "")


def list_visible_windows(exclude_hwnds: set[int] | None = None) -> list[tuple[int, str]]:
    """Enumerate visible top-level windows with non-empty titles."""
    if sys.platform != "win32":
        return []
    excluded = exclude_hwnds or set()
    results: list[tuple[int, str]] = []
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = (enum_proc_t, wintypes.LPARAM)
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = (wintypes.HWND,)
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user32.GetWindowTextW.restype = ctypes.c_int

        @enum_proc_t
        def _callback(hwnd: int, _lparam: int) -> bool:
            h_int = int(hwnd)
            if h_int in excluded or not user32.IsWindowVisible(hwnd):
                return True
            length = int(user32.GetWindowTextLengthW(hwnd))
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title and title not in ("Program Manager", "Default IME", "MSCTFIME UI"):
                results.append((h_int, title))
            return True

        user32.EnumWindows(_callback, 0)
    except Exception:
        return []
    results.sort(key=lambda item: (0 if "petit" in item[1].casefold() else 1, item[1].casefold()))
    return results


def focus_window(hwnd: int) -> bool:
    """Bring ``hwnd`` to the foreground (best-effort, non-crashing)."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsWindow.argtypes = (wintypes.HWND,)
        user32.IsWindow.restype = wintypes.BOOL
        user32.IsIconic.argtypes = (wintypes.HWND,)
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.ShowWindow.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        user32.SetForegroundWindow.restype = wintypes.BOOL

        h_obj = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h_obj):
            return False
        if user32.IsIconic(h_obj):
            user32.ShowWindow(h_obj, _SW_RESTORE)
        return bool(user32.SetForegroundWindow(h_obj))
    except Exception:
        return False


class HighResTimerGuard:
    """Requests 1ms Windows multimedia timer resolution while active."""

    def __init__(self, period_ms: int = 1) -> None:
        self._period_ms = max(1, int(period_ms))
        self._active = False
        self._winmm = None

    def __enter__(self) -> "HighResTimerGuard":
        if sys.platform == "win32":
            try:
                winmm = ctypes.WinDLL("winmm")
                winmm.timeBeginPeriod.argtypes = (wintypes.UINT,)
                winmm.timeBeginPeriod.restype = wintypes.UINT
                winmm.timeEndPeriod.argtypes = (wintypes.UINT,)
                winmm.timeEndPeriod.restype = wintypes.UINT
                if int(winmm.timeBeginPeriod(self._period_ms)) == 0:
                    self._winmm = winmm
                    self._active = True
            except Exception:
                pass
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        if self._active and self._winmm is not None:
            try:
                self._winmm.timeEndPeriod(self._period_ms)
            except Exception:
                pass
            self._active = False
