"""Deterministic short-answer grading for the bundled synthetic dataset.

This is intentionally a small, visible rule set rather than an LLM judge. The
pilot dataset ships explicit accepted answers, so a reviewer can audit every
label without another model in the loop. Limits are documented in the README.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable


_ANSWER_LABEL_RE = re.compile(r"(?:【\s*)?(?:最终)?(?:答案|回答|结果|答)(?:\s*】)?\s*(?:为|是)?\s*[:：]?\s*([^\n]+)")
_MARKDOWN_RE = re.compile(r"[`*_~]")
_STRIP_RE = re.compile(r"[\s\u3000，。！？、；：,.!?;；:（）()\[\]【】《》<>…—\-_/\\'\"“”‘’]+")
_NEGATIONS = ("不是", "并非", "不为", "错误", "不对", "有误", "更正为")


def _nfkc_lower(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text)).lower()


def prepare_response(response: str) -> str:
    """Pull out the most answer-like line without changing its meaning."""

    text = _MARKDOWN_RE.sub("", str(response or "")).strip()
    labelled = _ANSWER_LABEL_RE.findall(text)
    if labelled:
        return labelled[-1].strip()
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def normalize_answer(text: str) -> str:
    """Normalize punctuation, width, whitespace, and case; keep ``%``."""

    prepared = prepare_response(text)
    normalized = _STRIP_RE.sub("", _nfkc_lower(prepared))
    return normalized.strip()


def _contains_with_safe_boundary(candidate: str, needle: str) -> bool:
    """Avoid matching ``1次`` inside ``11次`` while allowing short Chinese answers."""

    if not needle:
        return False
    if not any(ch.isdigit() for ch in needle):
        return needle in candidate
    start = 0
    while True:
        index = candidate.find(needle, start)
        if index < 0:
            return False
        before_ok = index == 0 or not candidate[index - 1].isdigit()
        end = index + len(needle)
        after_ok = end == len(candidate) or not candidate[end].isdigit()
        if before_ok and after_ok:
            return True
        start = index + 1


def _negated_at(candidate: str, index: int) -> bool:
    prefix = candidate[max(0, index - 4):index]
    return any(prefix.endswith(negation) for negation in ("不是", "并非", "不为"))


def _numeric_runs(text: str) -> list[str]:
    return re.findall(r"\d+", text)


def grade_response(response: str, answer: str, aliases: Iterable[str] | None = None) -> tuple[bool, str]:
    """Return ``(is_correct, matched_answer)`` using accepted answer strings.

    The grader first strips answer labels such as "最终答案：". It then accepts
    an exact match, or an accepted answer at the start/end of the response.
    A numeric answer may appear inside a sentence only when the response carries
    no other numeric tokens (so "截止时间为2月28日18:00" is accepted, while
    "不是60分，是85分" is not). This favors transparent, conservative grading
    over semantic paraphrase matching.
    """

    candidate = normalize_answer(response)
    if not candidate:
        return False, ""
    accepted = [answer, *(aliases or [])]
    seen: set[str] = set()
    for alias in sorted(accepted, key=lambda item: len(str(item)), reverse=True):
        needle = normalize_answer(str(alias))
        if not needle or needle in seen:
            continue
        seen.add(needle)
        if candidate == needle:
            return True, str(alias)
        if candidate.startswith(needle):
            following = candidate[len(needle):len(needle) + 5]
            if not any(following.startswith(marker) for marker in ("不对", "错误", "不是", "并非", "有误")):
                return True, str(alias)
        if candidate.endswith(needle):
            if not _negated_at(candidate, len(candidate) - len(needle)):
                return True, str(alias)
        if len(needle) < 2 or not _contains_with_safe_boundary(candidate, needle):
            continue
        index = candidate.find(needle)
        if _negated_at(candidate, index):
            continue
        if not any(ch.isdigit() for ch in needle):
            return True, str(alias)
        if _numeric_runs(candidate) == _numeric_runs(needle):
            return True, str(alias)
    return False, ""
