"""macOS native keyboard and pixel-smooth scroll output via Quartz CGEvent."""

from __future__ import annotations

import math
import time

import Quartz

# Standard macOS ANSI virtual keycodes (HIToolbox/Events.h).
KEYCODES: dict[str, int] = {
    "a": 0,
    "s": 1,
    "d": 2,
    "f": 3,
    "h": 4,
    "g": 5,
    "z": 6,
    "x": 7,
    "c": 8,
    "v": 9,
    "b": 11,
    "q": 12,
    "w": 13,
    "e": 14,
    "r": 15,
    "y": 16,
    "t": 17,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "9": 25,
    "7": 26,
    "8": 28,
    "0": 29,
    "]": 30,
    "o": 31,
    "u": 32,
    "[": 33,
    "i": 34,
    "p": 35,
    "return": 36,
    "enter": 36,
    "l": 37,
    "j": 38,
    "k": 40,
    "n": 45,
    "m": 46,
    "tab": 48,
    "space": 49,
    "delete": 51,
    "backspace": 51,
    "escape": 53,
    "esc": 53,
    "home": 115,
    "page_up": 116,
    "end": 119,
    "page_down": 121,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
}

MODIFIER_FLAGS: dict[str, int] = {
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "command": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "ctrl": Quartz.kCGEventFlagMaskControl,
    "control": Quartz.kCGEventFlagMaskControl,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "opt": Quartz.kCGEventFlagMaskAlternate,
    "option": Quartz.kCGEventFlagMaskAlternate,
}

MOUSE_BUTTON_EVENTS: dict[str, tuple[int, int, int]] = {
    "mouse_left": (
        Quartz.kCGEventLeftMouseDown,
        Quartz.kCGEventLeftMouseUp,
        Quartz.kCGMouseButtonLeft,
    ),
    "mouse_right": (
        Quartz.kCGEventRightMouseDown,
        Quartz.kCGEventRightMouseUp,
        Quartz.kCGMouseButtonRight,
    ),
}


def is_mouse_action(action: str) -> bool:
    return action.strip().lower() in MOUSE_BUTTON_EVENTS


def has_post_event_access() -> bool:
    """Return True if this process is allowed to post synthetic CGEvents."""
    return bool(Quartz.CGPreflightPostEventAccess())


def parse_shortcut(shortcut: str) -> tuple[int, int]:
    """Parse a shortcut like 'cmd+shift+[' into (keycode, modifier_flags)."""
    parts = [part.strip().lower() for part in shortcut.split("+") if part.strip()]
    if not parts:
        raise ValueError(f"Empty shortcut: {shortcut!r}")

    key_name = parts[-1]
    if key_name not in KEYCODES:
        raise ValueError(f"Unknown key {key_name!r} in shortcut {shortcut!r}")

    flags = 0
    for modifier in parts[:-1]:
        if modifier not in MODIFIER_FLAGS:
            raise ValueError(f"Unknown modifier {modifier!r} in shortcut {shortcut!r}")
        flags |= MODIFIER_FLAGS[modifier]

    return KEYCODES[key_name], flags


KEYCODE_TAB = 48
KEYCODE_ESCAPE = 53
KEYCODE_COMMAND = 55

_EVENT_SOURCE = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
DOUBLE_CLICK_INTERVAL = 0.45
DOUBLE_CLICK_MAX_DISTANCE = 6.0
MAX_CLICK_COUNT = 3
_last_click_action: str | None = None
_last_click_time: float = 0.0
_last_click_pos: tuple[float, float] = (0.0, 0.0)
_active_click_count: dict[str, int] = {}


def _private_event_source():
    """Return an isolated event source so modifier flags do not leak across events."""
    return _EVENT_SOURCE


def send_shortcut(shortcut: str) -> None:
    """Post a key-down and key-up CGEvent for the given shortcut string."""
    keycode, flags = parse_shortcut(shortcut)
    source = _private_event_source()
    key_down = Quartz.CGEventCreateKeyboardEvent(source, keycode, True)
    key_up = Quartz.CGEventCreateKeyboardEvent(source, keycode, False)
    Quartz.CGEventSetFlags(key_down, flags)
    Quartz.CGEventSetFlags(key_up, 0)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_down)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_up)


def send_smooth_scroll(delta_y: int, delta_x: int = 0) -> None:
    """Post a pixel-level smooth scroll CGEvent."""
    if delta_y == 0 and delta_x == 0:
        return
    event = Quartz.CGEventCreateScrollWheelEvent(
        _private_event_source(),
        Quartz.kCGScrollEventUnitPixel,
        2,
        int(delta_y),
        int(delta_x),
    )
    Quartz.CGEventSetFlags(event, 0)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def _current_mouse_location() -> tuple[float, float]:
    loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return float(loc.x), float(loc.y)


