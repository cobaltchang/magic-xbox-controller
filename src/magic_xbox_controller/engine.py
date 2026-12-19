"""Profile-driven Xbox controller loop with smooth scroll and trigger hysteresis."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import time
from typing import Any

import yaml

from .controller import (
    AXIS_MAP,
    BUTTON_MAP,
    XboxController,
    find_first_controller,
    init_sdl,
    quit_sdl,
)
import pygame
from .haptics import HAPTIC_PATTERNS, HapticSequencer
from .macos_input import (
    app_switcher_cancel,
    app_switcher_confirm,
    app_switcher_next,
    app_switcher_prev,
    app_switcher_open,
    has_post_event_access,
    is_mouse_action,
    move_mouse_by,
    parse_shortcut,
    send_shortcut,
    send_smooth_scroll,
    set_mouse_button,
)
from .macos_notifications import NotificationWatcher

POLL_HZ = 100.0
POLL_INTERVAL = 1.0 / POLL_HZ
RECONNECT_INTERVAL = 1.0
TRIGGER_RELEASE_RATIO = 0.6
APP_SWITCHER_REPEAT_DELAY = 0.35
APP_SWITCHER_REPEAT_INTERVAL = 0.14
APP_SWITCHER_CANCEL_THRESHOLD = 0.45
EDGE_BUMP_COOLDOWN = 0.45
SCROLL_AXIS_LOCK_RATIO = 1.5


@dataclass(frozen=True)
class HapticsConfig:
    enabled: bool = True
    intensity: float = 0.7
    on_notification: bool = True
    on_edge_bump: bool = True
    on_mouse_click: bool = True


@dataclass(frozen=True)
class ButtonBinding:
    shortcut: str
    repeat: bool = False
    repeat_delay: float = 0.35
    repeat_interval: float = 0.12
    haptic: str | None = None


@dataclass(frozen=True)
class TriggerBinding:
    shortcut: str
    threshold: float = 0.5
    haptic: str | None = None


@dataclass(frozen=True)
class ScrollConfig:
    axis_y: str = "left_y"
    axis_x: str | None = None
    deadzone: float = 0.18
    speed: float = 950.0  # pixels per second at full deflection
    curve: float = 1.8
    invert_y: bool = False
    invert_x: bool = False
    axis_lock: bool = True


@dataclass(frozen=True)
class MouseConfig:
    axis_x: str = "right_x"
    axis_y: str = "right_y"
    deadzone: float = 0.16
    speed: float = 1100.0  # pixels per second at full stick deflection
    curve: float = 2.0
    invert_x: bool = False
    invert_y: bool = False
    sniper_button: str | None = None
    sniper_speed_scale: float = 0.35


@dataclass(frozen=True)
class Profile:
    name: str
    description: str = ""
    buttons: dict[str, ButtonBinding] = field(default_factory=dict)
    triggers: dict[str, TriggerBinding] = field(default_factory=dict)
    scroll: ScrollConfig | None = None
    mouse: MouseConfig | None = None
    app_switcher_button: str | None = None


@dataclass(frozen=True)
class AppConfig:
    switch_profile_button: str
    rumble_on_switch: bool
    profiles: list[Profile]
    lock_button: str | None = None
    haptics: HapticsConfig = field(default_factory=HapticsConfig)


def _validate_action(action: str) -> None:
    if not is_mouse_action(action):
        parse_shortcut(action)


def _validate_haptic(haptic: str | None) -> str | None:
    if haptic is None:
        return None
    name = str(haptic)
    if name not in HAPTIC_PATTERNS:
        raise ValueError(f"Unknown haptic pattern: {name!r}")
    return name


def _parse_button_binding(raw: str | dict[str, Any]) -> ButtonBinding:
    if isinstance(raw, str):
        _validate_action(raw)
        return ButtonBinding(shortcut=raw)
    shortcut = raw["shortcut"]
    _validate_action(shortcut)
    return ButtonBinding(
        shortcut=shortcut,
        repeat=bool(raw.get("repeat", False)),
        repeat_delay=float(raw.get("repeat_delay", 0.35)),
        repeat_interval=float(raw.get("repeat_interval", 0.12)),
        haptic=_validate_haptic(raw.get("haptic")),
    )


def load_config(config_path: Path) -> AppConfig:
    with config_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)

    switch_btn = str(raw.get("switch_profile_button", "menu"))
    if switch_btn not in BUTTON_MAP:
        raise ValueError(f"Unknown switch_profile_button: {switch_btn!r}")

    lock_btn_raw = raw.get("lock_button")
    lock_btn: str | None = None
    if lock_btn_raw is not None:
        lock_btn = str(lock_btn_raw)
        if lock_btn not in BUTTON_MAP:
            raise ValueError(f"Unknown lock_button: {lock_btn!r}")

    haptics_raw = raw.get("haptics") or {}
    haptics_cfg = HapticsConfig(
        enabled=bool(haptics_raw.get("enabled", True)),
        intensity=float(haptics_raw.get("intensity", 0.7)),
        on_notification=bool(haptics_raw.get("on_notification", True)),
        on_edge_bump=bool(haptics_raw.get("on_edge_bump", True)),
        on_mouse_click=bool(haptics_raw.get("on_mouse_click", True)),
    )

    profiles: list[Profile] = []
    for name, section in raw.get("profiles", {}).items():
        buttons: dict[str, ButtonBinding] = {}
        for btn_name, binding_raw in (section.get("buttons") or {}).items():
            if btn_name not in BUTTON_MAP:
                raise ValueError(f"Unknown button {btn_name!r} in profile {name!r}")
            buttons[btn_name] = _parse_button_binding(binding_raw)

        triggers: dict[str, TriggerBinding] = {}
        for axis_name, trig_raw in (section.get("triggers") or {}).items():
            if axis_name not in AXIS_MAP:
                raise ValueError(f"Unknown trigger axis {axis_name!r} in profile {name!r}")
            if isinstance(trig_raw, str):
                parse_shortcut(trig_raw)
                triggers[axis_name] = TriggerBinding(shortcut=trig_raw)
            else:
                shortcut = trig_raw["shortcut"]
                parse_shortcut(shortcut)
                triggers[axis_name] = TriggerBinding(
                    shortcut=shortcut,
                    threshold=float(trig_raw.get("threshold", 0.5)),
                    haptic=_validate_haptic(trig_raw.get("haptic")),
                )

        scroll_raw = section.get("scroll")
        scroll_cfg: ScrollConfig | None = None
        if scroll_raw:
            scroll_cfg = ScrollConfig(
                axis_y=str(scroll_raw.get("axis_y", "left_y")),
                axis_x=scroll_raw.get("axis_x"),
                deadzone=float(scroll_raw.get("deadzone", 0.18)),
                speed=float(scroll_raw.get("speed", 950.0)),
                curve=float(scroll_raw.get("curve", 1.8)),
                invert_y=bool(scroll_raw.get("invert_y", False)),
                invert_x=bool(scroll_raw.get("invert_x", False)),
                axis_lock=bool(scroll_raw.get("axis_lock", True)),
            )

        mouse_raw = section.get("mouse")
        mouse_cfg: MouseConfig | None = None
        if mouse_raw:
            sniper_btn_raw = mouse_raw.get("sniper_button")
            sniper_btn: str | None = None
            if sniper_btn_raw is not None:
                sniper_btn = str(sniper_btn_raw)
                if sniper_btn not in BUTTON_MAP:
                    raise ValueError(
                        f"Unknown sniper_button {sniper_btn!r} in profile {name!r}"
                    )
            mouse_cfg = MouseConfig(
                axis_x=str(mouse_raw.get("axis_x", "right_x")),
                axis_y=str(mouse_raw.get("axis_y", "right_y")),
                deadzone=float(mouse_raw.get("deadzone", 0.16)),
                speed=float(mouse_raw.get("speed", 1100.0)),
                curve=float(mouse_raw.get("curve", 2.0)),
                invert_x=bool(mouse_raw.get("invert_x", False)),
                invert_y=bool(mouse_raw.get("invert_y", False)),
                sniper_button=sniper_btn,
                sniper_speed_scale=float(mouse_raw.get("sniper_speed_scale", 0.35)),
            )

        app_switcher_btn = section.get("app_switcher_button")
        if app_switcher_btn is not None:
            app_switcher_btn = str(app_switcher_btn)
            if app_switcher_btn not in BUTTON_MAP:
                raise ValueError(
                    f"Unknown app_switcher_button {app_switcher_btn!r} in profile {name!r}"
                )

        profiles.append(
            Profile(
                name=str(name),
                description=str(section.get("description", "")),
                buttons=buttons,
                triggers=triggers,
                scroll=scroll_cfg,
                mouse=mouse_cfg,
                app_switcher_button=app_switcher_btn,
            )
        )

    if not profiles:
        raise ValueError("No profiles defined in configuration.")

    return AppConfig(
        switch_profile_button=switch_btn,
        rumble_on_switch=bool(raw.get("rumble_on_switch", True)),
        profiles=profiles,
        lock_button=lock_btn,
        haptics=haptics_cfg,
    )


def _apply_response_curve(value: float, deadzone: float, curve: float) -> float:
    magnitude = abs(value)
    if magnitude <= deadzone:
        return 0.0
    scaled = (magnitude - deadzone) / (1.0 - deadzone)
    curved = scaled ** curve
    return curved if value >= 0 else -curved


def _apply_radial_curve(
    raw_x: float, raw_y: float, deadzone: float, curve: float
) -> tuple[float, float]:
    magnitude = math.hypot(raw_x, raw_y)
    if magnitude <= deadzone:
        return 0.0, 0.0
    clamped = min(magnitude, 1.0)
    scaled = ((clamped - deadzone) / (1.0 - deadzone)) ** curve
    return (raw_x / magnitude) * scaled, (raw_y / magnitude) * scaled


class ControllerEngine:
    def __init__(
        self,
        config: AppConfig,
        initial_profile: str | None = None,
        verbose: bool = False,
        disable_rumble: bool = False,
    ) -> None:
        self.config = config
        self.verbose = verbose
        self.profile_index = 0
        if initial_profile:
            for idx, profile in enumerate(config.profiles):
                if profile.name == initial_profile:
                    self.profile_index = idx
                    break
            else:
                available = ", ".join(p.name for p in config.profiles)
                raise ValueError(f"Profile {initial_profile!r} not found. Available: {available}")

        haptics_enabled = config.haptics.enabled and not disable_rumble
        self._haptics = HapticSequencer(
            enabled=haptics_enabled,
            intensity=config.haptics.intensity,
        )
        self._notifications = NotificationWatcher()
        self._locked = False
        self._sniper_mode = False
        self._at_screen_edge = False
        self._last_edge_bump = 0.0

        self._prev_buttons: dict[str, bool] = {}
        self._hold_next_fire: dict[str, float] = {}
        self._trigger_latched: dict[str, bool] = {}
        self._held_mouse_actions: set[str] = set()
        self._app_switcher_active = False
        self._scroll_rem_y = 0.0
        self._scroll_rem_x = 0.0
        self._mouse_rem_x = 0.0
        self._mouse_rem_y = 0.0

    @property
    def current_profile(self) -> Profile:
        return self.config.profiles[self.profile_index]

    def _release_held_inputs(self) -> None:
        if self._app_switcher_active:
            app_switcher_cancel()
            self._app_switcher_active = False
        for action in list(self._held_mouse_actions):
            set_mouse_button(action, False)
        self._held_mouse_actions.clear()

    def _reset_input_state(self) -> None:
        self._release_held_inputs()
        self._hold_next_fire.clear()
        self._trigger_latched.clear()
        self._scroll_rem_y = 0.0
        self._scroll_rem_x = 0.0
        self._mouse_rem_x = 0.0
        self._mouse_rem_y = 0.0

    def _switch_profile(self, ctrl: XboxController, now: float) -> None:
        self.profile_index = (self.profile_index + 1) % len(self.config.profiles)
        self._sniper_mode = False
        self._reset_input_state()
        profile = self.current_profile
        print(f"\n[MODE] Switched to '{profile.name}' — {profile.description}")
        if self.config.rumble_on_switch:
            self._haptics.play("profile_switch", now, ctrl)

    def _toggle_lock(self, ctrl: XboxController, now: float) -> None:
        self._locked = not self._locked
        if self._locked:
            self._reset_input_state()
            self._haptics.play("lock", now, ctrl)
            print(f"\n[LOCKED] Controller paused. Press '{self.config.lock_button}' to resume.")
        else:
            self._haptics.play("unlock", now, ctrl)
            print("\n[UNLOCKED] Controller active.")

    def _log_action(self, source: str, detail: str) -> None:
        if not self.verbose:
            return
        if len(self.config.profiles) > 1:
            print(f"  [{self.current_profile.name}] {source} -> {detail}")
        else:
            print(f"  {source} -> {detail}")

    def _fire(
        self,
        source: str,
        shortcut: str,
        *,
        haptic: str | None = None,
        now: float = 0.0,
        ctrl: XboxController | None = None,
    ) -> None:
        send_shortcut(shortcut)
        if haptic and ctrl is not None:
            self._haptics.play(haptic, now, ctrl)
        self._log_action(source, shortcut)

    def _handle_app_switcher(
        self, buttons: dict[str, bool], axes: dict[str, float], now: float, ctrl: XboxController
    ) -> None:
        switcher_btn = self.current_profile.app_switcher_button

        def newly_pressed(name: str | None) -> bool:
            return bool(name and buttons.get(name, False) and not self._prev_buttons.get(name, False))

        if newly_pressed("a") or newly_pressed(switcher_btn):
            app_switcher_confirm()
            self._app_switcher_active = False
            self._hold_next_fire.clear()
            self._haptics.play("switcher_confirm", now, ctrl)
            self._log_action("app_switcher", "confirm")
            self._prev_buttons = buttons
            return

        lt_cancel = (
            axes.get("lt", 0.0) >= APP_SWITCHER_CANCEL_THRESHOLD
            and not self._trigger_latched.get("lt", False)
        )
        if newly_pressed("b") or lt_cancel:
            app_switcher_cancel()
            self._app_switcher_active = False
            self._hold_next_fire.clear()
            if lt_cancel:
                self._trigger_latched["lt"] = True
            self._haptics.play("switcher_cancel", now, ctrl)
            self._log_action("app_switcher", "cancel")
            self._prev_buttons = buttons
            return

        step_bindings = (
            ("dpad_right", app_switcher_next, "next"),
            ("rb", app_switcher_next, "next"),
            ("dpad_left", app_switcher_prev, "prev"),
            ("lb", app_switcher_prev, "prev"),
        )
        for btn_name, fn, label in step_bindings:
            pressed = buttons.get(btn_name, False)
            was_pressed = self._prev_buttons.get(btn_name, False)
            if pressed and not was_pressed:
                fn()
                self._haptics.play("switcher_step", now, ctrl)
                self._log_action("app_switcher", f"{btn_name} -> {label}")
                self._hold_next_fire[btn_name] = now + APP_SWITCHER_REPEAT_DELAY
            elif pressed:
                next_fire = self._hold_next_fire.get(btn_name)
                if next_fire is not None and now >= next_fire:
                    fn()
                    self._haptics.play("switcher_step", now, ctrl)
                    self._log_action("app_switcher", f"{btn_name} -> {label}")
                    self._hold_next_fire[btn_name] = now + APP_SWITCHER_REPEAT_INTERVAL
            elif not pressed and was_pressed:
                self._hold_next_fire.pop(btn_name, None)

        self._prev_buttons = buttons

    def _handle_buttons(self, buttons: dict[str, bool], now: float, ctrl: XboxController) -> None:
        switch_btn = self.config.switch_profile_button
        if (
            len(self.config.profiles) > 1
            and buttons.get(switch_btn)
            and not self._prev_buttons.get(switch_btn, False)
        ):
            self._switch_profile(ctrl, now)
            self._prev_buttons = buttons
            return

        app_switcher_btn = self.current_profile.app_switcher_button
        if (
            app_switcher_btn
            and buttons.get(app_switcher_btn)
            and not self._prev_buttons.get(app_switcher_btn, False)
        ):
            self._release_held_inputs()
            self._hold_next_fire.clear()
            app_switcher_open()
            self._app_switcher_active = True
            self._haptics.play("switcher_open", now, ctrl)
            self._log_action(app_switcher_btn, "app_switcher OPEN")
            self._prev_buttons = buttons
            return

        mouse_cfg = self.current_profile.mouse
        sniper_btn = mouse_cfg.sniper_button if mouse_cfg else None
        if (
            sniper_btn
            and buttons.get(sniper_btn)
            and not self._prev_buttons.get(sniper_btn, False)
        ):
            self._sniper_mode = not self._sniper_mode
            if self._sniper_mode:
                self._haptics.play("sniper_on", now, ctrl)
                self._log_action(sniper_btn, "sniper_mode ON")
            else:
                self._haptics.play("sniper_off", now, ctrl)
                self._log_action(sniper_btn, "sniper_mode OFF")

        for btn_name, binding in self.current_profile.buttons.items():
            pressed = buttons.get(btn_name, False)
            was_pressed = self._prev_buttons.get(btn_name, False)

            if is_mouse_action(binding.shortcut):
                action = binding.shortcut.strip().lower()
                if pressed and not was_pressed:
                    set_mouse_button(action, True)
                    self._held_mouse_actions.add(action)
                    if self.config.haptics.on_mouse_click:
                        self._haptics.play(binding.haptic or action, now, ctrl)
                    self._log_action(btn_name, f"{action} DOWN")
                elif not pressed and was_pressed and action in self._held_mouse_actions:
                    set_mouse_button(action, False)
                    self._held_mouse_actions.discard(action)
                    self._log_action(btn_name, f"{action} UP")
                continue

            if pressed and not was_pressed:
                self._fire(btn_name, binding.shortcut, haptic=binding.haptic, now=now, ctrl=ctrl)
                if binding.repeat:
                    self._hold_next_fire[btn_name] = now + binding.repeat_delay
            elif pressed and binding.repeat:
                next_fire = self._hold_next_fire.get(btn_name)
                if next_fire is not None and now >= next_fire:
                    self._fire(btn_name, binding.shortcut)
                    self._hold_next_fire[btn_name] = now + binding.repeat_interval
            elif not pressed and was_pressed:
                self._hold_next_fire.pop(btn_name, None)

        self._prev_buttons = buttons

    def _handle_triggers(self, axes: dict[str, float], now: float, ctrl: XboxController) -> None:
        for axis_name, binding in self.current_profile.triggers.items():
            value = axes.get(axis_name, 0.0)
            latched = self._trigger_latched.get(axis_name, False)
            if not latched and value >= binding.threshold:
                self._fire(axis_name, binding.shortcut, haptic=binding.haptic, now=now, ctrl=ctrl)
                self._trigger_latched[axis_name] = True
            elif latched and value <= binding.threshold * TRIGGER_RELEASE_RATIO:
                self._trigger_latched[axis_name] = False

    def _handle_scroll(self, axes: dict[str, float], dt: float) -> None:
        scroll_cfg = self.current_profile.scroll
        if scroll_cfg is None:
            return

        raw_y = axes.get(scroll_cfg.axis_y, 0.0)
        raw_x = axes.get(scroll_cfg.axis_x, 0.0) if scroll_cfg.axis_x else 0.0

        if scroll_cfg.axis_x and scroll_cfg.axis_lock:
            abs_x, abs_y = abs(raw_x), abs(raw_y)
            if abs_y >= abs_x * SCROLL_AXIS_LOCK_RATIO:
                raw_x = 0.0
            elif abs_x >= abs_y * SCROLL_AXIS_LOCK_RATIO:
                raw_y = 0.0

        curved_y = _apply_response_curve(raw_y, scroll_cfg.deadzone, scroll_cfg.curve)
        # Positive stick-down scrolls the viewport down (negative CGEvent pixel delta under macOS Natural Scrolling).
        direction_y = 1.0 if scroll_cfg.invert_y else -1.0
        self._scroll_rem_y += curved_y * scroll_cfg.speed * dt * direction_y
        delta_y = int(self._scroll_rem_y)
        self._scroll_rem_y -= delta_y

        delta_x = 0
        if scroll_cfg.axis_x:
            curved_x = _apply_response_curve(raw_x, scroll_cfg.deadzone, scroll_cfg.curve)
            direction_x = 1.0 if scroll_cfg.invert_x else -1.0
            self._scroll_rem_x += curved_x * scroll_cfg.speed * dt * direction_x
            delta_x = int(self._scroll_rem_x)
            self._scroll_rem_x -= delta_x

        if delta_y != 0 or delta_x != 0:
            send_smooth_scroll(delta_y=delta_y, delta_x=delta_x)

    def _handle_mouse(self, axes: dict[str, float], dt: float, now: float, ctrl: XboxController) -> None:
        mouse_cfg = self.current_profile.mouse
        if mouse_cfg is None:
            return

        raw_x = axes.get(mouse_cfg.axis_x, 0.0)
        raw_y = axes.get(mouse_cfg.axis_y, 0.0)
        curved_x, curved_y = _apply_radial_curve(
            raw_x, raw_y, mouse_cfg.deadzone, mouse_cfg.curve
        )
        if curved_x == 0.0 and curved_y == 0.0:
            self._at_screen_edge = False
            return

        dir_x = -1.0 if mouse_cfg.invert_x else 1.0
        dir_y = -1.0 if mouse_cfg.invert_y else 1.0
        effective_speed = (
            mouse_cfg.speed * mouse_cfg.sniper_speed_scale
            if self._sniper_mode
            else mouse_cfg.speed
        )
        self._mouse_rem_x += curved_x * effective_speed * dt * dir_x
        self._mouse_rem_y += curved_y * effective_speed * dt * dir_y

        step_x = int(self._mouse_rem_x)
        step_y = int(self._mouse_rem_y)
        self._mouse_rem_x -= step_x
        self._mouse_rem_y -= step_y

        if step_x != 0 or step_y != 0:
            hit_edge = move_mouse_by(
                float(step_x),
                float(step_y),
                left_button_held="mouse_left" in self._held_mouse_actions,
            )
            if (
                hit_edge
                and not self._at_screen_edge
                and self.config.haptics.on_edge_bump
                and now - self._last_edge_bump >= EDGE_BUMP_COOLDOWN
            ):
                self._haptics.play("edge_bump", now, ctrl)
                self._last_edge_bump = now
            self._at_screen_edge = hit_edge

    def run(self) -> int:
        if not has_post_event_access():
            print(
                "[WARN] macOS Accessibility permission is not granted for this terminal.\n"
                "       Go to System Settings -> Privacy & Security -> Accessibility\n"
                "       and enable your terminal app, otherwise shortcuts/scroll will be ignored.\n"
            )

        init_sdl()
        if self.config.haptics.on_notification:
            self._notifications.start()
        ctrl: XboxController | None = None
        try:
            while True:
                pygame.event.pump()
                if ctrl is None or not ctrl.attached:
                    if ctrl is not None:
                        print("[INFO] Controller disconnected. Waiting to reconnect...")
                        self._haptics.clear(ctrl)
                        ctrl.close()
                        ctrl = None
                        self._reset_input_state()
                    ctrl = find_first_controller()
                    if ctrl is None:
                        time.sleep(RECONNECT_INTERVAL)
                        continue
                    self._prev_buttons = ctrl.read_buttons()
                    profile = self.current_profile
                    print(f"[READY] Connected: {ctrl.name}")
                    if len(self.config.profiles) > 1:
                        print(f"[MODE]  Active profile: '{profile.name}' — {profile.description}")
                        print(
                            f"        Press '{self.config.switch_profile_button}' to switch profiles, "
                            "Ctrl+C to quit."
                        )
                    else:
                        print("        Running. Press Ctrl+C to quit.")
                    last_tick = time.monotonic()
                    self._haptics.play("connect", last_tick, ctrl)

                now = time.monotonic()
                dt = min(now - last_tick, 0.05)
                last_tick = now

                if self.config.haptics.on_notification:
                    notifying_app = self._notifications.poll(now)
                    if notifying_app:
                        self._haptics.play("notification", now, ctrl)
                        self._log_action("notification", f"{notifying_app} -> buzz")

                buttons = ctrl.read_buttons()
                axes = ctrl.read_axes()

                lock_btn = self.config.lock_button
                if (
                    lock_btn
                    and buttons.get(lock_btn)
                    and not self._prev_buttons.get(lock_btn, False)
                ):
                    self._toggle_lock(ctrl, now)
                    self._prev_buttons = buttons
                elif self._locked:
                    self._prev_buttons = buttons
                elif self._app_switcher_active:
                    self._handle_app_switcher(buttons, axes, now, ctrl)
                else:
                    self._handle_buttons(buttons, now, ctrl)
                    if not self._app_switcher_active:
                        self._handle_triggers(axes, now, ctrl)
                        self._handle_scroll(axes, dt)
                        self._handle_mouse(axes, dt, now, ctrl)

                self._haptics.tick(now, ctrl)
                time.sleep(POLL_INTERVAL)
        except KeyboardInterrupt:
            print("\nStopped.")
            return 0
        finally:
            self._notifications.close()
            self._release_held_inputs()
            if ctrl is not None:
                self._haptics.clear(ctrl)
                ctrl.close()
            quit_sdl()
