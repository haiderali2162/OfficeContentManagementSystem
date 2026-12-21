"""Build-time feature profile for portable EXE builds (v0.2.80, expanded v0.2.81).

The developer edits ``build_profile.json`` in the project root, then runs
``build_with_profile.bat``. That script validates the file and tells
``app.spec`` to bundle it into the EXE as ``build_profile.bundled.json``.

At runtime this module answers four questions:

* Which navigation pages are visible, locked, or hidden?
* Which optional features (imports, exports, printing, backups, database
  switching, registration lock) are enabled, and may a single page further
  restrict them?
* Which record limits apply (clients, calculations, estimates, Naqsha
  records, import rows), including stricter per-page overrides?
* How long must the user wait between two Area Calculator calculations or
  two "Calculate estimate" actions?

Source runs read ``build_profile.json`` so a profile can be tested before
building. A frozen EXE reads only its bundled copy, so editing a JSON file
next to the EXE cannot unlock a distributed build.

Limits use ``0`` for unlimited. Cooldowns use ``0`` for no cooldown. This
module only controls the build's feature surface; it does not change or
migrate stored data.
"""

from __future__ import annotations

import json
import logging
import sys
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any, Iterable

logger = logging.getLogger(__name__)

PROFILE_FORMAT = 1
SOURCE_PROFILE_NAME = "build_profile.json"
BUNDLED_PROFILE_NAME = "build_profile.bundled.json"
MAX_PROFILE_NAME_LENGTH = 80

# Navigation keys currently provided by ``ui.navigation.build_navigation``.
PAGE_KEYS: tuple[str, ...] = (
    "dashboard",
    "clients",
    "area_calculator",
    "valuation",
    "naqsha",
    "inheritance",
    "drawings",
    "extensions",
    "help",
    "settings",
)

PAGE_MODES: tuple[str, ...] = ("normal", "locked", "hidden")

PAGE_LABELS: dict[str, str] = {
    "dashboard": "Dashboard",
    "clients": "FBR Clients",
    "area_calculator": "Area Calculator",
    "valuation": "Valuation & Taxes",
    "naqsha": "Naqsha",
    "inheritance": "Inheritance",
    "drawings": "Aks / Masavi / Shajra",
    "extensions": "Extensions",
    "help": "Help / User Manual",
    "settings": "Settings",
}

#: Page-level feature overrides. These are the only feature switches whose
#: choke points know which page triggered them, so they can be restricted per
#: page. A page value can only turn an already-enabled global feature OFF; it
#: never re-enables a feature disabled globally.
PAGE_FEATURE_KEYS: tuple[str, ...] = (
    "imports",
    "exports",
    "printing",
)

FEATURE_KEYS: tuple[str, ...] = (
    "security_lock",
    "database_switch",
    "backup",
    "imports",
    "exports",
    "printing",
)

FEATURE_LABELS: dict[str, str] = {
    "security_lock": "registration lock",
    "database_switch": "database switching",
    "backup": "automatic backups",
    "imports": "data imports",
    "exports": "file exports and generated PDFs",
    "printing": "direct printing",
}

LIMIT_KEYS: tuple[str, ...] = (
    "clients",
    "area_calculations",
    "valuation_estimates",
    "naqsha_records",
    "import_rows",
)

LIMIT_LABELS: dict[str, str] = {
    "clients": "client records",
    "area_calculations": "saved area calculations",
    "valuation_estimates": "saved valuation estimates",
    "naqsha_records": "saved Naqsha khewat records",
    "import_rows": "rows in one import",
}

#: Time-based action limits. The key is the profile option name; the value is
#: the friendly action description used in error messages.
COOLDOWN_KEYS: tuple[str, ...] = (
    "area_calculation_seconds",
    "valuation_estimate_seconds",
)

COOLDOWN_LABELS: dict[str, str] = {
    "area_calculation_seconds": "Area Calculator calculation",
    "valuation_estimate_seconds": "valuation estimate calculation",
}

#: Short action names accepted by :func:`cooldown_seconds`.
COOLDOWN_ACTION_KEYS: dict[str, str] = {
    "area_calculation": "area_calculation_seconds",
    "valuation_estimate": "valuation_estimate_seconds",
}


class BuildProfileError(ValueError):
    """Raised when ``build_profile.json`` contains invalid settings."""


class BuildFeatureDisabledError(RuntimeError):
    """Raised when a disabled build feature is used."""


class BuildLimitError(RuntimeError):
    """Raised when a configured build limit has been reached."""


class BuildCooldownError(RuntimeError):
    """Raised when a configured time-based action cooldown is active."""


