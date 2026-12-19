"""Interactive inspector that prints Xbox controller button and axis events."""

from __future__ import annotations

import time

from .controller import find_first_controller, init_sdl, quit_sdl
import pygame

POLL_INTERVAL_SECONDS = 0.02
AXIS_REPORT_DELTA = 0.12
AXIS_DEADZONE = 0.15


def run_inspect() -> int:
    init_sdl()
    try:
        ctrl = find_first_controller()
        if ctrl is None:
            print("No game controller detected. Connect your Xbox controller via Bluetooth and retry.")
            return 1

        print(f"Connected: {ctrl.name}")
        print(f"SDL mapping: {ctrl.get_mapping()}")
        print("Press buttons or move sticks/triggers (Ctrl+C to quit)...")

        prev_buttons = ctrl.read_buttons()
        prev_axes = ctrl.read_axes()

        while True:
            pygame.event.pump()
            if not ctrl.attached:
                print("Controller disconnected.")
                return 1

            buttons = ctrl.read_buttons()
            for name, pressed in buttons.items():
                if pressed != prev_buttons[name]:
                    state = "DOWN" if pressed else "UP"
                    print(f"[BUTTON] {name:<12} {state}")
            prev_buttons = buttons

            axes = ctrl.read_axes()
            for name, value in axes.items():
                display_value = 0.0 if abs(value) < AXIS_DEADZONE else value
                prev_display = 0.0 if abs(prev_axes[name]) < AXIS_DEADZONE else prev_axes[name]
                if abs(display_value - prev_display) >= AXIS_REPORT_DELTA or (
                    display_value == 0.0 and prev_display != 0.0
                ):
                    print(f"[AXIS]   {name:<12} {display_value:+.2f}")
                    prev_axes[name] = value

            time.sleep(POLL_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    finally:
        quit_sdl()
