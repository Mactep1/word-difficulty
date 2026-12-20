import io
import zipfile
from dataclasses import replace

import pytest
from openpyxl import load_workbook

from word_difficulty.batch import combine_documents
from word_difficulty.cleanup import CleanupConfig
from word_difficulty.export import csv_bytes, json_bytes, txt_bytes, xlsx_bytes
from word_difficulty.frequency import import_coca
from word_difficulty.learning import LearningStore, build_plan
from word_difficulty.models import Document, Occurrence, Segment, UnitStats
from word_difficulty.parsers import parse_document
from word_difficulty.pipeline import analyze, analyze_frequency
from word_difficulty.reading import ReadingTracker, partition_fingerprint
from word_difficulty.review import ReplayAnalyzer, ReviewRun, ReviewStore


def item(
    word, section="first", *, lemma=None, pos="NOUN", source="book.txt", sentence=None, **kwargs
):
    sentence = sentence or f"{word} in {section}."
    return Occurrence(
        lemma or word.lower(),
        word,
        pos,
        sentence,
        sentence.index(word),
        sentence.index(word) + len(word),
        section,
        source_file=source,
        section_id=section,
        **kwargs,
    )


def sample_result(mode="frequency", lexicon=None):
    items = [
        item("mechanism"),
        item("mechanism"),
        item("investigate", pos="VERB"),
        item("mechanism", "second"),
        item("rare", "second"),
        item("rare", "second"),
        item("unlisted", "second"),
        item("mechanism", "third", sentence="mechanism FUTURE_SECRET."),
        item("EndingSecret", "third", proper=True),
    ]
    document = Document(
        "book.txt", [Segment("Sample.", "p1")], source_hashes={"book.txt": "book-fingerprint"}
    )
    analyzer = ReplayAnalyzer("test", items)
    if mode == "cefr":
        return analyze(document, analyzer, lexicon)
    index = import_coca("ranks.csv", b"rank,word\n6000,mechanism\n2000,investigate\n22000,rare\n")
    return analyze_frequency(document, analyzer, index)


def test_personal_words_are_pos_specific_atomic_and_reversible(tmp_path):
    store = LearningStore(tmp_path / "learning.sqlite3")
    store.save_words(
        [
            {"word": "BOOK", "pos": "NOUN", "status": "known"},
            {"word": "book", "pos": "VERB", "status": "unknown"},
        ]
    )
    assert store.words() == {("book", "NOUN"): "known", ("book", "VERB"): "unknown"}
    with pytest.raises(ValueError):
        store.save_words(
            [
                {"word": "book", "pos": "VERB", "status": "known"},
                {"word": "two words", "pos": "NOUN", "status": "known"},
            ]
        )
    assert store.words()[("book", "VERB")] == "unknown"
    exported = store.export_csv()
    other = LearningStore(tmp_path / "other.sqlite3")
    assert other.import_csv(exported) == 2
    assert other.words() == store.words()
    other.save_words([{"word": "book", "pos": "NOUN", "status": "unmarked"}])
    assert ("book", "NOUN") not in LearningStore(other.path).words()


@pytest.mark.parametrize(
    "content",
    [
        b"\xff",
        b"word,status\nbook,known\n",
        b"word,pos,status\nbook,NOUN,nope\n",
        b"word,pos,status\nbook,NOUN,known\nBOOK,NOUN,fuzzy\n",
    ],
)
def test_invalid_vocabulary_import_changes_nothing(tmp_path, content):
    store = LearningStore(tmp_path / "learning.sqlite3")
    with pytest.raises(ValueError):
        store.import_csv(content)
    assert not store.words()


def test_reading_tracker_splits_at_sentence_boundaries_and_isolation():
    document = Document("book.txt", [])
    tracker = ReadingTracker(document, words_per_unit=3)
    sentence = "one two three four."
    items = [item(word, sentence=sentence) for word in ("one", "two", "three", "four")]
    items += [item("five", sentence="five six."), item("six", sentence="five six.")]
    tagged = list(tracker.occurrences(items))
    assert len(tracker.units) == 2
    assert len({value.unit_id for value in tagged[:4]}) == 1
    assert tagged[4].unit_id != tagged[0].unit_id
    assert [unit["raw_occurrences"] for unit in tracker.units] == [4, 2]
    tracker = ReadingTracker(document)
    list(tracker.occurrences([item("one", source="a.txt"), item("two", source="b.txt")]))
    assert len(tracker.units) == 2
    assert tracker.units[0]["id"] != tracker.units[1]["id"]


