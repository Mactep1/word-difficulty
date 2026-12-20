"""Dictionary evidence and context-scoped human decisions. No model calls."""

import csv
import hashlib
import io
import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from .cleanup import CATEGORY_NAMES, CleanupConfig, normalize_surface
from .dictionary import DictionaryIndex
from .models import Occurrence, ReviewEntry

REVIEW_VERSION = "dictionary-review-v1"
DECISIONS = {"pending": "待核对", "keep": "保留", "exclude": "排除", "correct": "修正词形"}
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
)
SPECIAL_USAGE = re.compile(
    r"\b(?:dialect|non[- ]standard|colloquial|slang|fictional|harry\s+potter)\b|哈利[·波特]*|咒语|虚构|[\[（(](?:口|方|俚)[\]）)]|口语|方言|俚语",
    re.I,
)


def dictionary_links(surface: str, lemma: str, records: list[dict]) -> bool:
    for record in records:
        variants = {normalize_surface(record["word"])}
        for exchange in record.get("exchange", "").split("/"):
            if ":" in exchange:
                variants.update(
                    normalize_surface(word) for word in exchange.split(":", 1)[1].split(",")
                )
        if {surface, lemma} <= variants:
            return True
    return False


def validate_decision(payload: dict) -> dict:
    key = payload.get("id", "")
    action = payload.get("decision", "pending")
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("核对记录缺少有效 id；请使用软件导出的核对表。")
    if action not in DECISIONS:
        raise ValueError("decision 需要是 pending、keep、exclude 或 correct。")
    lemma = normalize_surface(payload.get("corrected_lemma") or "")
    pos = (payload.get("corrected_pos") or "").strip().upper()
    if action == "correct":
        if not re.fullmatch(r"[a-z]+(?:'[a-z]+)*", lemma):
            raise ValueError("修正词形需要填写一个完整英文原型词。")
        if pos not in POSITIONS:
            raise ValueError("修正词形需要选择有效词性。")
    else:
        lemma, pos = "", ""
    return {
        "id": key,
        "decision": action,
        "corrected_lemma": lemma,
        "corrected_pos": pos,
        "note": str(payload.get("note") or "").strip(),
    }


class ReviewStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        connection = self._connect()
        try:
            with connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS decisions (id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
                )
                connection.execute("CREATE TABLE IF NOT EXISTS revision (value INTEGER NOT NULL)")
                if connection.execute("SELECT value FROM revision").fetchone() is None:
                    connection.execute("INSERT INTO revision VALUES (0)")
        finally:
            connection.close()

    def _connect(self):
        return sqlite3.connect(self.path, timeout=30)

    @property
    def revision(self) -> int:
        connection = self._connect()
        try:
            return connection.execute("SELECT value FROM revision").fetchone()[0]
        finally:
            connection.close()

    def get_many(self, keys) -> dict[str, dict]:
        keys = list(keys)
        result = {}
        connection = self._connect()
        try:
            for start in range(0, len(keys), 500):
                batch = keys[start : start + 500]
                marks = ",".join("?" for _ in batch)
                result.update(
                    (key, json.loads(payload))
                    for key, payload in connection.execute(
                        f"SELECT id, payload FROM decisions WHERE id IN ({marks})", batch
                    )
                )
        finally:
            connection.close()
        return result

    def save_many(self, records: list[dict]) -> None:
        records = [validate_decision(record) for record in records]
        if len({record["id"] for record in records}) != len(records):
            raise ValueError("核对表存在重复 id，请每个词条保留一行。")
        connection = self._connect()
        try:
            with connection:
                for record in records:
                    if record["decision"] == "pending":
                        connection.execute("DELETE FROM decisions WHERE id = ?", (record["id"],))
                    else:
                        connection.execute(
                            "INSERT OR REPLACE INTO decisions VALUES (?, ?)",
                            (record["id"], json.dumps(record, ensure_ascii=False)),
                        )
                if records:
                    connection.execute("UPDATE revision SET value = value + 1")
        finally:
            connection.close()


def import_review_csv(content: bytes, store: ReviewStore) -> int:
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
        if not {"id", "decision"} <= set(reader.fieldnames or []):
            raise ValueError("核对表需要 id 和 decision 列，请使用软件导出的核对表。")
        records = [row for row in reader if any(row.values())]
        store.save_many(records)
        return len(records)
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("核对表需要 UTF-8 编码的 CSV。") from exc


