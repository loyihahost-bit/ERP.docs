"""LLM provayderlari: strukturaviy (JSON Schema) chiqish, xatolarni ushlash va log.

Ikki provayder bitta interfeysga ega (`structured()`):
  * ClaudeClient — Anthropic Claude (standart: claude-opus-5-5; bitta model hamma bosqichda)
  * GroqClient   — Groq (OpenAI-mos API): rasmli bosqich uchun vision modeli,
                   matnli bosqichlar (xulosa, verifier) uchun alohida matn modeli

Umumiy mantiq (BaseLLMClient): Pydantic tekshiruvi + xato bo'lsa 1 marta tuzattirish,
refusal / max_tokens holatlari, token hisobi va har chaqiruvni results/<run>/llm_calls.jsonl
fayliga yozish (rasmlar base64 o'rniga qisqa belgi bilan) — himoyada "natijalar dalili".
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Type

from pydantic import BaseModel, ValidationError

from .config import Settings


class LLMError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Reply:
    """Provayderdan qat'i nazar bir xil shakldagi javob."""
    text: str
    stop: str                      # "end" | "max_tokens" | "refusal"
    model: str
    request_id: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int | None = None
    fallback_used: bool = False
    refusal_category: str | None = None


def _redact(content: Any) -> Any:
    """Log uchun: rasm ma'lumotlarini olib tashlash."""
    if isinstance(content, list):
        out = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "image":
                out.append({"type": "image", "note": f"<jpeg {len(b['source']['data']) * 3 // 4 // 1024} KB>"})
            else:
                out.append(b)
        return out
    return content


def _has_images(content) -> bool:
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "image" for b in content)


class BaseLLMClient:
    provider = "base"
    max_images_per_request = 12

    def __init__(self, log_path: Path | None = None):
        self.log_path = log_path
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.models_used: set[str] = set()

    def describe(self) -> str:
        return f"{self.provider}: " + ", ".join(sorted(self.models_used)) if self.models_used else self.provider

    def _log(self, record: dict) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def _call(self, system: list[dict], content, schema: dict, effort: str, max_tokens: int) -> Reply:
        raise NotImplementedError

    def structured(self, *, stage: str, system: list[dict], content: list[dict] | str,
                   schema: dict, model_cls: Type[BaseModel], effort: str = "medium",
                   max_tokens: int = 16000) -> BaseModel:
        """JSON Schema bilan chaqiradi, Pydantic bilan tekshiradi; xato bo'lsa 1 marta tuzattiradi."""
        attempt_content = content
        for attempt in (1, 2):
            t0 = time.time()
            r = self._call(system, attempt_content, schema, effort, max_tokens)
            dt = round(time.time() - t0, 2)
            self.calls += 1
            self.input_tokens += r.input_tokens
            self.output_tokens += r.output_tokens
            self.models_used.add(r.model)
            rec = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "stage": stage, "attempt": attempt,
                "provider": self.provider, "model": r.model, "fallback_used": r.fallback_used,
                "request_id": r.request_id, "stop": r.stop, "latency_sec": dt, "effort": effort,
                "usage": {"input": r.input_tokens, "output": r.output_tokens, "cache_read": r.cache_read},
                "request": {"system": [b["text"][:400] + "…" for b in system], "user": _redact(attempt_content)},
                "response_text": r.text,
            }
            if r.stop == "refusal":
                self._log(rec | {"error": f"refusal: {r.refusal_category}"})
                raise LLMError("REFUSAL", "Model ushbu kontentni tahlil qilishdan bosh tortdi "
                                          f"(kategoriya: {r.refusal_category}).")
            if r.stop == "max_tokens":
                self._log(rec | {"error": "max_tokens"})
                if attempt == 1:
                    max_tokens = min(max_tokens * 2, 64000)
                    continue
                raise LLMError("TRUNCATED", "Javob token limitiga yetib qirqildi.")
            try:
                parsed = model_cls.model_validate_json(r.text)
                self._log(rec | {"validation": "ok"})
                return parsed
            except ValidationError as e:
                errs = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:10])
                self._log(rec | {"validation": f"failed: {errs}"})
                if attempt == 2:
                    raise LLMError("INVALID_OUTPUT", f"Model javobi sxemaga mos kelmadi: {errs}") from e
                fix = (f"\n\nYour previous answer failed validation: {errs}. "
                       "Return the full JSON again with these problems fixed.")
                attempt_content = (content + fix) if isinstance(content, str) else \
                    list(content) + [{"type": "text", "text": fix}]
        raise LLMError("INVALID_OUTPUT", "Yaroqli javob olinmadi.")


