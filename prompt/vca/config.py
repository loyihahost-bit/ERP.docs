"""Tizim sozlamalari. Hammasi muhit o'zgaruvchilari orqali o'zgartiriladi."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """ROOT/.env dagi KALIT=QIYMAT qatorlarini muhitga yuklaydi (mavjud qiymatlar ustidan yozmaydi)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


def _default_provider() -> str:
    p = os.getenv("VCA_PROVIDER")
    if p:
        return p.lower()
    return "groq" if os.getenv("GROQ_API_KEY") and not os.getenv("ANTHROPIC_API_KEY") else "anthropic"

PROMPTS_DIR = ROOT / "prompts"
RESULTS_DIR = ROOT / "results"

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}
ALLOWED_TRANSCRIPT_EXTENSIONS = {".srt", ".vtt"}
SUPPORTED_LANGUAGES = {"uz": "o'zbek (lotin yozuvi)", "en": "English", "ru": "русский"}


@dataclass
class Settings:
    provider: str = field(default_factory=_default_provider)          # anthropic | groq
    model: str = field(default_factory=lambda: os.getenv("VCA_MODEL", "claude-opus-5-5"))
    groq_vision_model: str = field(default_factory=lambda: os.getenv("VCA_GROQ_VISION_MODEL", "qwen/qwen3.8-27b"))
    groq_text_model: str = field(default_factory=lambda: os.getenv("VCA_GROQ_TEXT_MODEL", "openai/gpt-oss-120b"))
    asr: bool = field(default_factory=lambda: os.getenv("VCA_ASR", "1") == "1")   # subtitr bo'lmasa nutqni aniqlash
    asr_language: str = field(default_factory=lambda: os.getenv("VCA_ASR_LANG", "uz"))  # uz|ru|en|auto
    asr_model: str = field(default_factory=lambda: os.getenv("VCA_ASR_MODEL", "whisper-large-v3"))
    groq_vision_max_output: int = int(os.getenv("VCA_GROQ_VISION_MAX_OUTPUT", "8000"))  # bepul tarif OTPM=1000
    groq_max_images: int = int(os.getenv("VCA_GROQ_MAX_IMAGES", "2"))  # bepul tarif ITPM=7000: ~2050 token/rasm
    # Kirish cheklovlari
    max_video_mb: float = float(os.getenv("VCA_MAX_VIDEO_MB", "200"))
    max_duration_sec: float = float(os.getenv("VCA_MAX_DURATION_SEC", "900"))
    min_duration_sec: float = 0.5
    # Sahna aniqlash parametrlari
    sample_fps: float = 4.0            # sekundiga nechta kadr tekshiriladi
    cut_threshold: float = 0.35        # Bhattacharyya masofasi (keskin o'tish)
    drift_threshold: float = 0.50      # sahna boshidan to'plangan o'zgarish (sekin o'tish / fade)
    min_scene_sec: float = 0.8         # bundan qisqa sahnalar qo'shniga qo'shiladi
    max_scenes: int = 40               # LLMga yuboriladigan maksimal sahna soni
    long_scene_sec: float = 8.0        # bundan uzun sahnadan 2 ta kalit kadr olinadi
    keyframe_max_side: int = 768       # kalit kadr o'lchami (token tejash)
    dark_brightness: float = 18.0      # o'rtacha yorqinlik shundan past bo'lsa "qorong'i"
    # LLM bosqichlari
    scenes_per_batch: int = 6
    effort_scene: str = "medium"
    effort_summary: str = "high"
    effort_verifier: str = "medium"
    max_correction_rounds: int = 1     # self-correction urinishlari
    min_grounding_score: float = 0.8   # verifier bahosi shundan past bo'lsa qayta yozdiriladi
