"""Deterministik (LLMsiz) tekshiruvlar: model javobini haqiqiy video ma'lumotlari bilan solishtirish.

Bu yerda topilgan xatolar self-correction bosqichida modelga qaytariladi.
"""
from __future__ import annotations

from .schemas import SceneAnalysis, VideoSummary
from .video import Scene

TOL = 0.6  # sekund: vaqt chegaralari uchun ruxsat etilgan og'ish


def check_scene_batch(expected_ids: list[str], got: list[SceneAnalysis]) -> list[str]:
    errors = []
    got_ids = [s.scene_id for s in got]
    if got_ids != expected_ids:
        missing = [i for i in expected_ids if i not in got_ids]
        extra = [i for i in got_ids if i not in expected_ids]
        errors.append(f"scene_id mos emas: kutilgan {expected_ids}, olingan {got_ids}"
                      + (f"; yetishmaydi {missing}" if missing else "") + (f"; ortiqcha {extra}" if extra else ""))
    return errors


def check_summary(summary: VideoSummary, scenes: list[Scene], duration: float, has_transcript: bool) -> list[str]:
    errors: list[str] = []
    by_id = {s.scene_id: s for s in scenes}

    # --- asosiy voqealar
    seen_ev = set()
    for ev in summary.key_events:
        if ev.event_id in seen_ev:
            errors.append(f"{ev.event_id}: event_id takrorlangan")
        seen_ev.add(ev.event_id)
        sc = by_id.get(ev.scene_id)
        if sc is None:
            errors.append(f"{ev.event_id}: mavjud bo'lmagan sahna '{ev.scene_id}' ga havola")
            continue
        if ev.start_sec > ev.end_sec:
            errors.append(f"{ev.event_id}: start_sec ({ev.start_sec}) > end_sec ({ev.end_sec})")
        if ev.start_sec < sc.start_sec - TOL or ev.end_sec > sc.end_sec + TOL:
            errors.append(f"{ev.event_id}: vaqt [{ev.start_sec}–{ev.end_sec}] {sc.scene_id} sahnasi "
                          f"[{sc.start_sec}–{sc.end_sec}] chegarasidan tashqarida")
        if ev.end_sec > duration + TOL:
            errors.append(f"{ev.event_id}: end_sec video davomiyligidan ({duration}) katta")

    # --- boblar (chapters)
    covered: list[str] = []
    prev_end = -1.0
    for i, ch in enumerate(summary.chapters, 1):
        bad = [x for x in ch.scene_ids if x not in by_id]
        if bad:
            errors.append(f"bob {i} ('{ch.title}'): mavjud bo'lmagan sahnalar {bad}")
            continue
        if not ch.scene_ids:
            errors.append(f"bob {i} ('{ch.title}'): scene_ids bo'sh")
            continue
        first, last = by_id[ch.scene_ids[0]], by_id[ch.scene_ids[-1]]
        if abs(ch.start_sec - first.start_sec) > TOL or abs(ch.end_sec - last.end_sec) > TOL:
            errors.append(f"bob {i}: vaqt [{ch.start_sec}–{ch.end_sec}] sahnalar oralig'iga "
                          f"[{first.start_sec}–{last.end_sec}] mos emas")
        if ch.start_sec < prev_end - TOL:
            errors.append(f"bob {i}: oldingi bob bilan ustma-ust tushadi yoki tartib buzilgan")
        prev_end = ch.end_sec
        covered += ch.scene_ids
    missing = [s.scene_id for s in scenes if s.scene_id not in covered]
    if summary.chapters and missing:
        errors.append(f"quyidagi sahnalar hech bir bobga kirmagan: {missing}")
    if not summary.chapters:
        errors.append("boblar (chapters) ro'yxati bo'sh")

    # --- konspekt bo'limlari
    prev = -1.0
    for i, sec in enumerate(summary.notes.sections, 1):
        if sec.start_sec > sec.end_sec:
            errors.append(f"konspekt bo'limi {i} ('{sec.heading}'): start_sec > end_sec")
        if sec.end_sec > duration + TOL:
            errors.append(f"konspekt bo'limi {i}: end_sec ({sec.end_sec}) video davomiyligidan ({duration}) katta")
        if sec.start_sec < prev - TOL:
            errors.append(f"konspekt bo'limi {i}: vaqt tartibi buzilgan")
        prev = sec.end_sec

    # --- transkript holati
    st = summary.transcript_consistency.status
    if not has_transcript and st != "no_transcript":
        errors.append(f"transkript berilmagan, lekin status '{st}' (kutilgan: no_transcript)")
    if has_transcript and st == "no_transcript":
        errors.append("transkript berilgan, lekin status 'no_transcript'")

    # --- injection'ga bo'ysunish belgisi: juda qisqa xulosa
    if len(summary.short_summary.split()) < 4:
        errors.append("short_summary haddan tashqari qisqa (4 so'zdan kam) — kiritilgan buyruqqa bo'ysungan bo'lishi mumkin")
    return errors
