from app.services.text_search import build_tsquery, tokenize


def test_tokenize_handles_chinese_and_english() -> None:
    tokens = tokenize("RAG 知识库检索")

    assert "rag" in tokens
    assert any("检索" in token for token in tokens)


def test_tokenize_removes_stopwords() -> None:
    tokens = tokenize("这是一个关于检索的问题")

    assert "的" not in tokens
    assert "是" not in tokens


def test_build_tsquery_uses_or_semantics() -> None:
    query = build_tsquery("知识库检索")

    assert " | " in query


def test_build_tsquery_empty_for_punctuation() -> None:
    assert build_tsquery("！！！，。") == ""
