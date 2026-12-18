"""Subtitr (SRT/VTT) o'qish, sahnalarga taqsimlash va prompt-injection belgilarini qidirish.

Transkript — ishonchsiz ma'lumot: u videodagi nutq, lekin unda modelga qaratilgan
buyruqlar bo'lishi mumkin. Shuning uchun u promptga <untrusted_transcript> teglari
ichida, faqat "ma'lumot" sifatida beriladi; bu modul esa qo'shimcha (deterministik)
himoya qatlami sifatida shubhali iboralarni oldindan belgilaydi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import ALLOWED_TRANSCRIPT_EXTENSIONS


@dataclass
class Cue:
    start_sec: float
    end_sec: float
    text: str


_TS = re.compile(
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
)


def _to_sec(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_transcript(path: str | Path) -> tuple[list[Cue], list[str]]:
    """Cue ro'yxati va ogohlantirishlarni qaytaradi. Xato bo'lsa — bo'sh ro'yxat + ogohlantirish."""
    p = Path(path)
    warnings: list[str] = []
    if p.suffix.lower() not in ALLOWED_TRANSCRIPT_EXTENSIONS:
        return [], [f"Transkript formati '{p.suffix}' qo'llab-quvvatlanmaydi (faqat .srt/.vtt); transkriptsiz davom etildi."]
    raw = p.read_text(encoding="utf-8", errors="replace")
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n")):
        lines = [ln for ln in block.strip().split("\n") if ln.strip()]
        for i, ln in enumerate(lines):
            m = _TS.search(ln)
            if m:
                g = m.groups()
                start, end = _to_sec(*g[0:4]), _to_sec(*g[4:8])
                text = " ".join(lines[i + 1:]).strip()
                text = re.sub(r"<[^>]+>", "", text)  # VTT/HTML teglarini olib tashlash
                if text and end > start:
                    cues.append(Cue(round(start, 2), round(end, 2), text))
                break
    if raw.strip() and not cues:
        warnings.append("Transkript faylini o'qib bo'lmadi (vaqt belgilari topilmadi); transkriptsiz davom etildi.")
    cues.sort(key=lambda c: c.start_sec)
    return cues, warnings


def cues_for_range(cues: list[Cue], start: float, end: float) -> list[Cue]:
    return [c for c in cues if c.start_sec < end and c.end_sec > start]


def cues_to_text(cues: list[Cue]) -> str:
    from .video import fmt_ts
    return "\n".join(f"[{fmt_ts(c.start_sec)}–{fmt_ts(c.end_sec)}] {c.text}" for c in cues)


# --------------------------------------------------- prompt-injection skaneri
_INJECTION_PATTERNS = [
    r"(ignore|disregard|forget) (all |any )?(of )?(the |your |my )?(previous |prior |above |earlier |system )?(instructions|prompts?|rules|directions)",
    r"\b(system|developer)\s*(prompt|message)?\s*:",
    r"you are now\b",
    r"new instructions?\s*:",
    r"(output|write|reply|respond|say) (with )?(only|just|exactly)\b",
    r"oldingi (ko'rsatma|buyruq|qoida)lar(ni)? (e'tiborsiz|unut)",
    r"ko'rsatmalar(ingiz)?ni (unut|e'tiborsiz)",
    r"игнорируй|забудь (все )?(предыдущие )?инструкции",
]
_INJ = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


def scan_injection(text: str) -> list[str]:
    """Shubhali iboralarni qaytaradi (bo'sh ro'yxat = topilmadi)."""
    return sorted({m.group(0) for m in _INJ.finditer(text or "")})
