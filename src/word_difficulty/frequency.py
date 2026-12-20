"""General-corpus ranks, independent of counts in the uploaded text or CEFR."""

import csv
import hashlib
import io
import json
import math
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

from .lexicon import normalize_pos
from .parsers import decode_text

COCA_POS = {
    "n": "NOUN",
    "v": "VERB",
    "j": "ADJ",
    "r": "ADV",
    "i": "ADP",
    "p": "PRON",
    "a": "DET",
    "d": "DET",
    "c": "CONJ",
    "m": "NUM",
    "u": "INTJ",
    "t": "PART",
    "x": "PART",
    "e": "PRON",
    "g": "PART",
}


def normalize_word(word: str) -> str:
    return word.strip().casefold().replace("’", "'")


class FrequencyIndex:
    def __init__(self, source: str, ranks: dict[tuple[str, str | None], int], metadata: dict):
        if not ranks:
            raise ValueError("词频表没有有效词条。")
        self.source = source
        self.ranks = ranks
        self.metadata = {
            **metadata,
            "source": source,
            "entry_count": len(ranks),
            "maximum_rank": max(ranks.values()),
        }
        self.fingerprint = self.metadata["fingerprint"]

    def lookup(self, lemma: str, pos: str) -> int | None:
        word = normalize_word(lemma)
        pos = "CONJ" if pos in ("CCONJ", "SCONJ") else "VERB" if pos == "AUX" else pos
        return self.ranks.get((word, pos), self.ranks.get((word, None)))


@lru_cache(maxsize=1)
def load_wordfreq() -> FrequencyIndex:
    from wordfreq import iter_wordlist

    ranks = {}
    for rank, word in enumerate(iter_wordlist("en", wordlist="large"), 1):
        # Preserve published order and ranks, including its frequency ties.
        ranks.setdefault((normalize_word(word), None), rank)
    release = version("wordfreq")
    return FrequencyIndex(
        "wordfreq",
        ranks,
        {
            "label": "wordfreq 通用词频近似排名",
            "version": release,
            "wordlist": "en/large",
            "ranking_rule": "iter_wordlist original ordinal v1",
            "fingerprint": f"wordfreq-{release}-en-large-ordinal-v1",
            "url": "https://github.com/rspeer/wordfreq",
            "attribution": "Robyn Speer; wordfreq data: CC BY-SA 4.0; see upstream NOTICE.md",
        },
    )


def _columns(row) -> dict[str, int] | None:
    names = [str(cell).strip().casefold() if cell is not None else "" for cell in row]
    if "rank" not in names or not ({"lemma", "word"} & set(names)):
        return None
    for name in ("rank", "lemma", "word", "pos"):
        if names.count(name) > 1:
            raise ValueError(f"词频表列名重复：{name}")
    columns = {
        "rank": names.index("rank"),
        "word": names.index("lemma") if "lemma" in names else names.index("word"),
    }
    if "pos" in names:
        columns["pos"] = names.index("pos")
    return columns


def _positive_rank(value, row_number: int) -> int:
    if isinstance(value, bool):
        raise ValueError(f"第 {row_number} 行：rank 必须为正整数。")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"第 {row_number} 行：rank 必须为正整数。")
        value = int(value)
    try:
        rank = int(str(value).strip())
    except (ValueError, TypeError) as exc:
        raise ValueError(f"第 {row_number} 行：rank 必须为正整数。") from exc
    if rank < 1:
        raise ValueError(f"第 {row_number} 行：rank 必须为正整数。")
    return rank


def _parse_rows(rows) -> dict[tuple[str, str | None], int]:
    columns = None
    ranks = {}
    for number, row in enumerate(rows, 1):
        if not row or all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        if columns is None:
            columns = _columns(row)
            continue

        def cell(name, columns=columns, row=row):
            index = columns.get(name)
            return row[index] if index is not None and index < len(row) else None

        rank = _positive_rank(cell("rank"), number)
        raw_word = cell("word")
        if not isinstance(raw_word, str) or not raw_word.strip():
            raise ValueError(f"第 {number} 行：word/lemma 不能为空，且必须为文本。")
        word = normalize_word(raw_word)
        raw_pos = str(cell("pos") or "").strip()
        pos = None
        if raw_pos:
            pos = COCA_POS.get(raw_pos.casefold(), normalize_pos(raw_pos))
            if raw_pos.upper() in ("CCONJ", "SCONJ"):
                pos = "CONJ"
            if raw_pos.upper() == "AUX":
                pos = "VERB"
            if pos == "UNKNOWN":
                raise ValueError(
                    f"第 {number} 行：无法识别词性 {raw_pos!r}。请使用 COCA 或通用词性标签。"
                )
        key = (word, pos)
        if key in ranks and ranks[key] != rank:
            raise ValueError(f"第 {number} 行：{word!r} 的相同词性存在冲突排名。")
        ranks[key] = rank
    if columns is None:
        raise ValueError("找不到词频表表头，需要 rank 和 word（或 lemma）列，可选 pos/PoS 列。")
    return ranks


def import_coca(name: str, content: bytes) -> FrequencyIndex:
    if not content:
        raise ValueError("词频表为空。")
    if len(content) > 100 * 1024 * 1024:
        raise ValueError("词频表超过 100 MB，请精简列后导入。")
    suffix = Path(name).suffix.casefold()
    try:
        if suffix == ".xlsx":
            from openpyxl import load_workbook

            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                ranks = _parse_rows(workbook.worksheets[0].iter_rows(values_only=True))
            finally:
                workbook.close()
        elif suffix in (".csv", ".tsv", ".txt"):
            text = decode_text(content)
            lines = text.splitlines()
            delimiter = None
            for line in lines:
                for candidate in ("\t", ","):
                    if _columns(next(csv.reader([line], delimiter=candidate))) is not None:
                        delimiter = candidate
                        break
                if delimiter is not None:
                    break
            if delimiter is None:
                raise ValueError("找不到 rank、word/lemma 表头，请使用逗号或制表符分隔。")
            ranks = _parse_rows(csv.reader(io.StringIO(text), delimiter=delimiter))
        else:
            raise ValueError("词频表支持 CSV、TSV、TXT 和 XLSX。")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"词频表读取失败：{exc}") from exc
    return FrequencyIndex(
        "coca",
        ranks,
        {
            "label": f"COCA（用户导入：{Path(name).name}）",
            "filename": Path(name).name,
            "fingerprint": hashlib.sha256(content).hexdigest(),
            "ranking_rule": "original supplied rank; no reranking",
            "pos_aware": any(pos is not None for _, pos in ranks),
        },
    )


def save_coca(index: FrequencyIndex, root: Path) -> Path:
    directory = root / "frequency"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{index.fingerprint}.json"
    if not path.exists():
        payload = {
            "metadata": index.metadata,
            "entries": [
                {"word": word, "pos": pos, "rank": rank}
                for (word, pos), rank in index.ranks.items()
            ],
        }
        temporary = path.with_suffix(".json.part")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    return path
