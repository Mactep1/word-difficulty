"""Local personal vocabulary and a pure, scope-limited reading planner."""

import csv
import io
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from .cleanup import normalize_surface
from .models import LEVELS, Analysis, Entry
from .reading import partition_fingerprint

STATUSES = {"unmarked": "未标记", "known": "认识", "fuzzy": "模糊", "unknown": "不认识"}
POSITIONS = (
    "NOUN",
    "VERB",
    "ADJ",
    "ADV",
    "ADP",
    "PRON",
    "DET",
    "NUM",
    "INTJ",
    "PART",
    "CCONJ",
    "SCONJ",
    "PROPN",
    "X",
    "SYM",
)


def validate_word(record: dict) -> dict:
    word = normalize_surface(record.get("word") or "")
    pos = (record.get("pos") or "").strip().upper()
    pos = "VERB" if pos == "AUX" else pos
    status = (record.get("status") or "").strip()
    if not re.fullmatch(r"[a-z]+(?:'[a-z]+)*", word):
        raise ValueError("word 需要填写英文原型词，每行一个词条。")
    if pos not in POSITIONS:
        raise ValueError("pos 需要填写词性，例如 NOUN、VERB 或 ADJ。")
    if status not in STATUSES:
        raise ValueError("status 需要是 unmarked、known、fuzzy 或 unknown。")
    return {"word": word, "pos": pos, "status": status}


class LearningStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS vocabulary (word TEXT, pos TEXT, status TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(word,pos))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS progress (book_id TEXT, partition TEXT, position INTEGER NOT NULL, PRIMARY KEY(book_id,partition))"
            )

    def _connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def words(self) -> dict[tuple[str, str], str]:
        with closing(self._connect()) as connection:
            return {
                (word, pos): status
                for word, pos, status in connection.execute(
                    "SELECT word,pos,status FROM vocabulary ORDER BY word,pos"
                )
            }

    def save_words(self, records: list[dict]):
        records = [validate_word(record) for record in records]
        if len({(r["word"], r["pos"]) for r in records}) != len(records):
            raise ValueError("个人词库存在重复的 word 和 pos，请每个词条保留一行。")
        with closing(self._connect()) as connection, connection:
            for record in records:
                if record["status"] == "unmarked":
                    connection.execute(
                        "DELETE FROM vocabulary WHERE word=? AND pos=?",
                        (record["word"], record["pos"]),
                    )
                else:
                    connection.execute(
                        "INSERT OR REPLACE INTO vocabulary(word,pos,status) VALUES (?,?,?)",
                        (record["word"], record["pos"], record["status"]),
                    )

    def import_csv(self, content: bytes) -> int:
        try:
            reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
            if not {"word", "pos", "status"} <= set(reader.fieldnames or []):
                raise ValueError("个人词库需要 word、pos、status 列。")
            records = [row for row in reader if any(row.values())]
            self.save_words(records)
            return len(records)
        except (UnicodeError, csv.Error) as exc:
            raise ValueError("个人词库需要 UTF-8 编码的 CSV。") from exc

    def export_csv(self) -> bytes:
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["word", "pos", "status"])
        writer.writerows((word, pos, status) for (word, pos), status in self.words().items())
        return stream.getvalue().encode("utf-8-sig")

    def progress(self, units: list[dict]) -> int:
        if not units:
            return 0
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT position FROM progress WHERE book_id=? AND partition=?",
                (units[0]["book_id"], partition_fingerprint(units)),
            ).fetchone()
        return min(row[0], len(units)) if row else 0

    def save_progress(self, units: list[dict], position: int):
        if not units or position not in range(len(units) + 1):
            raise ValueError("请选择有效的阅读进度。")
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT OR REPLACE INTO progress VALUES (?,?,?)",
                (units[0]["book_id"], partition_fingerprint(units), position),
            )


@dataclass
class Recommendation:
    entry: Entry
    status: str
    unit_count: int
    book_count: int
    rank: int | None
    reason: str


@dataclass
class ReadingPlan:
    analysis: Analysis
    recommendations: list[Recommendation]
    ordinary_occurrences: int
    known_occurrences: int
    selected_occurrences: int
    candidate_count: int
    rank_source: str