def test_real_epub_units_follow_spine_and_keep_titles(analyzer):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>',
        )
        archive.writestr(
            "OPS/book.opf",
            '<package><manifest><item id="a" href="a.xhtml"/><item id="b" href="b.xhtml"/></manifest><spine><itemref idref="b"/><itemref idref="a"/></spine></package>',
        )
        archive.writestr(
            "OPS/a.xhtml", "<html><body><h1>Later</h1><p>A mechanism appears.</p></body></html>"
        )
        archive.writestr(
            "OPS/b.xhtml", "<html><body><h1>Earlier</h1><p>We investigate.</p></body></html>"
        )
    document = parse_document("book.epub", stream.getvalue())
    tracker = ReadingTracker(document)
    list(tracker.occurrences(analyzer.occurrences(document)))
    assert [unit["label"] for unit in tracker.units] == ["Earlier", "Later"]
    assert [unit["section"][1] for unit in tracker.units] == ["OPS/b.xhtml", "OPS/a.xhtml"]


@pytest.mark.parametrize("suffix", ["srt", "vtt"])
def test_subtitle_windows_use_start_time_without_splitting_merged_sentences(analyzer, suffix):
    source = "1\n00:09:59,000 --> 00:10:01,000\nWe investigate\n\n2\n00:10:01,000 --> 00:10:03,000\nmechanisms.\n\n3\n00:20:01,000 --> 00:20:03,000\nA new sentence.\n"
    if suffix == "vtt":
        source = "WEBVTT\n\n" + source.replace(",", ".")
    document = parse_document(f"movie.{suffix}", source.encode())
    tracker = ReadingTracker(document)
    tagged = list(tracker.occurrences(analyzer.occurrences(document)))
    assert len(tracker.units) == 2
    assert tracker.units[0]["label"] == "00:00–00:10"
    assert tracker.units[1]["label"] == "00:20–00:30"
    assert len({item.unit_id for item in tagged if item.lemma in ("investigate", "mechanism")}) == 1


def test_real_text_splitting_preserves_all_occurrences(analyzer):
    document = parse_document("long.txt", ("We investigate mechanisms. " * 700).encode())
    tracker = ReadingTracker(document)
    tagged = list(tracker.occurrences(analyzer.occurrences(document)))
    assert len(tagged) == 2100
    assert len(tracker.units) == 2
    assert tracker.units[0]["raw_occurrences"] == 2001


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_recommendation_counts_ranking_known_states_and_coverage(lexicon, mode):
    result = sample_result(mode, lexicon)
    units = result.metadata["reading"]["units"][:2]
    reference = import_coca("r.csv", b"rank,word\n6000,mechanism\n2000,investigate\n22000,rare\n")
    plan = build_plan(
        result, result.entries, units, {("investigate", "VERB"): "known"}, reference=reference
    )
    assert [r.entry.lemma for r in plan.recommendations] == ["mechanism", "rare", "unlisted"]
    assert plan.ordinary_occurrences == 7
    assert plan.known_occurrences == 1
    assert plan.selected_occurrences == 6
    assert plan.recommendations[0].unit_count == 2
    assert plan.recommendations[0].book_count == 4
    assert "3 次" in plan.recommendations[0].reason
    general = build_plan(result, result.entries, units, {}, goal="general", reference=reference)
    assert [r.entry.lemma for r in general.recommendations] == [
        "investigate",
        "mechanism",
        "rare",
        "unlisted",
    ]
    budget = build_plan(result, result.entries, units, {}, budget=1, reference=reference)
    assert budget.candidate_count == 4
    assert len(budget.recommendations) == 1
    assert budget.selected_occurrences == 3


def test_cefr_levels_merge_to_one_budget_slot_and_pos_stays_distinct():
    result = sample_result()
    units = result.metadata["reading"]["units"][:1]
    original = result.entries[0]
    # Two disjoint model groups for the same lemma/POS, each with one occurrence.
    stats = {units[0]["id"]: UnitStats(1, ["mechanism"], [], "book.txt")}
    entries = [
        replace(original, lemma="mechanism", level="B1", count=1, unit_stats=stats),
        replace(original, lemma="mechanism", level="C1", count=1, unit_stats=stats),
    ]
    result = replace(result, entries=entries, metadata={**result.metadata, "mode": "cefr"})
    reference = import_coca("r.csv", b"rank,word\n5001,mechanism\n")
    plan = build_plan(result, entries, units, {}, reference=reference)
    assert len(plan.recommendations) == 1
    assert plan.analysis.entries[0].count == 2
    assert plan.analysis.entries[0].level == "C1"


