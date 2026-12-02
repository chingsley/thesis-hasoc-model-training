from __future__ import annotations

import random
import re
import unicodedata
from typing import Callable, Dict, Iterable, List

import numpy as np
import pandas as pd

from .evaluate import compute_metrics

ENGLISH_STOPWORDS = ["the", "is", "and", "not", "very", "this"]
DIGIT_SUBS = {"a": "4", "e": "3", "i": "1", "o": "0", "s": "5"}

# Tone marks of Igbo and Yoruba, as combining characters (the form they take after
# Unicode NFD): grave (low tone), acute (high tone), macron (mid tone or downstep),
# and circumflex and caron (falling and rising tones).
TONE_MARKS = frozenset(["\u0300", "\u0301", "\u0304", "\u0302", "\u030c"])
# The Combining Diacritical Marks block. It holds every mark that Igbo and Yoruba
# letters decompose to: the tone marks above, the under-dot (U+0323), the vertical
# line below that some Yoruba text uses instead (U+0329), and the dot above of
# Igbo "n with dot above" (U+0307). Marks outside the block are left alone on purpose:
# the emoji variation selector (U+FE0F) is also a non-spacing mark, and removing
# it would alter posts that carry no diacritic at all.
_DIACRITIC_FIRST = "\u0300"
_DIACRITIC_LAST = "\u036f"


def remove_punctuation(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text, flags=re.UNICODE)


def flip_casing(text: str) -> str:
    return "".join(char.lower() if char.isupper() else char.upper() for char in text)


def digit_swap(text: str) -> str:
    chars = []
    for char in text:
        replacement = DIGIT_SUBS.get(char.lower())
        if replacement and random.random() < 0.3:
            chars.append(replacement)
        else:
            chars.append(char)
    return "".join(chars)


def inject_code_mix_noise(text: str) -> str:
    tokens = text.split()
    if not tokens:
        return text
    insertions = max(1, min(3, len(tokens) // 5))
    for _ in range(insertions):
        index = random.randint(0, len(tokens))
        tokens.insert(index, random.choice(ENGLISH_STOPWORDS))
    return " ".join(tokens)


def _strip_marks(text: str, should_remove: Callable[[str], bool]) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    kept = "".join(char for char in decomposed if not should_remove(char))
    if len(kept) == len(decomposed):
        # Nothing was removed: return the post exactly as it was written, so that a
        # post without marks is never altered by Unicode re-normalization alone.
        return text
    return unicodedata.normalize("NFC", kept)


def strip_tone_marks(text: str) -> str:
    """Remove tone marks only; under-dots and other letter marks stay.

    Example: "Ọmọ àlè" becomes "Ọmọ ale". The letters ọ, ẹ, ṣ, ị, ụ and ṅ are kept,
    because their marks distinguish letters, not tones.
    """
    return _strip_marks(text, lambda char: char in TONE_MARKS)


def strip_diacritics(text: str) -> str:
    """Remove tone marks, under-dots and every other combining diacritic.

    Example: "Ọmọ àlè" becomes "Omo ale", which is how Igbo and Yoruba are often
    typed online.
    """
    return _strip_marks(text, lambda char: _DIACRITIC_FIRST <= char <= _DIACRITIC_LAST)


def run_robustness_suite(
    frame: pd.DataFrame,
    predictor: Callable[[List[str]], Dict[str, np.ndarray]],
    seed: int = 42,
) -> Dict[str, Dict[str, float]]:
    random.seed(seed)
    clean = predictor(frame["tweet"].tolist())
    clean_metrics = compute_metrics(frame["label_id"], clean["predictions"], clean.get("probabilities"))
    scenarios = {
        "clean": frame["tweet"].tolist(),
        "punctuation_removed": [remove_punctuation(text) for text in frame["tweet"]],
        "casing_flipped": [flip_casing(text) for text in frame["tweet"]],
        "digit_swapped": [digit_swap(text) for text in frame["tweet"]],
        "code_mix_noise": [inject_code_mix_noise(text) for text in frame["tweet"]],
        # The two diacritic scenarios are deterministic and come last, so they do not
        # shift the random draws of the scenarios above.
        "tone_marks_removed": [strip_tone_marks(text) for text in frame["tweet"]],
        "diacritics_removed": [strip_diacritics(text) for text in frame["tweet"]],
    }
    results = {"clean": clean_metrics}
    for name, texts in scenarios.items():
        if name == "clean":
            continue
        output = predictor(texts)
        metrics = compute_metrics(frame["label_id"], output["predictions"], output.get("probabilities"))
        metrics["macro_f1_delta_vs_clean"] = float(metrics["macro_f1"] - clean_metrics["macro_f1"])
        # How many posts the scenario actually altered. A small drop in macro-F1 says
        # little when few posts were changed (e.g. few test posts carry tone marks).
        changed = sum(1 for before, after in zip(scenarios["clean"], texts) if before != after)
        metrics["changed_count"] = int(changed)
        metrics["changed_fraction"] = float(changed) / len(texts) if texts else 0.0
        results[name] = metrics
    return results
