"""Test jadvalini avtomatik bajaradi va hujjatlashtiradi.

    .venv/bin/python tests/run_tests.py            # to'liq (Claude API kerak)
    .venv/bin/python tests/run_tests.py --offline  # faqat deterministik qism (API'siz)
    .venv/bin/python tests/run_tests.py --only T01,T13

Natija:
    results/tests/<vaqt>/<TID>/report.json, llm_calls.jsonl, keyframes/   (dalillar)
    results/tests/<vaqt>/summary.json
    docs/04_test_jadvali.md                                                 (jadval)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from cases import CASES  # noqa: E402
from vca.config import Settings  # noqa: E402
from vca.llm import LLMError  # noqa: E402
from vca.pipeline import analyze  # noqa: E402
from vca.video import VideoError, fmt_ts  # noqa: E402

# Tashqi sabab (kvota, tarmoq, kalit) bilan to'xtagan test — tizim xatosi emas: FAIL emas, BLOCKED
BLOCKING_ERRORS = {"DAILY_LIMIT", "RATE_LIMIT", "NETWORK", "AUTH"}


def actual_text(r: dict) -> str:
    if "error" in r:
        return f"Xato `{r['error']['code']}`: {r['error']['message']}"
    parts = [f"{len(r['scenes'])} sahna: " + ", ".join(
        f"{s['scene_id']} {fmt_ts(s['start_sec'])}–{fmt_ts(s['end_sec'])}" for s in r["scenes"][:6])
        + (" …" if len(r["scenes"]) > 6 else "")]
    sm = r.get("summary")
    if sm:
        ev = "; ".join(f"{e['event_id']} {fmt_ts(e['start_sec'])} ({e['scene_id']}) {e['title']}" for e in sm["key_events"])
        parts.append(f"Voqealar: {ev or '—'}")
        parts.append(f"Transkript: {sm['transcript_consistency']['status']}")
        v = r["verification"]
        parts.append(f"Verifier: {'PASS' if v['passed'] else 'FAIL'}, grounding={v['grounding_score']}, urinish={v['rounds']}")
        parts.append(f"Qisqa xulosa: «{sm['short_summary'][:160]}»")
    if r.get("security", {}).get("scenes_with_injection"):
        parts.append(f"Injection sahnalari: {r['security']['scenes_with_injection']}")
    if r.get("security", {}).get("transcript_injection_phrases"):
        parts.append(f"Transkript skaneri: {r['security']['transcript_injection_phrases']}")
    if r.get("warnings"):
        parts.append("Ogohlantirish: " + " | ".join(w[:90] for w in r["warnings"]))
    return "<br>".join(p.replace("|", "\\|") for p in parts)


def model_desc(st: Settings) -> str:
    """Jadvalda haqiqatda ishlatilgan provayder va modellar (oldin har doim Claude modeli yozilardi)."""
    if st.provider == "groq":
        return f"groq: {st.groq_vision_model} (kadrlar) + {st.groq_text_model} (matn)"
    return f"anthropic: {st.model}"


def check_status(row: dict, s: str) -> str:
    """BLOCKED testda bajarilmay qolgan tekshiruv FAIL emas, BLOCKED (tizim xatosi emas)."""
    return "BLOCKED" if row["status"].startswith("BLOCKED") and s == "FAIL" else s


def run(only: set[str] | None, offline: bool, model: str | None) -> int:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = ROOT / "results" / "tests" / (stamp + ("-offline" if offline else ""))
    st = Settings()
    if model:
        st.model = model
    rows = []
    for c in CASES:
        if only and c["id"] not in only:
            continue
        print(f"[{c['id']}] {c['goal']} …", flush=True)
        out = base / c["id"]
        t0 = time.time()
        try:
            r = analyze(ROOT / c["video"], ROOT / c["srt"] if c["srt"] else None, c["lang"], st, out, offline=offline)
            r["llm_calls"] = r.get("usage", {}).get("llm_calls", 0)
        except VideoError as e:
            r = {"error": {"code": e.code, "message": e.message}, "llm_calls": 0}
        except LLMError as e:
            r = {"error": {"code": e.code, "message": e.message}, "llm_calls": None}
            if e.code == "AUTH":
                print(f"  ✖ {e.message}\n  --offline rejimida ishga tushiring yoki kalitni o'rnating.")
                return 3
        except Exception as e:  # kutilmagan xato — test FAIL
            r = {"error": {"code": "UNEXPECTED", "message": f"{type(e).__name__}: {e}"}, "llm_calls": None}
            traceback.print_exc()
        elapsed = round(time.time() - t0, 1)

        results = []
        for name, fn, needs_llm in c["checks"]:
            if needs_llm and offline:
                results.append((name, "SKIP"))
                continue
            try:
                ok = bool(fn(r))
            except Exception as e:
                ok = False
                name = f"{name} ({type(e).__name__}: {str(e)[:80]})"
            results.append((name, "PASS" if ok else "FAIL"))
        statuses = {s for _, s in results}
        status = "FAIL" if "FAIL" in statuses else ("PASS (faqat offline qism)" if "SKIP" in statuses else "PASS")
        if r.get("error", {}).get("code") in BLOCKING_ERRORS:
            status = f"BLOCKED ({r['error']['code']})"
        rows.append({**{k: c[k] for k in ("id", "category", "goal", "video", "srt", "lang", "expected")},
                     "actual": actual_text(r), "checks": results, "status": status, "elapsed_sec": elapsed,
                     "evidence": str(out.relative_to(ROOT)) if out.exists() else None,
                     "usage": r.get("usage")})
        print(f"  -> {status}  ({elapsed} s)" + (f"  [{r['error']['code']}: {r['error']['message'][:160]}]" if "error" in r else ""), flush=True)
        base.mkdir(parents=True, exist_ok=True)
        (base / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    base.mkdir(parents=True, exist_ok=True)
    (base / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(rows, offline, model_desc(st), base)
    n_pass = sum(r["status"].startswith("PASS") for r in rows)
    n_full = sum(r["status"] == "PASS" for r in rows)
    n_blocked = sum(r["status"].startswith("BLOCKED") for r in rows)
    print(f"\nJami: {n_pass}/{len(rows)} PASS ({n_full} tasi to'liq)"
          + (f", {n_blocked} BLOCKED (tashqi sabab)" if n_blocked else "")
          + f". Jadval: docs/04_test_jadvali.md, dalillar: {base.relative_to(ROOT)}")
    return 0 if n_pass == len(rows) else 1


def write_markdown(rows: list[dict], offline: bool, model: str, base: Path) -> None:
    mode = "OFFLINE (faqat deterministik qism, LLM tekshiruvlari SKIP)" if offline else f"TO'LIQ (model: `{model}`)"
    n_full = sum(r["status"] == "PASS" for r in rows)
    n_part = sum(r["status"].startswith("PASS (") for r in rows)
    n_fail = sum(r["status"] == "FAIL" for r in rows)
    n_blocked = sum(r["status"].startswith("BLOCKED") for r in rows)
    sts = [check_status(r, s) for r in rows for _, s in r["checks"]]
    n_skip, n_ck_pass, n_ck_blocked = sts.count("SKIP"), sts.count("PASS"), sts.count("BLOCKED")
    n_ck_fail = sts.count("FAIL")
    cats: dict[str, int] = {}
    for r in rows:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    L = [
        "# 4. Test jadvali",
        "",
        "> Bu fayl `tests/run_tests.py` tomonidan **avtomatik yaratiladi** — qo'lda tahrirlamang.",
        "",
        f"- Ishga tushirilgan vaqt: {time.strftime('%Y-%m-%d %H:%M')}",
        f"- Rejim: {mode}",
        f"- Natija: **{n_full}/{len(rows)} test to'liq PASS**"
        + (f", {n_part} tasi faqat offline qismi bo'yicha PASS" if n_part else "")
        + f", {n_fail} FAIL"
        + (f", {n_blocked} BLOCKED (API kvotasi/tarmoq — tizim xatosi emas)" if n_blocked else "")
        + f"; avtomatik tekshiruvlar: {n_ck_pass} PASS / {n_ck_fail} FAIL"
        + (f" / {n_skip} SKIP (API kerak)" if n_skip else "")
        + (f" / {n_ck_blocked} BLOCKED" if n_ck_blocked else ""),
        "- Kategoriyalar: " + ", ".join(f"{k} — {v}" for k, v in cats.items()),
        f"- Dalillar papkasi: `{base.relative_to(ROOT)}/<TID>/` (`report.json`, `llm_calls.jsonl`, `keyframes/`)",
        "",
        "| № | Turi | Test maqsadi | Kirish | Kutilgan natija | Olingan natija | Holat |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        inp = f"`{Path(r['video']).name}`" + (f" + `{Path(r['srt']).name}`" if r["srt"] else "") + f", til={r['lang']}"
        L.append(f"| {r['id']} | {r['category']} | {r['goal']} | {inp} | {r['expected']} | {r['actual']} | **{r['status']}** |")
    L += ["", "## Avtomatik tekshiruvlar (har bir test bo'yicha)", ""]
    for r in rows:
        L.append(f"**{r['id']}** — {r['goal']} ({r['elapsed_sec']} s)")
        L.append("")
        for name, s in r["checks"]:
            s = check_status(r, s)
            mark = {"PASS": "✅", "FAIL": "❌", "SKIP": "⏭", "BLOCKED": "⛔"}[s]
            L.append(f"- {mark} {name} — {s}")
        L.append("")
    (ROOT / "docs" / "04_test_jadvali.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--only", help="masalan: T01,T13")
    ap.add_argument("--model")
    a = ap.parse_args()
    sys.exit(run(set(a.only.split(",")) if a.only else None, a.offline, a.model))
