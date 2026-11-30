"""Narrow CPython signal-race compatibility hooks (v0.2.42).

Two related behaviours caused the reported error:

* ``signal.signal()`` can fail with ``OSError: Signal N ignored due to race
  condition`` if a signal arrives while Flet is changing SIGINT/SIGTERM.
  The signal is intentionally ignored, so retrying is safe.
* CPython can also report the same text as an *unraisable* exception when a
  tripped signal has no Python handler by the time ``PyErr_CheckSignals()``
  runs. Python signal handlers only run in the main thread, so moving a long
  workbook scan to a worker thread avoids generating that error there.

Only these exact signal-race messages are filtered. Every other OSError,
unraisable exception, and signal error keeps its normal behaviour.
"""

from __future__ import annotations

import signal
import sys
from typing import Any, Callable

_original_signal = signal.signal
_signal_guard_installed = False
_unraisable_filter_installed = False

Handler = Callable[[int, Any], Any] | int


def is_signal_race_error(exc: BaseException | None) -> bool:
    """Return True only for the exact transient signal-race OSError."""
    if not isinstance(exc, OSError):
        return False
    text = str(exc).casefold()
    return "signal" in text and "ignored due to race condition" in text


def signal_with_retry(signum: int, handler: Handler) -> Any:
    """Call ``signal.signal``, retrying only the transient signal race."""
    for attempt in range(3):
        try:
            return _original_signal(signum, handler)
        except OSError as exc:
            if not is_signal_race_error(exc) or attempt == 2:
                raise
    raise AssertionError("unreachable")  # pragma: no cover - loop always returns


def filter_unraisable_race(unraisable: Any, original_hook: Callable[[Any], None]) -> None:
    """Forward an unraisable exception unless it is the exact signal race."""
    if is_signal_race_error(getattr(unraisable, "exc_value", None)):
        return
    original_hook(unraisable)


def install_signal_race_guard() -> None:
    """Install the guarded ``signal.signal`` once, before Flet starts."""
    global _signal_guard_installed
    if _signal_guard_installed:
        return
    signal.signal = signal_with_retry
    _signal_guard_installed = True


def install_unraisable_race_filter() -> None:
    """Suppress only the exact signal-race unraisable message."""
    global _unraisable_filter_installed
    if _unraisable_filter_installed:
        return
    original_hook = sys.unraisablehook

    def filtered(unraisable: Any) -> None:
        filter_unraisable_race(unraisable, original_hook)

    sys.unraisablehook = filtered
    _unraisable_filter_installed = True


def install_signal_compat_hooks() -> None:
    """Install every narrow signal compatibility hook before Flet starts."""
    install_signal_race_guard()
    install_unraisable_race_filter()
