"""Provide citable excerpts without asking the model to reproduce punctuation."""

import re
from collections.abc import Iterator


def _chunks(text: str) -> Iterator[str]:
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        while len(sentence) > 360:
            end = sentence.rfind(" ", 0, 360)
            end = end if end >= 16 else 360
            yield sentence[:end]
            sentence = sentence[end:].lstrip()
        yield sentence


def excerpts(text: str) -> dict[str, str]:
    return {f"@{i}": chunk for i, chunk in enumerate(_chunks(text), 1) if len(chunk) >= 16}


def resolve_quote(raw: str, text: str, passages: dict[str, str]) -> str:
    candidate = " ".join(raw.split())
    if candidate in passages:
        return passages[candidate]
    return candidate if candidate and candidate in text else ""
