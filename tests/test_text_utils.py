"""Unit tests for text normalization, OpenCC conversion, and FTS5 tokenization."""

from knowledge_db.text_utils import (
    expand_query_variants,
    extract_query_fts_tokens,
    format_fts_match,
    to_simplified,
    to_traditional_tw,
    tokenize_for_fts_index,
)


def test_opencc_conversions() -> None:
    assert to_traditional_tw("高血压") == "高血壓"
    assert to_traditional_tw("肾小球滤过率") == "腎小球濾過率"
    assert to_simplified("高血壓") == "高血压"
    assert to_traditional_tw("Glucose [Mass/volume]") == "Glucose [Mass/volume]"


def test_tokenize_for_fts_index_bilingual_and_codes() -> None:
    indexed = tokenize_for_fts_index("8480-6 Systolic blood pressure 糖化血红蛋白 HbA1c")
    tokens = set(indexed.split())
    assert "8480_6" in tokens
    assert "8480" in tokens
    assert "6" in tokens
    assert "systolic" in tokens
    assert "hba1c" in tokens
    # Traditional Chinese bigrams from s2twp conversion
    assert "糖化" in tokens
    assert "血紅" in tokens
    assert "蛋白" in tokens


def test_extract_query_fts_tokens_drops_stopwords_and_splits_cjk() -> None:
    tokens = extract_query_fts_tokens("Type 2 diabetes mellitus in adults")
    assert "in" not in tokens
    assert "diabetes" in tokens
    assert "mellitus" in tokens

    zh_tokens = extract_query_fts_tokens("糖化血色素 HbA1c")
    assert "hba1c" in zh_tokens
    assert "糖化" in zh_tokens
    assert "血色" in zh_tokens


def test_format_fts_match_quotes_all_tokens() -> None:
    expr = format_fts_match(["8480_6", "糖化", 'a"b'], operator="AND")
    assert expr == '"8480_6" AND "糖化" AND "ab"'
    assert format_fts_match([]) == ""


def test_expand_query_variants_cross_strait_medical_terms() -> None:
    variants = expand_query_variants("全血球計數檢查")
    assert "全血球計數" in variants
    assert "全血細胞計數檢查" in variants
    assert "全血細胞計數" in variants

    hb_variants = expand_query_variants("糖化血色素")
    assert "糖化血紅蛋白" in hb_variants

    na_variants = expand_query_variants("血清鈉")
    assert "血清 鈉" in na_variants
