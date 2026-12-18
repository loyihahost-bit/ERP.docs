# 6. Qisqa texnik hisobot — AI Video Content Analyzer

**Topshiriq №22.** Videoni sahnalarga ajratish, asosiy voqealarni aniqlash va avtomatik tavsif yaratish tizimi.
**Majburiy texnik yo'nalishlar:** Multimodal + Summarization + Structured output.

## Muammo

Videoning mazmunini bilish uchun uni to'liq ko'rish kerak. Qo'lda sahnalarga bo'lish, voqealarni belgilash va tavsif yozish sekin va subyektiv. Oddiy "videoni LLMga berib xulosa so'rash" esa ikki muammo tug'diradi: (1) model vaqt belgilarini va ko'rmagan narsalarni o'ylab topadi (hallucination), (2) natijani boshqa tizimlar ishlata olmaydi (strukturasiz matn).

## Yechim

Gibrid pipeline: **o'lchanadigan narsani kod qiladi, ma'noni model chiqaradi, natijani yana kod va ikkinchi model tekshiradi.**

1. OpenCV: kirish tekshiruvi → sahna chegaralari (HSV gistogramma, Bhattacharyya; cut + fade) → kalit kadrlar → harakat/yorqinlik statistikasi.
2. Claude (multimodal): har 6 sahna paketi uchun kalit kadrlar + statistika + transkript bo'lagi → har sahna bo'yicha JSON (tavsif, obyektlar, ekran matni, sahna turi, muhimlik, asosiy voqeami, ishonch, noaniqlik, injection belgisi).
3. Claude (summarization): sahna JSON'lari + transkript → sarlavha, qisqa/batafsil xulosa, mavzular, asosiy voqealar (vaqt + dalil), boblar, transkript mosligi, cheklovlar.
4. Tekshiruv: kod validatori (vaqt, ID, qamrov) + LLM verifier (da'vo → dalil, `grounding_score`). Muvaffaqiyatsiz bo'lsa — aniq xatolar bilan **self-correction**.

Majburiy yo'nalishlarning amaldagi ifodasi:

| Yo'nalish | Qanday amalga oshirilgan | Dalil |
|---|---|---|
| **Multimodal** | Har sahnadan 1–2 JPEG kadr `image` bloklari sifatida + matnli statistika + transkript bitta so'rovda | `vca/pipeline.py::_scene_blocks`, `llm_calls.jsonl` (`"type":"image"` yozuvlari), `keyframes/` |
| **Summarization** | Map-reduce: sahna darajasida tavsif → butun video xulosasi, voqealar, boblar | `prompts/developer_summary.md`, `report.json → summary` |
| **Structured output** | 3 ta JSON Schema `output_config.format` orqali + Pydantic qayta tekshiruvi | `vca/schemas.py`, `python -m vca schema`, test `schema_valid` |

## Foydalanilgan texnologiyalar

Python 3.12 · **Groq** API (Groq SDK 1.7): vision `qwen/qwen3.8-27b`, matn `openai/gpt-oss-120b`, strict JSON Schema — sinovlar shu bilan o'tkazilgan · muqobil provayder: Anthropic Claude (`claude-opus-5-5`, structured outputs, effort, prompt caching, refusal fallback) · OpenCV 5.1 (FFmpeg backend) · NumPy · Pydantic 2 · Flask 3 (veb + REST API) · unittest.

## Prompt dizayni (qisqacha)

- system (umumiy rol + tamoyillar + xavfsizlik) / developer (bosqich vazifasi + maydon yo'riqnomasi + few-shot) / user (faqat ma'lumot, shablon) — uchta qatlam alohida fayllarda.
- Few-shot: 3 namuna — oddiy, qorong'i kadr (to'qimaslik), injection (qayd etib, bajarmaslik).
- Delimiters: `<untrusted_transcript>`, `<scene_analyses>`, `<candidate_summary>`, `<revision_feedback>`.
- Grounding signal: `motion=static|low|medium|high`, `dark=true|false` — model statik kadrdan harakat to'qimasligi uchun.
- Batafsil: [03_promptlar.md](03_promptlar.md).

## Test natijalari

14 ta test holati (odatiy 2, murakkab 3, noto'g'ri/chala 3, chegaraviy 4, xavfsizlik 2), har birida 2–7 ta avtomatik tekshiruv; kutilgan va olingan natija jadvali [04_test_jadvali.md](04_test_jadvali.md) da (skript avtomatik yaratadi). Qo'shimcha 14 ta unit/integratsion test (`tests/test_unit.py`).

| Qism | Holat |
|---|---|
| Deterministik qism (sahna aniqlash, kirish xatolari, transkript, injection skaneri) | **14/14 PASS** (offline rejim), sahna chegaralari sintetik videolarda ground truth bilan bir xil |
| Unit + stub integratsion testlar (self-correction sikli, refusal, yaroqsiz JSON, untrusted teglar) | **14/14 OK** |
| LLM qismi (multimodal tavsif, xulosa, verifier, injection'ga chidamlilik) | `tests/run_tests.py` ni API kaliti bilan ishga tushirgandan keyin 04-jadvalga avtomatik yoziladi |

## Cheklovlar

- Nutq `.srt/.vtt` orqali yoki Whisper ASR bilan kiradi. Sinovda avtomatik til aniqlash o'zbekcha nutqni qozoqcha deb oldi, shuning uchun nutq tili standart holda `uz` qilib beriladi. Jim videoda Whisper "Thank you for watching" kabi iboralarni to'qiydi; bunday segmentlar filtr bilan tashlab yuboriladi.
- Model kalit kadrlarni ko'radi, uzluksiz videoni emas: kadrlar orasidagi qisqa voqealar o'tkazib yuborilishi mumkin.
- Sahna aniqlash chegaralari (0.35 / 0.50) umumiy videolar uchun tanlangan; juda dinamik videolarda (sport, kamera tez harakatlanishi) ortiqcha bo'linish bo'lishi mumkin.
- Verifier ham LLM — u 100% ishonchli emas; shuning uchun faktik tekshiruvlar kodda.
- Sinov videolari sintetik (natijani oldindan bilish uchun); real videolar himoyada qo'shimcha ko'rsatiladi.
- Xarajat: Opus modelida bir daqiqalik video taxminan 3–5 so'rov; `VCA_MODEL=claude-sonnet-5-5` arzonroq variant.

## Takomillashtirish

1. **ASR sifati**: o'zbek tiliga moslangan nutq modeli; hozircha Whisper o'zbekcha nutqda so'z xatolariga yo'l qo'yadi.
2. Uzun sahnalar uchun ko'proq kadr yoki qisqa klip (adaptive sampling: `motion` yuqori bo'lsa ko'proq kadr).
3. Sahna aniqlashni o'rganiladigan modelga (TransNetV2) almashtirish va real dataset'da (masalan, BBC Planet Earth shot boundary) F1 o'lchash.
4. Eval to'plamini real videolar bilan kengaytirish, verifier'ni inson baholari bilan kalibrlash.
5. Asinxron navbat (Celery/RQ) va natijalar bazasi; videolar bo'yicha semantik qidiruv (embedding).
