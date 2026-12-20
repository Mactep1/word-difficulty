import csv
import io
import json

import pytest
from openpyxl import Workbook, load_workbook

from word_difficulty.export import csv_bytes, json_bytes, txt_bytes, xlsx_bytes
from word_difficulty.frequency import import_coca, load_wordfreq, save_coca
from word_difficulty.models import Analysis, Document, Entry, Occurrence, frequency_band
from word_difficulty.pipeline import analyze_frequency


@pytest.mark.parametrize(
    ("rank", "band"),
    [
        (None, None),
        (1, "1K"),
        (1000, "1K"),
        (1001, "2K"),
        (5000, "5K"),
        (5001, "6K"),
        (20000, "20K"),
        (20001, "20K+"),
    ],
)
def test_band_boundaries(rank, band):
    assert frequency_band(rank) == band


def test_wordfreq_ranks_preserve_upstream_order():
    from wordfreq import iter_wordlist

    index = load_wordfreq()
    for rank, word in enumerate(iter_wordlist("en", wordlist="large"), 1):
        if rank > 20001:
            break
        assert index.lookup(word, "NOUN") == rank
    assert index.lookup("the", "DET") < index.lookup("hypothesis", "NOUN")
    assert index.lookup("xyzznonexistentwordqq", "NOUN") is None
    assert index.metadata["version"] == "3.1.1"
    assert load_wordfreq() is index


def test_coca_official_style_preamble_pos_and_sparse_original_ranks(tmp_path):
    data = (
        "Official format example (synthetic data)\n\n"
        "rank\tlemma\tPoS\tfreq\n"
        "1000\tAddress\tn\t100\n1001\taddress\tv\t90\n"
        "20001\tRARE\tj\t1\n5001\tlemma’s\t\t4\n"
    ).encode()
    index = import_coca("sample.txt", data)
    assert index.lookup("ADDRESS", "NOUN") == 1000
    assert index.lookup("address", "VERB") == 1001
    assert index.lookup("address", "ADJ") is None
    assert index.lookup("rare", "ADJ") == 20001
    assert index.lookup("lemma's", "VERB") == 5001
    assert index.lookup("the", "DET") is None  # No fallback to wordfreq.
    assert index.metadata["entry_count"] == 4
    assert index.metadata["maximum_rank"] == 20001
    path = save_coca(index, tmp_path)
    assert path.parent == tmp_path / "frequency"
    assert json.loads(path.read_text(encoding="utf-8"))["metadata"] == index.metadata
    assert save_coca(index, tmp_path) == path
    assert import_coca("sample.txt", data.replace(b"1000", b"999")).fingerprint != index.fingerprint


def test_coca_xlsx_and_universal_pos():
    workbook = Workbook()
    workbook.active.append(["Description"])
    workbook.active.append(["Rank", "word", "pos"])
    for row in [(1, "and", "CCONJ"), (2, "be", "AUX"), (3, "of", "ADP")]:
        workbook.active.append(row)
    stream = io.BytesIO()
    workbook.save(stream)
    index = import_coca("sample.xlsx", stream.getvalue())
    assert index.lookup("and", "SCONJ") == 1
    assert index.lookup("be", "AUX") == 2
    assert index.lookup("of", "ADP") == 3


@pytest.mark.parametrize(
    "data",
    [
        b"rank,word\n0,test\n",
        b"rank,word\n-1,test\n",
        b"rank,word\n1.5,test\n",
        b"rank,word\nNaN,test\n",
        b"rank,word\n1,\n",
        b"rank,word\n",
        b"rank,word,pos\n1,test,unsupported\n",
        b"rank,word\n1,test\n2,TEST\n",
        b"rank,rank,word\n1,2,test\n",
        b"word,count\ntest,10\n",
        b"",
        b"not an xlsx",
    ],
)
def test_invalid_coca_rejected(data):
    with pytest.raises(ValueError):
        import_coca("sample.csv", data)


def test_invalid_workbook_rejected():
    with pytest.raises(ValueError, match="读取失败"):
        import_coca("broken.xlsx", b"broken")


class Analyzer:
    version = "synthetic"

    def __init__(self, repeats=1):
        self.repeats = repeats

    def occurrences(self, document):
        for _ in range(self.repeats):
            for lemma, pos, proper in [
                ("common", "ADJ", False),
                ("rare", "ADJ", False),
                ("unknownword", "NOUN", False),
                ("Harry", "PROPN", True),
            ]:
                yield Occurrence(
                    lemma, lemma, pos, "=example()", 0, 4, "book:1", proper, "book.txt"
                )


def sample_analysis(repeats=1):
    index = import_coca("sample.csv", b"rank,lemma\n5000,common\n20001,rare\n")
    return analyze_frequency(Document("book.txt", []), Analyzer(repeats), index)


def test_corpus_rank_is_independent_of_document_count_and_filters():
    result = sample_analysis()
    repeated = sample_analysis(7)
    assert [(e.lemma, e.frequency_rank, e.frequency_band) for e in result.entries] == [
        (e.lemma, e.frequency_rank, e.frequency_band) for e in repeated.entries
    ]
    assert {e.count for e in repeated.entries} == {7}
    assert repeated.entries[0].file_counts == {"book.txt": 7}
    assert result.summary["ranked_entries"] == 2
    assert result.summary["unlisted_entries"] == 1
    assert result.summary["proper_entries"] == 1
    assert {e.lemma for e in result.filtered_frequency()} == {"rare", "unknownword"}
    assert [e.lemma for e in result.filtered_frequency(include_unlisted=False)] == ["rare"]
    assert {e.lemma for e in result.filtered_frequency(include_proper=True)} == {
        "rare",
        "unknownword",
        "Harry",
    }
    assert [e.lemma for e in result.filtered_frequency(0, False, bands=["5K"])] == ["common"]
    assert [e.lemma for e in result.filtered_frequency(bands=[])] == ["unknownword"]
    assert [e.lemma for e in result.filtered_frequency(query="RARE")] == ["rare"]


def test_frequency_exports_keep_schema_ranks_and_unknown_separate():
    result = sample_analysis(3)
    table = list(
        csv.DictReader(io.StringIO(csv_bytes(result.entries, mode="frequency").decode("utf-8-sig")))
    )
    assert table[0]["语料排名"] == "5000"
    assert table[0]["文中次数"] == "3"
    assert "CEFR" not in table[0]
    assert table[0]["例句"] == "'=example()"
    assert table[1]["词频分档"] == "20K+"
    assert next(row for row in table if row["单词"] == "unknownword")["语料排名"] == ""
    workbook = load_workbook(io.BytesIO(xlsx_bytes(result)))
    for sheet in ["5K", "20K+", "未收录", "专有名词"]:
        assert workbook[sheet].max_row == 2
    assert workbook["5K"]["F2"].value == 5000
    assert workbook["5K"]["I2"].data_type != "f"
    filtered = result.filtered_frequency(include_unlisted=False)
    assert txt_bytes(filtered) == b"rare\n"
    payload = json.loads(json_bytes(result, filtered))
    assert payload["metadata"]["mode"] == "frequency"
    assert payload["metadata"]["frequency"]["source"] == "coca"
    assert payload["entries"][0]["frequency_rank"] == 20001


def test_old_cefr_data_defaults_are_compatible():
    entry = Entry(**{"lemma": "word", "pos": "NOUN", "level": "B1", "proper": False})
    result = Analysis("old.txt", [entry], {}, [], {})
    assert result.mode == "cefr"
    assert result.filtered() == [entry]
    assert entry.frequency_rank is None
