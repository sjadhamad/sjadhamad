"""Rule-based diagnostics (blueprint Phase 2 core): detect bottleneck, confidence.

Pure rules first (deterministic, testable on a weak device) — no ML in v0.1.
Every finding carries: evidence (numbers), confidence, and next measurement.
"""
from __future__ import annotations

from typing import Optional


def _finding(code: str, title: str, confidence: str, evidence: dict,
             next_step: str) -> dict:
    return {"code": code, "title": title, "confidence": confidence,
            "evidence": evidence, "next_step": next_step}


def diagnose(context: Optional[dict] = None,
             s2_result: Optional[dict] = None,
             s3_result: Optional[dict] = None,
             s1_result: Optional[dict] = None,
             startup_count: Optional[int] = None) -> list[dict]:
    findings: list[dict] = []

    # --- RAM pressure (S2) ------------------------------------------------
    if s2_result and s2_result.get("ok"):
        s = s2_result["summary"]
        if s.get("used_max_pct", 0) >= 90:
            findings.append(_finding(
                "ram_pressure_high",
                "ضغط ذاكرة مرتفع أثناء الاستخدام العادي",
                "high" if s["pressure_episodes"] > 3 else "medium",
                {"max_used_pct": s["used_max_pct"],
                 "avail_min_mb": s["avail_min_mb"],
                 "pressure_episodes": s["pressure_episodes"]},
                "شغّل S2 مع فتح ألسنة المتصفح المعتادة لقياس أثرها مباشرة",
            ))
        elif s.get("used_max_pct", 0) >= 75:
            findings.append(_finding(
                "ram_pressure_moderate",
                "ضغط ذاكرة متوسط — قريب من الحد",
                "medium",
                {"max_used_pct": s["used_max_pct"],
                 "avail_min_mb": s["avail_min_mb"]},
                "راقب برامج بدء التشغيل (startup_entries) — الأثر الأكبر هنا",
            ))

    # --- Charger gap (S3 settings) ---------------------------------------
    if s3_result:
        ps = s3_result.get("power_settings") or {}
        summary = ps.get("summary") or {}
        boost_dc = summary.get("boost_dc")
        epp_dc, epp_ac = summary.get("epp_dc"), summary.get("epp_ac")
        if boost_dc == "disabled" and summary.get("boost_ac") not in (None, "disabled"):
            findings.append(_finding(
                "boost_off_on_dc",
                "وضع الترفيع (Boost) معطّل على البطارية فقط",
                "high",
                {"boost_ac": summary.get("boost_ac"), "boost_dc": boost_dc},
                "شغّل S3 على الشاحن ثم على البطارية لقياس أثره على التردد الفعلي",
            ))
        if epp_dc is not None and epp_ac is not None and epp_dc > epp_ac:
            findings.append(_finding(
                "epp_bias_dc",
                "تفضيل كفاءة الطاقة (EPP) أقوى على البطارية — سلوك متوقع",
                "medium",
                {"epp_ac": epp_ac, "epp_dc": epp_dc},
                "قياس S3 على الوضعين قبل أي تغيير؛ الفرق المتوقع في حدود 5–15%",
            ))
        if s3_result.get("temp_c") is not None and s3_result["temp_c"] >= 90:
            findings.append(_finding(
                "thermal_high",
                "حرارة مرتفعة أثناء الحمل القصير",
                "medium" if s3_result["temp_c"] < 95 else "high",
                {"temp_c": s3_result["temp_c"]},
                "شغّل S3 مرة ثانية بعد استقرار الجهاز (بارد) للمقارنة",
            ))
        if s3_result.get("power_source") == "dc":
            # user's headline symptom: slow on battery
            findings.append(_finding(
                "dc_context",
                "قياس حالي على البطارية — السياق الذي أبلغت عن البطء فيه",
                "info",
                {"battery_pct": s3_result.get("battery_pct")},
                "كرّر نفس القياس على الشاحن لبناء المقارنة",
            ))

    # --- Startup load ------------------------------------------------------
    if startup_count is not None:
        if startup_count >= 10:
            findings.append(_finding(
                "startup_heavy",
                "عدد عناصر بدء تشغيل كبير",
                "medium",
                {"startup_entries": startup_count},
                "راجع القائمة يدوياً — أي إيقاف سيكون قراراً مستقبلياً (خارج MVP)",
            ))
        elif startup_count >= 5:
            findings.append(_finding(
                "startup_moderate",
                "عدد برامج بدء تشغيل متوسط",
                "low",
                {"startup_entries": startup_count},
                "توثيق القائمة فقط في هذه المرحلة",
            ))

    # --- S1 timing ---------------------------------------------------------
    if s1_result and s1_result.get("ok"):
        s = s1_result.get("summary") or {}
        if s.get("median") and s["median"] > 5.0:
            findings.append(_finding(
                "launch_slow",
                "زمن فتح التطبيق مرتفع (>5 ثوانٍ)",
                "medium" if s.get("cv_ok") is not False else "low",
                {"median_s": s["median"], "cv": s.get("cv")},
                "قارن على الشاحن vs البطارية (S1 على كل وضع)",
            ))
        if s1_result.get("cv_ok") is False:
            findings.append(_finding(
                "s1_noisy",
                "قياس S1 غير مستقر (CV > 10%) — لا تُعتمد نتائجه بعد",
                "info",
                {"cv": s.get("cv")},
                "أعد الجلسة في وقت هادئ؛ لا تُتخذ أي قرار من قياس ضوضائي",
            ))

    if not findings:
        findings.append(_finding(
            "no_signal",
            "لا إشارة اختناق واضحة من القياسات المتاحة",
            "info",
            {},
            "أكمل S2 (مدة أطول مع استخدامك الحقيقي) ثم S1 على الوضعين",
        ))
    return findings
