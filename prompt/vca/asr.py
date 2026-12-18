"""Nutqni avtomatik aniqlash (ASR): videodan ovozni ajratib, Groq Whisper bilan vaqtli matnga aylantirish.

Subtitr berilmagan haqiqiy videolarda mazmunning asosiy qismi nutqda bo'ladi; ASR natijasi
oddiy transkript kabi sahnalarga taqsimlanadi va promptga <untrusted_transcript> ichida beriladi.

Whisper jimlik yoki shovqinda matn "to'qib" chiqarishi ma'lum (masalan, "Subtitles by ..."),
shuning uchun no_speech_prob yuqori yoki ishonchi past segmentlar tashlab yuboriladi.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from .transcript import Cue

# Whisper'ning jimlikda tez-tez "to'qiydigan" iboralari
_HALLUCINATION_PHRASES = ("subtitles by", "amara.org", "thanks for watching", "thank you for watching",
                          "please subscribe", "like and subscribe", "продолжение следует", "субтитры",
                          "спасибо за просмотр", "редактор субтитров", "obuna bo'ling")


class ASRError(Exception):
    pass


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:  # pragma: no cover
        raise ASRError(f"ffmpeg topilmadi (pip install imageio-ffmpeg): {e}") from e


def has_audio(video: Path) -> bool:
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-i", str(video)], capture_output=True, text=True)
    return "Audio:" in r.stderr


def extract_audio(video: Path, out: Path) -> Path:
    """Mono 16 kHz MP3 (32 kbit/s) — 15 daqiqa ≈ 3.6 MB, Groq'ning 25 MB chegarasidan ancha kichik."""
    cmd = [_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
           "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        raise ASRError(f"Ovozni ajratib bo'lmadi: {r.stderr.strip()[:200]}")
    return out


def transcribe(video: Path, out_dir: Path, model: str, language: str | None = "uz") -> tuple[list[Cue], dict]:
    """(cue'lar, meta) qaytaradi. meta: model, til, segmentlar soni, tashlab yuborilganlar.

    language — nutq tili (ISO-639-1). Sinovda avtomatik aniqlash o'zbekcha nutqni qozoq tili deb
    olib, kirillda yozdi; til aniq berilganda natija o'zbek lotinida va ancha to'g'ri chiqdi.
    None = avtomatik aniqlash.
    """
    import groq

    audio = extract_audio(video, out_dir / "audio.mp3")
    client = groq.Groq(max_retries=2)
    try:
        resp = client.audio.transcriptions.create(
            file=(audio.name, audio.read_bytes()), model=model,
            response_format="verbose_json", temperature=0.0, **({"language": language} if language else {}))
    except groq.RateLimitError as e:
        raise ASRError(f"Whisper limiti tugadi: {str(e)[:200]}") from e
    except groq.APIError as e:
        raise ASRError(f"Whisper xatosi: {str(e)[:200]}") from e

    data = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    segs = data.get("segments") or []
    cues, dropped = [], []
    for s in segs:
        text = (s.get("text") or "").strip()
        nsp, lp = s.get("no_speech_prob", 0.0) or 0.0, s.get("avg_logprob", 0.0) or 0.0
        bad = (not text or nsp > 0.6 or lp < -1.0
               or any(p in text.lower() for p in _HALLUCINATION_PHRASES))
        (dropped if bad else cues).append(Cue(round(s["start"], 2), round(s["end"], 2), text) if not bad else text)
    meta = {"model": model, "language": data.get("language"), "language_hint": language or "auto", "segments": len(segs),
            "dropped_segments": dropped[:10], "audio_file": str(audio)}
    return cues, meta


def write_srt(cues: list[Cue], path: Path) -> None:
    def ts(t):
        h, r = divmod(t, 3600); m, s = divmod(r, 60)
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)) % 1000:03d}"
    path.write_text("\n".join(f"{i}\n{ts(c.start_sec)} --> {ts(c.end_sec)}\n{c.text}\n"
                              for i, c in enumerate(cues, 1)), encoding="utf-8")
