"""Intelligent long-script chunking (Step 7).

Pure, deterministic, dependency-free modules: no imports from the app, the
TTS engine, or the network, so it can be unit-tested instantly.

Chunk strategy (best boundary first):

1. paragraphs  — blank-line separated blocks are kept whole when possible
2. sentences   — a paragraph over ``max_chars`` is split after ``. ! ?``
3. clauses     — a sentence over ``max_sentence_chars`` is split after
                 ``, ; :`` (kept attached to the preceding text)
4. hard limit  — only a unit still over the cap is wrapped at whitespace
                 (a single over-long word is broken, nothing else)

Guarantees
----------
* Every word, character, and punctuation mark intended for synthesis appears
  in the resulting chunk sequence exactly once, in the original order.
* No text is added, dropped, duplicated, or reordered.
* Whitespace normalization is minimal and documented: leading/trailing
  whitespace is stripped and every internal run of whitespace (including
  single newlines) is collapsed to a single space. Blank lines delimit
  paragraphs and are removed.
* Every output chunk is at most ``max_chars`` characters.
* The only case where a separator can appear that was not in the source is a
  single token longer than ``max_chars``: it is sliced (no characters lost or
  duplicated) and the seam becomes a chunk boundary.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_CLAUSE_RE = re.compile(r"(?<=[,;:])\s+")


@dataclass(frozen=True)
class Chunk:
    index: int
    total: int
    text: str
    chars: int = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "chars", len(self.text))


def split_paragraphs(text: str) -> list[str]:
    """Split text into non-empty, normalized paragraphs.

    Blank lines separate paragraphs. Within a paragraph, internal whitespace
    (spaces, tabs, single newlines) is collapsed to single spaces.
    """
    text = text.strip()
    if not text:
        return []
    parts = re.split(r"\n\s*\n", text)
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p.strip()]


def split_sentences(text: str) -> list[str]:
    """Split text after sentence-ending punctuation (``. ! ?``).

    The punctuation stays attached to the preceding text; any following
    whitespace is consumed by the split.
    """
    parts = re.split(_SENTENCE_RE, text.strip())
    return [p for p in parts if p]


def split_clauses(text: str) -> list[str]:
    """Split text after clause boundaries (``, ; :`` + whitespace)."""
    parts = re.split(_CLAUSE_RE, text.strip())
    return [p for p in parts if p]


def _hard_wrap(text: str, max_chars: int) -> list[str]:
    """Wrap text to at most ``max_chars`` at whitespace.

    Falls back to the whole text on empty input. ``break_long_words=True``
    only ever breaks a single word that is itself longer than ``max_chars``.
    """
    if not text:
        return []
    return textwrap.wrap(text, width=max_chars, break_long_words=True, break_on_hyphens=False)


def _fit_sentence(sentence: str, max_chars: int, max_sentence_chars: int) -> list[str]:
    """Return sentence segments, each at most ``max_chars`` characters.

    A sentence at or below ``max_sentence_chars`` is returned whole. A longer
    sentence is broken at clause boundaries and the clauses are packed back
    into segments of at most ``max_chars`` (unused joining whitespace only).
    With no usable clause boundary the sentence is hard-wrapped as a fallback.
    """
    if len(sentence) <= max_sentence_chars:
        return [sentence]
    clauses = split_clauses(sentence)
    if len(clauses) <= 1:
        if len(sentence) <= max_chars:
            return [sentence]
        return _hard_wrap(sentence, max_chars)
    return _pack(clauses, max_chars, _hard_wrap)


def _pack(units: list[str], max_chars: int, break_unit) -> list[str]:
    """Greedily join units with a single space into segments <= ``max_chars``.

    A unit longer than ``max_chars`` is flattened via ``break_unit`` (which
    must yield only sub-units at most ``max_chars`` long).
    """
    segments: list[str] = []
    buf: list[str] = []
    buf_len = 0

    def flush() -> None:
        nonlocal buf, buf_len
        if buf:
            segments.append(" ".join(buf))
            buf = []
            buf_len = 0

    for unit in units:
        if len(unit) > max_chars:
            flush()
            for sub in break_unit(unit):
                segments.append(sub)
            continue
        if buf and buf_len + 1 + len(unit) > max_chars:
            flush()
        buf.append(unit)
        buf_len += len(unit) + 1
    flush()
    return segments


def chunk_text(text: str, *, max_chars: int, max_sentence_chars: int) -> list[Chunk]:
    """Chunk ``text`` into synthesis-safe pieces with metadata.

    Raises ``ValueError`` for non-positive limits or
    ``max_sentence_chars > max_chars``. Returns an empty list for empty or
    whitespace-only input.
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive.")
    if max_sentence_chars <= 0:
        raise ValueError("max_sentence_chars must be positive.")
    if max_sentence_chars > max_chars:
        raise ValueError("max_sentence_chars must not exceed max_chars.")

    paragraphs = split_paragraphs(text)
    if not paragraphs:
        return []

    units: list[str] = []
    for para in paragraphs:
        sentences = split_sentences(para)
        if len(para) <= max_chars and all(len(s) <= max_sentence_chars for s in sentences):
            units.append(para)
            continue
        for sentence in sentences:
            if not sentence:
                continue
            units.extend(_fit_sentence(sentence, max_chars, max_sentence_chars))

    pieces = _pack(units, max_chars, _hard_wrap)
    total = len(pieces)
    return [Chunk(index=i, total=total, text=text_) for i, text_ in enumerate(pieces)]


def join_chunks(chunks: list[Chunk]) -> str:
    """Reconstruct the normalized source text from chunk texts.

    Useful for tests verifying no-loss / no-dup / ordering guarantees.
    """
    return " ".join(c.text for c in chunks)