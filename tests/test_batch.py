import pytest

from word_difficulty.batch import batch_identity, combine_documents
from word_difficulty.cache import PredictionCache
from word_difficulty.models import Document, Segment
from word_difficulty.parsers import parse_document
from word_difficulty.pipeline import analyze


def test_combine_preserves_boundaries_raw_text_and_source_warnings():
    first = Document("first.txt", [Segment("First sentence.", "段落 1", "original first")])
    second = Document(
        "second.pdf", [Segment("Second sentence.", "第 2 页", "original second")], ["Check layout"]
    )
    combined = combine_documents([first, second])
    assert combined.source_files == ["first.txt", "second.pdf"]
    assert [segment.text for segment in combined.segments] == [
        "First sentence.",
        "Second sentence.",
    ]
    assert combined.segments[0].location == "first.txt · 段落 1"
    assert combined.segments[1].source_file == "second.pdf"
    assert combined.segments[1].raw_text == "original second"
    assert combined.warnings == ["second.pdf：Check layout"]
    assert first.segments[0].location == "段落 1"


def test_same_filenames_have_distinct_source_labels():
    combined = combine_documents(
        [
            parse_document("book.txt", b"First sentence."),
            parse_document("book.txt", b"Second sentence."),
        ]
    )
    assert len(set(combined.source_files)) == 2
    assert combined.segments[0].source_file != combined.segments[1].source_file


def test_single_document_keeps_original_names_and_locations():
    document = parse_document("sample.txt", b"We investigate mechanisms.")
    assert combine_documents([document]) is document
    assert document.source_files == ["sample.txt"]
    assert document.segments[0].source_file == "sample.txt"
    assert document.segments[0].location == "正文 · 段落 1"


def test_empty_batch_rejected():
    with pytest.raises(ValueError, match="没有可分析"):
        combine_documents([])


def test_batch_identity_includes_every_filename_and_content_without_concatenation_ambiguity():
    original = [("first.txt", b"one"), ("second.txt", b"two")]
    assert batch_identity(original) == batch_identity(original.copy())
    assert batch_identity(original) != batch_identity(original[:1])
    assert batch_identity(original) != batch_identity([original[0], ("second.txt", b"changed")])
    assert batch_identity(original) != batch_identity([original[0], ("renamed.txt", b"two")])
    assert batch_identity([("a", b"bc")]) != batch_identity([("ab", b"c")])


def test_multi_file_analysis_counts_and_retains_all_sources_beyond_example_limit(analyzer, lexicon):
    documents = [parse_document(f"book{i}.txt", b"We investigate mechanisms.") for i in range(4)]
    result = analyze(combine_documents(documents), analyzer, lexicon)
    entry = next(entry for entry in result.entries if entry.lemma == "investigate")
    assert entry.count == 4
    assert entry.file_counts == {f"book{i}.txt": 1 for i in range(4)}
    assert len(entry.examples) == 3
    assert result.summary["file_count"] == 4
    assert result.metadata["source_files"] == [f"book{i}.txt" for i in range(4)]
    assert all(sum(entry.file_counts.values()) == entry.count for entry in result.entries)
    assert all("book" in example["location"] for example in entry.examples)


def test_source_names_do_not_invalidate_reusable_context_predictions(analyzer):
    documents = [parse_document(name, b"We investigate mechanisms.") for name in ("a.txt", "b.txt")]
    occurrences = [next(analyzer.occurrences(document)) for document in documents]
    assert occurrences[0].source_file != occurrences[1].source_file
    assert PredictionCache.key(occurrences[0], "v1") == PredictionCache.key(occurrences[1], "v1")
