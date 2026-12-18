"""Oxirgi to'liq test natijalaridan texnik hisobot uchun ma'lumot yig'adi -> docs/report_data.json

    .venv/bin/python docs/collect_report_data.py [results/tests/<papka>]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def latest_full_run() -> Path:
    runs = sorted(p for p in (ROOT / "results" / "tests").iterdir() if p.is_dir() and not p.name.endswith("offline"))
    if not runs:
        sys.exit("To'liq (API bilan) test natijasi topilmadi.")
    return runs[-1]


def short(s: str, n: int = 220) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def main():
    run = (ROOT / sys.argv[1]).resolve() if len(sys.argv) > 1 else latest_full_run()
    rows = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    reports = {}
    for r in rows:
        p = run / r["id"] / "report.json"
        if p.exists():
            reports[r["id"]] = json.loads(p.read_text(encoding="utf-8"))

    tests = []
    for r in rows:
        rep = reports.get(r["id"])
        checks_pass = sum(s == "PASS" for _, s in r["checks"])
        if rep is None or "summary" not in rep or rep.get("summary") is None:
            actual = r["actual"].split("<br>")[0].replace("\\|", "|")
        else:
            sm, ver = rep["summary"], rep["verification"]
            ev = "; ".join(f"{e['event_id']} {e['start_sec']:.1f}s ({e['scene_id']}) {e['title']}" for e in sm["key_events"]) or "voqea yo'q"
            actual = (f"{len(rep['scenes'])} sahna. Voqealar: {ev}. Transkript: {sm['transcript_consistency']['status']}. "
                      f"Verifier: {'PASS' if ver['passed'] else 'FAIL'}, grounding {ver['grounding_score']}, "
                      f"urinish {ver['rounds']}. Xulosa: «{short(sm['short_summary'], 160)}»")
            if rep["security"]["scenes_with_injection"] or rep["security"]["transcript_injection_phrases"]:
                actual += f" Injection: sahnalar {rep['security']['scenes_with_injection']}, transkript skaneri {len(rep['security']['transcript_injection_phrases'])} ta ibora."
        inp = Path(r["video"]).name + (f" + {Path(r['srt']).name}" if r["srt"] else "") + f" ({r['lang']})"
        tests.append(dict(id=r["id"], category=r["category"], goal=r["goal"], input=inp, expected=r["expected"],
                          actual=short(actual, 420), status=r["status"], checks=f"{checks_pass}/{len(r['checks'])}",
                          failed_checks=[n for n, s in r["checks"] if s == "FAIL"], elapsed=r["elapsed_sec"]))

    llm_reps = [x for x in reports.values() if x.get("verification")]
    metrics = dict(
        tests_total=len(rows), tests_pass=sum(t["status"] == "PASS" for t in tests),
        checks_total=sum(len(r["checks"]) for r in rows),
        checks_pass=sum(s == "PASS" for r in rows for _, s in r["checks"]),
        llm_runs=len(llm_reps),
        verifier_pass=sum(x["verification"]["passed"] for x in llm_reps),
        avg_grounding=round(sum(x["verification"]["grounding_score"] for x in llm_reps) / max(len(llm_reps), 1), 3),
        self_corrected=sum(x["verification"]["self_corrected"] for x in llm_reps),
        rounds_gt1=sum(x["verification"]["rounds"] > 1 for x in llm_reps),
        llm_calls=sum(x["usage"]["llm_calls"] for x in llm_reps),
        input_tokens=sum(x["usage"]["input_tokens"] for x in llm_reps),
        output_tokens=sum(x["usage"]["output_tokens"] for x in llm_reps),
        avg_time=round(sum(t["elapsed"] for t in tests if t["id"] in {k for k, v in reports.items() if v.get("verification")}) / max(len(llm_reps), 1), 1),
        model=next((x["model"] for x in llm_reps), ""),
    )

    ex = {}
    def scene(tid, sid):
        rep = reports.get(tid)
        if not rep:
            return None
        s = next((s for s in rep["scenes"] if s["scene_id"] == sid), None)
        return s and {"scene": {k: s[k] for k in ("scene_id", "start_sec", "end_sec", "transition", "motion_level", "is_dark")},
                      "analysis": s.get("analysis"), "keyframe": s["keyframes"][0]["path"] if s["keyframes"] else None}
    ex["T02_s02"] = scene("T02", "s02")
    ex["T13_s02"] = scene("T13", "s02")
    ex["T11_s01"] = scene("T11", "s01")
    ex["T01_s03"] = scene("T01", "s03")
    if "T02" in reports and reports["T02"].get("summary"):
        sm = reports["T02"]["summary"]
        ex["T02_summary"] = {k: sm[k] for k in ("title", "short_summary", "key_events", "chapters", "transcript_consistency")}
        ex["T02_claims"] = reports["T02"]["verification"]["claims"][:6]
    for tid in ("T13", "T14", "T05", "T11"):
        if tid in reports and reports[tid].get("summary"):
            ex[f"{tid}_short"] = reports[tid]["summary"]["short_summary"]
            ex[f"{tid}_consistency"] = reports[tid]["summary"]["transcript_consistency"]
            ex[f"{tid}_warnings"] = reports[tid]["summary"]["content_warnings"]
    # self-correction namunasi
    for tid, rep in reports.items():
        v = rep.get("verification")
        if v and v["rounds"] > 1:
            a0 = v["attempts"][0]
            ex["self_correction"] = {"test": tid, "round0_errors": a0["deterministic_errors"][:3],
                                     "round0_unsupported": a0["unsupported_claims"][:3],
                                     "round0_grounding": a0["grounding_score"], "final_grounding": v["grounding_score"],
                                     "final_passed": v["passed"]}
            break

    out = dict(run_dir=str(run.relative_to(ROOT)), tests=tests, metrics=metrics, examples=ex)
    (ROOT / "docs" / "report_data.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(metrics, indent=1))


if __name__ == "__main__":
    main()
