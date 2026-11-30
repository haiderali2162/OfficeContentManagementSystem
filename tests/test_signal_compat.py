"""Tests for the narrow CPython signal-race compatibility hooks."""

import signal
import sys
from types import SimpleNamespace

import pytest

from core import signal_compat


def test_signal_with_retry_retries_the_exact_race(monkeypatch):
    calls = []

    def flaky(signum, handler):
        calls.append((signum, handler))
        if len(calls) == 1:
            raise OSError("Signal 2 ignored due to race condition")
        return "previous-handler"

    monkeypatch.setattr(signal_compat, "_original_signal", flaky)
    handler = lambda *_args: None
    assert signal_compat.signal_with_retry(signal.SIGINT, handler) == "previous-handler"
    assert len(calls) == 2


def test_signal_with_retry_does_not_hide_other_errors(monkeypatch):
    calls = []

    def broken(_signum, _handler):
        calls.append(1)
        raise OSError("Permission denied")

    monkeypatch.setattr(signal_compat, "_original_signal", broken)
    with pytest.raises(OSError, match="Permission denied"):
        signal_compat.signal_with_retry(signal.SIGTERM, lambda *_args: None)
    assert len(calls) == 1


def test_signal_with_retry_stops_after_three_races(monkeypatch):
    calls = []

    def always_racing(_signum, _handler):
        calls.append(1)
        raise OSError("Signal 2 ignored due to race condition")

    monkeypatch.setattr(signal_compat, "_original_signal", always_racing)
    with pytest.raises(OSError, match="Signal 2 ignored due to race condition"):
        signal_compat.signal_with_retry(signal.SIGINT, lambda *_args: None)
    assert len(calls) == 3


def test_signal_race_helper_rejects_lookalikes():
    assert signal_compat.is_signal_race_error(
        OSError("Signal 15 ignored due to race condition")
    )
    assert not signal_compat.is_signal_race_error(
        OSError("Signal 2 ignored because of something else")
    )
    assert not signal_compat.is_signal_race_error(
        ValueError("Signal 2 ignored due to race condition")
    )


def test_unraisable_filter_drops_only_the_exact_signal_race():
    forwarded = []

    race = SimpleNamespace(
        exc_value=OSError("Signal 2 ignored due to race condition")
    )
    signal_compat.filter_unraisable_race(race, forwarded.append)
    assert forwarded == []

    other_error = SimpleNamespace(exc_value=OSError("Permission denied"))
    signal_compat.filter_unraisable_race(other_error, forwarded.append)
    assert forwarded == [other_error]

    wrong_type = SimpleNamespace(
        exc_value=ValueError("Signal 2 ignored due to race condition")
    )
    signal_compat.filter_unraisable_race(wrong_type, forwarded.append)
    assert forwarded == [other_error, wrong_type]


def test_unraisable_filter_installs_once_and_forwards_other_errors(monkeypatch):
    forwarded = []
    monkeypatch.setattr(sys, "unraisablehook", forwarded.append)
    monkeypatch.setattr(signal_compat, "_unraisable_filter_installed", False)

    signal_compat.install_unraisable_race_filter()
    installed = sys.unraisablehook
    signal_compat.install_unraisable_race_filter()
    assert sys.unraisablehook is installed

    race = SimpleNamespace(
        exc_value=OSError("Signal 2 ignored due to race condition")
    )
    installed(race)
    assert forwarded == []

    other_error = SimpleNamespace(exc_value=RuntimeError("real bug"))
    installed(other_error)
    assert forwarded == [other_error]


def test_install_signal_compat_hooks_installs_both_hooks(monkeypatch):
    installed = []
    monkeypatch.setattr(
        signal_compat, "install_signal_race_guard",
        lambda: installed.append("signal"),
    )
    monkeypatch.setattr(
        signal_compat, "install_unraisable_race_filter",
        lambda: installed.append("unraisable"),
    )

    signal_compat.install_signal_compat_hooks()

    assert installed == ["signal", "unraisable"]
