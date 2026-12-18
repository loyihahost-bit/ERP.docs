"""Buyruq satri interfeysi.

    python -m vca analyze video.mp4 [--srt sub.srt] [--lang uz|en|ru] [--offline] [--out DIR]
    python -m vca schema            # strukturaviy chiqish sxemalarini chop etish
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Settings
from .llm import LLMError
from .pipeline import analyze
from .schemas import SCENE_BATCH_SCHEMA, SUMMARY_SCHEMA, VERIFIER_SCHEMA
from .video import VideoError, fmt_ts


def _print_report(r: dict) -> None:
    v = r["video"]
    print(f"\n=== {v['filename']} | {fmt_ts(v['duration_sec'])} | {len(r['scenes'])} sahna ===")
    for s in r["scenes"]:
        a = s.get("analysis") or {}
        star = " ★" if a.get("is_key_event") else ""
        desc = a.get("visual_description", f"motion={s['motion_score']} brightness={s['mean_brightness']}")
        print(f"  {s['scene_id']} [{fmt_ts(s['start_sec'])}–{fmt_ts(s['end_sec'])}]{star} {desc}")
    sm = r.get("summary")
    if sm:
        print(f"\nSarlavha: {sm['title']}\nQisqa: {sm['short_summary']}\n\nBatafsil: {sm['detailed_summary']}")
        print("\nAsosiy voqealar:")
        for e in sm["key_events"]:
            print(f"  {e['event_id']} {fmt_ts(e['start_sec'])} ({e['scene_id']}) {e['title']} — {e['confidence']}")
        ver = r["verification"]
        print(f"\nTekshiruv: {'PASS' if ver['passed'] else 'FAIL'} | grounding={ver['grounding_score']} | "
              f"urinishlar={ver['rounds']}")
    for w in r["warnings"]:
        print(f"⚠ {w}")
    if r.get("konspekt_md"):
        print("\n" + "=" * 70 + "\n" + r["konspekt_md"] + "=" * 70)
    print(f"\nHisobot: {r['output_dir']}/report.json  ({r['elapsed_sec']} s)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vca", description="AI Video Content Analyzer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="videoni tahlil qilish")
    a.add_argument("video")
    a.add_argument("--srt", help="subtitr fayli (.srt/.vtt)")
    a.add_argument("--lang", default="uz", choices=["uz", "en", "ru"])
    a.add_argument("--offline", action="store_true", help="faqat sahna aniqlash (API'siz)")
    a.add_argument("--out", help="natija papkasi")
    a.add_argument("--model", help="Claude modeli (standart: claude-opus-5-5)")
    a.add_argument("--json", action="store_true", help="to'liq JSON hisobotni chop etish")
    a.add_argument("--no-asr", action="store_true", help="subtitr bo'lmasa ham nutqni aniqlamaslik")
    a.add_argument("--speech-lang", default=None, choices=["uz", "ru", "en", "auto"], help="videodagi nutq tili (standart: uz)")
    a.add_argument("--reuse-scenes", metavar="REPORT_JSON",
                   help="oldingi report.json dagi sahna tahlillaridan foydalanish (faqat xulosa qayta yoziladi)")
    sub.add_parser("schema", help="JSON sxemalarni chop etish")
    args = ap.parse_args(argv)

    if args.cmd == "schema":
        print(json.dumps({"scene_batch": SCENE_BATCH_SCHEMA, "summary": SUMMARY_SCHEMA,
                          "verifier": VERIFIER_SCHEMA}, indent=2))
        return 0

    st = Settings()
    if args.model:
        st.model = args.model
    if args.no_asr:
        st.asr = False
    if args.speech_lang:
        st.asr_language = args.speech_lang
    try:
        r = analyze(args.video, args.srt, args.lang, st, Path(args.out) if args.out else None,
                    offline=args.offline, progress=lambda m: print(f"… {m}", file=sys.stderr),
                    reuse_scenes_from=args.reuse_scenes)
    except (VideoError, LLMError) as e:
        print(json.dumps({"error": {"code": e.code, "message": e.message}}, ensure_ascii=False))
        return 2
    print(json.dumps(r, ensure_ascii=False, indent=2) if args.json else "", end="")
    if not args.json:
        _print_report(r)
    return 0
