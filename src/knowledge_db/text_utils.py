"""Text normalization, Traditional/Simplified Chinese conversion, and FTS5 tokenization."""

from __future__ import annotations

import functools
import re

from opencc import OpenCC

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]+")
_ASCII_CODE_RE = re.compile(r"[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*")
_ASCII_SPLIT_RE = re.compile(r"[._/-]+")
_WHITESPACE_RE = re.compile(r"\s+")

_STOP_TOKENS = frozenset(
    {
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "of",
        "on",
        "or",
        "the",
        "to",
        "with",
    }
)

# Common Taiwan (zh-TW) -> Mainland (zh-CN) clinical/lab phrasing pairs for FTS bridging.
# Ordered longest-first so multi-character phrases substitute before shorter substrings.
_TW_TO_CN_MEDICAL_PHRASES: tuple[tuple[str, str], ...] = (
    ("甲狀腺刺激素", "促甲狀腺激素"),
    ("丙胺酸轉胺酶", "丙氨酸氨基轉移酶"),
    ("天門冬胺酸轉胺酶", "天門冬氨酸氨基轉移酶"),
    ("糖化血色素", "糖化血紅蛋白"),
    ("全血球計數", "全血細胞計數"),
    ("血球計數", "血細胞計數"),
    ("三酸甘油酯", "甘油三酯"),
    ("心肌梗塞", "心肌梗死"),
    ("腎絲球", "腎小球"),
    ("肌酸酐", "肌酐"),
    ("血色素", "血紅蛋白"),
    ("血紅素", "血紅蛋白"),
    ("紅血球", "紅細胞"),
    ("白血球", "白細胞"),
    ("超音波", "超聲"),
    ("腦中風", "腦卒中"),
    ("X光", "X射線"),
    ("x光", "X射線"),
)

_GENERIC_ZH_SUFFIXES = ("檢查", "檢驗", "測定", "項目")
# Single-character Chinese lab analytes often written attached to specimen terms (e.g., 血清鈉 -> 血清 鈉)
_CJK_CHEM_ANALYTES = frozenset("鈉鉀鈣鐵鎂磷氯銅鋅鋰鉛汞碘鋁錳硒鉻")
_CHEM_SUFFIX_RE = re.compile(
    rf"([\u4e00-\u9fff]+)([" + "".join(sorted(_CJK_CHEM_ANALYTES)) + r"])(?=$|[^\u4e00-\u9fff])"
)


@functools.lru_cache(maxsize=4)
def _get_opencc(mode: str) -> OpenCC:
    return OpenCC(mode)


def to_traditional_tw(text: str) -> str:
    """Convert Simplified Chinese (or mixed text) into Taiwan Traditional Chinese."""
    if not text:
        return ""
    if not _CJK_RE.search(text):
        return text
    return _get_opencc("s2twp").convert(text)


def to_simplified(text: str) -> str:
    """Convert Traditional Chinese into Simplified Chinese for cross-script lexical matching."""
    if not text:
        return ""
    if not _CJK_RE.search(text):
        return text
    return _get_opencc("tw2s").convert(text)


def normalize_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def contains_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


def _extract_ascii_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _ASCII_CODE_RE.finditer(text.lower()):
        raw = match.group(0)
        if any(sep in raw for sep in "._/-"):
            joined = _ASCII_SPLIT_RE.sub("_", raw)
            if joined not in seen:
                seen.add(joined)
                tokens.append(joined)
            for part in _ASCII_SPLIT_RE.split(raw):
                if part and part not in seen:
                    seen.add(part)
                    tokens.append(part)
        else:
            if raw not in seen:
                seen.add(raw)
                tokens.append(raw)
    return tokens


def _extract_cjk_tokens(text: str, include_unigrams_for_long: bool) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _CJK_RE.finditer(text):
        run = match.group(0)
        if len(run) == 1:
            if run not in seen:
                seen.add(run)
                tokens.append(run)
            continue
        for i in range(len(run) - 1):
            bg = run[i : i + 2]
            if bg not in seen:
                seen.add(bg)
                tokens.append(bg)
        if include_unigrams_for_long:
            for ch in run:
                if ch not in seen:
                    seen.add(ch)
                    tokens.append(ch)
    return tokens


def tokenize_for_fts_index(text: str) -> str:
    """Tokenize mixed English + CJK text for SQLite FTS5 indexing."""
    if not text:
        return ""
    tokens = _extract_ascii_tokens(text)
    cjk_source = text
    if _CJK_RE.search(text):
        tw = to_traditional_tw(text)
        if tw != text:
            cjk_source = f"{text} {tw}"
    tokens.extend(_extract_cjk_tokens(cjk_source, include_unigrams_for_long=True))
    # Deduplicate while preserving order
    deduped = list(dict.fromkeys(tokens))
    return " ".join(deduped)


def extract_query_fts_tokens(text: str, max_tokens: int = 24) -> list[str]:
    """Extract normalized FTS5 query tokens from user input."""
    if not text:
        return []
    ascii_tokens = _extract_ascii_tokens(text)
    # Remove single-letter stop words like 'a' unless it's the whole query
    filtered_ascii = [t for t in ascii_tokens if t not in _STOP_TOKENS]
    if not filtered_ascii and ascii_tokens:
        filtered_ascii = ascii_tokens

    cjk_tokens: list[str] = []
    if _CJK_RE.search(text):
        tw = to_traditional_tw(text)
        cjk_tokens = _extract_cjk_tokens(tw, include_unigrams_for_long=False)
        if tw != text:
            for tok in _extract_cjk_tokens(text, include_unigrams_for_long=False):
                if tok not in cjk_tokens:
                    cjk_tokens.append(tok)

    combined = list(dict.fromkeys(filtered_ascii + cjk_tokens))
    return combined[:max_tokens]


def format_fts_match(tokens: list[str], operator: str = "OR") -> str:
    """Safely quote tokens for SQLite FTS5 MATCH."""
    if not tokens:
        return ""
    quoted = [f'"{tok.replace(chr(34), "")}"' for tok in tokens if tok]
    if not quoted:
        return ""
    return f" {operator} ".join(quoted)


def expand_query_variants(text: str) -> list[str]:
    """Generate Taiwan/Mainland clinical phrasing variants for lexical FTS recall."""
    variants = [text]
    if not _CJK_RE.search(text):
        return variants

    # Strip trailing generic Chinese test suffixes like "檢查" for cleaner AND queries
    stripped = text
    for suffix in _GENERIC_ZH_SUFFIXES:
        stripped = stripped.replace(suffix, " ")
    stripped = normalize_whitespace(stripped)
    if stripped and stripped not in variants:
        variants.append(stripped)

    mapped = text
    for tw_term, cn_term in _TW_TO_CN_MEDICAL_PHRASES:
        if tw_term in mapped:
            mapped = mapped.replace(tw_term, cn_term)
    if mapped != text and mapped not in variants:
        variants.append(mapped)

    mapped_stripped = mapped
    for suffix in _GENERIC_ZH_SUFFIXES:
        mapped_stripped = mapped_stripped.replace(suffix, " ")
    mapped_stripped = normalize_whitespace(mapped_stripped)
    if mapped_stripped and mapped_stripped not in variants:
        variants.append(mapped_stripped)

    chem_split = _CHEM_SUFFIX_RE.sub(r"\1 \2", stripped or text)
    chem_split = normalize_whitespace(chem_split)
    if chem_split and chem_split not in variants:
        variants.append(chem_split)

    return variants
