"""Arxitektura sxemasini PNG sifatida chizadi (docs/architecture.png) — texnik hisobot uchun.

    .venv/bin/python docs/make_diagram.py
"""
from pathlib import Path

import cv2
import numpy as np

W, H = 1600, 1030
img = np.full((H, W, 3), 255, np.uint8)
F = cv2.FONT_HERSHEY_SIMPLEX
BLUE, GREEN, ORANGE, GREY, RED = (180, 110, 40), (70, 140, 40), (30, 140, 230), (90, 90, 90), (50, 50, 200)


def box(x, y, w, h, title, lines, color, fill=(250, 250, 250)):
    cv2.rectangle(img, (x, y), (x + w, y + h), fill, -1)
    cv2.rectangle(img, (x, y), (x + w, y + h), color, 3)
    cv2.putText(img, title, (x + 14, y + 34), F, 0.78, color, 2, cv2.LINE_AA)
    for i, ln in enumerate(lines):
        cv2.putText(img, ln, (x + 14, y + 66 + i * 28), F, 0.6, (40, 40, 40), 1, cv2.LINE_AA)


def arrow(p, q, color=GREY, label=None, lpos=None):
    cv2.arrowedLine(img, p, q, color, 3, cv2.LINE_AA, tipLength=0.025 * 600 / max(1, int(np.hypot(q[0] - p[0], q[1] - p[1]))))
    if label:
        x, y = lpos or ((p[0] + q[0]) // 2 + 8, (p[1] + q[1]) // 2)
        cv2.putText(img, label, (x, y), F, 0.55, color, 1, cv2.LINE_AA)


def group(x, y, w, h, title, color):
    cv2.rectangle(img, (x, y), (x + w, y + h), color, 2, cv2.LINE_8)
    cv2.putText(img, title, (x + (260 if x < 100 else 12), y + 28), F, 0.7, color, 2, cv2.LINE_AA)


cv2.putText(img, "AI Video Content Analyzer - arxitektura va ma'lumot oqimi", (40, 50), F, 1.05, (30, 30, 30), 2, cv2.LINE_AA)

box(40, 90, 330, 120, "Foydalanuvchi", ["Web UI / CLI / REST API", "video + .srt (ixtiyoriy) + til"], GREY)

group(20, 240, 760, 420, "Deterministik qism (OpenCV, LLMsiz)", GREEN)
box(40, 285, 330, 150, "1. Kirishni tekshirish", ["format, hajm, davomiylik,", "buzilgan fayl -> xato kodi", "(LLM chaqirilmaydi)"], GREEN)
box(420, 285, 340, 150, "2. Sahna aniqlash", ["HSV gistogramma,", "Bhattacharyya masofasi", "cut + fade (gradual)"], GREEN)
box(420, 470, 340, 170, "3. Kalit kadrlar", ["1-2 JPEG / sahna", "motion: static/low/med/high", "yorqinlik, is_dark"], GREEN)
box(40, 470, 330, 170, "4. Transkript", [".srt/.vtt parser,", "sahnalarga taqsimlash,", "injection skaneri"], GREEN)

group(820, 90, 760, 760, "LLM prompt pipeline (Groq: Qwen vision + GPT-OSS / Claude)", BLUE)
box(840, 140, 720, 150, "5. Sahna tahlili  [MULTIMODAL]", ["kadr(lar) + statistika + <untrusted_transcript>",
    "paketlarda (rasm limiti bo'yicha), system + developer + few-shot", "-> SCENE_BATCH JSON Schema"], BLUE)
box(840, 330, 720, 150, "6. Umumlashtirish  [SUMMARIZATION]", ["sahna JSON'lari + transkript ->",
    "sarlavha, xulosa, asosiy voqealar, boblar, moslik",
    "-> SUMMARY JSON Schema  [STRUCTURED OUTPUT]"], BLUE)
box(840, 520, 350, 150, "7a. Kod validatori", ["vaqt chegaralari, scene_id,", "boblar qamrovi, transkript", "holati"], ORANGE)
box(1210, 520, 350, 150, "7b. Verifier (LLM-judge)", ["da'vo -> dalil:", "supported / partial / unsup.", "grounding_score"], ORANGE)
box(840, 700, 720, 130, "8. Self-correction", ["PASS emas bo'lsa (xato, grounding < 0.8, injection'ga bo'ysunish):",
    "xatolar <revision_feedback> sifatida 6-bosqichga qaytadi"], RED)

box(40, 720, 740, 130, "Natija", ["report.json (sahnalar, xulosa, voqealar, tekshiruv, xavfsizlik)",
    "llm_calls.jsonl (har so'rov/javob log) + keyframes/*.jpg + veb sahifa"], GREY)

arrow((205, 210), (205, 285))
arrow((370, 360), (420, 360))
arrow((590, 435), (590, 470))
arrow((760, 555), (840, 215), BLUE)
arrow((370, 555), (420, 555))
arrow((1200, 290), (1200, 330), BLUE)
arrow((1015, 480), (1015, 520), ORANGE)
arrow((1190, 595), (1210, 595), ORANGE)
arrow((1385, 670), (1385, 700), RED, "needs_revision", (1395, 692))
arrow((1560, 765), (1575, 765), RED)
cv2.line(img, (1575, 765), (1575, 405), RED, 3, cv2.LINE_AA)
arrow((1575, 405), (1560, 405), RED)
arrow((840, 600), (780, 760), GREY, "PASS", (790, 690))

box(40, 900, 740, 110, "Xavfsizlik qatlamlari", ["system qoidalari, delimiters, few-shot, JSON Schema, Pydantic,", "regex skaneri, verifier injection_compliance"], GREY)
box(840, 900, 720, 110, "Provayderlar (vca/llm.py)", ["GroqClient: qwen/qwen3.8-27b (rasm), openai/gpt-oss-120b (matn)", "ClaudeClient: claude-opus-5-5 (muqobil)"], GREY)

out = Path(__file__).parent / "architecture.png"
cv2.imwrite(str(out), img)
print(out)
