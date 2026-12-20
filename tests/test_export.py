import csv
import io
import json
import sqlite3

import pytest
from openpyxl import load_workbook

from word_difficulty.export import (
    COLUMNS,
    FREQUENCY_COLUMNS,
    csv_bytes,
    json_bytes,
    review_csv_bytes,
    rows,
    txt_bytes,
    xlsx_bytes,
)
from word_difficulty.models import Analysis, Entry


def sample():
    entries = [
        Entry(
            "investigate",
            "VERB",
            "B1",
            False,
            3,
            ["investigated"],
            [{"sentence": "=unsafe()", "location": "正文 · 段落 1"}],
            ["wordlist"],
        ),
        Entry("unknownword", "NOUN", None, False, 1, ["unknownword"], [], ["uncertain"]),
    ]
    return Analysis("sample.txt", entries, {"occurrences": 4}, [], {})


def test_csv_has_bom_and_preserves_unknown_and_counts():
    result = sample()
    data = csv_bytes(result.entries)
    assert data.startswith(b"\xef\xbb\xbf")
    table = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    assert table[0]["频次"] == "3"
    assert table[0]["例句"] == "'=unsafe()"
    assert table[0]["最低模型概率"] == ""
    assert table[1]["CEFR"] == "待确认"


def test_xlsx_groups_and_filtered_export_scope():
    result = sample()
    workbook = load_workbook(io.BytesIO(xlsx_bytes(result, result.entries[:1])))
    assert workbook["B1"].max_row == 2
    assert workbook["待确认"].max_row == 1
    assert workbook["B1"]["G2"].data_type != "f"
    assert workbook["B1"]["F2"].value == 3
    assert workbook["B1"].freeze_panes == "A2"


def test_json_distinguishes_complete_and_filtered_results():
    result = sample()
    full = json.loads(json_bytes(result))
    filtered = json.loads(json_bytes(result, result.entries[:1]))
    assert full["export_scope"] == "complete"
    assert len(full["entries"]) == 2
    assert filtered["export_scope"] == "filtered"
    assert len(filtered["entries"]) == 1


def test_txt_one_lemma_per_line_deduplicates_pos_and_levels_in_order():
    entries = [
        Entry("address", "NOUN", "A1", False, forms=["addresses"]),
        Entry("investigate", "VERB", "B1", False, forms=["investigated"]),
        Entry("address", "VERB", "B1", False),
        Entry("investigate", "VERB", "B2", False),
    ]
    assert txt_bytes(entries) == b"address\ninvestigate\n"
    assert txt_bytes(entries[1:2]) == b"investigate\n"


def test_txt_empty_export_is_empty_file():
    assert txt_bytes([]) == b""


