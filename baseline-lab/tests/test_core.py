import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from baseline_lab import stats
from baseline_lab.diagnostics import diagnose
from baseline_lab.powercfg import parse_processor_settings
from baseline_lab.storage import Store


# ---------------------------------------------------------------- stats
def test_summarize_basic():
    s = stats.summarize([1.0, 2.0, 3.0])
    assert s["n"] == 3
    assert s["median"] == 2.0
    assert s["mean"] == 2.0


def test_summarize_empty():
    assert stats.summarize([]) is None


def test_cv_ok_threshold():
    tight = stats.summarize([2.0, 2.02, 1.98])
    assert stats.cv_ok(tight) is True
    loose = stats.summarize([1.0, 3.0, 5.0])
    assert stats.cv_ok(loose) is False
    assert stats.cv_ok(None) is None


def test_significant_rule():
    a = stats.summarize([10.0, 10.1, 9.9, 10.0, 10.05])
    b = stats.summarize([12.0, 12.1, 11.9, 12.0, 12.05])
    assert stats.significant(a, b) is True
    c = stats.summarize([10.0, 10.4, 9.6, 10.2, 9.8])
    d = stats.summarize([10.1, 10.5, 9.7, 10.3, 9.9])
    assert stats.significant(c, d) is False
    assert stats.significant(a, None) is None


def test_pct_delta():
    assert stats.pct_delta(100, 110) == 10.0
    assert stats.pct_delta(0, 5) is None


# ------------------------------------------------------- powercfg parsing
SAMPLE_POWERCFG = """
Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (High performance)

  GUID Alias: SUB_PROCESSOR

    GUID Alias: PERFBOOSTMODE
      Power Setting GUID: be337238-0d82-4146-a960-4f3749d470c7  (Processor performance boost mode)
        Current AC Power Setting Index: 0x00000002
        Current DC Power Setting Index: 0x00000000

    GUID Alias: PERFEPP
      Power Setting GUID: 5d76a2ca-e8c0-402f-a133-2158492d58ad  (Energy Performance Preference)
        Current AC Power Setting Index: 0x00000000
        Current DC Power Setting Index: 0x00000080

    GUID Alias: PERFMINPROCSTATE
      Power Setting GUID: 893dee8e-2bef-41e0-89c6-b55d0929964c  (Processor performance minimum processor state)
        Current AC Power Setting Index: 0x00000005
        Current DC Power Setting Index: 0x00000005

    GUID Alias: PERFMAXPROCSTATE
      Power Setting GUID: dea5b893-2df6-42ee-8813-a6b638d1cc10  (Processor performance maximum processor state)
        Current AC Power Setting Index: 0x00000064
        Current DC Power Setting Index: 0x00000064
"""


def test_parse_processor_settings():
    out = parse_processor_settings(SAMPLE_POWERCFG)
    assert out["perf_boost_mode"]["ac"] == 2
    assert out["perf_boost_mode"]["dc"] == 0
    assert out["energy_performance_preference"]["ac"] == 0
    assert out["energy_performance_preference"]["dc"] == 128
    assert out["min_processor_state"]["ac"] == 5
    assert out["max_processor_state"]["dc"] == 100


def test_parse_empty():
    assert parse_processor_settings("") == {}


# -------------------------------------------------------------- storage
def test_store_roundtrip(tmp_path):
    store = Store(tmp_path)
    rid = store.save_run("S1", {"power_source": "ac"},
                         {"ok": True, "summary": {"median": 1.2}},
                         power_source="ac")
    assert rid >= 1
    latest = store.latest("S1", power_source="ac")
    assert latest is not None
    assert latest["result"]["summary"]["median"] == 1.2
    assert store.latest("S1", power_source="dc") is None
    assert store.latest("S1")["id"] == rid
    hist = store.history("S1")
    assert len(hist) == 1
    store.close()


def test_store_samples(tmp_path):
    store = Store(tmp_path)
    rid = store.save_run("S2", {}, {"ok": True})
    store.save_samples(rid, [("2026-12-11T00:00:00", "mem_percent", 55.5)])
    row = store.conn.execute(
        "SELECT value FROM samples WHERE run_id=?", (rid,)).fetchone()
    assert row["value"] == 55.5
    store.close()


# ---------------------------------------------------------- diagnostics
def test_diagnose_ram_pressure():
    s2 = {"ok": True, "summary": {
        "used_max_pct": 95.0, "avail_min_mb": 300.0,
        "pressure_episodes": 6, "duration_s": 120, "n_samples": 60}}
    findings = diagnose(s2_result=s2)
    codes = [f["code"] for f in findings]
    assert "ram_pressure_high" in codes
    f = next(x for x in findings if x["code"] == "ram_pressure_high")
    assert f["confidence"] == "high"
    assert f["evidence"]["max_used_pct"] == 95.0


def test_diagnose_boost_off_on_dc():
    s3 = {"power_source": "dc", "temp_c": 55.0, "battery_pct": 60.0,
          "power_settings": {"summary": {
              "boost_ac": "aggressive", "boost_dc": "disabled",
              "epp_ac": 0, "epp_dc": 128}}}
    findings = diagnose(s3_result=s3)
    codes = [f["code"] for f in findings]
    assert "boost_off_on_dc" in codes
    assert "epp_bias_dc" in codes
    assert "dc_context" in codes


def test_diagnose_no_signal():
    findings = diagnose()
    assert len(findings) == 1
    assert findings[0]["code"] == "no_signal"


def test_diagnose_s1_noisy():
    s1 = {"ok": True, "repeat": 5, "cv_ok": False,
          "summary": {"median": 2.0, "cv": 0.35}}
    findings = diagnose(s1_result=s1)
    codes = [f["code"] for f in findings]
    assert "s1_noisy" in codes


def test_diagnose_every_finding_has_fields():
    s2 = {"ok": True, "summary": {
        "used_max_pct": 92.0, "avail_min_mb": 200.0,
        "pressure_episodes": 5, "duration_s": 60, "n_samples": 30}}
    s3 = {"power_source": "dc", "temp_c": 96.0,
          "power_settings": {"summary": {
              "boost_ac": "enabled", "boost_dc": "disabled",
              "epp_ac": 0, "epp_dc": 64}}}
    for f in diagnose(s2_result=s2, s3_result=s3, startup_count=12):
        assert set(f) == {"code", "title", "confidence", "evidence",
                          "next_step"}
        assert f["confidence"] in {"high", "medium", "low", "info"}