# =============================================================== Claude
# Server tomonidagi "refusal fallback" faqat shu modellarda qo'llab-quvvatlanadi
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}


class ClaudeClient(BaseLLMClient):
    provider = "anthropic"
    max_images_per_request = 12

    def __init__(self, model: str, log_path: Path | None = None):
        super().__init__(log_path)
        import anthropic
        self._anthropic = anthropic
        self.model = model
        self.client = anthropic.Anthropic(max_retries=3)

    def _call(self, system, content, schema, effort, max_tokens) -> Reply:
        anthropic = self._anthropic
        kwargs: dict[str, Any] = dict(
            model=self.model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
        try:
            if self.model in _FALLBACK_MODELS:
                resp = self.client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
            else:
                resp = self.client.messages.create(**kwargs)
        except anthropic.AuthenticationError as e:
            raise LLMError("AUTH", "API kaliti noto'g'ri yoki yo'q. `ant auth login` qiling yoki ANTHROPIC_API_KEY o'rnating.") from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError("PERMISSION", f"Ruxsat yo'q: {e.message}") from e
        except anthropic.NotFoundError as e:
            raise LLMError("MODEL_NOT_FOUND", f"Model topilmadi ({self.model}): {e.message}") from e
        except anthropic.BadRequestError as e:
            raise LLMError("BAD_REQUEST", f"So'rov rad etildi: {e.message}") from e
        except anthropic.RateLimitError as e:
            raise LLMError("RATE_LIMIT", "So'rovlar limiti tugadi, birozdan keyin qayta urinib ko'ring.") from e
        except anthropic.APIStatusError as e:
            raise LLMError("API_ERROR", f"API xatosi ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("NETWORK", "Claude API bilan aloqa yo'q (internetni tekshiring).") from e
        except TypeError as e:  # SDK hech qanday kalit/profil topmasa shunday xato beradi
            if "authentication" in str(e).lower():
                raise LLMError("AUTH", "Claude API kaliti topilmadi. `ant auth login` qiling "
                                       "yoki ANTHROPIC_API_KEY o'rnating.") from e
            raise
        u = resp.usage
        stop = {"refusal": "refusal", "max_tokens": "max_tokens"}.get(resp.stop_reason, "end")
        det = getattr(resp, "stop_details", None)
        return Reply(
            text=next((b.text for b in resp.content if b.type == "text"), ""), stop=stop,
            model=getattr(resp, "model", self.model), request_id=getattr(resp, "_request_id", None),
            input_tokens=(u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
            + (getattr(u, "cache_creation_input_tokens", 0) or 0),
            output_tokens=u.output_tokens or 0, cache_read=getattr(u, "cache_read_input_tokens", None),
            fallback_used=any(getattr(b, "type", "") == "fallback" for b in resp.content),
            refusal_category=getattr(det, "category", None))


# =============================================================== Groq
class GroqClient(BaseLLMClient):
    """Groq (OpenAI-mos chat.completions). Rasmli so'rov -> vision modeli, matnli -> text modeli.

    Farqlar: alohida "developer" roli yo'q — system va developer bloklari ikkita system xabari
    sifatida yuboriladi; rasm `image_url` (data: URI) ko'rinishida; JSON Schema
    `response_format={"type": "json_schema", strict: true}` orqali; vision modeli bitta
    so'rovda ≤ 3 rasm qabul qiladi (pipeline paketlarni shunga qarab tuzadi).
    """
    provider = "groq"

    def __init__(self, vision_model: str, text_model: str, max_images: int, log_path: Path | None = None,
                 vision_max_output: int = 8000):
        super().__init__(log_path)
        # Bepul tarifda vision modelining OTPM limiti 1000; Groq "kutilgan chiqish"ni max_tokens'dan
        # hisoblaydi (16000 -> 1508 > 1000, rad etiladi; 8000 o'tadi). Shuning uchun chegara qo'yamiz.
        self.vision_max_output = vision_max_output
        import groq
        self._groq = groq
        self.vision_model, self.text_model = vision_model, text_model
        self.max_images_per_request = max_images
        try:
            self.client = groq.Groq(max_retries=2)
        except groq.GroqError as e:
            raise LLMError("AUTH", "Groq API kaliti topilmadi: GROQ_API_KEY ni .env yoki muhitda o'rnating.") from e

    PAD_NOTE = ("Note: each keyframe image was padded to a square with solid black bars; "
                "the black bars are padding, not part of the video frame.")

    @staticmethod
    def _pad_square(b64: str) -> str:
        """16:9 kadrni qora chiziqlar bilan kvadratga to'ldirish.

        Sinovda aniqlandi: Groq'dagi vision modeli to'rtburchak bo'lmagan rasmni o'zi
        (oq rang bilan) to'ldiradi va model kadrda yo'q "oq soha"ni tasvirlay boshlaydi
        (hallucination). O'zimiz qora rangda to'ldirib, buni promptda aytganimizda xato yo'qoladi.
        """
        import base64
        import cv2
        import numpy as np
        img = cv2.imdecode(np.frombuffer(base64.b64decode(b64), np.uint8), cv2.IMREAD_COLOR)
        h, w = img.shape[:2]
        if h != w:
            d = abs(w - h)
            t, b_ = (d // 2, d - d // 2) if w > h else (0, 0)
            l, r = (0, 0) if w > h else (d // 2, d - d // 2)
            img = cv2.copyMakeBorder(img, t, b_, l, r, cv2.BORDER_CONSTANT, value=(0, 0, 0))
        return base64.b64encode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1]).decode()

    @classmethod
    def _convert(cls, content):
        if isinstance(content, str):
            return content
        out = []
        for b in content:
            if b.get("type") == "image":
                out.append({"type": "image_url", "image_url": {
                    "url": f"data:image/jpeg;base64,{cls._pad_square(b['source']['data'])}"}})
            else:
                out.append({"type": "text", "text": b["text"]})
        if _has_images(content):
            out.insert(1, {"type": "text", "text": cls.PAD_NOTE})
        return out

    def _call(self, system, content, schema, effort, max_tokens) -> Reply:
        groq = self._groq
        model = self.vision_model if _has_images(content) else self.text_model
        kwargs: dict[str, Any] = dict(
            model=model, max_completion_tokens=min(max_tokens, 32000,
                                                   self.vision_max_output if model == self.vision_model else 32000),
            messages=[{"role": "system", "content": b["text"]} for b in system]
            + [{"role": "user", "content": self._convert(content)}],
            response_format={"type": "json_schema",
                             "json_schema": {"name": "output", "strict": True, "schema": schema}},
        )
        if model.startswith("openai/gpt-oss"):
            kwargs["reasoning_effort"] = {"low": "low", "medium": "medium"}.get(effort, "high")
        json_retries = 0
        for wait_round in range(10):  # bepul tarif: minutlik token limiti — kutib qayta urinamiz
            try:
                resp = self.client.chat.completions.create(**kwargs)
                break
            except groq.BadRequestError as e:
                # strict JSON rejimida model sxemaga mos bo'lmagan javob yaratsa Groq 400
                # "json_validate_failed" qaytaradi — bu tasodifiy generatsiya xatosi, qayta urinamiz
                body = getattr(e, "body", None) or {}
                code = (body.get("error", body) or {}).get("code") if isinstance(body, dict) else None
                if code == "json_validate_failed" and json_retries < 2:
                    json_retries += 1
                    self._log({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "json_validate_failed_retry",
                               "model": model, "detail": str(e)[:300]})
                    continue
                self._raise(e, model)
            except groq.RateLimitError as e:
                # "Request too large ... output tokens per minute (OTPM): Limit L, Requested R" — kutish
                # yordam bermaydi (so'rovning o'zi katta); max_tokens'ni mutanosib kamaytirib darhol qayta yuboramiz
                m = re.search(r"\(OTPM\): Limit (\d+), Requested (\d+)", str(e))
                if m and wait_round < 9:
                    limit, req = int(m.group(1)), int(m.group(2))
                    new_max = max(256, int(kwargs["max_completion_tokens"] * limit / req * 0.9))
                    self._log({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "otpm_reduce_max_tokens",
                               "model": model, "from": kwargs["max_completion_tokens"], "to": new_max})
                    kwargs["max_completion_tokens"] = new_max
                    continue
                if wait_round >= 9:
                    raise LLMError("RATE_LIMIT", "Groq limitiga yetildi (bepul tarif), keyinroq qayta urinib ko'ring.") from e
                ra = e.response.headers.get("retry-after") if e.response is not None else None
                if ra and float(ra) > 120:  # kunlik (TPD/RPD) limit — kutish ma'nosiz
                    self._log({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "daily_limit", "model": model,
                               "retry_after": ra, "detail": str(e)[:300]})
                    raise LLMError("DAILY_LIMIT", f"Groq bepul tarifining kunlik limiti tugadi ({model}). "
                                   f"Taxminan {round(float(ra) / 60)} daqiqadan keyin qayta urinib ko'ring "
                                   "yoki boshqa kalit / pullik tarifdan foydalaning.") from e
                delay = min(float(ra) if ra else 20.0, 90.0) + 1.0
                self._log({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "rate_limit_wait",
                           "model": model, "sleep_sec": delay, "detail": str(e)[:300]})
                time.sleep(delay)
            except Exception as e:
                status = getattr(e, "status_code", None)
                self._log({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "api_error", "model": model,
                           "status": status, "detail": f"{type(e).__name__}: {str(e)[:400]}"})
                # vaqtinchalik xatolar (server band, tarmoq, 413 = minutlik limit to'lgan) — kutib qayta urinamiz
                transient = status in (413, 498, 500, 502, 503, 504) or isinstance(e, groq.APIConnectionError)
                if transient and wait_round < 9:
                    time.sleep(30 if status == 413 else 10)
                    continue
                self._raise(e, model)
        else:  # 10 urinish ham "qayta urinish" bilan tugadi (masalan, kutishlardan keyin yana JSON xatosi)
            raise LLMError("RATE_LIMIT", "Groq so'rovi bir necha urinishdan keyin ham bajarilmadi, keyinroq qayta urinib ko'ring.")
        return self._reply(resp, model)

    def _raise(self, e: Exception, model: str):
        groq = self._groq
        try:
            raise e
        except groq.AuthenticationError as e:
            raise LLMError("AUTH", "Groq API kaliti noto'g'ri.") from e
        except groq.NotFoundError as e:
            raise LLMError("MODEL_NOT_FOUND", f"Model topilmadi ({model}).") from e
        except groq.BadRequestError as e:
            raise LLMError("BAD_REQUEST", f"So'rov rad etildi ({model}): {str(e)[:300]}") from e
        except groq.APIStatusError as e:
            raise LLMError("API_ERROR", f"API xatosi ({e.status_code}): {str(e)[:300]}") from e
        except groq.APIConnectionError as e:
            raise LLMError("NETWORK", "Groq API bilan aloqa yo'q (internetni tekshiring).") from e

    def _reply(self, resp, model: str) -> Reply:
        ch = resp.choices[0]
        stop = {"length": "max_tokens", "content_filter": "refusal"}.get(ch.finish_reason, "end")
        u = resp.usage
        return Reply(text=ch.message.content or "", stop=stop, model=resp.model or model,
                     request_id=getattr(resp, "id", None), input_tokens=u.prompt_tokens or 0,
                     output_tokens=u.completion_tokens or 0)


def make_client(settings: Settings, log_path: Path | None = None) -> BaseLLMClient:
    if settings.provider == "groq":
        return GroqClient(settings.groq_vision_model, settings.groq_text_model,
                          settings.groq_max_images, log_path, settings.groq_vision_max_output)
    if settings.provider == "anthropic":
        return ClaudeClient(settings.model, log_path)
    raise LLMError("BAD_PROVIDER", f"Noma'lum provayder: {settings.provider} (anthropic | groq)")
