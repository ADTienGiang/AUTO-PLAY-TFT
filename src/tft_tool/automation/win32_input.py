from __future__ import annotations

import ctypes
import random
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

MAPVK_VK_TO_VSC = 0

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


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
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.GetSystemMetrics.restype = ctypes.c_int


VK_MAP: dict[str, int] = {
    **{chr(c): c for c in range(ord("a"), ord("z") + 1)},
    **{str(d): ord(str(d)) for d in range(10)},
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    "space": 0x20,
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
}
# Uppercase ASCII maps to exact Win32 VK codes (0x41..0x5A)
for _c in range(ord("a"), ord("z") + 1):
    VK_MAP[chr(_c)] = _c - 32


def vk_from_name(key_name: str) -> int | None:
    k = key_name.strip().lower()
    return VK_MAP.get(k)


class Win32Input:
    """Low-level Win32 SendInput wrapper using hardware scan codes and virtual-desktop coords."""

    def __init__(self, jitter_px: int = 2) -> None:
        self.jitter_px = max(0, int(jitter_px))
        self._left_down = False

    @staticmethod
    def get_foreground_title() -> str:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def is_game_focused(self, keywords: list[str]) -> bool:
        if not keywords:
            return True
        title = self.get_foreground_title().lower()
        if not title:
            return False
        return any(kw.lower() in title for kw in keywords)

    @staticmethod
    def get_cursor_pos() -> tuple[int, int]:
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
        return 0, 0

    @staticmethod
    def _to_absolute(x: int, y: int) -> tuple[int, int]:
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = max(1, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        vh = max(1, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        ax = int(round((x - vx) * 65535.0 / max(1, vw - 1)))
        ay = int(round((y - vy) * 65535.0 / max(1, vh - 1)))
        return max(0, min(65535, ax)), max(0, min(65535, ay))

    @staticmethod
    def _send_mouse(dx: int, dy: int, flags: int) -> None:
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0),
        )
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def move_to(self, x: int, y: int) -> None:
        ax, ay = self._to_absolute(x, y)
        self._send_mouse(ax, ay, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)

    def left_click(self, x: int, y: int, hold_ms: int = 24, restore_cursor: bool = False) -> None:
        orig = self.get_cursor_pos() if restore_cursor else None
        jx = random.randint(-self.jitter_px, self.jitter_px) if self.jitter_px else 0
        jy = random.randint(-self.jitter_px, self.jitter_px) if self.jitter_px else 0
        self.move_to(x + jx, y + jy)
        time.sleep(0.012)
        self._left_down = True
        self._send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
        time.sleep(max(0.01, hold_ms / 1000.0))
        self._send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
        self._left_down = False
        if orig is not None:
            time.sleep(0.01)
            self.move_to(orig[0], orig[1])

    def drag(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        steps: int = 8,
        duration_ms: int = 130,
    ) -> None:
        self.move_to(x1, y1)
        time.sleep(0.025)
        self._left_down = True
        self._send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.035)
        step_sleep = max(0.006, (duration_ms / 1000.0) / max(1, steps))
        for i in range(1, steps + 1):
            t = i / float(steps)
            cx = round(x1 + (x2 - x1) * t)
            cy = round(y1 + (y2 - y1) * t)
            self.move_to(cx, cy)
            time.sleep(step_sleep)
        time.sleep(0.03)
        self._send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
        self._left_down = False

    def press_key(self, key_name: str, hold_ms: int = 28) -> bool:
        vk = vk_from_name(key_name)
        if vk is None:
            return False
        sc = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
        flags_down = KEYEVENTF_SCANCODE if sc else 0
        flags_up = (KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP) if sc else KEYEVENTF_KEYUP
        down = INPUT(
            type=INPUT_KEYBOARD,
            ki=KEYBDINPUT(wVk=0 if sc else vk, wScan=sc, dwFlags=flags_down, time=0, dwExtraInfo=0),
        )
        up = INPUT(
            type=INPUT_KEYBOARD,
            ki=KEYBDINPUT(wVk=0 if sc else vk, wScan=sc, dwFlags=flags_up, time=0, dwExtraInfo=0),
        )
        user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
        time.sleep(max(0.012, hold_ms / 1000.0))
        user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))
        return True

    def release_all(self) -> None:
        if self._left_down:
            self._send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
            self._left_down = False
