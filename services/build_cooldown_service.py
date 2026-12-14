"""Time-based action cooldowns for build profiles (v0.2.81).

A build profile can ask for a minimum wait between two Area Calculator
calculations or two "Calculate estimate" actions (``cooldowns`` section in
``build_profile.json``). The wait is a per-database preference stored in the
existing ``app_settings`` table, so it survives an application restart.

The service deliberately keeps the check and the record apart:

* :func:`check_cooldown` runs *before* the work and raises
  :class:`~core.build_profile.BuildCooldownError` when the user must wait.
* :func:`record_cooldown` runs only *after* a successful calculation, so a
  validation error never consumes the user's next action.

Cooldown values of ``0`` mean "off" and make every call a no-op. Existing
databases need no migration: the state is one additive ``app_settings`` key
per action, created the first time an action is recorded.
"""

from __future__ import annotations

import time
from typing import Any

from core.build_profile import (
    COOLDOWN_LABELS,
    BuildCooldownError,
    cooldown_seconds,
)
from services.settings_service import get_setting, set_setting

#: ``app_settings`` key prefix for the last-action timestamp of each action.
COOLDOWN_KEY_PREFIX = "build_cooldown:"


def _setting_key(action: str) -> str:
    return f"{COOLDOWN_KEY_PREFIX}{action}"


def _action_label(action: str) -> str:
    label = COOLDOWN_LABELS.get(
        f"{action}_seconds", action.replace("_", " ")
    )
    return label[:1].upper() + label[1:]


def format_wait(seconds: int) -> str:
    """Return a short human-readable delay such as ``2 minutes 5 seconds``."""
    remaining = max(0, int(seconds))
    minutes, secs = divmod(remaining, 60)
    parts: list[str] = []
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if secs or not parts:
        parts.append(f"{secs} second{'s' if secs != 1 else ''}")
    return " ".join(parts)


def _last_action_at(action: str) -> float | None:
    value: Any = get_setting(_setting_key(action), None)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def remaining_seconds(action: str, *, now: float | None = None) -> int:
    """Return whole seconds left before ``action`` may run again.

    Returns ``0`` when the cooldown is off, no action was recorded yet, or the
    stored timestamp is invalid. A clock that moved backwards is treated as a
    finished cooldown rather than locking the user out indefinitely.
    """
    wait = cooldown_seconds(action)
    if wait <= 0:
        return 0
    last = _last_action_at(action)
    if last is None:
        return 0
    current = time.time() if now is None else float(now)
    elapsed = current - last
    if elapsed < 0:
        return 0
    remaining = wait - int(elapsed)
    return max(0, remaining)


def check_cooldown(action: str, *, now: float | None = None) -> None:
    """Raise :class:`BuildCooldownError` while ``action`` is cooling down."""
    remaining = remaining_seconds(action, now=now)
    if remaining <= 0:
        return
    label = _action_label(action)
    raise BuildCooldownError(
        f"{label} is limited in this build. Please wait "
        f"{format_wait(remaining)} before the next attempt."
    )


def record_cooldown(action: str, *, now: float | None = None) -> None:
    """Store the successful completion time for ``action``.

    Does nothing when the profile has no cooldown for the action, so the
    setting table does not collect meaningless rows in unrestricted builds.
    """
    if cooldown_seconds(action) <= 0:
        return
    set_setting(_setting_key(action), time.time() if now is None else float(now))


def clear_cooldown(action: str) -> None:
    """Remove the recorded timestamp for one action (tests/support)."""
    set_setting(_setting_key(action), None)
