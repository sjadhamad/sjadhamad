"""Integration-ish tests: scenarios run read-only and CLI wiring works."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from baseline_lab import scenarios
from baseline_lab.cli import main


def test_s1_runs_and_is_fast():
    # /bin/true exits immediately — proves the spawn/ready path works.
    result = scenarios.s1_launch(target="/bin/true", repeat=2, timeout=10)
    assert result["ok"] is True
    assert result["repeat"] == 2
    assert len(result["times_s"]) == 2
    assert result["summary"]["median"] < 2.0


def test_s1_missing_target():
    result = scenarios.s1_launch(target="/nonexistent/binary", repeat=1)
    assert result["ok"] is False


def test_s2_short_sampling():
    result = scenarios.s2_memory(duration_s=2, interval_s=0.5)
    assert result["ok"] is True
    assert result["summary"]["n_samples"] >= 2
    assert result["summary"]["avail_min_mb"] > 0
    # samples returned for storage
    assert len(result["samples"]) >= 4


def test_s3_charger_capture():
    result = scenarios.s3_charger(duration_s=2)
    assert result["scenario"] == "S3"
    assert result["power_source"] in {"ac", "dc", "unknown"}
    # freq summary may be None on exotic VMs, but structure must exist
    assert "freq_under_load" in result
    assert "power_settings" in result


def test_s3_compare_merge():
    ac = {"power_source": "ac", "temp_c": 50.0,
          "power_settings": {"summary": {
              "boost_ac": "aggressive", "boost_dc": "disabled",
              "epp_ac": 0, "epp_dc": 128}},
          "freq_under_load": {"n": 10, "median": 2400.0, "mean": 2400.0,
                              "sd": 50.0, "cv": 0.02, "min": 2300.0,
                              "max": 2500.0}}
    dc = {"power_source": "dc", "temp_c": 55.0,
          "power_settings": {"summary": {
              "boost_ac": "aggressive", "boost_dc": "disabled",
              "epp_ac": 0, "epp_dc": 128}},
          "freq_under_load": {"n": 10, "median": 1200.0, "mean": 1200.0,
                              "sd": 80.0, "cv": 0.06, "min": 1100.0,
                              "max": 1300.0}}
    cmp = scenarios.s3_compare(ac, dc)
    assert cmp["scenario"] == "S3-compare"
    assert abs(cmp["freq"]["freq_mean_delta_pct"] - 100.0) < 1e-6
    assert cmp["freq"]["significant"] is True
    assert cmp["settings"]["boost_dc"]["differs"] is False


def test_cli_end_to_end(tmp_path, capsys):
    data = str(tmp_path)
    # profile -> s1 -> s2(2s) -> diagnose -> report, all against tmp data-dir
    assert main(["--data-dir", data, "profile"]) == 0
    assert main(["--data-dir", data, "s1", "2"]) == 0
    assert main(["--data-dir", data, "s2", "2", "--interval", "0.5"]) == 0
    assert main(["--data-dir", data, "diagnose"]) == 0
    assert main(["--data-dir", data, "report"]) == 0
    report = (Path(data) / "report.md").read_text(encoding="utf-8")
    assert "تقرير خط الأساس" in report
    assert "S1" in report
    # compare must fail gracefully with missing ac/dc runs
    assert main(["--data-dir", data, "compare"]) == 1
    out = capsys.readouterr().out
    assert json.dumps  # silence linter
    assert "missing" in out


def test_report_sections(tmp_path):
    from baseline_lab.storage import Store
    from baseline_lab.report import build_report
    from baseline_lab.diagnostics import diagnose
    store = Store(tmp_path)
    store.save_run("S1", {"power_source": "dc"}, {
        "ok": True, "target": "/bin/true", "repeat": 5, "cv_ok": True,
        "times_s": [0.01] * 5,
        "summary": {"n": 5, "median": 0.01, "mean": 0.01, "sd": 0.0,
                    "cv": 0.0, "min": 0.01, "max": 0.01}})
    findings = diagnose()
    md = build_report(store, findings, s3_compare=None)
    assert "قراءة فقط" in md
    assert "فرق الشاحن" in md
    assert "برامج بدء التشغيل" in md
    store.close()
