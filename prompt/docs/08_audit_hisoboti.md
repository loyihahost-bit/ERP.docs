# 8. Tizim auditi: topilgan xatolar, tuzatishlar va sinov natijalari

Sana: 2026-12-18 · Qamrov: butun loyiha (`vca/`, `web/`, `prompts/`, `tests/`, `docs/`).

## 8.1. Umumiy holat

Tizim arxitekturasi to'g'ri: deterministik bosqichlar (OpenCV, validator) va LLM bosqichlari aniq
ajratilgan, chiqishlar JSON Schema + Pydantic bilan cheklangan, xatolar tiplangan kodlarga aylanadi.
Audit **13 ta nuqson** topdi: 2 tasi yuqori, 7 tasi o'rta, 4 tasi past darajali. Ularning **hammasi
tuzatildi va regressiya testi bilan tasdiqlandi**. Audit davomida 1 ta xatoni o'zim kiritib
qo'ygandim (F-string); uni linter ushladi va u ham tuzatildi.

Loyihada ma'lumotlar bazasi, autentifikatsiya va foydalanuvchi rollari **yo'q**: natijalar
`results/` papkasidagi fayllarda saqlanadi, ilova esa faqat `127.0.0.1` da ishlaydigan bir
foydalanuvchili lokal vosita. Shu sababli audit talablaridagi DB (sxema, migratsiya, indeks) va
rollar bo'limlari bu loyihaga taalluqli emas. Ularning o'rniga fayl tizimidagi natijalarning
yaxlitligi va parallel so'rovlar tekshirildi.

## 8.2. Tekshirilgan modullar

| Modul | Nima tekshirildi |
|---|---|
| `vca/video.py` | probe (format, hajm, davomiylik), sahna aniqlash, kalit kadrlar; MP4/WebM/MKV, stream konteynerlar |
| `vca/transcript.py`, `vca/asr.py` | SRT/VTT o'qish, injection skaneri, Whisper ASR, ffmpeg xatolari |
| `vca/llm.py` | Claude/Groq mijozlari, qayta urinish sikllari, limit (TPM/TPD/OTPM) va JSON xatolari |
| `vca/pipeline.py`, `vca/validate.py`, `vca/konspekt.py` | bosqichlar tartibi, self-correction, validator qoidalari, konspekt |
| `vca/schemas.py`, `vca/prompts.py`, `prompts/` | sxema ↔ Pydantic mosligi, shablon o'zgaruvchilari, few-shot |
| `vca/cli.py` | argumentlar, xato chiqishi, exit kodlari |
| `web/app.py` | barcha marshrutlar: `/`, `/analyze`, `/retry`, `/job`, `/api/job`, `/result`, `/runs`, `/api/analyze`, 413 |
| `web/templates/*` | yuklash, jarayon, xato va natija sahifalari; XSS; JS sintaksisi (`node --check`) |
| `tests/` | unit, veb, 14 ta real holat; test yurgizgichining hisoboti |

## 8.3. Topilgan va tuzatilgan nuqsonlar

