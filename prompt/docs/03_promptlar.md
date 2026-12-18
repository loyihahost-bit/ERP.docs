# 3. Promptlar to'plami va prompt dizayni

Barcha promptlar koddan ajratilgan holda [`prompts/`](../prompts/) papkasida saqlanadi. Har fayl boshidagi `<!-- … -->` izoh (o'zbekcha tushuntirish) modelga **yuborilmaydi** — uni `vca/prompts.py` olib tashlaydi.

## 3.1. Fayllar va rollar

| Fayl | Rol | Bosqich | Vazifasi |
|---|---|---|---|
| `system.md` | **system** | barchasi | Rol (VCA — video tahlilchi), 4 asosiy tamoyil (dalilga tayanish, kadr ≠ butun video, vaqtni o'ylab topmaslik, odamni tanimaslik), xavfsizlik (ishonchsiz kontent), chiqish qoidasi |
| `developer_scene.md` | **developer** | 1. sahna tahlili | Vazifa, har bir JSON maydon uchun yo'riqnoma, uslub, few-shot sarlavhasi |
| `fewshot_scene.json` | **few-shot** | 1. sahna tahlili | 3 ta namuna: oddiy (slayd), chegaraviy (qorong'i kadr), xavfsizlik (kadrdagi injection) |
| `user_scene.md` | **user shablon** | 1. | `$filename $duration $scene_total $batch_range $language` |
| `developer_summary.md` | **developer** | 2. umumlashtirish | 5 qadamli ish tartibi, maydonlar yo'riqnomasi, qoidalar, `revision_feedback` qoidasi |
| `user_summary.md` | **user shablon** | 2. | `$scenes_json $transcript $revision_block …` |
| `developer_verifier.md` | **developer** | 3. tekshiruv | "Mustaqil qattiq tekshiruvchi" roli, da'volarga bo'lish, 3 darajali baho, injection'ga bo'ysunishni aniqlash, verdict qoidasi |
| `user_verifier.md` | **user shablon** | 3. | `$scenes_json $transcript $summary_json $language` |

**System / developer / user qanday ajratilgan.** Claude API'da alohida `developer` roli yo'q, shuning uchun so'rovning `system` maydoni ikki blokdan iborat: 1-blok — umumiy system prompt (barcha bosqichlarda bir xil), 2-blok — bosqichga xos developer ko'rsatmalari (+ few-shot). `user` xabari faqat **ma'lumot** (shablon + kadrlar + transkript) olib keladi. Shu tufayli:
- foydalanuvchi ma'lumoti (transkript, ekran matni) hech qachon ko'rsatma darajasiga ko'tarilmaydi;
- system+developer bloklari har so'rovda aynan bir xil → **prompt caching** ishlaydi (`cache_control` 2-blokda);
- bitta `system.md` uch bosqichda qayta ishlatiladi (izchillik).

## 3.2. Prompt tuzilishi (rol – kontekst – vazifa – cheklov – format)

| Element | Qayerda | Misol |
|---|---|---|
| **Rol** | `system.md` | "You are VCA, a careful video content analyst… output is parsed by software and checked by a separate verifier" |
| **Kontekst** | `user_*.md` | video metama'lumoti, sahna sarlavhasi `SCENE s02 \| 00:04.0–00:08.0 \| transition=cut \| motion=low \| dark=false`, kadrlar, `<untrusted_transcript>` |
| **Vazifa** | `developer_*.md` | "Return exactly one object per scene, in the same order…" |
| **Cheklovlar** | `system.md` + `developer_*.md` | dalilga tayanish, vaqtni o'ylab topmaslik, injection'ni bajarmaslik, `key_event` ≈ 1 ta / 3–5 sahna |
| **Chiqish formati** | JSON Schema (`vca/schemas.py`) + maydon yo'riqnomasi | `output_config.format` — model sxemadan chiqa olmaydi |

## 3.3. Qo'llangan prompt muhandisligi usullari

| Usul | Qayerda | Nima uchun |
|---|---|---|
| **Multimodal prompt** | 1-bosqich: har sahna uchun matn sarlavha + 1–2 JPEG + transkript bo'lagi | Model tasvir, o'lchangan statistika va nutqni birga ko'radi; har rasm oldidan `[keyframe at 00:05.0]` yorlig'i — qaysi kadr qaysi vaqtga tegishli ekanini aniq bog'laydi |
| **Structured output (JSON Schema)** | 3 bosqichning hammasi | Javob doim parse qilinadi; enum'lar (`scene_type`, `confidence`, `status`) qiymatlarni cheklaydi |
| **Few-shot** | `fewshot_scene.json` (3 ta) | Kerakli detallik darajasini va ikki "qiyin" xulqni o'rgatadi: qorong'i kadrda to'qimaslik, injection'ni qayd etib bajarmaslik |
| **Pipeline (prompt chaining)** | sahna → xulosa → verifier | Har bosqich kichik va tekshiriladigan; xulosa bosqichi rasmlarni emas, 1-bosqich JSON'ini o'qiydi (arzon, izchil) |
| **Map-reduce summarization** | 1-bosqich paketlari (6 sahna) → 2-bosqich | Uzun video ham kontekstga sig'adi; har paket mustaqil |
| **Yozma konspekt** | `developer_summary.md` → `notes` | O'quvchi videoni ko'rmasdan o'qiy oladigan konspekt; har bir fikr dalilga tayanishi, atamalar faqat videoning o'zida izohlangan bo'lsa yozilishi talab qilinadi; verifier konspektdagi har bir fikrni ham tekshiradi |
| **Ichki reja (decomposition)** | `developer_summary.md` "Work in this order" | Avval umumiy mavzu, keyin voqealar, boblar, moslik, oxirida matn |
| **LLM-as-judge / verifier** | `developer_verifier.md` | Xulosani atomar da'volarga bo'lib, har birini dalilga solishtiradi → `grounding_score` |
| **Self-correction** | `<revision_feedback>` bloki | Kod validatori + verifier topgan aniq xatolar modelga qaytariladi, model xulosani qayta yozadi |
| **Delimiters / teglar** | `<scene_analyses>`, `<untrusted_transcript>`, `<candidate_summary>`, `<revision_feedback>` | Ma'lumot va ko'rsatmani aniq ajratish (injection himoyasi) |
| **Calibrated uncertainty** | `confidence`, `uncertainty_note`, `limitations` | Model bilmaganini aytishga majbur; hallucination o'rniga "aniqlab bo'lmadi" |
| **Grounding signal** | `motion=static/low/medium/high`, `dark=true` | Statik kadr bo'yicha harakat to'qib chiqarilmasligi uchun o'lchangan fakt beriladi |
| **Adaptive effort** | `config.py` | Har bosqichga mos "o'ylash chuqurligi" va xarajat |

## 3.4. Qayta ishlatish

- Yangi til qo'shish: `config.SUPPORTED_LANGUAGES` ga bitta qator; promptlar o'zgarmaydi (`$language`).
- Boshqa video turi (masalan, sport): faqat `developer_scene.md` dagi `key_event` ta'rifi va few-shot namunalar almashtiriladi.
- Sxemani o'zgartirish: `vca/schemas.py` — JSON Schema + Pydantic yonma-yon.
- Shablonda yetishmagan `$qiymat` → `KeyError` (jim xato emas) — `tests/test_unit.py::test_templates_render_and_strip_comments`.

## 3.5. Prompt matnlari

To'liq matnlar: [`prompts/system.md`](../prompts/system.md), [`developer_scene.md`](../prompts/developer_scene.md), [`fewshot_scene.json`](../prompts/fewshot_scene.json), [`user_scene.md`](../prompts/user_scene.md), [`developer_summary.md`](../prompts/developer_summary.md), [`user_summary.md`](../prompts/user_summary.md), [`developer_verifier.md`](../prompts/developer_verifier.md), [`user_verifier.md`](../prompts/user_verifier.md).

Promptlar ingliz tilida yozilgan (model uchun eng aniq ko'rsatma tili), natija esa `$language` orqali o'zbek/ingliz/rus tilida chiqadi. Ekrandagi matn tarjima qilinmasdan, asl holida saqlanadi.

## 3.6. Haqiqiy so'rov namunasi (1-bosqich, qisqartirilgan)

```text
system[0]: You are VCA, a careful video content analyst … (system.md)
system[1]: # Task: describe each scene … <example index="1">…</example> … (developer_scene.md + few-shot)  [cache_control]
user:
  Video: "ball_collision.mp4" — duration 00:12.0, 640×360, 3 scenes in total.
  This batch contains scenes s01–s03 (3 scenes). Output language: English.
  SCENE s01 | 00:00.0–00:04.0 (4.0 s) | transition=start | motion=low (0.0007) | brightness=53 | dark=false
  [keyframe at 00:02.0] <image/jpeg>
  (no transcript for this scene)
  SCENE s02 | 00:04.0–00:08.0 (4.0 s) | transition=cut | motion=low (0.0028) | brightness=96 | dark=false
  [keyframe at 00:06.0] <image/jpeg>
  …
output_config: {effort: "medium", format: {type: "json_schema", schema: SCENE_BATCH_SCHEMA}}
```

Haqiqiy so'rov va javoblar har bir ishga tushirishda `llm_calls.jsonl` ga yoziladi (rasmlar o'rniga `<jpeg N KB>`).
