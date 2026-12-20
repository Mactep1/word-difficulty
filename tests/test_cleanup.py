import csv
import io
import json
from dataclasses import replace

import pytest
from openpyxl import load_workbook

from word_difficulty.cleanup import CleanupConfig, CleanupFilter, parse_exclude_list
from word_difficulty.export import csv_bytes, json_bytes, txt_bytes, xlsx_bytes
from word_difficulty.frequency import import_coca
from word_difficulty.models import Document, Occurrence
from word_difficulty.parsers import parse_document
from word_difficulty.pipeline import analyze, analyze_frequency


def occurrence(surface, lemma=None, **kwargs):
    return Occurrence(
        lemma or surface.lower(), surface, "NOUN", "=example()", 0, len(surface), "p1", **kwargs
    )


class Analyzer:
    version = "synthetic"

    def __init__(self, items):
        self.items = items

    def occurrences(self, document):
        yield from self.items


def test_custom_normalization_deduplication_and_fingerprint():
    first = CleanupConfig.from_text("harry-potter", "\nLUMOS\r\ns’pose\ncustomword\nCUSTOMWORD\n")
    second = CleanupConfig.from_text("harry-potter", "customword\ns'pose\nlumos")
    assert first == second
    assert first.metadata["fingerprint"] == second.metadata["fingerprint"]
    assert first.rules["lumos"][0] == "spell"
    assert first.rules["customword"][0] == "custom"
    assert CleanupConfig().metadata["enabled"] is False
    assert (
        CleanupConfig.from_text(text="otherword").metadata["fingerprint"]
        != second.metadata["fingerprint"]
    )
    assert parse_exclude_list(b"\xef\xbb\xbflumos\r\n") == "lumos\r\n"


@pytest.mark.parametrize("text", ["two words", "lumos,yeh", "123", "word!", "# comment"])
def test_invalid_word_lines_are_actionable(text):
    with pytest.raises(ValueError, match="第 2 行"):
        CleanupConfig.from_text(text="\n" + text)


def test_invalid_reference_or_encoding_is_rejected():
    with pytest.raises(ValueError, match="预设"):
        CleanupConfig("unknown")
    with pytest.raises(ValueError, match="UTF-8"):
        parse_exclude_list(b"\xff\xfe")


def test_exact_surface_filter_does_not_use_lemma_substrings_or_missing_dictionary():
    items = [
        occurrence("Lumos", "lumo"),
        occurrence("MUGGLES", "muggle"),
        occurrence("s’pose", "suppose"),
        occurrence("lumosity"),
        occurrence("terminal"),
        occurrence("realword", "lumos"),
        occurrence("zephyrium"),
        occurrence("Muggleton"),
    ]
    cleaner = CleanupFilter(CleanupConfig("harry-potter"), "book.txt")
    kept = list(cleaner.occurrences(items))
    assert [item.surface for item in kept] == [
        "lumosity",
        "terminal",
        "realword",
        "zephyrium",
        "Muggleton",
    ]
    assert cleaner.summary == {
        "occurrences": 8,
        "retained_occurrences": 5,
        "excluded_occurrences": 3,
        "excluded_entries": 3,
    }
    excluded = {entry.forms[0]: entry for entry in cleaner.excluded_entries}
    assert excluded["Lumos"].lemma == "lumo"
    assert excluded["Lumos"].category == "spell"
    assert excluded["MUGGLES"].category == "fictional"
    assert excluded["s’pose"].category == "dialect"


