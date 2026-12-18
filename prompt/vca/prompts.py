"""Promptlarni fayldan yuklash va shablonlarni to'ldirish.

Promptlar kod ichida emas, prompts/ papkasida saqlanadi: ularni kodga tegmasdan
tahrirlash, versiyalash va himoyada ko'rsatish oson. Fayl boshidagi <!-- ... -->
izohi (o'zbekcha tushuntirish) modelga yuborilmaydi.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from string import Template

from .config import PROMPTS_DIR

_COMMENT = re.compile(r"^\s*<!--.*?-->\s*", re.DOTALL)


@lru_cache(maxsize=None)
def load(name: str) -> str:
    text = (PROMPTS_DIR / name).read_text(encoding="utf-8")
    return _COMMENT.sub("", text, count=1).strip()


def render(name: str, **values) -> str:
    """$placeholder'larni to'ldiradi; yetishmagan qiymat bo'lsa KeyError (jim xato emas)."""
    return Template(load(name)).substitute(**{k: str(v) for k, v in values.items()})


@lru_cache(maxsize=None)
def fewshot_scene_block() -> str:
    examples = json.loads((PROMPTS_DIR / "fewshot_scene.json").read_text(encoding="utf-8"))
    parts = []
    for i, ex in enumerate(examples, 1):
        parts.append(
            f"<example index=\"{i}\">\n<input>\n{ex['input']}\n</input>\n"
            f"<output>\n{json.dumps(ex['output'], ensure_ascii=False, indent=1)}\n</output>\n</example>"
        )
    return "\n\n".join(parts)


def system_blocks(stage: str) -> list[dict]:
    """System (umumiy) + developer (bosqichga xos) bloklari.

    Claude API'da alohida "developer" roli yo'q, shuning uchun developer ko'rsatmalari
    system maydonidagi ikkinchi blok sifatida beriladi. Ikkala blok ham har so'rovda
    bir xil bo'lgani uchun prompt caching ishlaydi (cache_control oxirgi blokda).
    """
    dev = load(f"developer_{stage}.md")
    if stage == "scene":
        dev = dev + "\n\n" + fewshot_scene_block()
    return [
        {"type": "text", "text": load("system.md")},
        {"type": "text", "text": dev, "cache_control": {"type": "ephemeral"}},
    ]
