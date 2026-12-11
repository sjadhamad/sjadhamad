"""Scenario runners S1–S4 (read-only: timing/sampling only, no system changes)."""
from __future__ import annotations

import statistics
import subprocess
import sys
import time
from typing import Optional

import psutil

from . import stats
from .context import capture
from .winutil import last_boot_duration_ms

IS_WINDOWS = sys.platform == "win32"


# ---------------------------------------------------------------- S1: launch
def s1_launch(target: Optional[str] = None, repeat: int = 5,
              timeout: float = 60.0) -> dict:
    """S1: cold-ish app launch timing.

    Default target on Windows: notepad.exe (always present, safe).
    Measures: spawn -> first window/process ready heuristic.
    Read-only: starts a program the user could start anyway; closes what we opened.
    """
    if target is None:
        target = "notepad.exe" if IS_WINDOWS else "/bin/true"
    times: list[float] = []
    errors: list[str] = []
    for i in range(repeat):
        t0 = time.perf_counter()
        try:
            proc = subprocess.Popen(
                target, shell=False,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            return {"scenario": "S1", "target": target, "ok": False,
                    "errors": [f"target not found: {target}"], "repeat": 0}
        # Ready heuristic: poll() reaps short-lived children (a zombie would
        # otherwise keep pid_exists True forever); for long-running apps,
        # first observed CPU consumption marks "spawned and running".
        ready = False
        deadline = t0 + timeout
        while time.perf_counter() < deadline:
            if proc.poll() is not None:
                # Exited quickly (console tool) — treat exit as "done".
                ready = True
                break
            try:
                p = psutil.Process(proc.pid)
                if p.cpu_times().user + p.cpu_times().system > 0.001:
                    ready = True
                    break
            except psutil.Error:
                # Process vanished between poll and query — treat as done.
                ready = True
                break
            time.sleep(0.01)
        dt = time.perf_counter() - t0
        if ready:
            times.append(dt)
        else:
            errors.append(f"run {i + 1}: timeout after {timeout}s")
            try:
                psutil.Process(proc.pid).kill()
            except psutil.Error:
                pass
        # Cleanup only what we spawned.
        try:
            proc.poll()
            if proc.returncode is None and psutil.pid_exists(proc.pid):
                # leave user-facing apps running? No: we spawned it, close it.
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass
        time.sleep(0.5)  # cool-down between runs
    summary = stats.summarize(times)
    return {
        "scenario": "S1",
        "target": target,
        "ok": bool(times),
        "repeat": repeat,
        "times_s": [round(t, 3) for t in times],
        "summary": summary,
        "cv_ok": stats.cv_ok(summary),
        "errors": errors,
        "note": "time = spawn -> process consuming CPU (heuristic, ±10ms polling)",
    }


# ------------------------------------------------------- S2: memory sampling
def s2_memory(duration_s: int = 120, interval_s: float = 2.0) -> dict:
    """S2: passive memory sampling during normal use (no load injected).

    Records available RAM, percent used, swap used, page-fault proxy
    (ctx switches are not page faults; we record hard faults via
    psutil.io_counters when available).
    """
    samples: list[tuple[str, str, float]] = []
    t_end = time.time() + duration_s
    io0 = None
    try:
        io0 = psutil.disk_io_counters()
    except Exception:
        pass
    while time.time() < t_end:
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        samples.append((ts, "mem_available_mb", vm.available / 1024 / 1024))
        samples.append((ts, "mem_percent", vm.percent))
        samples.append((ts, "swap_used_mb", sw.used / 1024 / 1024))
        time.sleep(interval_s)
    avail = [v for _, m, v in samples if m == "mem_available_mb"]
    pct = [v for _, m, v in samples if m == "mem_percent"]
    summary = {
        "duration_s": duration_s,
        "n_samples": len(avail),
        "avail_min_mb": round(min(avail), 0) if avail else None,
        "avail_mean_mb": round(statistics.fmean(avail), 0) if avail else None,
        "used_max_pct": round(max(pct), 1) if pct else None,
        "pressure_episodes": sum(1 for p in pct if p >= 85),
    }
    return {"scenario": "S2", "ok": bool(samples), "summary": summary,
            "samples": samples}


# --------------------------------------------------- S3: charger-gap compare
def s3_charger(duration_s: int = 30) -> dict:
    """S3: capture power settings + CPU frequency behaviour on CURRENT source.

    Run once on AC and once on DC; `compare` merges the two.
    Also runs a short spin-load to observe real frequency under load.
    """
    ctx = capture(power_settings=True)
    # Short spin load: sample frequency while one busy thread runs.
    freqs: list[float] = []
    import threading
    stop = threading.Event()

    def burn():
        x = 0
        while not stop.is_set():
            x = (x * 1103515245 + 12345) % 2147483647

    th = threading.Thread(target=burn, daemon=True)
    th.start()
    t_end = time.time() + duration_s
    while time.time() < t_end:
        f = psutil.cpu_freq()
        if f and f.current:
            freqs.append(float(f.current))
        time.sleep(1.0)
    stop.set()
    th.join(timeout=2)
    freq_summary = stats.summarize(freqs)
    return {
        "scenario": "S3",
        "ok": bool(ctx.get("power_settings", {}).get("available")) or bool(freqs),
        "power_source": ctx.get("power_source"),
        "power_settings": ctx.get("power_settings"),
        "freq_under_load": freq_summary,
        "temp_c": ctx.get("cpu_temp_c"),
        "battery_pct": ctx.get("battery_pct"),
        "note": "run once on AC and once on DC, then: baseline-lab compare",
    }


def s3_compare(ac_run: dict, dc_run: dict) -> dict:
    """Merge two S3 runs (one 'ac', one 'dc') into a charger-gap verdict."""
    ac_f = ac_run.get("freq_under_load") or {}
    dc_f = dc_run.get("freq_under_load") or {}
    ac_settings = (ac_run.get("power_settings") or {}).get("summary", {})
    dc_settings = (dc_run.get("power_settings") or {}).get("summary", {})
    deltas = {}
    if ac_f.get("mean") and dc_f.get("mean"):
        deltas["freq_mean_delta_pct"] = stats.pct_delta(
            dc_f["mean"], ac_f["mean"])
        deltas["significant"] = stats.significant(ac_f, dc_f)
    setting_diffs = {}
    for key in ("boost_ac", "boost_dc", "epp_ac", "epp_dc",
                "min_state_ac", "min_state_dc"):
        a, d = ac_settings.get(key), dc_settings.get(key)
        if a is not None or d is not None:
            setting_diffs[key] = {"ac": a, "dc": d,
                                  "differs": a != d}
    return {
        "scenario": "S3-compare",
        "freq": deltas,
        "settings": setting_diffs,
        "ac_freq_mean_mhz": ac_f.get("mean"),
        "dc_freq_mean_mhz": dc_f.get("mean"),
        "ac_temp_c": ac_run.get("temp_c"),
        "dc_temp_c": dc_run.get("temp_c"),
    }


# ------------------------------------------------------------ S4: boot time
def s4_boot() -> dict:
    """S4: boot duration from Event Log (Windows), uptime fallback elsewhere."""
    data = last_boot_duration_ms()
    if data is None:
        return {"scenario": "S4", "ok": False,
                "errors": ["boot diagnostics unavailable on this OS"]}
    return {"scenario": "S4", "ok": data.get("boot_time_ms") is not None,
            **data}