@pytest.mark.parametrize("reveal", [False, True])
def test_preparation_exports_never_contain_later_examples_or_audit(reveal):
    result = sample_result()
    units = result.metadata["reading"]["units"][:2]
    # Even hostile global metadata/warnings must not be copied into this export.
    result.warnings.append("FUTURE_SECRET")
    result.metadata["review"] = {"note": "FUTURE_SECRET"}
    result.metadata["parse_errors"] = ["FUTURE_SECRET"]
    plan = build_plan(result, result.entries, units, {}, read_position=0, reveal_examples=reveal)
    assert plan.analysis.excluded_entries == []
    assert plan.analysis.review_entries == []
    assert all(not entry.unit_stats for entry in plan.analysis.entries)
    if not reveal:
        assert all(not entry.examples for entry in plan.analysis.entries)
    else:
        assert any(entry.examples for entry in plan.analysis.entries)
    assert b"FUTURE_SECRET" not in json_bytes(plan.analysis)
    assert b"FUTURE_SECRET" not in csv_bytes(plan.analysis.entries, mode=plan.analysis.mode)
    assert b"FUTURE_SECRET" not in txt_bytes(plan.analysis.entries)
    workbook = load_workbook(io.BytesIO(xlsx_bytes(plan.analysis)))
    assert all(
        "FUTURE_SECRET" not in str(cell.value)
        for sheet in workbook
        for row in sheet
        for cell in row
    )


def test_progress_survives_rename_but_not_content_or_partition_changes(tmp_path):
    result = sample_result()
    units = result.metadata["reading"]["units"]
    store = LearningStore(tmp_path / "learning.sqlite3")
    assert store.progress(units) == 0
    store.save_progress(units, 2)
    renamed = [
        {**unit, "source_file": "renamed.txt", "id": f"new-{i}"} for i, unit in enumerate(units)
    ]
    assert partition_fingerprint(renamed) == partition_fingerprint(units)
    assert LearningStore(store.path).progress(renamed) == 2
    assert store.progress([{**unit, "book_id": "changed"} for unit in units]) == 0
    assert (
        store.progress([{**unit, "raw_occurrences": unit["raw_occurrences"] + 1} for unit in units])
        == 0
    )
    with pytest.raises(ValueError):
        store.save_progress(units, 99)


def test_late_unit_examples_exist_beyond_global_three_example_limit():
    items = [item("mechanism", str(index)) for index in range(5)]
    result = analyze_frequency(
        Document("book.txt", []),
        ReplayAnalyzer("v1", items),
        import_coca("r.csv", b"rank,word\n5001,mechanism\n"),
    )
    assert len(result.entries[0].examples) == 3
    units = result.metadata["reading"]["units"][4:]
    plan = build_plan(result, result.entries, units, {}, reveal_examples=True)
    assert len(plan.analysis.entries[0].examples) == 1
    assert plan.analysis.entries[0].examples[0]["location"] == "4"


def test_manual_correction_metadata_and_cleaning_are_preserved(dictionary, tmp_path, lexicon):
    from word_difficulty.review import import_review_csv

    document = Document("book.txt", [])
    items = [item("mechanisms", lemma="badlemma"), item("Lumos")]
    store = ReviewStore(tmp_path / "review.sqlite3")
    review = ReviewRun(dictionary, store, "v1")
    first = analyze(
        document,
        ReplayAnalyzer("v1", items),
        lexicon,
        cleanup=CleanupConfig("harry-potter"),
        review=review,
    )
    case = next(entry for entry in first.review_entries if "mechanisms" in entry.forms)
    import_review_csv(
        f"id,decision,corrected_lemma,corrected_pos\n{case.id},correct,mechanism,NOUN\n".encode(),
        store,
    )
    second = analyze(
        document,
        ReplayAnalyzer("v1", items),
        lexicon,
        cleanup=CleanupConfig("harry-potter"),
        review=ReviewRun(dictionary, store, "v1"),
    )
    assert second.summary["excluded_occurrences"] == 1
    assert second.metadata["reading"]["units"][0]["raw_occurrences"] == 2
    plan = build_plan(
        second,
        second.entries,
        second.metadata["reading"]["units"],
        {("mechanism", "NOUN"): "known"},
    )
    assert not plan.recommendations
    assert plan.known_occurrences == plan.ordinary_occurrences == 1


def test_same_filenames_and_duplicate_sources_keep_unit_statistics_separate(analyzer):
    documents = [parse_document("book.txt", b"We investigate mechanisms.") for _ in range(2)]
    combined = combine_documents(documents)
    result = analyze_frequency(
        combined, analyzer, import_coca("r.csv", b"rank,word\n5001,mechanism\n")
    )
    units = result.metadata["reading"]["units"]
    assert len(units) == 2
    assert units[0]["id"] != units[1]["id"]
    assert units[0]["book_id"] == units[1]["book_id"]
    plan = build_plan(result, result.entries, units[:1], {})
    assert all(sum(entry.file_counts.values()) == entry.count for entry in plan.analysis.entries)
    with pytest.raises(ValueError):
        build_plan(result, result.entries, units, {})
