# AI Video Content Analyzer (VCA)

Videoni **sahnalarga ajratadigan**, **asosiy voqealarni** vaqt belgisi bilan aniqlaydigan va **avtomatik tavsif** (strukturaviy JSON xulosa) yaratadigan tizim. Natija oxirida video nima haqidaligi **yozma konspekt** ko'rinishida beriladi (`konspekt.md`).
Prompt Engineering fani, yakuniy loyiha №22 — **Multimodal + Summarization + Structured output**.

```
video (+ .srt) ─► OpenCV: tekshiruv, sahnalar, kalit kadrlar ─► Claude (multimodal): har sahna JSON
                ─► Claude: xulosa / voqealar / boblar JSON ─► kod validatori + LLM verifier
                ─► (xato bo'lsa) self-correction ─► report.json + veb sahifa
```

## Ishga tushirish

```bash
cd ~/Desktop/prompt
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # bir marta (allaqachon qilingan)

# LLM provayderi — kalitni .env fayliga yozing (.env.example dan nusxa oling):
#   Groq (standart, bepul tarif):  GROQ_API_KEY=gsk_...
#   yoki Anthropic Claude:         VCA_PROVIDER=anthropic va ANTHROPIC_API_KEY=sk-ant-... (yoki `ant auth login`)

.venv/bin/python tests/make_test_data.py        # sinov videolarini yaratish (allaqachon qilingan)
.venv/bin/python web/app.py                     # veb-ilova: http://127.0.0.1:5000
```

Veb-ilovada videoni sahifaga tashlash (yoki tanlash) kifoya: fayl darhol yuklanadi va to'liq AI tahlili o'zi boshlanadi, tugmani bosish shart emas. Jarayon sahifasida bosqichlar va foiz ko'rinadi; tayyor bo'lgach natija o'zi ochiladi. Natija sahifasida konspekt, voqealar, sahnalar, nutq matni va tekshiruv tablari bor, har bir vaqt belgisi bosilganda video o'sha joydan qo'yiladi. Xato bo'lsa (masalan, Groq kunlik limiti) "Qayta urinish" tugmasi videoni qayta yuklamasdan tahlilni takrorlaydi. Bosh sahifada oxirgi tahlillar ro'yxati turadi.

CLI va API:

```bash
.venv/bin/python -m vca analyze video.mp4 --srt sub.srt --lang uz   # to'liq tahlil
.venv/bin/python -m vca analyze video.mp4 --offline                 # faqat sahna aniqlash (API'siz)
.venv/bin/python -m vca analyze video.mp4 --reuse-scenes results/.../report.json  # sahnalarni qayta tahlil qilmasdan faqat xulosa/konspekt
.venv/bin/python -m vca analyze video.mp4 --speech-lang ru           # nutq tili (standart uz; auto = avtomatik aniqlash)
.venv/bin/python -m vca analyze video.mp4 --no-asr                  # nutqni matnga aylantirmaslik
.venv/bin/python -m vca schema                                      # JSON Schema'lar
curl -F video=@video.mp4 -F lang=en http://127.0.0.1:5000/api/analyze  # REST API
```

Sozlamalar (`.env.example`): `VCA_PROVIDER` (`groq` | `anthropic`), Groq uchun `VCA_GROQ_VISION_MODEL` (standart `qwen/qwen3.8-27b`) va `VCA_GROQ_TEXT_MODEL` (standart `openai/gpt-oss-120b`), Claude uchun `VCA_MODEL` (standart `claude-opus-5-5`), `VCA_MAX_VIDEO_MB`, `VCA_MAX_DURATION_SEC`, `VCA_WEB_PARALLEL` (veb-ilovada bir vaqtda ishlaydigan AI tahlillari soni, standart 1 — qolganlari navbatda turadi; tezkor rejim navbatsiz).

Ikki provayder bitta interfeys orqali ishlaydi (`vca/llm.py`): promptlar, sxemalar va pipeline bir xil. Groq'da rasmli bosqich vision modeliga, xulosa va verifier esa alohida matn modeliga boradi — verifier xulosani yozgan modeldan boshqa model bo'ladi.

## Nutqni matnga aylantirish (ASR)

