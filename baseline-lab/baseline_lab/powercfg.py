"""Read-only powercfg wrappers (Windows). All queries, zero writes.

Power plan processor settings expose AC and DC indices side by side, which
is exactly what the charger-gap scenario (S3) needs.
"""
from __future__ import annotations

import re
import subprocess
import sys
from typing import Optional

IS_WINDOWS = sys.platform == "win32"

# Well-known SUB_PROCESSOR setting GUIDs (stable across locales; powercfg
# output labels are localized, so we key on GUIDs, never on text).
KNOWN_SETTINGS = {
    "be337238-0d82-4146-a960-4f3749d470c7": "perf_boost_mode",
    "5d76a2ca-e8c0-402f-a133-2158492d58ad": "energy_performance_preference",
    "893dee8e-2bef-41e0-89c6-b55d0929964c": "min_processor_state",
    "dea5b893-2df6-42ee-8813-a6b638d1cc10": "max_processor_state",
}

GUID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                     r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")
HEX_RE = re.compile(r"0x([0-9a-fA-F]+)")

BOOST_NAMES = {
    0: "disabled", 1: "enabled", 2: "efficient_enabled",
    3: "aggressive", 4: "efficient_aggressive",
    5: "aggressive_at_guaranteed", 6: "efficient_aggressive_at_guaranteed",
}


def _powercfg(args: list[str], timeout: int = 20) -> Optional[str]:
    if not IS_WINDOWS:
        return None
    try:
        out = subprocess.run(["powercfg"] + args, capture_output=True,
                             timeout=timeout)
        # powercfg writes in the console codepage; GUIDs/hex are ASCII-safe.
        text = out.stdout.decode("utf-8", errors="replace")
        return text if out.returncode == 0 else None
    except Exception:
        return None


def parse_processor_settings(text: str) -> dict:
    """Parse `powercfg /q SCHEME_CURRENT SUB_PROCESSOR` output.

    Locale-independent: blocks are keyed by GUID; inside a block the first
    0xNN hex line is the AC index and the second the DC index (stable
    structure across languages).
    """
    settings: dict[str, dict] = {}
    current_guid: Optional[str] = None
    hex_seen = 0
    for line in text.splitlines():
        g = GUID_RE.search(line)
        if g:
            guid = g.group(1).lower()
            # A line can be the subgroup header or a setting; only start a
            # block if hex values follow. Reset and remember candidate.
            current_guid = guid
            hex_seen = 0
            if guid not in settings:
                settings[guid] = {
                    "name": KNOWN_SETTINGS.get(guid, guid),
                    "ac": None,
                    "dc": None,
                }
            continue
        if current_guid and hex_seen < 2:
            h = HEX_RE.search(line)
            if h:
                val = int(h.group(1), 16)
                if hex_seen == 0:
                    settings[current_guid]["ac"] = val
                else:
                    settings[current_guid]["dc"] = val
                hex_seen += 1
    # Keep only known, meaningful settings (drop subgroup headers with no values).
    out = {}
    for guid, data in settings.items():
        if data["ac"] is None and data["dc"] is None:
            continue
        if guid in KNOWN_SETTINGS:
            out[data["name"]] = data
    return out


def get_active_scheme() -> Optional[str]:
    text = _powercfg(["-getactivescheme"])
    if not text:
        return None
    m = re.search(r"([0-9a-fA-F-]{36})\s*\(([^)]*)\)", text)
    if m:
        return f"{m.group(2)} [{m.group(1).lower()}]"
    return text.strip()


def get_power_settings() -> dict:
    """Active scheme + processor AC/DC settings. {} when unavailable."""
    if not IS_WINDOWS:
        return {"available": False, "reason": "not-windows"}
    text = _powercfg(["-q", "SCHEME_CURRENT", "SUB_PROCESSOR"])
    if text is None:
        return {"available": False, "reason": "powercfg-failed"}
    settings = parse_processor_settings(text)
    boost = settings.get("perf_boost_mode", {})
    epp = settings.get("energy_performance_preference", {})
    return {
        "available": True,
        "active_scheme": get_active_scheme(),
        "settings": settings,
        "summary": {
            "boost_ac": BOOST_NAMES.get(boost.get("ac"), boost.get("ac")),
            "boost_dc": BOOST_NAMES.get(boost.get("dc"), boost.get("dc")),
            "epp_ac": epp.get("ac"),
            "epp_dc": epp.get("dc"),
            "min_state_ac": settings.get("min_processor_state", {}).get("ac"),
            "min_state_dc": settings.get("min_processor_state", {}).get("dc"),
        },
    }
