"""SDL2 GameController wrapper with canonical button and axis names."""

from __future__ import annotations

import os
from typing import Optional

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
# Headless SDL setup so controller events work in a terminal without opening a window.
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")

import pygame
from pygame._sdl2 import controller as sdl_controller

AXIS_MAX_VALUE = 32767.0
TRIGGER_AXES = frozenset({"lt", "rt"})
# SDL2 SDL_CONTROLLER_BUTTON_MISC1 (Xbox Series X|S Share button), not exposed as a pygame constant.
SDL_CONTROLLER_BUTTON_MISC1 = 15

BUTTON_MAP: dict[str, int] = {
    "a": pygame.CONTROLLER_BUTTON_A,
    "b": pygame.CONTROLLER_BUTTON_B,
    "x": pygame.CONTROLLER_BUTTON_X,
    "y": pygame.CONTROLLER_BUTTON_Y,
    "dpad_up": pygame.CONTROLLER_BUTTON_DPAD_UP,
    "dpad_down": pygame.CONTROLLER_BUTTON_DPAD_DOWN,
    "dpad_left": pygame.CONTROLLER_BUTTON_DPAD_LEFT,
    "dpad_right": pygame.CONTROLLER_BUTTON_DPAD_RIGHT,
    "lb": pygame.CONTROLLER_BUTTON_LEFTSHOULDER,
    "rb": pygame.CONTROLLER_BUTTON_RIGHTSHOULDER,
    "l3": pygame.CONTROLLER_BUTTON_LEFTSTICK,
    "r3": pygame.CONTROLLER_BUTTON_RIGHTSTICK,
    "menu": pygame.CONTROLLER_BUTTON_START,
    "view": pygame.CONTROLLER_BUTTON_BACK,
    "guide": pygame.CONTROLLER_BUTTON_GUIDE,
    "share": SDL_CONTROLLER_BUTTON_MISC1,
}

AXIS_MAP: dict[str, int] = {
    "left_x": pygame.CONTROLLER_AXIS_LEFTX,
    "left_y": pygame.CONTROLLER_AXIS_LEFTY,
    "right_x": pygame.CONTROLLER_AXIS_RIGHTX,
    "right_y": pygame.CONTROLLER_AXIS_RIGHTY,
    "lt": pygame.CONTROLLER_AXIS_TRIGGERLEFT,
    "rt": pygame.CONTROLLER_AXIS_TRIGGERRIGHT,
}


def init_sdl() -> None:
    if not pygame.display.get_init():
        pygame.display.init()
    if not sdl_controller.get_init():
        sdl_controller.init()


def quit_sdl() -> None:
    if sdl_controller.get_init():
        sdl_controller.quit()
    if pygame.display.get_init():
        pygame.display.quit()


class XboxController:
    """Thin wrapper over SDL2 GameController exposing normalized states."""

    def __init__(self, device_index: int = 0) -> None:
        self._controller = sdl_controller.Controller(device_index)
        self._joystick = self._controller.as_joystick()

    @property
    def name(self) -> str:
        return self._controller.name

    @property
    def attached(self) -> bool:
        return bool(self._controller.get_init() and self._controller.attached())

    def get_mapping(self) -> dict[str, str]:
        return self._controller.get_mapping()

    def read_buttons(self) -> dict[str, bool]:
        return {
            name: bool(self._controller.get_button(code))
            for name, code in BUTTON_MAP.items()
        }

    def read_axes(self) -> dict[str, float]:
        axes: dict[str, float] = {}
        for name, code in AXIS_MAP.items():
            raw = self._controller.get_axis(code)
            normalized = max(-1.0, min(1.0, raw / AXIS_MAX_VALUE))
            if name in TRIGGER_AXES:
                normalized = max(0.0, normalized)
            axes[name] = normalized
        return axes

    def rumble(self, low_freq: float = 0.3, high_freq: float = 0.5, duration_ms: int = 80) -> None:
        try:
            self._joystick.rumble(low_freq, high_freq, duration_ms)
        except pygame.error:
            pass

    def stop_rumble(self) -> None:
        try:
            self._joystick.stop_rumble()
        except pygame.error:
            pass

    def close(self) -> None:
        if self._controller.get_init():
            self._controller.quit()


def find_first_controller() -> Optional[XboxController]:
    """Return the first connected SDL2-compatible game controller, or None."""
    count = sdl_controller.get_count()
    for index in range(count):
        if sdl_controller.is_controller(index):
            return XboxController(index)
    return None