Subtitr fayli berilmasa, dastur videodagi ovozni ajratib, Groq Whisper (`whisper-large-v3`) bilan matnga aylantiradi (`transcript_asr.srt`). Shunda konspekt nafaqat kadrlarga, balki videoda aytilgan gaplarga ham tayanadi. Nutq tili standart holda `uz` (veb sahifada "Videodagi nutq tili" tanlovi, CLI'da `--speech-lang`). Avtomatik aniqlash o'zbekcha nutqni ko'pincha qozoqcha deb oladi, shuning uchun tilni aniq bergan ma'qul. Jim videolarda Whisper "Thank you for watching" kabi iboralarni to'qiydi; bunday segmentlar filtrlanadi. ASR matni modelga "taxminiy, xato bo'lishi mumkin" degan izoh bilan beriladi.

**Muhim:** veb sahifadagi "Faqat sahnalarga ajratish" belgisi qo'yilsa, AI ishlamaydi: na tavsif, na konspekt bo'ladi.

## Groq bepul tarifi limitlari

Vision modeli (`qwen/qwen3.8-27b`): so'rovda ≤ 3 rasm, minutiga 8000 token, **kuniga 200 000 token** (sirpanuvchi 24 soat). Limit hisoblagichi har rasmni ≈ 2050 token deb baholaydi, shuning uchun bir kunda taxminan 30 ta rasmli so'rov yuborish mumkin. Bundan tashqari vision modelida **daqiqasiga 1000 ta chiqish tokeni** (OTPM) cheklovi bor: Groq kutilgan chiqishni `max_tokens` dan hisoblaydi, shuning uchun vision so'rovlari `VCA_GROQ_VISION_MAX_OUTPUT=8000` bilan cheklangan, OTPM xatosi kelsa esa `max_tokens` avtomatik kamaytirilib qayta yuboriladi. Kunlik limit tugasa dastur `DAILY_LIMIT` xatosini va qancha kutish kerakligini aytadi. Tejash uchun: qisqa videolar, `--reuse-scenes`, yoki boshqa kalit / pullik tarif.

## Testlar

```bash
.venv/bin/python tests/run_tests.py             # 14 holat, LLM API bilan; docs/04_test_jadvali.md ni yangilaydi
.venv/bin/python tests/run_tests.py --offline   # faqat deterministik qism
.venv/bin/python tests/run_tests.py --only T13  # bitta test
.venv/bin/python -m unittest tests/test_unit.py tests/test_web.py -v   # 40 unit/integratsion/veb test (API'siz)
```

Har bir test uchun dalillar: `results/tests/<vaqt>/<TID>/report.json`, `llm_calls.jsonl` (har LLM so'rovi va javobi), `keyframes/*.jpg`.

## Loyiha tuzilishi

```
vca/            config · video (OpenCV) · transcript · prompts · schemas · llm (Groq / Claude) · validate · pipeline · cli
prompts/        system.md · developer_{scene,summary,verifier}.md · user_{scene,summary,verifier}.md · fewshot_scene.json
web/            Flask ilova + shablonlar (yuklash, jarayon, natija sahifasi), REST API
tests/          make_test_data.py · cases.py (14 holat) · run_tests.py · test_unit.py · test_web.py · data/
docs/           01 muammo · 02 arxitektura · 03 promptlar · 04 test jadvali · 05 xavfsizlik · 06 texnik hisobot · 07 himoya
results/        ishga tushirish natijalari va test dalillari
```

## Baholash mezonlari bo'yicha xarita

| Mezon (ball) | Qayerda |
|---|---|
| 1. Muammo va talablar (1.0) | [docs/01_muammo_va_talablar.md](docs/01_muammo_va_talablar.md) |
| 2. Prompt arxitekturasi (2.0) | [prompts/](prompts/), [docs/03_promptlar.md](docs/03_promptlar.md), `vca/prompts.py` |
| 3. Majburiy usullar: Multimodal, Summarization, Structured output (2.0) | `vca/pipeline.py`, `vca/schemas.py`, [docs/06_texnik_hisobot.md](docs/06_texnik_hisobot.md#yechim) |
| 4. Funksionallik (1.5) | `web/app.py`, `vca/cli.py`, REST `/api/analyze` |
| 5. Testlash (1.5) | [docs/04_test_jadvali.md](docs/04_test_jadvali.md), `tests/` |
| 6. Ishonchlilik va xavfsizlik (1.0) | [docs/05_xavfsizlik_va_ishonchlilik.md](docs/05_xavfsizlik_va_ishonchlilik.md), T11–T14 |
| 7. Hujjatlashtirish va himoya (1.0) | `docs/`, [docs/07_himoya_rejasi.md](docs/07_himoya_rejasi.md) |

Majburiy materiallar: prototip (veb/CLI/API) · promptlar to'plami (`prompts/`) · arxitektura sxemasi (`docs/02`) · test jadvali (`docs/04`) · natijalar dalili (`results/`) · texnik hisobot (`docs/06`).
