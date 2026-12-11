"""Markdown report generation from stored runs + findings."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from . import __version__


def _fmt(v, suffix: str = "") -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.1f}{suffix}"
    return f"{v}{suffix}"


def build_report(store, findings: list[dict],
                 s3_compare: Optional[dict] = None) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# تقرير خط الأساس — baseline-lab",
        "",
        f"- **الإصدار:** {__version__} (قراءة فقط — لا تغييرات على النظام)",
        f"- **تاريخ التقرير:** {now}",
        f"- **قاعدة البيانات:** `{store.db_path}`",
        "",
        "## 1. التشخيص (قواعد حتمية، كل بند بأدلته)",
        "",
    ]
    if findings:
        lines.append("| # | النتيجة | الثقة | الأدلة | الخطوة التالية |")
        lines.append("|---|---|---|---|---|")
        for i, f in enumerate(findings, 1):
            ev = ", ".join(f"{k}={v}" for k, v in f["evidence"].items()) or "—"
            lines.append(f"| {i} | {f['title']} | {f['confidence']} | "
                         f"`{ev}` | {f['next_step']} |")
    else:
        lines.append("_لا توجد نتائج تشخيص بعد — شغّل `diagnose`._")
    lines.append("")

    # --- S1 ---------------------------------------------------------------
    s1 = store.latest("S1")
    lines.append("## 2. S1 — زمن فتح التطبيق")
    lines.append("")
    if s1:
        r = s1["result"]
        s = r.get("summary") or {}
        lines.append(f"- الهدف: `{r.get('target')}` — "
                     f"**{r.get('repeat')}** تكرارات، "
                     f"الجهاز: {s1['context'].get('power_source')}")
        lines.append(f"- الوسيط: **{_fmt(s.get('median'), 's')}** | "
                     f"المتوسط: {_fmt(s.get('mean'), 's')} | "
                     f"SD: {_fmt(s.get('sd'), 's')} | "
                     f"CV: {_fmt((s.get('cv') or 0) * 100, '%')}")
        cv_ok = r.get("cv_ok")
        verdict = ("مقبول (CV≤10%)" if cv_ok else
                   "غير مستقر (CV>10%)" if cv_ok is False else "غير معروف")
        lines.append(f"- جودة القياس: **{verdict}**")
        if r.get("times_s"):
            lines.append(f"- الخام: `{r['times_s']}`")
    else:
        lines.append("_لم يُشغَّل بعد: `python -m baseline_lab s1`_")
    lines.append("")

    # --- S2 ---------------------------------------------------------------
    s2 = store.latest("S2")
    lines.append("## 3. S2 — ضغط الذاكرة (عينات سلبية)")
    lines.append("")
    if s2:
        s = s2["result"].get("summary") or {}
        lines.append(f"- مدة المراقبة: {s.get('duration_s')}s، "
                     f"عينات: {s.get('n_samples')}")
        lines.append(f"- أقل ذاكرة متاحة: **{_fmt(s.get('avail_min_mb'), ' MB')}** | "
                     f"أعلى استخدام: **{_fmt(s.get('used_max_pct'), '%')}** | "
                     f"فصول ضغط (≥85%): {s.get('pressure_episodes')}")
    else:
        lines.append("_لم يُشغَّل: `python -m baseline_lab s2`_")
    lines.append("")

    # --- S3 ---------------------------------------------------------------
    lines.append("## 4. S3 — فرق الشاحن (السؤال الأساسي)")
    lines.append("")
    if s3_compare:
        c = s3_compare
        lines.append(f"- متوسط التردد تحت الحمل: "
                     f"شاحن **{_fmt(c.get('ac_freq_mean_mhz'), ' MHz')}** ↔ "
                     f"بطارية **{_fmt(c.get('dc_freq_mean_mhz'), ' MHz')}**")
        if c.get("freq", {}).get("freq_mean_delta_pct") is not None:
            sig = c["freq"].get("significant")
            sig_txt = ("ذو دلالة (>2SD)" if sig else
                       "غير ذي دلالة (ضمن الضوضاء)" if sig is False else "غير محسوب")
            lines.append(f"- فرق الشاحن: "
                         f"**{_fmt(c['freq']['freq_mean_delta_pct'], '%')}** — {sig_txt}")
        diff_settings = [k for k, v in c.get("settings", {}).items()
                         if v.get("differs")]
        if diff_settings:
            lines.append(f"- إعدادات طاقة تختلف بين الوضعين: "
                         f"`{', '.join(diff_settings)}`")
        else:
            lines.append("- إعدادات الطاقة متطابقة بين الوضعين "
                         "(الفرق إن وُجد سلوك/حرارة لا سياسة)")
    else:
        lines.append("_لبناء المقارنة: شغّل `s3` على الشاحن، ثم على البطارية، "
                     "ثم `compare`._")
    lines.append("")

    # --- S4 ---------------------------------------------------------------
    s4 = store.latest("S4")
    lines.append("## 5. S4 — زمن الإقلاع")
    lines.append("")
    if s4:
        r = s4["result"]
        if r.get("boot_time_ms") is not None:
            lines.append(f"- زمن الإقلاع: **{r['boot_time_ms'] / 1000:.1f}s** "
                         f"(المصدر: {r.get('source')})")
        elif r.get("uptime_s") is not None:
            lines.append(f"- زمن الإقلاع غير متاح من السجل — "
                         f"التشغيل الحالي: {_fmt(r.get('uptime_s'), 's')} "
                         f"(المصدر: {r.get('source')})")
        else:
            lines.append(f"- زمن الإقلاع غير متاح على هذا النظام "
                         f"(يُقرأ من سجل Diagnostics-Performance على Windows).")
    else:
        lines.append("_لم يُشغَّل: `python -m baseline_lab s4`_")
    lines.append("")

    # --- Startup -----------------------------------------------------------
    from .winutil import startup_entries
    entries = startup_entries()
    lines.append("## 6. برامج بدء التشغيل (قراءة فقط)")
    lines.append("")
    if entries is None:
        lines.append("_غير متاح على هذا النظام (يُقرأ على Windows)._")
    elif not entries:
        lines.append("_لا عناصر مسجلة في مفاتيح Run أو مجلد Startup._")
    else:
        lines.append(f"**{len(entries)}** عنصر:")
        lines.append("")
        lines.append("| المصدر | الاسم | الأمر |")
        lines.append("|---|---|---|")
        for e in entries:
            val = str(e.get("value", "")).replace("|", "\\|")
            if len(val) > 80:
                val = val[:77] + "..."
            lines.append(f"| {e.get('source', '—')} | {e.get('name', '—')} | "
                         f"`{val}` |")
    lines.append("")
    lines += [
        "---",
        "",
        "**ملاحظة صدق:** هذا تقرير قياس فقط. أي رقم هنا ليس ادعاء تحسين. "
        "التغييرات (إن وافق عليها لاحقاً) تُقاس قبل/بعد بالبروتوكول نفسه.",
        "",
    ]
    return "\n".join(lines)
