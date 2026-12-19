"""Non-blocking dual-motor haptic pattern sequencer for Xbox controllers."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Protocol


class RumbleDevice(Protocol):
    def rumble(self, low_freq: float = 0.3, high_freq: float = 0.5, duration_ms: int = 80) -> None: ...
    def stop_rumble(self) -> None: ...


@dataclass(frozen=True)
class RumbleStep:
    low_freq: float
    high_freq: float
    duration_ms: int
    gap_ms: int = 0


HAPTIC_PATTERNS: dict[str, tuple[RumbleStep, ...]] = {
    "connect": (
        RumbleStep(0.15, 0.35, 60, gap_ms=50),
        RumbleStep(0.25, 0.50, 80),
    ),
    "profile_switch": (RumbleStep(0.25, 0.50, 85),),
    "lock": (
        RumbleStep(0.55, 0.20, 75, gap_ms=55),
        RumbleStep(0.20, 0.15, 50),
    ),
    "unlock": (
        RumbleStep(0.15, 0.35, 50, gap_ms=50),
        RumbleStep(0.45, 0.55, 80),
    ),
    "sniper_on": (RumbleStep(0.40, 0.15, 60),),
    "sniper_off": (
        RumbleStep(0.0, 0.35, 30, gap_ms=35),
        RumbleStep(0.0, 0.45, 35),
    ),
    "switcher_open": (
        RumbleStep(0.15, 0.35, 40, gap_ms=35),
        RumbleStep(0.25, 0.50, 55),
    ),
    "switcher_step": (RumbleStep(0.0, 0.28, 22),),
    "switcher_confirm": (RumbleStep(0.40, 0.30, 65),),
    "switcher_cancel": (RumbleStep(0.45, 0.0, 75),),
    "mouse_left": (RumbleStep(0.0, 0.25, 22),),
    "mouse_right": (RumbleStep(0.18, 0.28, 28),),
    "edge_bump": (RumbleStep(0.32, 0.12, 32),),
    "page_top": (RumbleStep(0.0, 0.40, 35),),
    "page_bottom": (RumbleStep(0.40, 0.0, 45),),
    "slideshow_start": (RumbleStep(0.45, 0.45, 110),),
    "escape": (RumbleStep(0.25, 0.10, 35),),
    "shutter": (
        RumbleStep(0.12, 0.55, 28, gap_ms=35),
        RumbleStep(0.35, 0.45, 45),
    ),
    "notification": (
        RumbleStep(0.28, 0.42, 75, gap_ms=95),
        RumbleStep(0.28, 0.42, 75),
    ),
}


class HapticSequencer:
    """Schedules multi-step rumble patterns without blocking the polling loop."""

    def __init__(self, enabled: bool = True, intensity: float = 0.7) -> None:
        self.enabled = enabled
        self.intensity = max(0.0, min(1.0, intensity))
        self._queue: deque[RumbleStep] = deque()
        self._next_step_at: float = 0.0

    def play(self, pattern_name: str, now: float, device: RumbleDevice | None = None) -> None:
        if not self.enabled or self.intensity <= 0.0:
            return
        steps = HAPTIC_PATTERNS.get(pattern_name)
        if not steps:
            return
        # Latest event preempts any in-flight pattern so tactile feedback stays snappy.
        self._queue = deque(steps)
        self._next_step_at = now
        if device is not None:
            self.tick(now, device)

    def tick(self, now: float, device: RumbleDevice) -> None:
        if not self._queue or now < self._next_step_at:
            return
        step = self._queue.popleft()
        low = min(1.0, step.low_freq * self.intensity)
        high = min(1.0, step.high_freq * self.intensity)
        device.rumble(low_freq=low, high_freq=high, duration_ms=step.duration_ms)
        self._next_step_at = now + (step.duration_ms + step.gap_ms) / 1000.0

    def clear(self, device: RumbleDevice | None = None) -> None:
        self._queue.clear()
        self._next_step_at = 0.0
        if device is not None:
            device.stop_rumble()