| # | Daraja | Nuqson (qanday takrorlandi) | Asosiy sabab | Tuzatish | Regressiya testi |
|---|---|---|---|---|---|
| 1 | **Yuqori** | Kirill harfli nomli video (`видео.mp4`) va subtitr (`субтитры.srt`) **rad etilardi**: "'' formati qo'llab-quvvatlanmaydi" (400). Brauzer tekshiruvidan o'tib, serverda yiqilardi. | `secure_filename("видео.mp4")` → `"mp4"`: lotin bo'lmagan harflar bilan birga nuqta ham ketib, kengaytma yo'qoladi | `_safe_name()`: nom va kengaytma alohida tozalanadi (`видео.mp4` → `video.mp4`); subtitr nomi videonikiga teng bo'lsa ham ustidan yozilmaydi | `test_safe_name_keeps_extension_for_non_latin_names`, `test_cyrillic_video_and_subtitle_names_are_accepted` (eski xatti-harakat bilan FAIL bo'lishi mutatsiya bilan tekshirildi) |
| 2 | **Yuqori** | Davomiyligi yozilmagan WebM/MKV (brauzer, ekran yozuvi, stream) → `TOO_SHORT: 0.00 s`. Bu tuzatilsa ham, bunday fayllarda **kalit kadrlar umuman chiqmasdi** (AI'ga rasm bormasdi). | OpenCV kadrlar sonini `-9.2e16` deb qaytaradi; indeksi yo'q faylda kadrga sakrash (seek) ishlamaydi | `probe()`: kadrlar soni noma'lum bo'lsa sanaladi (15 daqiqadan keyin to'xtaydi), o'rtacha fps hisoblanadi; `extract_keyframes()`: seek ishlamasa, kadrlar ketma-ket o'qiladi | `test_stream_container_without_duration_is_analyzed` (stream MKV: 12 s, 3 sahna, har birida kadr) |
| 3 | O'rta | Retry'ni ikki marta bosish yoki ikki tab → **ikkita tahlil bitta papkaga** yozadi | "ishlayaptimi?" tekshiruvi bilan ishga tushirish atomik emas edi | `_launch()` bitta qulf ostida; ishlayotgan bo'lsa yangisi boshlanmaydi | `test_double_retry_starts_only_one_analysis` (4 parallel so'rov → 1 tahlil) |
| 4 | O'rta | Tezkor natijadan "To'liq AI tahlili"ga o'tilganda AI limitga urilsa, **tezkor natija ham yo'qolardi** | retry boshida `report.json` o'chirilardi | Fayl o'chirilmaydi (yangisi faqat muvaffaqiyatda yoziladi); xato sahifasida "Oldingi natijani ko'rish" tugmasi | `test_failed_retry_keeps_previous_result` |
| 5 | O'rta | Tahlil paytida server qayta ishga tushsa, jarayon sahifasi **cheksiz** "Server bilan aloqa yo'q…" deb kutardi; sahifani yangilash esa 404 berardi | jarayon faqat xotirada; 404 tarmoq xatosi deb qaraldi | 404 bo'lsa sahifa yangilanadi; video bor, natija yo'q bo'lsa `INTERRUPTED` holati va "Qayta urinish" ko'rsatiladi | `test_job_lost_on_restart_offers_retry_instead_of_endless_wait` + skrinshot |
| 6 | O'rta | **CSRF**: istalgan sayt foydalanuvchi brauzeri orqali `127.0.0.1:5000/analyze` yoki `/retry` ga forma yuborib, API kvotasini sarflatishi mumkin edi | autentifikatsiya yo'q, kelib chiqish (origin) tekshirilmasdi | POST'da `Origin` shu server bo'lmasa → 403 `FORBIDDEN_ORIGIN`; curl va skriptlar (Origin yo'q) ishlashda davom etadi | `test_post_from_other_site_is_rejected`, `test_same_origin_and_scripts_are_allowed`; real serverda curl bilan: 403 |
| 7 | O'rta | Bir nechta video bir vaqtda AI tahliliga tushsa, bepul tarifning umumiy minutlik limitini bo'lishib, bir-birini `RATE_LIMIT` ga olib kelardi; UI esa "Navbatda…" deb ko'rsatardi, holbuki haqiqiy navbat yo'q edi | parallel cheklov yo'q edi | AI tahlillari navbati (`VCA_WEB_PARALLEL`, standart 1); navbatda turgan tahlil "Navbatda: oldingi tahlil tugashini kutmoqda…" deb ko'rsatiladi; tezkor rejim navbatsiz | `test_ai_jobs_wait_for_a_free_slot`, `test_offline_jobs_do_not_wait` |
| 8 | O'rta | CLI: `--srt` noto'g'ri yo'l → `FileNotFoundError` traceback; bundan tashqari subtitr "berilgan" deb hisoblanib, ASR ham o'tkazib yuborilardi | fayl mavjudligi tekshirilmasdi | Kirish xatosi `TRANSCRIPT_NOT_FOUND` (exit 2, JSON) | `test_missing_transcript_file_is_input_error` |
| 9 | Past | Groq qayta urinish sikli "qayta urinish" bilan tugasa (9 kutish + JSON xatosi) → `UnboundLocalError: resp` | `for` siklida tugash holati ko'rib chiqilmagan | `for … else: raise LLMError("RATE_LIMIT")` | `test_groq_retry_loop_exhaustion_raises_llmerror` |
| 10 | Past | ffmpeg topilmasa (`has_audio`) butun tahlil `UNEXPECTED` bilan to'xtardi | chaqiruv `try` dan tashqarida edi | ASR xatosi → ogohlantirish, tahlil davom etadi | `test_asr_tool_failure_becomes_warning` |
| 11 | Past | `/api/analyze`: kutilmagan xatoda HTML 500 sahifa (JSON emas); kirish xatosida bo'sh papka qolardi; `offline=1/true` e'tiborsiz qoldirilardi (faqat `on`); `params.json` saqlanmasdi | — | JSON 500 `UNEXPECTED` (traceback server logiga), papka tozalanadi, `on/1/true/yes` qabul qilinadi, parametrlar saqlanadi | `TestApi` (4 test) |
| 12 | Past | Yaroqsiz video bilan CLI ishga tushsa `results/runs/` da bo'sh papka qolardi; transkript uzunligi oxirgi cue bo'yicha tekshirilardi (eng uzun bo'yicha emas); jarayon sahifasi self-correction'da "Xulosa" bosqichiga qaytmasdi; xotiradagi `JOBS` har tahlilning to'liq hisobotini keraksiz saqlardi | — | papka validatsiyadan keyin yaratiladi; `max(end_sec)`; stepper tuzatildi; hisobot xotirada saqlanmaydi (diskda bor) | `test_invalid_video_does_not_create_output_dir` |

| 13 | O'rta | Test jadvali (`docs/04`) har doim `model: claude-opus-5-5` deb yozardi, holbuki sinovlar Groq bilan o'tkazilgan — **himoyadagi dalil noto'g'ri modelni ko'rsatardi**; kvota tugagan testlar `FAIL` deb sanalardi | yurgizgich `Settings.model` (faqat Claude uchun) ni yozardi; tashqi to'xtash turi ajratilmagan | `model_desc()` haqiqiy provayder va modellarni yozadi; `BLOCKED` holati (test va tekshiruv darajasida) | real sinov jadvali qayta yaratildi: `groq: qwen/qwen3.8-27b + openai/gpt-oss-120b` |

Audit davomida o'zim kiritgan xato: `run_tests.py`da f-string prefiksi tushib qolgan, natijada
jadvalga `{n_ck_pass}` harfma-harf yozilardi. `ruff` buni ushladi, tuzatildi.

Test yurgizgichi ham yaxshilandi: API kvotasi, tarmoq yoki kalit sabab to'xtagan holat endi
`FAIL` emas, **`BLOCKED`** deb belgilanadi. Avval kvota tugashi tizim xatosi kabi ko'rinardi.

## 8.4. Testlar

| To'plam | Soni | Natija | Izoh |
|---|---|---|---|
| `tests/test_unit.py` | 21 (5 tasi yangi) | ✅ 21/21 | pipeline, validator, Groq limitlari, audit regressiyalari |
| `tests/test_web.py` (yangi) | 19 | ✅ 19/19 | Flask test client; haqiqiy OpenCV tahlili (tezkor rejim) |
| `tests/run_tests.py --offline` | 14 holat | ✅ 14/14 (deterministik qism) | |
| `tests/run_tests.py` (real Groq) | 14 holat | ✅ 4 PASS · ❌ 0 FAIL · ⛔ 10 BLOCKED | T01 (to'liq ma'ruza oqimi, 9/9 tekshiruv, 138 s), T06, T07, T09 PASS. T01 dan keyin Groq'ning kunlik vision kvotasi (`DAILY_LIMIT`) tugadi, qolganlari bajarilmadi. Dalillar: `results/tests/20261218-172758/` |
| Statik tahlil `ruff` (E, F, W, B, S) | — | ✅ toza | `E741` (`l` o'zgaruvchi nomi) uslub masalasi sifatida qoldirildi |
| JS sintaksisi (`node --check`, render qilingan sahifalar) | 4 sahifa | ✅ | |
| Qo'lda / real server | — | ✅ | kirill nomli yuklash, cross-origin 403, uzilgan tahlil → retry → natija; skrinshotlar |

Mock'lar faqat tashqi xizmat xatolarini (limit, kutilmagan xato) yoki sekin oqimni simulyatsiya
qilish uchun ishlatildi. Haqiqiy integratsiya esa real Groq API bilan alohida tasdiqlandi:
`tiny_1s.mp4` → 3 so'rov, verifier PASS (grounding 0.947), ekran matni "1 sekund" to'g'ri o'qildi.
T01 ham real API bilan to'liq o'tdi. Bloklangan 10 ta holat uchun kvota tiklangach to'liq to'plamni qayta ishga tushirish kerak: `.venv/bin/python tests/run_tests.py`. `--only` jadvalni faqat tanlangan qatorlar bilan qayta yozadi.

## 8.5. Xavfsizlik va unumdorlik

- **XSS:** Jinja avtomatik ekranlaydi, `|safe` ishlatilmagan; JSON `tojson` orqali kiritiladi. `innerHTML` faqat statik matn bilan ishlatiladi. Xavf topilmadi.
- **Path traversal:** `/runs/…` → `send_from_directory`; `..`, `%2F`, `.env` urinishlari 404 qaytaradi (test bilan).
- **Maxfiy ma'lumot:** API kaliti faqat `.gitignore` dagi `.env` da; repo, hujjatlar va loglarda `gsk_…` kaliti yo'q (tekshirildi).
- **CSRF:** tuzatildi (#6).
- **Autentifikatsiya yo'q:** ilova faqat `127.0.0.1` da ishlaydi. `/runs/` orqali yuklangan video, audio va LLM loglari ochiq, shuning uchun ilovani ommaviy tarmoqqa chiqarish **mumkin emas**. Bu dizayn qarori, nuqson emas.
- **DNS rebinding** (tuzatilmagan, past xavf): Host sarlavhasi tekshirilmaydi. Tavsiya: `Host` ∈ {127.0.0.1, localhost} oq ro'yxati.
- **Unumdorlik:** sahna aniqlash har kadrni dekodlaydi (O(n), 15 daqiqa bilan cheklangan). Kalit kadrlar uchun ketma-ket o'qish faqat seek ishlamaganda yoqiladi, shuning uchun oddiy MP4 tezligi o'zgarmagan. `JOBS` endi hisobotlarni xotirada saqlamaydi.

## 8.6. Hal qilinmagan masalalar va noaniq talablar

| Masala | Holat |
|---|---|
| Yuklangan subtitr yaroqsiz bo'lsa (vaqt belgisi yo'q), ASR'ga o'tilmaydi — tahlil transkriptsiz davom etadi | **Noaniq talab.** T08 shunday kutadi; ASR'ga avtomatik o'tish foydaliroq bo'lishi mumkin, ammo bu biznes qaror — o'zgartirilmadi |
| O'zgaruvchan fps (VFR) videolarda vaqt belgilari o'rtacha fps bo'yicha hisoblanadi (±kadr) | Ma'lum cheklov; aniqroq: `CAP_PROP_POS_MSEC` asosida |
| `/api/analyze` AI xatolarida (limit, tarmoq) 400 qaytaradi; semantik jihatdan 429/502 to'g'riroq | Ommaviy API kontrakti — o'zgartirilmadi, tavsiya |
| Sozlamalardagi raqamli muhit o'zgaruvchilari import paytida o'qiladi; noto'g'ri qiymat (`VCA_MAX_VIDEO_MB=abc`) ishga tushishda `ValueError` beradi | Past; tavsiya: aniq xabar bilan tekshirish |
| `run_tests.py --offline` ham `docs/04_test_jadvali.md` ni qayta yozadi: to'liq natija ustiga offline jadval tushishi mumkin | Past; tavsiya: offline jadvalni alohida faylga yozish |
| Groq bepul tarifi: kuniga ≈ 200K vision token — ≈ 30 rasmli so'rov | Tashqi cheklov |

## 8.7. Tavsiyalar

1. Ilovani tarmoqqa chiqarish kerak bo'lsa, avval autentifikatsiya va Host oq ro'yxatini qo'shing.
2. Uzoq navbat uchun jarayonlar holatini diskka yozing: server qayta ishga tushganda navbat ham tiklansin.
3. VFR videolar uchun vaqtni `CAP_PROP_POS_MSEC` bo'yicha hisoblang.
4. `/api/analyze` uchun asinxron variant qo'shing (`job_id` qaytarib, `/api/job` bilan kuzatish): 15 daqiqalik video sinxron HTTP so'rov uchun juda uzun.