def _clamp_to_displays(x: float, y: float) -> tuple[float, float]:
    err, displays, count = Quartz.CGGetActiveDisplayList(16, None, None)
    if err != 0 or count == 0:
        return x, y
    bounds = [Quartz.CGDisplayBounds(display_id) for display_id in displays[:count]]
    min_x = min(rect.origin.x for rect in bounds)
    min_y = min(rect.origin.y for rect in bounds)
    max_x = max(rect.origin.x + rect.size.width - 1.0 for rect in bounds)
    max_y = max(rect.origin.y + rect.size.height - 1.0 for rect in bounds)
    return max(min_x, min(max_x, x)), max(min_y, min(max_y, y))


def move_mouse_by(delta_x: float, delta_y: float, left_button_held: bool = False) -> bool:
    """Move the macOS cursor relative to its current position.

    Returns True when the movement was clamped by a display boundary.
    """
    if delta_x == 0.0 and delta_y == 0.0:
        return False
    cur_x, cur_y = _current_mouse_location()
    target_x = cur_x + delta_x
    target_y = cur_y + delta_y
    next_x, next_y = _clamp_to_displays(target_x, target_y)
    hit_edge = (next_x != target_x) or (next_y != target_y)
    event_type = (
        Quartz.kCGEventLeftMouseDragged if left_button_held else Quartz.kCGEventMouseMoved
    )
    event = Quartz.CGEventCreateMouseEvent(
        _private_event_source(),
        event_type,
        (next_x, next_y),
        Quartz.kCGMouseButtonLeft,
    )
    Quartz.CGEventSetFlags(event, 0)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    return hit_edge


def set_mouse_button(action: str, pressed: bool) -> None:
    """Post a mouse-down or mouse-up CGEvent with native multi-click state."""
    global _last_click_action, _last_click_time, _last_click_pos
    normalized = action.strip().lower()
    down_type, up_type, button_code = MOUSE_BUTTON_EVENTS[normalized]
    event_type = down_type if pressed else up_type
    cur_x, cur_y = _current_mouse_location()

    if pressed:
        now = time.monotonic()
        dist = math.hypot(cur_x - _last_click_pos[0], cur_y - _last_click_pos[1])
        prev_count = _active_click_count.get(normalized, 0)
        if (
            _last_click_action == normalized
            and (now - _last_click_time) <= DOUBLE_CLICK_INTERVAL
            and dist <= DOUBLE_CLICK_MAX_DISTANCE
            and prev_count < MAX_CLICK_COUNT
        ):
            click_count = prev_count + 1
        else:
            click_count = 1
        _last_click_action = normalized
        _last_click_time = now
        _last_click_pos = (cur_x, cur_y)
        _active_click_count[normalized] = click_count
    else:
        click_count = _active_click_count.get(normalized, 1)

    event = Quartz.CGEventCreateMouseEvent(
        _private_event_source(), event_type, (cur_x, cur_y), button_code
    )
    Quartz.CGEventSetIntegerValueField(
        event, Quartz.kCGMouseEventClickState, click_count
    )
    Quartz.CGEventSetFlags(event, 0)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def _send_key_with_cmd_held(keycode: int, extra_flags: int = 0) -> None:
    """Press and release a key while keeping Command held for macOS App Switcher."""
    source = _private_event_source()
    down_flags = Quartz.kCGEventFlagMaskCommand | extra_flags
    key_down = Quartz.CGEventCreateKeyboardEvent(source, keycode, True)
    key_up = Quartz.CGEventCreateKeyboardEvent(source, keycode, False)
    Quartz.CGEventSetFlags(key_down, down_flags)
    Quartz.CGEventSetFlags(key_up, Quartz.kCGEventFlagMaskCommand)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_down)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_up)


def app_switcher_open() -> None:
    """Hold Command and press Tab to open macOS App Switcher."""
    source = _private_event_source()
    cmd_down = Quartz.CGEventCreateKeyboardEvent(source, KEYCODE_COMMAND, True)
    Quartz.CGEventSetFlags(cmd_down, Quartz.kCGEventFlagMaskCommand)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, cmd_down)
    _send_key_with_cmd_held(KEYCODE_TAB)


def app_switcher_next() -> None:
    """Move highlight to the next app while Command stays held."""
    _send_key_with_cmd_held(KEYCODE_TAB)


def app_switcher_prev() -> None:
    """Move highlight to the previous app while Command stays held."""
    _send_key_with_cmd_held(KEYCODE_TAB, Quartz.kCGEventFlagMaskShift)


def app_switcher_confirm() -> None:
    """Release Command to switch to the highlighted app."""
    source = _private_event_source()
    cmd_up = Quartz.CGEventCreateKeyboardEvent(source, KEYCODE_COMMAND, False)
    Quartz.CGEventSetFlags(cmd_up, 0)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, cmd_up)


def app_switcher_cancel() -> None:
    """Press Escape then release Command to dismiss App Switcher without switching."""
    _send_key_with_cmd_held(KEYCODE_ESCAPE)
    app_switcher_confirm()