def test_audit_counts_all_files_but_bounds_examples():
    items = [
        replace(
            occurrence("Lumos", "lumo"), sentence=f"Sentence {i}", source_file=f"book{i % 2}.txt"
        )
        for i in range(8)
    ]
    cleaner = CleanupFilter(CleanupConfig("harry-potter"), "fallback.txt")
    assert list(cleaner.occurrences(items)) == []
    entry = cleaner.excluded_entries[0]
    assert entry.count == 8
    assert len(entry.examples) == 3
    assert all(example["source_file"] for example in entry.examples)
    assert entry.file_counts == {"book0.txt": 4, "book1.txt": 4}


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_exclusions_happen_before_lookup_and_model_and_export_scope(mode):
    class NeverLookup:
        fingerprint = "synthetic"

        def lookup(self, *args):
            raise AssertionError("Excluded word reached the provider")

    class NeverClassify:
        version = "synthetic"

        def predict(self, *args):
            raise AssertionError("Excluded word reached the classifier")

    document = Document("book.txt", [])
    analyzer = Analyzer([occurrence("Lumos", "lumo")])
    config = CleanupConfig("harry-potter")
    if mode == "cefr":
        result = analyze(document, analyzer, NeverLookup(), NeverClassify(), cleanup=config)
        assert result.summary["model_contexts"] == 0
    else:
        index = import_coca("sample.csv", b"rank,word\n1,lumos\n")
        index.lookup = NeverLookup().lookup
        result = analyze_frequency(document, analyzer, index, cleanup=config)
    assert result.entries == []
    assert result.summary["occurrences"] == result.summary["excluded_occurrences"] == 1
    assert result.summary["retained_occurrences"] == 0
    assert any("全部被" in warning for warning in result.warnings)
    assert not any("未识别到" in warning for warning in result.warnings)
    assert txt_bytes(result.entries) == b""
    assert (
        list(csv.DictReader(io.StringIO(csv_bytes(result.entries, mode=mode).decode("utf-8-sig"))))
        == []
    )
    for scope in (None, []):
        payload = json.loads(json_bytes(result, scope))
        assert payload["entries"] == []
        assert payload["excluded_entries"][0]["forms"] == ["Lumos"]
        assert payload["metadata"]["cleanup"]["rule_version"] == "1"
    workbook = load_workbook(io.BytesIO(xlsx_bytes(result, [])))
    assert workbook["已排除"].max_row == 2
    assert workbook["已排除"]["A2"].value == "Lumos"
    assert workbook["已排除"]["B2"].value == "lumo"
    assert workbook["已排除"]["F2"].value == "'=example()"
    assert workbook["已排除"]["F2"].data_type != "f"
    assert workbook["已排除"].freeze_panes == "A2"


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_real_nlp_filters_preserve_ordinary_unknown_words_and_counts(analyzer, lexicon, mode):
    document = parse_document(
        "sample.txt", b"Lumos! Yeh, Muggles investigate mechanisms. A zephyrium glimmered."
    )
    config = CleanupConfig.from_text("harry-potter", "mechanisms")
    if mode == "cefr":

        def run(cleanup):
            return analyze(document, analyzer, lexicon, cleanup=cleanup)

    else:
        index = import_coca("sample.csv", b"rank,word\n1,lumos\n6001,investigate\n")

        def run(cleanup):
            return analyze_frequency(document, analyzer, index, cleanup=cleanup)

    original = run(None)
    cleaned = run(config)
    assert not original.excluded_entries
    assert {e.lemma for e in cleaned.entries} >= {"investigate", "zephyrium"}
    assert {form.lower() for e in cleaned.entries for form in e.forms}.isdisjoint(
        {"lumos", "yeh", "muggles", "mechanisms"}
    )
    assert cleaned.summary["excluded_occurrences"] == 4
    assert cleaned.summary["occurrences"] == original.summary["occurrences"]
    assert sum(e.count for e in cleaned.entries) == cleaned.summary["retained_occurrences"]
    assert sum(e.count for e in cleaned.excluded_entries) == cleaned.summary["excluded_occurrences"]
    assert (
        cleaned.summary["occurrences"]
        == cleaned.summary["excluded_occurrences"] + cleaned.summary["retained_occurrences"]
    )
    assert run(CleanupConfig()).entries == original.entries


def test_mixed_surface_forms_with_same_lemma_only_remove_matching_occurrences(lexicon):
    items = [occurrence("lumos", "samelemma"), occurrence("normal", "samelemma")]
    result = analyze(
        Document("x.txt", []), Analyzer(items), lexicon, cleanup=CleanupConfig("harry-potter")
    )
    assert result.entries[0].count == 1
    assert result.entries[0].forms == ["normal"]
    assert result.excluded_entries[0].forms == ["lumos"]


def test_actual_apostrophe_tokenization_keeps_dialect_out_of_main_list(analyzer, lexicon):
    document = parse_document("x.txt", "I s’pose he is fattenin’ and staggerin’.".encode())
    result = analyze(document, analyzer, lexicon, cleanup=CleanupConfig("harry-potter"))
    assert {e.forms[0] for e in result.excluded_entries} == {"s’pose", "fattenin", "staggerin"}
    assert result.summary["excluded_occurrences"] == 3