class ReplayAnalyzer:
    def __init__(self, version: str, occurrences: list[Occurrence]):
        self.version, self.items = version, occurrences

    def occurrences(self, document):
        yield from self.items


class ReviewRun:
    def __init__(self, dictionary: DictionaryIndex, store: ReviewStore, nlp_version: str):
        self.dictionary, self.store, self.nlp_version = dictionary, store, nlp_version
        self.entries: list[ReviewEntry] = []

    def prepare(self, items, cleanup: CleanupConfig, document_name: str):
        from wordfreq import zipf_frequency

        items = list(items)
        groups = defaultdict(list)
        for item in items:
            groups[(normalize_surface(item.surface), item.lemma, item.pos, item.proper)].append(
                item
            )
        evidence = self.dictionary.lookup_many(word for key in groups for word in key[:2])
        rules = cleanup.rules
        group_ids = {}
        for key, values in groups.items():
            # Reuse decisions only when spelling, NLP interpretation AND all
            # distinct contexts match. Renaming a file does not change its text.
            contexts = sorted({(item.sentence, item.start, item.end) for item in values})
            group_ids[key] = hashlib.sha256(
                json.dumps(
                    [REVIEW_VERSION, self.nlp_version, key, contexts], ensure_ascii=False
                ).encode()
            ).hexdigest()
        decisions = self.store.get_many(group_ids.values())
        self.entries = []
        for key, values in groups.items():
            surface, lemma, pos, proper = key
            records = list(
                {word: evidence[word] for word in (surface, lemma) if word in evidence}.values()
            )
            reasons = []
            if surface in rules:
                reasons.append(f"命中{CATEGORY_NAMES[rules[surface][0]]}排除名单")
            if not records:
                reasons.append("原文拼写和词元均无词典释义；未收录不代表生造词")
            elif surface in evidence and lemma not in evidence:
                reasons.append("原文拼写有释义，但词元未收录；可能存在词形还原错误")
            elif (
                surface != lemma
                and surface in evidence
                and lemma in evidence
                and not dictionary_links(surface, lemma, records)
            ):
                reasons.append("拼写与词元都有释义，但词典未显示词形关系；请核对是否还原错误")
            if any(
                SPECIAL_USAGE.search(record["definition"] + "\n" + record["translation"])
                for record in records
            ):
                reasons.append("释义含口语、方言或作品相关提示，请结合原句判断")
            if proper:
                reasons.append("语言工具标为专有名词，请核对是否误标")
            decision = decisions.get(group_ids[key])
            if not reasons and decision is None:
                continue
            forms, examples, counts = [], [], {}
            for item in values:
                if item.surface not in forms:
                    forms.append(item.surface)
                source = item.source_file or document_name
                counts[source] = counts.get(source, 0) + 1
                example = {
                    "sentence": item.sentence,
                    "location": item.location,
                    "source_file": source,
                }
                if len(examples) < 3 and example not in examples:
                    examples.append(example)
            entry = ReviewEntry(
                group_ids[key],
                lemma,
                pos,
                proper,
                forms,
                len(values),
                reasons or ["已有人工决定"],
                records,
                examples,
                counts,
                zipf_frequency(surface, "en", wordlist="large"),
                "exclude" if surface in rules else "keep",
            )
            if decision:
                for field in ("decision", "corrected_lemma", "corrected_pos", "note"):
                    setattr(entry, field, decision[field])
            self.entries.append(entry)
        self.entries.sort(
            key=lambda entry: (
                entry.decision != "pending",
                -entry.count,
                entry.forms[0].casefold(),
                entry.pos,
            )
        )
        for item in items:
            key = (normalize_surface(item.surface), item.lemma, item.pos, item.proper)
            decision = decisions.get(group_ids[key])
            if decision and decision["decision"] == "correct":
                item = replace(
                    item,
                    lemma=decision["corrected_lemma"],
                    pos=decision["corrected_pos"],
                    proper=decision["corrected_pos"] == "PROPN",
                )
            yield item, decision

    @property
    def metadata(self) -> dict:
        return {
            "version": REVIEW_VERSION,
            "dictionary": self.dictionary.metadata,
            "decision_revision": self.store.revision,
            "scope": "same normalized spelling, NLP interpretation and distinct sentence contexts",
            "pending_policy": "retain unless explicit exclusion rule matches",
        }

    @property
    def summary(self) -> dict:
        return {
            "review_entries": len(self.entries),
            "pending_review_entries": sum(entry.decision == "pending" for entry in self.entries),
        }
