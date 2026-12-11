"""Windows-only read helpers (guarded, never raise, return None on other OS).

Everything here is strictly read-only: CIM queries, registry reads,
event-log reads. No writes, no state changes.
"""
from __future__ import annotations

import json
import sys
from typing import Optional

from .context import _run_ps

IS_WINDOWS = sys.platform == "win32"


def windows_profile() -> Optional[dict]:
    """One-shot CIM snapshot: model, BIOS, GPU, OS build, disk health."""
    if not IS_WINDOWS:
        return None
    script = (
        "$cs = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue; "
        "$bios = Get-CimInstance Win32_BIOS -ErrorAction SilentlyContinue; "
        "$os = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue; "
        "$gpu = Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | "
        "Select-Object -First 1; "
        "$disk = Get-PhysicalDisk -ErrorAction SilentlyContinue | "
        "Select-Object FriendlyName, HealthStatus, MediaType, @{n='SizeGB';e={[math]::Round($_.Size/1GB,0)}}; "
        "$o = [ordered]@{ "
        "manufacturer = $cs.Manufacturer; model = $cs.Model; "
        "bios = $bios.SMBIOSBIOSVersion; bios_date = $bios.ReleaseDate; "
        "os_build = $os.BuildNumber; os_caption = $os.Caption; "
        "gpu = $gpu.Name; "
        "disks = @($disk) "
        "} ; $o | ConvertTo-Json -Compress -Depth 4"
    )
    raw = _run_ps(script, timeout=20)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    if isinstance(data.get("disks"), dict):
        data["disks"] = [data["disks"]]
    return data


def startup_entries() -> Optional[list[dict]]:
    """Read startup programs (HKCU/HKLM Run keys + Startup folder). Read-only."""
    if not IS_WINDOWS:
        return None
    script = (
        "$out = @(); "
        "foreach ($path in @("
        "'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run', "
        "'HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run', "
        "'HKLM:\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Run'"
        ")) { "
        "  $k = Get-Item $path -ErrorAction SilentlyContinue; "
        "  if ($k) { foreach ($n in $k.GetValueNames()) { "
        "    $out += [pscustomobject]@{source=$path; name=$n; "
        "value=[string]$k.GetValue($n)} } } "
        "}; "
        "$sf = @(\"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\", "
        "\"$env:ProgramData\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\"); "
        "foreach ($d in $sf) { if (Test-Path $d) { "
        "  Get-ChildItem $d -File -ErrorAction SilentlyContinue | ForEach-Object { "
        "    $out += [pscustomobject]@{source='startup-folder'; "
        "name=$_.Name; value=$_.FullName} } } }; "
        "$out | ConvertTo-Json -Compress"
    )
    raw = _run_ps(script, timeout=20)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    if isinstance(data, dict):
        data = [data]
    return data


def last_boot_duration_ms() -> Optional[dict]:
    """Boot duration from Diagnostics-Performance event 100 (read-only).

    Falls back to last-boot timestamp only when the event is unavailable;
    duration is then honestly reported as unknown.
    """
    if not IS_WINDOWS:
        return None
    script = (
        "$e = Get-WinEvent -LogName 'Microsoft-Windows-Diagnostics-Performance/Operational' "
        "-ErrorAction SilentlyContinue | Where-Object Id -eq 100 | "
        "Select-Object -First 1; "
        "if ($e) { $e.ToXml() }"
    )
    raw = _run_ps(script, timeout=25)
    if raw and "<Event" in raw:
        import re
        m = re.search(r'Data Name="BootTime">(\d+)<', raw)
        t = re.search(r'Data Name="BootScore">(\d+)<', raw)
        if m:
            return {
                "boot_time_ms": int(m.group(1)),
                "boot_score": int(t.group(1)) if t else None,
                "source": "diagnostics-performance/event-100",
            }
    # Fallback: uptime only, duration unknown (stated as such in the report).
    import time
    import psutil
    return {
        "boot_time_ms": None,
        "last_boot_unix": psutil.boot_time(),
        "uptime_s": round(time.time() - psutil.boot_time(), 0),
        "source": "uptime-fallback",
    }
