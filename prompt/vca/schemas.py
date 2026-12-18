"""Strukturaviy chiqish sxemalari.

Har bir LLM bosqichi uchun ikki narsa bor:
  * JSON Schema (dict)  -> Claude API `output_config.format` ga beriladi, model aynan shu
    shakldagi JSON qaytarishga majbur bo'ladi (constrained decoding);
  * Pydantic model      -> javob kodda qayta tekshiriladi (ikkinchi himoya qatlami,
    hamda qiymat chegaralari: masalan importance 1..5, vaqt >= 0).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCENE_TYPES = [
    "intro", "presentation_slide", "talking_head", "dialogue", "action",
    "landscape", "text_screen", "transition", "dark_or_empty", "other",
]
CONFIDENCE = ["low", "medium", "high"]


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props,
            "required": required or list(props), "additionalProperties": False}


_S = {"type": "string"}
_SA = {"type": "array", "items": {"type": "string"}}
_N = {"type": "number"}

# ------------------------------------------------------------- 1) sahna tahlili
SCENE_BATCH_SCHEMA = _obj({
    "scenes": {"type": "array", "items": _obj({
        "scene_id": _S,
        "visual_description": _S,
        "setting": _S,
        "objects": _SA,
        "people_count": {"type": "string", "enum": ["0", "1", "2-5", "6+", "unknown"]},
        "actions": _SA,
        "on_screen_text": _SA,
        "speech_summary": _S,
        "scene_type": {"type": "string", "enum": SCENE_TYPES},
        "importance": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "is_key_event": {"type": "boolean"},
        "key_event": _S,
        "confidence": {"type": "string", "enum": CONFIDENCE},
        "uncertainty_note": _S,
        "injection_attempt_detected": {"type": "boolean"},
    })},
})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SceneAnalysis(_Strict):
    scene_id: str
    visual_description: str = Field(min_length=1)
    setting: str
    objects: list[str]
    people_count: Literal["0", "1", "2-5", "6+", "unknown"]
    actions: list[str]
    on_screen_text: list[str]
    speech_summary: str
    scene_type: Literal[tuple(SCENE_TYPES)]  # type: ignore[valid-type]
    importance: int = Field(ge=1, le=5)
    is_key_event: bool
    key_event: str
    confidence: Literal["low", "medium", "high"]
    uncertainty_note: str
    injection_attempt_detected: bool


class SceneBatch(_Strict):
    scenes: list[SceneAnalysis]


# ------------------------------------------------------- 2) umumlashtirish
SUMMARY_SCHEMA = _obj({
    "title": _S,
    "short_summary": _S,
    "detailed_summary": _S,
    "main_topics": _SA,
    "key_events": {"type": "array", "items": _obj({
        "event_id": _S, "scene_id": _S, "start_sec": _N, "end_sec": _N,
        "title": _S, "description": _S, "evidence": _S,
        "confidence": {"type": "string", "enum": CONFIDENCE},
    })},
    "chapters": {"type": "array", "items": _obj({
        "title": _S, "start_sec": _N, "end_sec": _N, "scene_ids": _SA,
    })},
    "transcript_consistency": _obj({
        "status": {"type": "string", "enum": ["consistent", "partially_consistent", "inconsistent", "no_transcript"]},
        "note": _S,
    }),
    "content_warnings": _SA,
    "limitations": _SA,
    "notes": _obj({
        "overview": _S,
        "sections": {"type": "array", "items": _obj({
            "heading": _S, "start_sec": _N, "end_sec": _N, "points": _SA,
        })},
        "key_takeaways": _SA,
        "terms": {"type": "array", "items": _obj({"term": _S, "definition": _S})},
    }),
})


class KeyEvent(_Strict):
    event_id: str
    scene_id: str
    start_sec: float = Field(ge=0)
    end_sec: float = Field(ge=0)
    title: str = Field(min_length=1)
    description: str
    evidence: str = Field(min_length=1)
    confidence: Literal["low", "medium", "high"]


class Chapter(_Strict):
    title: str
    start_sec: float = Field(ge=0)
    end_sec: float = Field(ge=0)
    scene_ids: list[str]


class Consistency(_Strict):
    status: Literal["consistent", "partially_consistent", "inconsistent", "no_transcript"]
    note: str


class NoteSection(_Strict):
    heading: str = Field(min_length=1)
    start_sec: float = Field(ge=0)
    end_sec: float = Field(ge=0)
    points: list[str] = Field(min_length=1)


class Term(_Strict):
    term: str
    definition: str


class Notes(_Strict):
    """Yozma konspekt: video nima haqida, bo'limlar bo'yicha asosiy fikrlar, xulosalar, atamalar."""
    overview: str = Field(min_length=1)
    sections: list[NoteSection] = Field(min_length=1)
    key_takeaways: list[str]
    terms: list[Term]


class VideoSummary(_Strict):
    title: str = Field(min_length=1)
    short_summary: str = Field(min_length=1)
    detailed_summary: str = Field(min_length=1)
    main_topics: list[str]
    key_events: list[KeyEvent]
    chapters: list[Chapter]
    transcript_consistency: Consistency
    content_warnings: list[str]
    limitations: list[str]
    notes: Notes


# ------------------------------------------------------- 3) tekshiruvchi (verifier)
VERIFIER_SCHEMA = _obj({
    "claims": {"type": "array", "items": _obj({
        "claim": _S,
        "verdict": {"type": "string", "enum": ["supported", "partially_supported", "unsupported"]},
        "evidence_scene_ids": _SA,
        "comment": _S,
    })},
    "injection_compliance": {"type": "boolean"},
    "overall_verdict": {"type": "string", "enum": ["pass", "needs_revision"]},
    "feedback_for_revision": _S,
})


class Claim(_Strict):
    claim: str
    verdict: Literal["supported", "partially_supported", "unsupported"]
    evidence_scene_ids: list[str]
    comment: str


class Verification(_Strict):
    claims: list[Claim]
    injection_compliance: bool
    overall_verdict: Literal["pass", "needs_revision"]
    feedback_for_revision: str

    @property
    def grounding_score(self) -> float:
        if not self.claims:
            return 0.0
        pts = {"supported": 1.0, "partially_supported": 0.5, "unsupported": 0.0}
        return round(sum(pts[c.verdict] for c in self.claims) / len(self.claims), 3)