def default_profile() -> dict[str, Any]:
    """Return a fresh profile that allows every existing feature."""
    return {
        "profile_format": PROFILE_FORMAT,
        "profile_name": "default",
        "application": {
            "show_locked_pages_in_navigation": True,
        },
        "pages": {key: "normal" for key in PAGE_KEYS},
        "features": {key: True for key in FEATURE_KEYS},
        "limits": {key: 0 for key in LIMIT_KEYS},
        "cooldowns": {key: 0 for key in COOLDOWN_KEYS},
        # Optional YYYY-MM-DD. After this local date, content actions are silently disabled.
        "disable_actions_after": None,
    }


def _as_bool(value: Any, label: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "yes", "on", "1"}:
            return True
        if text in {"false", "no", "off", "0"}:
            return False
    raise BuildProfileError(f"{label} must be true or false.")


def _as_limit(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise BuildProfileError(f"{label} must be a whole number (0 = unlimited).")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise BuildProfileError(
            f"{label} must be a whole number (0 = unlimited)."
        ) from None
    if number < 0:
        raise BuildProfileError(f"{label} cannot be negative.")
    return number


def _as_seconds(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise BuildProfileError(
            f"{label} must be a whole number of seconds (0 = no cooldown)."
        )
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise BuildProfileError(
            f"{label} must be a whole number of seconds (0 = no cooldown)."
        ) from None
    if number < 0:
        raise BuildProfileError(f"{label} cannot be negative.")
    return number


def _normalize_page_entry(key: str, value: Any) -> tuple[str, dict[str, Any]]:
    """Return ``(mode, page_overrides)`` for one ``pages`` entry.

    A page may use the short string form (``"normal"``/``"locked"``/
    ``"hidden"``) or an object with a ``mode`` plus optional ``features`` and
    ``limits`` overrides. The long form lets a build restrict one action or
    one limit on a single page without changing every page.
    """
    if isinstance(value, str):
        mode = value.strip().lower()
        if mode not in PAGE_MODES:
            raise BuildProfileError(
                f'pages.{key} must be "normal", "locked", or "hidden".'
            )
        return mode, {}

    if not isinstance(value, dict):
        raise BuildProfileError(
            f'pages.{key} must be "normal", "locked", "hidden", or an '
            "object with a mode."
        )

    overrides: dict[str, Any] = {}
    errors: list[str] = []

    unknown = set(value) - {"mode", "features", "limits", "$comment"}
    if unknown:
        errors.append(
            f"Unknown pages.{key} option(s): " + ", ".join(sorted(unknown))
        )

    mode_value = value.get("mode", "normal")
    mode = str(mode_value or "").strip().lower()
    if mode not in PAGE_MODES:
        errors.append(
            f'pages.{key}.mode must be "normal", "locked", or "hidden".'
        )

    features = value.get("features", {})
    if not isinstance(features, dict):
        errors.append(f"pages.{key}.features must be a JSON object.")
        features = {}
    unknown_features = set(features) - set(PAGE_FEATURE_KEYS)
    if unknown_features:
        errors.append(
            f"Unknown pages.{key} feature(s): "
            + ", ".join(sorted(unknown_features))
        )
    normalized_features: dict[str, bool] = {}
    for name, flag in features.items():
        if name not in PAGE_FEATURE_KEYS:
            continue
        try:
            normalized_features[name] = _as_bool(
                flag, f"pages.{key}.features.{name}"
            )
        except BuildProfileError as exc:
            errors.append(str(exc))
    if normalized_features:
        overrides["features"] = normalized_features

    limits = value.get("limits", {})
    if not isinstance(limits, dict):
        errors.append(f"pages.{key}.limits must be a JSON object.")
        limits = {}
    unknown_limits = set(limits) - set(LIMIT_KEYS)
    if unknown_limits:
        errors.append(
            f"Unknown pages.{key} limit(s): "
            + ", ".join(sorted(unknown_limits))
        )
    normalized_limits: dict[str, int] = {}
    for name, number in limits.items():
        if name not in LIMIT_KEYS:
            continue
        try:
            normalized_limits[name] = _as_limit(
                number, f"pages.{key}.limits.{name}"
            )
        except BuildProfileError as exc:
            errors.append(str(exc))
    if normalized_limits:
        overrides["limits"] = normalized_limits

    if errors:
        raise BuildProfileError("\n".join(errors))
    return mode, overrides


def normalize_profile(raw: Any) -> dict[str, Any]:
    """Validate and fill a profile, raising :class:`BuildProfileError`.

    Unknown page/feature/limit names are rejected so a typo in the settings
    file cannot silently leave a feature enabled.
    """
    if not isinstance(raw, dict):
        raise BuildProfileError("The build profile must be a JSON object.")

    profile = default_profile()
    errors: list[str] = []

    allowed_top_level = {
        "profile_format",
        "profile_name",
        "application",
        "pages",
        "features",
        "limits",
        "cooldowns",
        "disable_actions_after",
        "$comment",
    }
    unknown_top_level = set(raw) - allowed_top_level
    if unknown_top_level:
        errors.append(
            "Unknown top-level option(s): "
            + ", ".join(sorted(unknown_top_level))
        )

    profile_format = raw.get("profile_format", PROFILE_FORMAT)
    try:
        profile["profile_format"] = int(profile_format)
    except (TypeError, ValueError):
        errors.append("profile_format must be the number 1.")

    profile_name = raw.get("profile_name", "default")
    if not isinstance(profile_name, str) or not profile_name.strip():
        errors.append("profile_name must be a non-empty text value.")
    else:
        profile["profile_name"] = profile_name.strip()[:MAX_PROFILE_NAME_LENGTH]

    application = raw.get("application", {})
    if not isinstance(application, dict):
        errors.append("application must be a JSON object.")
        application = {}
    unknown_application = set(application) - {"show_locked_pages_in_navigation"}
    if unknown_application:
        errors.append(
            "Unknown application option(s): "
            + ", ".join(sorted(unknown_application))
        )
    if "show_locked_pages_in_navigation" in application:
        try:
            profile["application"]["show_locked_pages_in_navigation"] = _as_bool(
                application["show_locked_pages_in_navigation"],
                "application.show_locked_pages_in_navigation",
            )
        except BuildProfileError as exc:
            errors.append(str(exc))

    pages = raw.get("pages", {})
    if not isinstance(pages, dict):
        errors.append("pages must be a JSON object.")
        pages = {}
    unknown_pages = set(pages) - set(PAGE_KEYS)
    if unknown_pages:
        errors.append("Unknown page(s): " + ", ".join(sorted(unknown_pages)))
    for key, value in pages.items():
        if key not in PAGE_KEYS:
            continue
        try:
            mode, overrides = _normalize_page_entry(key, value)
        except BuildProfileError as exc:
            errors.extend(str(exc).splitlines())
            continue
        if overrides:
            profile["pages"][key] = {"mode": mode, **overrides}
        else:
            profile["pages"][key] = mode

    features = raw.get("features", {})
    if not isinstance(features, dict):
        errors.append("features must be a JSON object.")
        features = {}
    unknown_features = set(features) - set(FEATURE_KEYS)
    if unknown_features:
        errors.append(
            "Unknown feature(s): " + ", ".join(sorted(unknown_features))
        )
    for key, value in features.items():
        if key not in FEATURE_KEYS:
            continue
        try:
            profile["features"][key] = _as_bool(value, f"features.{key}")
        except BuildProfileError as exc:
            errors.append(str(exc))

    limits = raw.get("limits", {})
    if not isinstance(limits, dict):
        errors.append("limits must be a JSON object.")
        limits = {}
    unknown_limits = set(limits) - set(LIMIT_KEYS)
    if unknown_limits:
        errors.append(
            "Unknown limit(s): " + ", ".join(sorted(unknown_limits))
        )
    for key, value in limits.items():
        if key not in LIMIT_KEYS:
            continue
        try:
            profile["limits"][key] = _as_limit(value, f"limits.{key}")
        except BuildProfileError as exc:
            errors.append(str(exc))

    cooldowns = raw.get("cooldowns", {})
    if not isinstance(cooldowns, dict):
        errors.append("cooldowns must be a JSON object.")
        cooldowns = {}
    unknown_cooldowns = set(cooldowns) - set(COOLDOWN_KEYS)
    if unknown_cooldowns:
        errors.append(
            "Unknown cooldown(s): " + ", ".join(sorted(unknown_cooldowns))
        )
    for key, value in cooldowns.items():
        if key not in COOLDOWN_KEYS:
            continue
        try:
            profile["cooldowns"][key] = _as_seconds(
                value, f"cooldowns.{key}"
            )
        except BuildProfileError as exc:
            errors.append(str(exc))

    # Optional expiry (silent action disable after date).
    raw_expiry = raw.get("disable_actions_after", None)
    if raw_expiry is None or (isinstance(raw_expiry, str) and not raw_expiry.strip()):
        profile["disable_actions_after"] = None
    elif isinstance(raw_expiry, str):
        try:
            # Validate YYYY-MM-DD
            date.fromisoformat(raw_expiry.strip())
            profile["disable_actions_after"] = raw_expiry.strip()
        except ValueError:
            errors.append("disable_actions_after must be null or a YYYY-MM-DD date string.")
    else:
        errors.append("disable_actions_after must be null or a YYYY-MM-DD date string.")

    if errors:
        raise BuildProfileError("\n".join(errors))
    return profile


def read_profile_file(path: str | Path) -> dict[str, Any]:
    """Read and validate one profile file; raises on missing/invalid JSON."""
    target = Path(path)
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise BuildProfileError(
            f"Could not read the build profile '{target}': {exc}"
        ) from exc
    except ValueError as exc:
        raise BuildProfileError(
            f"The build profile '{target}' is not valid JSON: {exc}"
        ) from exc
    return normalize_profile(raw)


def _profile_location() -> Path | None:
    """Return the profile file this process is allowed to read."""
    if getattr(sys, "frozen", False):
        bundle_dir = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return bundle_dir / BUNDLED_PROFILE_NAME
    return Path(__file__).resolve().parent.parent / SOURCE_PROFILE_NAME


_profile_cache: dict[str, Any] | None = None
_profile_source: str = "defaults"


def get_profile() -> dict[str, Any]:
    """Return the active profile, falling back to defaults on any error."""
    global _profile_cache, _profile_source
    if _profile_cache is not None:
        return _profile_cache
    location = _profile_location()
    if location is not None and location.exists():
        try:
            _profile_cache = read_profile_file(location)
            _profile_source = str(location)
            return _profile_cache
        except BuildProfileError as exc:
            logger.warning("Using default build profile: %s", exc)
    _profile_cache = default_profile()
    _profile_source = "defaults"
    return _profile_cache


def reset_profile_cache() -> None:
    """Forget the cached profile (used by tests and the build validator)."""
    global _profile_cache, _profile_source
    _profile_cache = None
    _profile_source = "defaults"


def use_profile(profile: Any) -> dict[str, Any]:
    """Install a validated profile in this process (tests/tooling)."""
    global _profile_cache, _profile_source
    _profile_cache = normalize_profile(profile)
    _profile_source = "in-memory profile"
    return _profile_cache


def profile_source() -> str:
    """Return a human-readable description of where the profile came from."""
    get_profile()
    return _profile_source


def profile_name() -> str:
    return str(get_profile().get("profile_name") or "default")


def _page_entry(key: str) -> Any:
    return get_profile()["pages"].get(str(key), "normal")


def page_mode(key: str) -> str:
    """Return ``normal``, ``locked``, or ``hidden`` for one page key."""
    entry = _page_entry(key)
    if isinstance(entry, dict):
        mode = entry.get("mode", "normal")
    else:
        mode = entry
    return mode if mode in PAGE_MODES else "normal"


def page_available(key: str) -> bool:
    """Return True only when the page is fully open (not locked/hidden)."""
    return page_mode(key) == "normal"


def _page_override(key: str, section: str, name: str) -> Any:
    entry = _page_entry(key)
    if not isinstance(entry, dict):
        return None
    values = entry.get(section)
    if not isinstance(values, dict):
        return None
    return values.get(str(name))


def show_locked_pages_in_navigation() -> bool:
    return bool(
        get_profile()["application"].get(
            "show_locked_pages_in_navigation", True
        )
    )


def page_visible(key: str) -> bool:
    """Return True when the page belongs in the sidebar for this build."""
    mode = page_mode(key)
    if mode == "normal":
        return True
    if mode == "locked":
        return show_locked_pages_in_navigation()
    return False


def page_locked(key: str) -> bool:
    return page_mode(key) == "locked"

def disable_actions_after() -> str | None:
    """Optional YYYY-MM-DD date after which UI actions are silently disabled."""
    val = get_profile().get("disable_actions_after")
    return str(val) if val else None

def actions_disabled_now(today: date | None = None) -> bool:
    """True when configured expiry date has passed (local date > expiry date)."""
    raw = disable_actions_after()
    if not raw:
        return False
    try:
        expiry = date.fromisoformat(raw)
    except Exception:
        return False
    today = today or date.today()
    return today > expiry



def feature_enabled(name: str, page: str | None = None) -> bool:
    """Return whether an optional feature is enabled in this build.

    When ``page`` is supplied, a page-level override can turn the feature off
    for that page only. Page overrides never re-enable a globally disabled
    feature, so a global ``false`` remains a master off switch.
    """
    enabled = bool(get_profile()["features"].get(str(name), True))
    if page is not None:
        override = _page_override(page, "features", name)
        if override is not None:
            enabled = enabled and bool(override)
    return enabled


def require_feature(name: str, page: str | None = None) -> None:
    """Raise :class:`BuildFeatureDisabledError` when a feature is disabled."""
    if feature_enabled(name, page):
        return
    label = FEATURE_LABELS.get(name, name.replace("_", " "))
    label = label[:1].upper() + label[1:]
    page_text = ""
    if page is not None:
        page_label = PAGE_LABELS.get(page, str(page).replace("_", " "))
        page_text = f" for the {page_label} page"
    raise BuildFeatureDisabledError(
        f"{label} is disabled in build profile "
        f"'{profile_name()}'{page_text}. Rebuild a profile that enables it "
        "to use this action."
    )


def limit(name: str, page: str | None = None) -> int:
    """Return one configured limit (``0`` means unlimited).

    A page-level limit only makes the global limit stricter. If the page
    value is ``0``, is higher than the global value, or the global value is
    unlimited, the effective limit is the global value.
    """
    try:
        global_limit = int(get_profile()["limits"].get(str(name), 0) or 0)
    except (TypeError, ValueError):
        global_limit = 0
    if page is None:
        return global_limit
    override = _page_override(page, "limits", name)
    if override is None:
        return global_limit
    try:
        page_limit = int(override)
    except (TypeError, ValueError):
        return global_limit
    if page_limit > 0 and (global_limit <= 0 or page_limit < global_limit):
        return page_limit
    return global_limit


def enforce_limit(
    name: str, current_count: int, page: str | None = None
) -> None:
    """Raise :class:`BuildLimitError` when adding one more record exceeds a limit."""
    maximum = limit(name, page)
    if maximum <= 0:
        return
    try:
        current = int(current_count)
    except (TypeError, ValueError):
        current = 0
    if current >= maximum:
        label = LIMIT_LABELS.get(name, name.replace("_", " "))
        page_text = ""
        if page is not None:
            page_label = PAGE_LABELS.get(page, str(page).replace("_", " "))
            page_text = f" on the {page_label} page"
        raise BuildLimitError(
            f"This build allows at most {maximum} {label}{page_text}. "
            "Delete older records or rebuild with a higher limit."
        )


def check_import_rows(row_count: int, page: str | None = None) -> None:
    """Reject an import that is larger than the configured row limit."""
    maximum = limit("import_rows", page)
    if maximum <= 0:
        return
    try:
        count = int(row_count)
    except (TypeError, ValueError):
        count = 0
    if count > maximum:
        page_text = ""
        if page is not None:
            page_label = PAGE_LABELS.get(page, str(page).replace("_", " "))
            page_text = f" on the {page_label} page"
        raise BuildLimitError(
            f"This build allows at most {maximum} rows in one import"
            f"{page_text}; the selected file has {count}."
        )


def cooldown_seconds(action: str) -> int:
    """Return the configured wait in seconds (``0`` = no cooldown)."""
    key = COOLDOWN_ACTION_KEYS.get(str(action), str(action))
    try:
        return int(get_profile()["cooldowns"].get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0


def describe(profile: dict[str, Any] | None = None) -> list[str]:
    """Return a short human-readable summary used by the build scripts."""
    data = profile if profile is not None else get_profile()
    lines = [f"Profile: {data['profile_name']}"]
    lines.append(
        "Locked pages shown in sidebar: "
        + ("yes" if data["application"]["show_locked_pages_in_navigation"] else "no")
    )
    for key in PAGE_KEYS:
        entry = data["pages"][key]
        if isinstance(entry, dict):
            lines.append(f"  page {key}: {entry.get('mode', 'normal')}")
            for name, flag in entry.get("features", {}).items():
                lines.append(f"    {name}: {'on' if flag else 'OFF'}")
            for name, number in entry.get("limits", {}).items():
                lines.append(
                    f"    limit {name}: {'unlimited' if not number else number}"
                )
        else:
            lines.append(f"  page {key}: {entry}")
    for key in FEATURE_KEYS:
        state = "on" if data["features"][key] else "OFF"
        lines.append(f"  feature {key}: {state}")
    for key in LIMIT_KEYS:
        value = data["limits"][key]
        lines.append(
            f"  limit {key}: {'unlimited' if not value else value}"
        )
    for key in COOLDOWN_KEYS:
        value = data.get("cooldowns", {}).get(key, 0)
        lines.append(
            f"  cooldown {key}: {'off' if not value else f'{value}s'}"
        )
    return lines


def iter_errors(profile: Any) -> Iterable[str]:
    """Yield validation errors without raising (used by tests/tools)."""
    try:
        normalize_profile(profile)
    except BuildProfileError as exc:
        for line in str(exc).splitlines():
            yield line
