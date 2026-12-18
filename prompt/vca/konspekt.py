"""Yozma konspektni (summary.notes) o'qishga qulay Markdown matnga aylantiradi -> konspekt.md"""
from __future__ import annotations

from .video import fmt_ts

LABELS = {
    "uz": dict(title="Konspekt", about="Video nima haqida", sections="Bo'limlar bo'yicha", takeaways="Asosiy xulosalar",
               terms="Atamalar", events="Asosiy voqealar", video="Video", duration="davomiyligi", none="—",
               note="Konspekt avtomatik yaratilgan va video dalillari bilan tekshirilgan"),
    "en": dict(title="Study notes", about="What the video is about", sections="By section", takeaways="Key takeaways",
               terms="Terms", events="Key events", video="Video", duration="duration", none="—",
               note="Generated automatically and checked against the video evidence"),
    "ru": dict(title="Конспект", about="О чём видео", sections="По разделам", takeaways="Главные выводы",
               terms="Термины", events="Ключевые события", video="Видео", duration="длительность", none="—",
               note="Создан автоматически и проверен по данным видео"),
}


def render_markdown(report: dict) -> str:
    sm = report["summary"]
    n = sm["notes"]
    L = LABELS.get(report.get("language", "uz"), LABELS["uz"])
    v = report["verification"]
    out = [f"# {L['title']}: {sm['title']}", "",
           f"*{L['video']}: {report['video']['filename']}, {L['duration']} {fmt_ts(report['video']['duration_sec'])}. "
           f"{L['note']} (grounding {v['grounding_score']}).*", "",
           f"## {L['about']}", "", n["overview"], ""]
    out += [f"## {L['sections']}", ""]
    for s in n["sections"]:
        out.append(f"### {fmt_ts(s['start_sec'])}–{fmt_ts(s['end_sec'])} · {s['heading']}")
        out += [f"- {p}" for p in s["points"]] + [""]
    if sm["key_events"]:
        out += [f"## {L['events']}", ""]
        out += [f"- **{fmt_ts(e['start_sec'])}** — {e['title']}: {e['description']}" for e in sm["key_events"]] + [""]
    out += [f"## {L['takeaways']}", ""]
    out += [f"{i}. {t}" for i, t in enumerate(n["key_takeaways"], 1)] or [L["none"]]
    out.append("")
    if n["terms"]:
        out += [f"## {L['terms']}", ""] + [f"- **{t['term']}** — {t['definition']}" for t in n["terms"]] + [""]
    return "\n".join(out)
