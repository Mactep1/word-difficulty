"""Reading units assigned before cleaning, without changing NLP sentences."""

import hashlib
import json
from dataclasses import replace

from .models import Document

UNIT_VERSION = "reading-units-v1"
WORDS_PER_UNIT = 2000
WINDOW_MS = 10 * 60 * 1000


class ReadingTracker:
    def __init__(self, document: Document, *, words_per_unit: int | None = None):
        self.document = document
        self.limit = WORDS_PER_UNIT if words_per_unit is None else words_per_unit
        if self.limit < 1:
            raise ValueError("阅读片段的词数需要大于零。")
        self.units: list[dict] = []

    def occurrences(self, items):
        states = {}
        for item in items:
            source = item.source_file or self.document.name
            sentence = (item.sentence_id or item.location, item.sentence)
            section = (
                ("time", item.start_ms // WINDOW_MS)
                if item.start_ms is not None
                else ("text", item.section_id)
            )
            previous = states.get(source)
            new_section = previous is None or previous["section"] != section
            new_part = (
                previous is not None
                and section[0] != "time"
                and previous["unit"]["raw_occurrences"] >= self.limit
                and previous["sentence"] != sentence
            )
            if new_section or new_part:
                ordinal = previous["ordinal"] + 1 if previous else 1
                part = previous["part"] + 1 if previous and not new_section else 1
                book_id = self.document.source_hashes.get(source)
                if not book_id:
                    text = "\n".join(
                        s.text
                        for s in self.document.segments
                        if (s.source_file or self.document.name) == source
                    )
                    book_id = hashlib.sha256(text.encode()).hexdigest()
                unit_id = hashlib.sha256(json.dumps([source, ordinal]).encode()).hexdigest()[:24]
                if section[0] == "time":
                    minute = section[1] * 10
                    label = f"{minute // 60:02}:{minute % 60:02}–{(minute + 10) // 60:02}:{(minute + 10) % 60:02}"
                elif item.section_title:
                    label = (
                        f"{item.section_title} · 片段 {part}" if part > 1 else item.section_title
                    )
                else:
                    label = f"阅读片段 {ordinal}"
                unit = {
                    "id": unit_id,
                    "source_file": source,
                    "book_id": book_id,
                    "index": ordinal,
                    "label": label,
                    "section": list(section),
                    "part": part,
                    "first_sentence": hashlib.sha256(item.sentence.encode()).hexdigest(),
                    "raw_occurrences": 0,
                }
                self.units.append(unit)
                states[source] = {
                    "ordinal": ordinal,
                    "part": part,
                    "section": section,
                    "sentence": sentence,
                    "unit": unit,
                }
            state = states[source]
            state["sentence"] = sentence
            state["unit"]["raw_occurrences"] += 1
            yield replace(item, unit_id=state["unit"]["id"])

    @property
    def metadata(self):
        return {
            "version": UNIT_VERSION,
            "words_per_unit": self.limit,
            "subtitle_window_ms": WINDOW_MS,
            "units": self.units,
        }


def partition_fingerprint(units: list[dict]) -> str:
    # Exclude filenames and unit IDs so a rename preserves reading progress.
    payload = [
        UNIT_VERSION,
        [
            (unit["section"], unit["part"], unit["raw_occurrences"], unit["first_sentence"])
            for unit in units
        ],
    ]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
