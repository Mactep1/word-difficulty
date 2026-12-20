import csv
import io
import json
from dataclasses import replace

import pytest
from openpyxl import load_workbook

from word_difficulty.cleanup import CleanupConfig
from word_difficulty.dictionary import DictionaryIndex, install_dictionary, setup_dictionary
from word_difficulty.export import json_bytes, review_csv_bytes, txt_bytes, xlsx_bytes
from word_difficulty.frequency import import_coca
from word_difficulty.models import Document, Occurrence
from word_difficulty.pipeline import analyze, analyze_frequency
from word_difficulty.review import ReplayAnalyzer, ReviewRun, ReviewStore, import_review_csv


def occurrence(surface, lemma=None, *, sentence=None, pos="NOUN", source="book.txt", proper=False):
    sentence = sentence or f"A {surface} appeared."
    start = sentence.index(surface)
    return Occurrence(
        lemma or surface.lower(),
        surface,
        pos,
        sentence,
        start,
        start + len(surface),
        "p1",
        proper,
        source,
    )


def run_review(dictionary, tmp_path, items, config=None, store=None):
    store = store or ReviewStore(tmp_path / "review.sqlite3")
    run = ReviewRun(dictionary, store, "synthetic-v1")
    result = analyze_frequency(
        Document("book.txt", []),
        ReplayAnalyzer("synthetic-v1", items),
        import_coca("sample.csv", b"rank,word\n6001,mechanism\n6002,quiddity\n"),
        cleanup=config,
        review=run,
    )
    return result, store


