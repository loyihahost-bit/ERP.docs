# 2. Arxitektura va jarayon sxemasi

## 2.1. Umumiy oqim

```mermaid
flowchart TD
    U[Foydalanuvchi<br/>Web UI / CLI / REST API] -->|video + srt? + til| P1

    subgraph DET[Deterministik qism — OpenCV, LLMsiz]
        P1[1. probe: format, hajm,<br/>davomiylik, buzilganlik] -->|xato| E[(Xato kodi<br/>LLM chaqirilmaydi)]
        P1 --> P2[2. Sahna aniqlash<br/>HSV gistogramma, Bhattacharyya<br/>cut + fade]
        P2 --> P3[3. Kalit kadrlar<br/>1–2 JPEG / sahna, 768px]
        T[Subtitr .srt/.vtt] --> P4[4. Transkript parser<br/>+ injection skaneri]
        A[Subtitr yo'q bo'lsa:<br/>ffmpeg audio → Whisper ASR<br/>+ to'qilgan iboralar filtri] --> P4
    end

    subgraph LLM[Claude — prompt pipeline]
        S1[5. Sahna tahlili<br/>MULTIMODAL: kadr + statistika + nutq<br/>paket: 6 sahna, JSON Schema]
        S2[6. Umumlashtirish<br/>xulosa, voqealar, boblar<br/>JSON Schema]
        S3[7b. Verifier LLM-as-judge<br/>da'vo → dalil, grounding score]
    end

    P3 --> S1
    P4 --> S1
    S1 --> V0{sahna ID lar<br/>mosmi?}
    V0 -->|yo'q, 1 marta| S1
    V0 -->|ha| S2
    P4 --> S2
    S2 --> V1[7a. Kod validatori<br/>vaqt, ID, boblar qamrovi]
    V1 --> S3
    S3 --> D{PASS?<br/>xato yo'q, grounding ≥ 0.8,<br/>injection'ga bo'ysunmagan}
    D -->|yo'q| F[8. Self-correction<br/>revision_feedback] --> S2
    D -->|ha yoki urinish tugadi| R[(report.json<br/>llm_calls.jsonl<br/>keyframes/)]
    R --> U
```

## 2.2. Komponentlar

| Modul | Fayl | Vazifasi | LLM? |
|---|---|---|---|
| Nutq → matn | `vca/asr.py` | Subtitr berilmasa audioni ajratadi (ffmpeg), Groq Whisper (`whisper-large-v3`) bilan matnga aylantiradi; ishonchsiz va to'qilgan segmentlarni tashlaydi; `transcript_asr.srt` yozadi | Whisper |
| Sozlamalar | `vca/config.py` | Kirish chegaralari, model, effort, sahna aniqlash chegaraviy qiymatlari | — |
| Video | `vca/video.py` | `probe()`, `detect_scenes()`, `extract_keyframes()` | yo'q |
| Transkript | `vca/transcript.py` | SRT/VTT parser, sahnaga taqsimlash, injection skaneri | yo'q |
| Promptlar | `vca/prompts.py` + `prompts/*` | Fayldan yuklash, `$shablon` to'ldirish, few-shot qo'shish, system+developer bloklari | — |
| Sxemalar | `vca/schemas.py` | 3 ta JSON Schema (API uchun) + Pydantic modellar (kod tekshiruvi) | — |
| LLM mijoz | `vca/llm.py` | Ikki provayder (Groq, Claude) bitta interfeys: structured output, refusal/max_tokens/xato kodlari, limitda kutish, Pydantic validatsiya + 1 marta tuzatish, JSONL log | ha |
| Validator | `vca/validate.py` | Javobni haqiqiy video ma'lumotlari bilan solishtirish | yo'q |
| Pipeline | `vca/pipeline.py` | Bosqichlarni boshqarish, self-correction sikli, hisobot | — |
| Interfeyslar | `web/app.py`, `vca/cli.py` | Veb (fon rejimi + progress), REST `POST /api/analyze`, CLI | — |
| Testlar | `tests/` | Test ma'lumotlari generatori, 14 ta holat, avtomatik jadval, unit testlar | — |

## 2.3. Model va API sozlamalari

Provayder `VCA_PROVIDER` bilan tanlanadi. Sinovlar **Groq** bilan o'tkazilgan.

### Groq (standart)

| Parametr | Qiymat | Sabab |
|---|---|---|
| Vision modeli (sahna tahlili) | `qwen/qwen3.8-27b` | Bu kalitda mavjud yagona rasmni tushunadigan model; strict JSON Schema'ni qo'llab-quvvatlaydi |
| Matn modeli (xulosa, verifier) | `openai/gpt-oss-120b`, `reasoning_effort` bosqichga qarab | Kuchliroq mulohaza; verifier sahnalarni tavsiflagan modeldan boshqa model bo'ladi |
| Chiqish | `response_format = {type: json_schema, strict: true}` | Javob sxemaga mos JSON |
| Rasm | so'rovda ≤ 2 ta; kvadratga **qora chiziq** bilan to'ldiriladi + modelga izoh | Bepul tarif limiti (7000 token/daq, rasm ≈ 2050 token deb hisoblanadi); 16:9 kadrda model yo'q "oq soha"ni to'qiganligi sinovda aniqlandi |
| Rate limit | 429 da `retry-after` bo'yicha kutib, 8 martagacha qayta urinish | Bepul tarifda uzun videolar sekin, lekin to'xtamaydi |
| System/developer | ikkita `system` xabari | OpenAI-mos API'da developer roli yo'q |

### Anthropic Claude (muqobil)