def build_plan(
    analysis: Analysis,
    candidates: list[Entry],
    units: list[dict],
    states: dict,
    *,
    read_position: int = 0,
    hide_known: bool = True,
    reveal_examples: bool = False,
    goal: str = "book",
    budget: int = 20,
    reference=None,
) -> ReadingPlan:
    if not units or not 1 <= budget <= 1000 or goal not in ("book", "general"):
        raise ValueError("请选择有效的预习范围、目标和数量。")
    reading = analysis.metadata.get("reading", {})
    all_units = reading.get("units", [])
    known_units = {unit["id"]: unit for unit in all_units}
    source = units[0]["source_file"]
    if any(unit.get("source_file") != source or unit["id"] not in known_units for unit in units):
        raise ValueError("预习范围必须属于同一份文件。")
    units = [known_units[unit["id"]] for unit in units]
    if len({unit["id"] for unit in units}) != len(units) or [
        unit["index"] for unit in units
    ] != list(range(units[0]["index"], units[-1]["index"] + 1)):
        raise ValueError("请选择连续且不重复的阅读单元。")
    selected_ids = {unit["id"] for unit in units}
    # Only selected units may supply examples. Reading progress controls whether
    # their examples are visible, never granting access to later units.
    visible_ids = {
        unit["id"] for unit in units if reveal_examples or unit["index"] <= read_position
    }
    ordinary = sum(
        stat.count
        for entry in analysis.entries
        if not entry.proper
        for key, stat in entry.unit_stats.items()
        if key in selected_ids
    )
    known = sum(
        stat.count
        for entry in analysis.entries
        if not entry.proper and states.get((normalize_surface(entry.lemma), entry.pos)) == "known"
        for key, stat in entry.unit_stats.items()
        if key in selected_ids
    )
    scope_entries = []
    for entry in candidates:
        if entry.proper:
            continue
        status = states.get((normalize_surface(entry.lemma), entry.pos), "unmarked")
        if hide_known and status == "known":
            continue
        stats = {key: value for key, value in entry.unit_stats.items() if key in selected_ids}
        count = sum(stat.count for stat in stats.values())
        if not count:
            continue
        forms = list(dict.fromkeys(form for stat in stats.values() for form in stat.forms))
        examples = []
        for unit in units:
            if unit["id"] in visible_ids and unit["id"] in stats:
                for example in stats[unit["id"]].examples:
                    if example not in examples and len(examples) < 3:
                        examples.append(example.copy())
        # Unit-local examples/forms are deliberately not retained on the cloned
        # entry: asdict() must not reveal hidden content in JSON exports.
        scoped = replace(
            entry,
            count=count,
            forms=forms,
            examples=examples,
            file_counts={source: count},
            unit_stats={},
            confidence=None,
        )
        scope_entries.append((scoped, set(stats), status))
    grouped = {}
    book_counts = {}
    for entry in analysis.entries:
        key = (normalize_surface(entry.lemma), entry.pos)
        book_counts[key] = book_counts.get(key, 0) + entry.file_counts.get(source, 0)
    for entry, ids, status in scope_entries:
        key = (normalize_surface(entry.lemma), entry.pos)
        if key not in grouped:
            grouped[key] = [entry, ids, status]
        else:
            previous, previous_ids, _ = grouped[key]
            levels = [value for value in (previous.level, entry.level) if value in LEVELS]
            grouped[key][0] = replace(
                previous,
                count=previous.count + entry.count,
                level=max(levels, key=LEVELS.index) if levels else None,
                forms=list(dict.fromkeys(previous.forms + entry.forms)),
                examples=(
                    previous.examples
                    + [example for example in entry.examples if example not in previous.examples]
                )[:3],
                file_counts={source: previous.count + entry.count},
                sources=list(dict.fromkeys(previous.sources + entry.sources)),
                reasons=list(dict.fromkeys(previous.reasons + entry.reasons)),
            )
            previous_ids.update(ids)
    recommendations = []
    rank_source = (
        analysis.metadata.get("frequency", {}).get("label", "所选语料库")
        if analysis.mode == "frequency"
        else "wordfreq 通用词频近似排名"
    )
    if analysis.mode == "cefr" and reference is None:
        from .frequency import load_wordfreq

        reference = load_wordfreq()
    for key, (entry, ids, status) in grouped.items():
        rank = (
            entry.frequency_rank
            if analysis.mode == "frequency"
            else reference.lookup(entry.lemma, entry.pos)
        )
        detail = (
            f"当前范围 {entry.count} 次，分布于 {len(ids)} 个阅读单元；本文件共 {book_counts[key]} 次；"
            + (f"语料排名 {rank:,}" if rank is not None else "语料排名未知")
        )
        recommendations.append(
            Recommendation(entry, status, len(ids), book_counts[key], rank, detail)
        )
    if goal == "book":
        recommendations.sort(
            key=lambda r: (
                -r.entry.count,
                -r.unit_count,
                r.rank if r.rank is not None else float("inf"),
                r.entry.lemma,
                r.entry.pos,
            )
        )
    else:
        recommendations.sort(
            key=lambda r: (
                r.rank if r.rank is not None else float("inf"),
                -r.entry.count,
                -r.unit_count,
                r.entry.lemma,
                r.entry.pos,
            )
        )
    candidate_count = len(recommendations)
    recommendations = recommendations[:budget]
    entries = [r.entry for r in recommendations]
    selected_count = sum(r.entry.count for r in recommendations if r.status != "known")
    # Build a fresh result, not a shallowly filtered full-book export. No global
    # metadata, warnings, review evidence or exclusion examples can cross scopes.
    metadata = {
        key: analysis.metadata[key]
        for key in ("mode", "app_version", "nlp", "frequency")
        if key in analysis.metadata
    }
    metadata.update(
        {
            "mode": analysis.mode,
            "source_files": [source],
            "learning": {
                "goal": goal,
                "budget": budget,
                "hide_known": hide_known,
                "examples_revealed": reveal_examples,
                "range": [{"index": unit["index"], "label": unit["label"]} for unit in units],
                "ordinary_occurrences": ordinary,
                "known_occurrences": known,
                "selected_occurrences": selected_count,
                "rank_source": rank_source,
            },
        }
    )
    summary = {
        "file_count": 1,
        "occurrences": sum(unit["raw_occurrences"] for unit in units),
        "vocabulary_entries": len(entries),
        "exported_occurrences": sum(entry.count for entry in entries),
    }
    scoped_analysis = Analysis(
        f"{Path(source).stem}.预习_{units[0]['index']}-{units[-1]['index']}",
        entries,
        summary,
        ["仅包含所选预习范围与推荐清单；例句遵循显示设置。完整审计请查看全文词表。"],
        metadata,
    )
    return ReadingPlan(
        scoped_analysis,
        recommendations,
        ordinary,
        known,
        selected_count,
        candidate_count,
        rank_source,
    )