def test_multi_file_provenance_is_in_csv_excel_and_json():
    result = sample()
    result.entries[0].file_counts = {"book.txt": 2, "movie.srt": 1}
    table = list(csv.DictReader(io.StringIO(csv_bytes(result.entries).decode("utf-8-sig"))))
    assert table[0]["来源文件"] == "book.txt; movie.srt"
    assert table[0]["各文件频次"] == "book.txt: 2; movie.srt: 1"
    workbook = load_workbook(io.BytesIO(xlsx_bytes(result)))
    assert workbook["B1"]["M2"].value == "book.txt; movie.srt"
    assert workbook["B1"]["N2"].value == "book.txt: 2; movie.srt: 1"
    payload = json.loads(json_bytes(result))
    assert payload["entries"][0]["file_counts"] == {"book.txt": 2, "movie.srt": 1}
    assert txt_bytes(result.entries[:1]) == b"investigate\n"


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_xlsx_chinese_definitions_are_excel_only_and_cover_all_vocabulary_sheets(dictionary, mode):
    result = sample()
    result.metadata["mode"] = mode
    if mode == "frequency":
        result.metadata["frequency"] = {"source": "wordfreq", "label": "test"}
        result.entries[0].frequency_rank = 5001
        result.entries[0].frequency_band = "6K"
        result.entries[0].frequency_source = "wordfreq"
    result.entries.append(Entry("omen", "PROPN", None, True, 1, ["Omen"], [], ["proper"]))
    before = (
        csv_bytes(result.entries, mode=mode),
        txt_bytes(result.entries),
        json_bytes(result),
        review_csv_bytes(result.review_entries),
        rows(result.entries, mode),
    )
    workbook = load_workbook(io.BytesIO(xlsx_bytes(result, dictionary=dictionary)))
    sheet = workbook["6K" if mode == "frequency" else "B1"]
    original_columns = FREQUENCY_COLUMNS if mode == "frequency" else COLUMNS
    assert [cell.value for cell in sheet[1]] == [
        original_columns[0],
        "中文释义",
        *original_columns[1:],
    ]
    assert sheet["B2"].value == "调查"
    assert sheet["B2"].alignment.wrap_text
    assert sheet.column_dimensions["B"].width == 60
    assert workbook["专有名词"]["B2"].value == "预兆"
    assert workbook["未收录" if mode == "frequency" else "待确认"]["B2"].value is None
    for other_sheet in workbook.worksheets[1:]:
        assert other_sheet["B1"].value == "中文释义"
    assert before == (
        csv_bytes(result.entries, mode=mode),
        txt_bytes(result.entries),
        json_bytes(result),
        review_csv_bytes(result.review_entries),
        rows(result.entries, mode),
    )
    summary = dict(workbook["摘要"].values)
    assert json.loads(summary["中文释义来源"])["sha256"] == dictionary.fingerprint


def test_xlsx_queries_selected_final_lemmas_once_and_preserves_multiple_definitions(
    dictionary, monkeypatch
):
    result = sample()
    result.entries[0] = Entry("mechanism", "NOUN", "B2", False, 1, ["mechanisms"])
    queries = []
    lookup = dictionary.lookup_many

    def record_lookup(words):
        queries.append(set(words))
        records = lookup(words)
        records["mechanism"]["translation"] = "机械装置\n机制"
        return records

    monkeypatch.setattr(dictionary, "lookup_many", record_lookup)
    workbook = load_workbook(
        io.BytesIO(xlsx_bytes(result, result.entries[:1], dictionary=dictionary))
    )
    assert queries == [{"mechanism"}]
    assert workbook["B2"]["B2"].value == "机械装置\n机制"
    assert workbook["待确认"].max_row == 1


@pytest.mark.parametrize("state", ["missing", "corrupt", "query_error"])
def test_xlsx_unavailable_dictionary_leaves_blank_and_explains_in_summary(
    tmp_path, monkeypatch, dictionary, state
):
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path / "isolated"))
    supplied_dictionary = None
    if state == "corrupt":
        path = tmp_path / "isolated" / "dictionary" / "ecdict.sqlite3"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"not a database")
    elif state == "query_error":

        def fail_lookup(words):
            raise sqlite3.DatabaseError("unreadable index")

        monkeypatch.setattr(dictionary, "lookup_many", fail_lookup)
        supplied_dictionary = dictionary
    workbook = load_workbook(io.BytesIO(xlsx_bytes(sample(), dictionary=supplied_dictionary)))
    assert workbook["B1"]["B2"].value is None
    assert "中文释义留空" in dict(workbook["摘要"].values)["中文释义来源"]


def test_xlsx_uses_installed_dictionary_without_enabling_review_and_escapes_definitions(
    dictionary, tmp_path, monkeypatch
):
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path))
    workbook = load_workbook(io.BytesIO(xlsx_bytes(sample())))
    assert workbook["B1"]["B2"].value == "调查"
    assert "词典核对" not in workbook.sheetnames
    lookup = dictionary.lookup_many

    def unsafe_definition(words):
        records = lookup(words)
        records["investigate"]["translation"] = "=unsafe()"
        return records

    monkeypatch.setattr(dictionary, "lookup_many", unsafe_definition)
    workbook = load_workbook(io.BytesIO(xlsx_bytes(sample(), dictionary=dictionary)))
    assert workbook["B1"]["B2"].value == "'=unsafe()"
    assert workbook["B1"]["B2"].data_type != "f"