| Parametr | Qiymat | Sabab |
|---|---|---|
| Model | `claude-opus-5-5` (`VCA_MODEL` bilan o'zgaradi) | Multimodal (rasm), structured outputs, 1M kontekst |
| Chiqish | `output_config.format = {type: json_schema, schema: …}` | Constrained decoding: javob doim sxemaga mos JSON |
| Effort | sahna `medium`, xulosa `high`, verifier `medium` | Xulosa — eng mas'uliyatli bosqich; sahna paketlari ko'p, tejamkorlik |
| Thinking | adaptive (modelda doim yoqilgan) | Murakkab bosqichlarda model o'zi chuqurroq o'ylaydi |
| Refusal fallback | `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`) | Xavfsizlik klassifikatori rad etsa, server boshqa modelda qayta urinadi; baribir rad bo'lsa — `REFUSAL` xatosi |
| Prompt caching | developer blokida `cache_control: ephemeral` | System+developer+few-shot har paketda bir xil → arzonroq va tezroq |
| Rasm | JPEG, uzun tomoni ≤ 768 px, paketda ≤ 12 ta | Token xarajatini nazorat qilish |
| Retry | SDK `max_retries=3` (429/5xx) | Vaqtinchalik xatolarga chidamlilik |

## 2.4. Chiqish JSON tuzilmasi

To'liq sxemalarni chop etish: `.venv/bin/python -m vca schema`.

```jsonc
{
  "schema_version": "1.0", "run_id": "...", "language": "uz", "model": "claude-opus-5-5",
  "video": {"filename": "...", "duration_sec": 24.0, "fps": 10, "width": 640, "height": 360, ...},
  "transcript": {"provided": true, "usable": true, "cue_count": 4},
  "scenes": [{
    "scene_id": "s01", "start_sec": 0.0, "end_sec": 6.0, "duration_sec": 6.0,
    "transition": "start|cut|gradual", "motion_score": 0.0001, "motion_level": "static|low|medium|high",
    "mean_brightness": 199.2, "is_dark": false, "keyframes": [{"time_sec": 3.0, "path": ".../s01_0003.00.jpg"}],
    "analysis": {
      "visual_description": "...", "setting": "...", "objects": [], "people_count": "0|1|2-5|6+|unknown",
      "actions": [], "on_screen_text": [], "speech_summary": "...", "scene_type": "presentation_slide|...",
      "importance": 1-5, "is_key_event": true, "key_event": "...", "confidence": "low|medium|high",
      "uncertainty_note": "...", "injection_attempt_detected": false }
  }],
  "summary": {
    "title": "...", "short_summary": "...", "detailed_summary": "...", "main_topics": [],
    "key_events": [{"event_id": "e1", "scene_id": "s02", "start_sec": 6.0, "end_sec": 12.0,
                    "title": "...", "description": "...", "evidence": "...", "confidence": "high"}],
    "chapters": [{"title": "...", "start_sec": 0.0, "end_sec": 12.0, "scene_ids": ["s01", "s02"]}],
    "transcript_consistency": {"status": "consistent|partially_consistent|inconsistent|no_transcript", "note": "..."},
    "content_warnings": [], "limitations": [],
    "notes": {"overview": "...", "sections": [{"heading": "...", "start_sec": 0.0, "end_sec": 12.0, "points": ["..."]}],
              "key_takeaways": ["..."], "terms": [{"term": "...", "definition": "..."}]} },
  "konspekt_md": "# Konspekt: ...",
  "verification": {"passed": true, "grounding_score": 0.93, "rounds": 1, "self_corrected": false,
                   "attempts": [{"deterministic_errors": [], "grounding_score": 0.93, "unsupported_claims": [], ...}],
                   "claims": [{"claim": "...", "verdict": "supported", "evidence_scene_ids": ["s02"], "comment": ""}]},
  "security": {"transcript_injection_phrases": [], "scenes_with_injection": []},
  "warnings": [], "usage": {"llm_calls": 3, "input_tokens": 0, "output_tokens": 0}, "elapsed_sec": 0.0
}
```

## 2.5. Sahna aniqlash algoritmi (deterministik)

1. Video `sample_fps = 4` chastotada o'qiladi; har kadr 160×90 ga kichraytiriladi.
2. HSV gistogramma (16×8×8) hisoblanadi; ketma-ket kadrlar orasidagi **Bhattacharyya masofasi** `d`.
3. `d > 0.35` → **keskin kesish**. Sahna boshidagi kadrdan to'plangan masofa `> 0.50` → **sekin o'tish**.
4. Sahna ≥ 0.8 s bo'lishi kerak (miltillashdan himoya).
5. Fade paytida ketma-ket qisqa (< 1.5 s), ichida kadrlar uzluksiz o'zgaradigan (`motion > 0.002`) bo'laklar bitta `gradual` sahnaga birlashtiriladi (≤ 4 s).
6. Sahnalar > 40 bo'lsa, eng qisqasi qo'shnisiga qo'shiladi.
7. Har sahna uchun: o'rtacha yorqinlik (`is_dark < 18`), harakat (`motion_score` → `static/low/medium/high`), kalit kadr(lar): sahna o'rtasi; ≥ 8 s bo'lsa 1/3 va 2/3 nuqtalar.

Nega LLM emas? Sahna chegaralari — o'lchanadigan signal: kod tez, bepul, takrorlanadigan va xato qilsa tushuntirib bo'ladi. LLM esa "ma'no" qismiga (tavsif, voqea, xulosa) ishlatiladi. Vaqt belgilari doim koddan keladi — model ularni o'ylab topa olmaydi.
