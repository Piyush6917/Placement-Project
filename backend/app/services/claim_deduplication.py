"""Conservative claim normalization and non-merging near-duplicate review."""

import re
import unicodedata
from difflib import SequenceMatcher
from itertools import combinations


def normalize_claim(statement: str) -> str:
    """Normalize typography, case, and whitespace without dropping meaning."""

    normalized = unicodedata.normalize("NFKC", statement or "")
    normalized = normalized.replace("\u2018", "'").replace("\u2019", "'")
    normalized = normalized.replace("\u201c", '"').replace("\u201d", '"')
    normalized = normalized.replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def _protected_tokens(statement: str) -> tuple[str, ...]:
    """Keep values, dates, and units equal before suggesting near duplicates."""

    patterns = re.findall(
        r"\b\d[\d,]*(?:\.\d+)?\s*(?:%|[a-z]{1,8})?\b|"
        r"\b(?:19|20)\d{2}(?:[-/]\d{1,2}){0,2}\b",
        normalize_claim(statement),
    )
    return tuple(token.replace(" ", "") for token in patterns)


def find_near_duplicate_pairs(
    claims: list[tuple[int, str]],
    threshold: float = 0.94,
) -> list[tuple[int, int]]:
    """Return review candidates only; never merge semantically distinct text."""

    candidates: list[tuple[int, int]] = []
    normalized = [
        (claim_id, normalize_claim(statement), _protected_tokens(statement))
        for claim_id, statement in claims
    ]

    for (first_id, first, first_values), (second_id, second, second_values) in combinations(normalized, 2):
        if first == second or first_values != second_values:
            continue
        if SequenceMatcher(None, first, second, autojunk=False).ratio() >= threshold:
            candidates.append((first_id, second_id))

    return candidates
