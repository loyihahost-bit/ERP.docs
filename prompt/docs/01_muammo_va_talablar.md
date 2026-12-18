# 1. Muammo tahlili va talablar

## 1.1. Muammo

Video — eng ko'p hajmli, lekin eng kam "qidiriladigan" kontent turi. 20 daqiqalik ma'ruza, yig'ilish yozuvi yoki kuzatuv videosida nima borligini bilish uchun uni boshidan oxirigacha ko'rish kerak. Qo'lda sahnalarga bo'lish, mazmun yozish va muhim lahzalarni belgilash ko'p vaqt oladi va subyektiv bo'ladi.

**Maqsad:** videoni avtomatik ravishda sahnalarga ajratadigan, har bir sahnani tavsiflaydigan, asosiy voqealarni vaqt belgisi bilan aniqlaydigan va butun video bo'yicha **tekshirilgan, strukturaviy (JSON)** xulosa beradigan tizim yaratish.

## 1.2. Foydalanuvchilar va ssenariylar

| Foydalanuvchi | Ssenariy | Tizimdan kutadi |
|---|---|---|
| Talaba / o'qituvchi | Ma'ruza videosini yuklaydi (+ subtitr) | Mavzular bo'yicha boblar, qisqa konspekt, "qaysi daqiqada nima" |
| Kontent menejer | Kanal videolarini kataloglaydi | Sarlavha, teglar (mavzular), tavsif, ogohlantirishlar |
| Tahlilchi / moderator | Videoni tez ko'rib chiqadi | Asosiy voqealar va ularning vaqti, xavfli/shubhali kontent belgisi |
| Dasturchi | Boshqa tizimga ulaydi | Barqaror JSON sxema, REST API |

**Asosiy ssenariy:** foydalanuvchi veb-sahifada video (va ixtiyoriy `.srt/.vtt` subtitr) yuklaydi, natija tilini tanlaydi → 1–3 daqiqada sahnalar vaqt chizig'i, kalit kadrlar, xulosa, asosiy voqealar, boblar va tekshiruv hisobotini ko'radi, `report.json` ni yuklab oladi.

## 1.3. Kirish ma'lumotlari

| Kirish | Format | Cheklov | Majburiy |
|---|---|---|---|
| Video | `.mp4 .mov .avi .mkv .webm .m4v` | ≤ 200 MB, 0.5 s … 15 daqiqa (sozlanadi) | ha |
| Transkript | `.srt` yoki `.vtt` (UTF-8) | vaqt belgilari bo'lishi shart | yo'q |
| Natija tili | `uz` / `en` / `ru` | — | standart `uz` |

## 1.4. Chiqish ma'lumotlari

Bitta `report.json` (to'liq tuzilma — [02_arxitektura.md](02_arxitektura.md#24-chiqish-json-tuzilmasi)):

- `video` — metama'lumot (davomiylik, fps, o'lcham);
- `scenes[]` — har sahna: `start_sec`, `end_sec`, o'tish turi, harakat darajasi, yorqinlik, kalit kadrlar **va** LLM tahlili (`visual_description`, `objects`, `on_screen_text`, `scene_type`, `importance`, `is_key_event`, `confidence`, `uncertainty_note`, `injection_attempt_detected` …);
- `summary` — `title`, `short_summary`, `detailed_summary`, `main_topics`, `key_events[]` (vaqt + dalil + ishonch), `chapters[]`, `transcript_consistency`, `content_warnings`, `limitations` va **`notes` — yozma konspekt**: video nima haqida (`overview`), bo'limlar bo'yicha asosiy fikrlar vaqti bilan (`sections[]`), asosiy xulosalar (`key_takeaways`), videoda izohlangan atamalar (`terms`). Konspekt alohida `konspekt.md` fayl sifatida ham saqlanadi va natija sahifasining oxirida ko'rsatiladi;
- `verification` — kod validatori xatolari, verifier da'volari, `grounding_score`, urinishlar soni (self-correction);
- `security`, `warnings`, `usage` (token, chaqiruvlar soni).

## 1.5. Funksional talablar

| ID | Talab |
|---|---|
| F1 | Videoni tekshirish: format, hajm, davomiylik, buzilganlik — aniq xato kodi bilan |
| F2 | Sahna chegaralarini aniqlash: keskin kesish (cut) va sekin o'tish (fade) |
| F3 | Har sahnadan 1–2 kalit kadr olish (multimodal kirish) |
| F4 | Subtitrni o'qish va sahnalarga vaqt bo'yicha taqsimlash |
| F5 | Har sahnani tasvir + statistika + nutq asosida tavsiflash (JSON Schema) |
| F6 | Asosiy voqealarni vaqt belgisi va dalili bilan aniqlash |
| F7 | Butun video bo'yicha qisqa va batafsil xulosa, mavzular, boblar |
| F8 | Transkript va tasvir mosligini baholash |
| F9 | Xulosani dalillarga nisbatan tekshirish (hallucination nazorati) va kerak bo'lsa qayta yozdirish |
| F10 | Natijani veb-sahifada, CLI'da va JSON API orqali berish; barcha LLM chaqiruvlarini log qilish |
| F12 | Subtitr berilmasa, videodagi nutqni avtomatik matnga aylantirish (Whisper ASR) va konspektda ishlatish |
| F11 | Video mazmunini yozma konspekt ko'rinishida berish (bo'limlar, xulosalar, atamalar) — videoni ko'rmasdan o'qish uchun |

## 1.6. Nofunksional talablar

| ID | Talab |
|---|---|
| N1 | Har bir LLM javobi JSON Schema bo'yicha cheklangan va Pydantic bilan qayta tekshiriladi |
| N2 | Video/transkript ichidagi matn — ishonchsiz ma'lumot; prompt injection bajarilmaydi |
| N3 | Model faqat berilgan dalilga tayanadi; noaniqlikni `confidence` va `uncertainty_note` orqali bildiradi |
| N4 | Vaqt belgilari modeldan emas, koddan keladi; model vaqtni o'zgartirsa validator ushlaydi |
| N5 | Xato kirishda LLM chaqirilmaydi (xarajat va xavfsizlik) |
| N6 | Promptlar koddan ajratilgan (`prompts/`), qayta ishlatiladi va versiyalanadi |
| N7 | Natija takrorlanadigan va tekshiriladigan: log + kalit kadrlar + report.json |

## 1.7. Tizim chegaralari (nima QILMAYDI)

- **Audio faqat nutq sifatida tahlil qilinadi.** Subtitr bo'lmasa Whisper nutqni matnga aylantiradi; musiqa, shovqin va boshqa tovushlar tahlil qilinmaydi. O'zbek tilida ASR xatolari bo'ladi, shuning uchun model ASR matnini "taxminiy" deb biladi.
- Model har sahnadan faqat 1–2 **statik kadr** ko'radi: kadrlar orasidagi qisqa voqealar ko'rinmasligi mumkin; harakat faqat o'lchangan `motion` darajasi orqali taxmin qilinadi.
- Odamlarni yuzidan **tanimaydi** (ism faqat ekranda yozilgan yoki nutqda aytilgan bo'lsa).
- Real vaqt (stream) rejimi yo'q; video ≤ 15 daqiqa, ≤ 40 sahna (ortiqchasi birlashtiriladi).
- Natija — yordamchi tavsif; huquqiy yoki tibbiy xulosa sifatida ishlatilmaydi.
