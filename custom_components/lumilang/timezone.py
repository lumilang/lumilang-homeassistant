"""The panel time contract (lumilang-interfaces HA-40): Home Assistant names the zone, the panel's own clock ticks.

Published retained on `dn/config/time` as `{"tz", "posix"}` when a panel starts and when the time zone
changes, and not retained with `"utc"` added when the panel comes online, when HA starts it and hourly; never a
per-minute tick. `posix` is the zone's rule as newlib's tzset() reads it.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path
import zoneinfo


def _tzif(tz: str) -> bytes | None:
    if not tz or tz.startswith("/") or ".." in tz.split("/"):
        return None
    try:
        return resources.files("tzdata").joinpath("zoneinfo", *tz.split("/")).read_bytes()
    except (ModuleNotFoundError, OSError):
        pass
    for base in zoneinfo.TZPATH:
        try:
            return Path(base, tz).read_bytes()
        except OSError:
            continue
    return None


def posix_rule(tz: str) -> str | None:
    """The POSIX TZ rule of an IANA zone: its TZif footer (RFC 8536 3.3); None for an unknown zone. Blocking."""
    data = _tzif(tz)
    if not data or not data.startswith(b"TZif") or data[4:5] < b"2" or not data.endswith(b"\n"):
        return None
    rule = data[data.rfind(b"\n", 0, len(data) - 1) + 1 : -1].decode("ascii", "replace")
    return rule or None