def test_dictionary_normalization_morphology_and_rejected_update_is_atomic(dictionary, tmp_path):
    assert (
        dictionary.lookup_many(["MECHANISM", "mechanisms", "nonexistent"])["mechanism"][
            "translation"
        ]
        == "机械装置"
    )
    assert "nonexistent" not in dictionary.lookup_many(["nonexistent"])
    assert dictionary.lookup_many([]) == {}
    assert setup_dictionary(tmp_path)["sha256"] == dictionary.fingerprint
    bad = tmp_path / "bad.csv"
    bad.write_text("word,translation\nx,y\n", encoding="utf-8")
    with pytest.raises(ValueError, match="需要"):
        install_dictionary(bad, dictionary.path)
    assert DictionaryIndex(dictionary.path).fingerprint == dictionary.fingerprint
    bad.write_text("word,definition,translation\nx,,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="有效"):
        install_dictionary(bad, dictionary.path)
    assert not list(dictionary.path.parent.glob("tmp*"))


def test_missing_and_corrupt_dictionary_are_actionable(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(ValueError, match="缺少"):
        DictionaryIndex(path)
    path.write_bytes(b"not a database")
    with pytest.raises(ValueError, match="损坏"):
        DictionaryIndex(path)


def test_screening_flags_evidence_but_does_not_delete_unknown_or_rare_words(dictionary, tmp_path):
    items = [
        occurrence("xyzzword"),
        occurrence("quiddity"),
        occurrence("mechanisms", "mechanism"),
        occurrence("omen", "oman"),
        occurrence("dunno"),
        occurrence("Muggle", "muggle"),
        occurrence("Knownname", proper=True),
        occurrence("terminal"),
    ]
    result, _ = run_review(dictionary, tmp_path, items)
    by_form = {entry.forms[0]: entry for entry in result.review_entries}
    assert set(by_form) == {"xyzzword", "omen", "dunno", "Muggle", "Knownname"}
    assert "词形关系" in by_form["omen"].reasons[0]
    assert "口语" in by_form["dunno"].reasons[0]
    assert by_form["xyzzword"].dictionary == []
    assert {record["word"] for record in by_form["omen"].dictionary} == {"omen", "oman"}
    assert result.summary["excluded_occurrences"] == 0
    assert result.summary["retained_occurrences"] == len(items)
    assert {entry.lemma for entry in result.entries} >= {"xyzzword", "quiddity"}
    assert result.metadata["review"]["dictionary"]["sha256"] == dictionary.fingerprint


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_manual_keep_overrides_rules_exclude_audits_and_correction_regrades(
    dictionary, lexicon, tmp_path, mode
):
    items = [
        occurrence("Lumos", "lumo"),
        occurrence("xyzzword"),
        occurrence("mechanisms", "badlemma"),
    ]
    first, store = run_review(dictionary, tmp_path, items, CleanupConfig("harry-potter"))
    entries = {entry.forms[0]: entry for entry in first.review_entries}
    store.save_many(
        [
            {"id": entries["Lumos"].id, "decision": "keep"},
            {"id": entries["xyzzword"].id, "decision": "exclude", "note": "人工确认"},
            {
                "id": entries["mechanisms"].id,
                "decision": "correct",
                "corrected_lemma": "mechanism",
                "corrected_pos": "NOUN",
            },
        ]
    )
    review = ReviewRun(dictionary, store, "synthetic-v1")
    analyzer = ReplayAnalyzer("synthetic-v1", items)
    if mode == "cefr":
        result = analyze(
            Document("book.txt", []),
            analyzer,
            lexicon,
            cleanup=CleanupConfig("harry-potter"),
            review=review,
        )
        assert next(entry for entry in result.entries if entry.lemma == "mechanism").level == "B2"
    else:
        result, _ = run_review(dictionary, tmp_path, items, CleanupConfig("harry-potter"), store)
        assert (
            next(entry for entry in result.entries if entry.lemma == "mechanism").frequency_rank
            == 6001
        )
    assert {entry.lemma for entry in result.entries} == {"lumo", "mechanism"}
    assert result.excluded_entries[0].category == "reviewed"
    assert result.excluded_entries[0].reason == "人工确认"
    assert result.summary["occurrences"] == 3
    assert result.summary["excluded_occurrences"] == 1
    assert result.summary["retained_occurrences"] == 2
    assert result.summary["pending_review_entries"] == 0
    assert [entry.forms for entry in result.entries if entry.lemma == "mechanism"] == [
        ["mechanisms"]
    ]


def test_decisions_reuse_only_same_context_and_nlp_interpretation(dictionary, tmp_path):
    original = occurrence("xyzzword")
    first, store = run_review(dictionary, tmp_path, [original])
    key = first.review_entries[0].id
    store.save_many([{"id": key, "decision": "exclude"}])
    renamed, _ = run_review(
        dictionary, tmp_path, [replace(original, source_file="renamed.txt")], store=store
    )
    assert renamed.summary["excluded_occurrences"] == 1
    duplicated, _ = run_review(dictionary, tmp_path, [original, original], store=store)
    assert duplicated.summary["excluded_occurrences"] == 2
    for changed in [
        occurrence("xyzzword", sentence="A xyzzword means something different."),
        replace(original, pos="VERB"),
        replace(original, lemma="otherlemma"),
    ]:
        result, _ = run_review(dictionary, tmp_path, [changed], store=store)
        assert result.summary["excluded_occurrences"] == 0
        assert result.review_entries[0].id != key
    review = ReviewRun(dictionary, store, "new-nlp-version")
    list(review.prepare([original], CleanupConfig(), "book.txt"))
    assert review.entries[0].decision == "pending"
    mixed, _ = run_review(
        dictionary,
        tmp_path,
        [original, occurrence("xyzzword", sentence="A xyzzword has another use.")],
        store=store,
    )
    assert mixed.summary["excluded_occurrences"] == 0


def test_multifile_counts_bound_examples_and_csv_roundtrip(dictionary, tmp_path):
    items = [
        occurrence("xyzzword", sentence=f"A xyzzword appeared {i}.", source=f"book{i % 2}.txt")
        for i in range(8)
    ]
    result, store = run_review(dictionary, tmp_path, items)
    entry = result.review_entries[0]
    assert entry.count == 8
    assert entry.file_counts == {"book0.txt": 4, "book1.txt": 4}
    assert len(entry.examples) == 3
    blob = review_csv_bytes(result.review_entries)
    assert blob.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(blob.decode("utf-8-sig"))))
    rows[0]["decision"] = "exclude"
    rows[0]["note"] = "核对完毕"
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
    assert import_review_csv(stream.getvalue().encode("utf-8-sig"), store) == 1
    updated, _ = run_review(dictionary, tmp_path, items, store=store)
    assert updated.summary["excluded_occurrences"] == 8
    assert txt_bytes(updated.entries) == b""
    payload = json.loads(json_bytes(updated, []))
    assert payload["review_entries"][0]["decision"] == "exclude"
    assert payload["excluded_entries"][0]["reason"] == "核对完毕"
    workbook = load_workbook(io.BytesIO(xlsx_bytes(updated, [])))
    assert workbook["词典核对"].max_row == 2
    assert workbook["已排除"]["J2"].value == "核对完毕"


def test_store_validation_is_atomic_and_pending_resets_decision(tmp_path):
    store = ReviewStore(tmp_path / "review.sqlite3")
    first, second = "a" * 64, "b" * 64
    store.save_many([{"id": first, "decision": "exclude"}])
    revision = store.revision
    for bad in [
        {"id": second, "decision": "unsupported"},
        {
            "id": second,
            "decision": "correct",
            "corrected_lemma": "two words",
            "corrected_pos": "NOUN",
        },
        {
            "id": second,
            "decision": "correct",
            "corrected_lemma": "word",
            "corrected_pos": "unsupported",
        },
        {"id": "invalid", "decision": "keep"},
    ]:
        with pytest.raises(ValueError):
            store.save_many([{"id": first, "decision": "keep"}, bad])
        assert store.get_many([first])[first]["decision"] == "exclude"
        assert store.revision == revision
    with pytest.raises(ValueError, match="重复"):
        store.save_many([{"id": first}, {"id": first}])
    store.save_many([{"id": first, "decision": "pending"}])
    assert ReviewStore(store.path).get_many([first]) == {}


@pytest.mark.parametrize(
    "content", [b"\xff", b"word,decision\nx,keep\n", b"id,decision\ninvalid,keep\n"]
)
def test_invalid_review_csv_has_no_effect(tmp_path, content):
    store = ReviewStore(tmp_path / "review.sqlite3")
    with pytest.raises(ValueError):
        import_review_csv(content, store)
    assert store.revision == 0
