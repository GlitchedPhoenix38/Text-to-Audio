"""Unit tests for the long-script chunker (pure, no GPU)."""

import re

import pytest

from backend.engine.chunker import (
    Chunk,
    chunk_text,
    join_chunks,
    split_paragraphs,
    split_sentences,
)


def norm(text: str) -> str:
    """The documented normalization: collapse whitespace + strip."""
    return re.sub(r"\s+", " ", text).strip()


def run(text: str, max_chars: int = 5000, max_sentence_chars: int = 1200):
    return chunk_text(text, max_chars=max_chars, max_sentence_chars=max_sentence_chars)


class TestBasics:
    def test_short_text_single_chunk(self):
        chunks = run("Hello world.")
        assert len(chunks) == 1
        assert chunks[0].text == "Hello world."
        assert chunks[0].index == 0
        assert chunks[0].total == 1
        assert chunks[0].chars == len("Hello world.")

    def test_empty_text_no_chunks(self):
        assert run("") == []

    def test_whitespace_only_no_chunks(self):
        assert run("   \n\t  \n\n  ") == []

    def test_empty_is_not_a_chunk(self):
        # A blank string must never produce a 1-chunk [""] result.
        assert run(" \n\n \n ") == []

    def test_returns_chunk_dataclass(self):
        chunks = run("One.")
        assert isinstance(chunks[0], Chunk)


class TestBoundaries:
    def test_multiple_paragraphs_kept_whole_when_they_fit(self):
        text = "First paragraph.\n\nSecond paragraph.\n\nThird paragraph."
        chunks = run(text)
        assert len(chunks) == 1
        assert chunks[0].text == "First paragraph. Second paragraph. Third paragraph."

    def test_multiple_paragraphs_split_when_they_exceed_limit(self):
        # Each paragraph ~60 chars, cap 100 => one paragraph per chunk.
        text = ("A" * 60) + "\n\n" + ("B" * 60) + "\n\n" + ("C" * 60)
        chunks = run(text, max_chars=100, max_sentence_chars=100)
        assert len(chunks) == 3
        assert chunks[0].text.startswith("A")
        assert chunks[1].text.startswith("B")
        assert chunks[2].text.startswith("C")

    def test_sentence_boundary_split(self):
        text = "One sentence. Two sentence. Three sentence."
        chunks = run(text, max_chars=16, max_sentence_chars=16)
        assert [c.text for c in chunks] == ["One sentence.", "Two sentence.", "Three sentence."]

    def test_split_sentences_keeps_punctuation(self):
        assert split_sentences("Hi there! How are you? Fine.") == [
            "Hi there!", "How are you?", "Fine.",
        ]

    def test_split_paragraphs_collapses_whitespace(self):
        assert split_paragraphs("A  b\nc.\n\n  D\tE  ") == ["A b c.", "D E"]

    def test_clause_boundary_used_before_hard_limit(self):
        # One sentence, commas, over the cap: must break at ", " not mid-word.
        text = "alpha, bravo, charlie, delta, echo, foxtrot, golf, hotel"
        chunks = run(text, max_chars=20, max_sentence_chars=20)
        assert len(chunks) > 1
        for c in chunks:
            assert len(c.text) <= 20
        # every chunk should end at a comma boundary except possibly the last
        for c in chunks[:-1]:
            assert c.text.endswith(",")

    def test_oversized_sentence_hard_wrap_fallback(self):
        # No sentence punctuation and no clause punctuation at all.
        text = "x" * 1000
        chunks = run(text, max_chars=300, max_sentence_chars=100)
        assert len(chunks) > 1
        assert all(len(c.text) <= 300 for c in chunks)

    def test_oversized_single_word_is_broken(self):
        text = "word" + ("z" * 900) + "tail"
        chunks = run(text, max_chars=200, max_sentence_chars=100)
        assert all(len(c.text) <= 200 for c in chunks)
        # A single token longer than the cap is the one documented case where a
        # separator may appear at the seam; every character is still preserved.
        assert "".join(c.text for c in chunks) == text


class TestGuarantees:
    def test_every_chunk_within_max_chars(self):
        text = ("para one sentence. " * 50) + "\n\n" + ("para two sentence. " * 50)
        chunks = run(text, max_chars=400, max_sentence_chars=200)
        assert all(c.chars <= 400 for c in chunks)

    def test_no_text_loss(self):
        text = "Alpha beta. Gamma, delta; epsilon: zeta.\n\nEta theta."
        chunks = run(text, max_chars=25, max_sentence_chars=25)
        assert join_chunks(chunks) == norm(text)

    def test_no_text_duplication(self):
        text = "Repeat me. Repeat me. Repeat me not."
        chunks = run(text, max_chars=15, max_sentence_chars=15)
        joined = join_chunks(chunks)
        assert joined.count("Repeat me.") == 2

    def test_order_preserved(self):
        text = "First. Second. Third. Fourth. Fifth."
        chunks = run(text, max_chars=14, max_sentence_chars=14)
        joined = join_chunks(chunks)
        assert joined == text
        positions = [joined.index(w) for w in ("First.", "Second.", "Third.", "Fourth.", "Fifth.")]
        assert positions == sorted(positions)

    def test_deterministic(self):
        text = ("Sentence number. " * 300) + "\n\n" + ("Another clause, here: indeed. " * 100)
        a = [c.text for c in run(text, max_chars=500, max_sentence_chars=200)]
        b = [c.text for c in run(text, max_chars=500, max_sentence_chars=200)]
        assert a == b

    def test_metadata_indices_and_total(self):
        text = ("Sentence. " * 200)
        chunks = run(text, max_chars=120, max_sentence_chars=120)
        assert [c.index for c in chunks] == list(range(len(chunks)))
        assert all(c.total == len(chunks) for c in chunks)
        assert all(c.chars == len(c.text) for c in chunks)

    def test_punctuation_preserved(self):
        text = 'He said, "Hello!" Then left; truly — amazing? Yes.'
        chunks = run(text, max_chars=20, max_sentence_chars=20)
        assert join_chunks(chunks) == text


class TestValidation:
    def test_non_positive_max_chars(self):
        with pytest.raises(ValueError):
            chunk_text("hi", max_chars=0, max_sentence_chars=1)

    def test_non_positive_max_sentence_chars(self):
        with pytest.raises(ValueError):
            chunk_text("hi", max_chars=100, max_sentence_chars=0)

    def test_sentence_cap_above_chunk_cap(self):
        with pytest.raises(ValueError):
            chunk_text("hi", max_chars=100, max_sentence_chars=200)