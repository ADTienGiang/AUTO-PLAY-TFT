from __future__ import annotations

import ctypes
import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from .win32_input import vk_from_name

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12


@dataclass(frozen=True)
class ParsedHotkey:
    raw: str
    main_vk: int
    ctrl: bool = False
    shift: bool = False
    alt: bool = False


def parse_hotkey(spec: str) -> ParsedHotkey | None:
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        return None
    ctrl = shift = alt = False
    main_part = ""
    for p in parts:
        if p in ("ctrl", "control"):
            ctrl = True
        elif p == "shift":
            shift = True
        elif p in ("alt", "menu"):
            alt = True
        else:
            main_part = p
    if not main_part:
        return None
    vk = vk_from_name(main_part)
    if vk is None:
        return None
    return ParsedHotkey(raw=spec.strip().lower(), main_vk=vk, ctrl=ctrl, shift=shift, alt=alt)


def _is_vk_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


class GlobalHotkeyManager(QObject):
    """Non-blocking Win32 global hotkey listener with rising-edge trigger detection."""

    triggered = Signal(str)  # emits action name (e.g. "hotkey_auto", "hotkey_xa", ...)

    def __init__(self, poll_interval_s: float = 0.02) -> None:
        super().__init__()
        self._poll_interval_s = poll_interval_s
        self._lock = threading.Lock()
        self._bindings: dict[str, ParsedHotkey] = {}
        self._prev_down: dict[str, bool] = {}
        self._running = False
        self._thread: threading.Thread | None = None

    def set_bindings(self, action_to_spec: dict[str, str]) -> None:
        parsed: dict[str, ParsedHotkey] = {}
        for action, spec in action_to_spec.items():
            hk = parse_hotkey(spec)
            if hk is not None:
                parsed[action] = hk
        with self._lock:
            self._bindings = parsed
            self._prev_down = {a: False for a in parsed}

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="GlobalHotkeyLoop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

    def _loop(self) -> None:
        while self._running:
            ctrl_down = _is_vk_down(VK_CONTROL)
            shift_down = _is_vk_down(VK_SHIFT)
            alt_down = _is_vk_down(VK_MENU)

            to_emit: list[str] = []
            with self._lock:
                for action, hk in self._bindings.items():
                    mods_ok = (
                        (hk.ctrl == ctrl_down)
                        and (hk.shift == shift_down)
                        and (hk.alt == alt_down)
                    )
                    is_down = mods_ok and _is_vk_down(hk.main_vk)
                    was_down = self._prev_down.get(action, False)
                    self._prev_down[action] = is_down
                    if is_down and not was_down:
                        to_emit.append(action)

            for action in to_emit:
                self.triggered.emit(action)

            time.sleep(self._poll_interval_s)
