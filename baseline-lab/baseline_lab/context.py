"""Context capture: power source, battery, frequencies, temperature (best effort).

Every measurement run stores this context so results are comparable
(blueprint controlled variables: charger state, uptime, ...).
"""
from __future__ import annotations

import platform
import subprocess
import sys
import time
from typing import Optional

import psutil

from .powercfg import get_power_settings

IS_WINDOWS = sys.platform == "win32"


def _run_ps(script: str, timeout: int = 15) -> Optional[str]:
    """Run a PowerShell snippet and return stdout, or None (never raises)."""
    if not IS_WINDOWS:
        return None
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=timeout, encoding="utf-8",
            errors="replace",
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        return None
    return None


def power_source() -> str:
    """'ac' | 'dc' | 'unknown' — from psutil (works on Windows laptops)."""
    try:
        bat = psutil.sensors_battery()
    except Exception:
        return "unknown"
    if bat is None:
        return "unknown"
    return "ac" if bat.power_plugged else "dc"


def battery_percent() -> Optional[float]:
    try:
        bat = psutil.sensors_battery()
    except Exception:
        return None
    return None if bat is None else round(float(bat.percent), 1)


def cpu_freq() -> dict:
    try:
        f = psutil.cpu_freq()
    except Exception:
        f = None
    if f is None:
        return {"current_mhz": None, "min_mhz": None, "max_mhz": None}
    return {
        "current_mhz": round(float(f.current), 0) if f.current else None,
        "min_mhz": round(float(f.min), 0) if f.min else None,
        "max_mhz": round(float(f.max), 0) if f.max else None,
    }


def cpu_temp_c() -> Optional[float]:
    """CPU/thermal-zone temperature in °C (Windows: ACPI WMI, best effort).

    psutil does not expose temperatures on Windows (GitHub psutil#1280),
    so we query MSAcpi_ThermalZoneTemperature; many laptops expose it,
    some do not. Returns None when unavailable — never guessed.
    """
    if not IS_WINDOWS:
        try:
            temps = psutil.sensors_temperatures()
            for entries in temps.values():
                for e in entries:
                    if e.current:
                        return round(float(e.current), 1)
        except Exception:
            return None
        return None
    raw = _run_ps(
        "(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature "
        "-ErrorAction SilentlyContinue | Select-Object -First 1 "
        "-ExpandProperty CurrentTemperature)"
    )
    if not raw:
        return None
    try:
        # Value is in tenths of Kelvin.
        return round(float(raw.strip()) / 10.0 - 273.15, 1)
    except ValueError:
        return None


def capture(power_settings: bool = True) -> dict:
    """Full context snapshot stored with every run."""
    vm = psutil.virtual_memory()
    freq = cpu_freq()
    ctx = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "machine": platform.machine(),
        "power_source": power_source(),
        "battery_pct": battery_percent(),
        "uptime_s": round(time.time() - psutil.boot_time(), 0),
        "cpu_percent": psutil.cpu_percent(interval=0.5),
        "cpu_freq": freq,
        "cpu_temp_c": cpu_temp_c(),
        "mem_total_mb": round(vm.total / 1024 / 1024, 0),
        "mem_available_mb": round(vm.available / 1024 / 1024, 0),
        "mem_percent": vm.percent,
        "swap_used_mb": round((psutil.swap_memory().used if psutil.swap_memory() else 0) / 1024 / 1024, 0),
    }
    if power_settings:
        ctx["power_settings"] = get_power_settings()
    return ctx
