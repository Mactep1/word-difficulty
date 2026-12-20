from dataclasses import asdict, dataclass, field
from typing import Any

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
FREQUENCY_BANDS = tuple(f"{i}K" for i in range(1, 21)) + ("20K+",)


def frequency_band(rank: int | None) -> str | None:
    if rank is None:
        return None
    if rank < 1:
        raise ValueError("语料排名必须为正整数。")
    return f"{(rank - 1) // 1000 + 1}K" if rank <= 20000 else "20K+"


@dataclass(frozen=True)
class Segment:
    text: str
    location: str
    raw_text: str = ""
    source_file: str = ""
    section_id: str = ""
    section_title: str = ""
    start_ms: int | None = None


@dataclass
class Document:
    name: str
    segments: list[Segment]
    warnings: list[str] = field(default_factory=list)
    source_files: list[str] = field(default_factory=list)
    source_hashes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Occurrence:
    lemma: str
    surface: str
    pos: str
    sentence: str
    start: int
    end: int
    location: str
    proper: bool = False
    source_file: str = ""
    section_id: str = ""
    section_title: str = ""
    start_ms: int | None = None
    sentence_id: str = ""
    unit_id: str = ""


@dataclass(frozen=True)
class Prediction:
    level: str | None
    source: str
    confidence: float | None = None
    probabilities: dict[str, float] = field(default_factory=dict)
    reason: str = ""


@dataclass
class UnitStats:
    count: int = 0
    forms: list[str] = field(default_factory=list)
    examples: list[dict[str, str]] = field(default_factory=list)
    source_file: str = ""


@dataclass
class Entry:
    lemma: str
    pos: str
    level: str | None
    proper: bool
    count: int = 0
    forms: list[str] = field(default_factory=list)
    examples: list[dict[str, str]] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    confidence: float | None = None
    reasons: list[str] = field(default_factory=list)
    file_counts: dict[str, int] = field(default_factory=dict)
    frequency_rank: int | None = None
    frequency_band: str | None = None
    frequency_source: str | None = None
    unit_stats: dict[str, UnitStats] = field(default_factory=dict)


@dataclass
class ExcludedEntry:
    lemma: str
    forms: list[str]
    category: str
    rule: str
    count: int = 0
    examples: list[dict[str, str]] = field(default_factory=list)
    file_counts: dict[str, int] = field(default_factory=dict)
    reason: str = ""


@dataclass
class ReviewEntry:
    id: str
    lemma: str
    pos: str
    proper: bool
    forms: list[str]
    count: int
    reasons: list[str]
    dictionary: list[dict]
    examples: list[dict[str, str]]
    file_counts: dict[str, int]
    wordfreq_zipf: float
    initial_action: str = "keep"
    decision: str = "pending"
    corrected_lemma: str = ""
    corrected_pos: str = ""
    note: str = ""


@dataclass
class Analysis:
    filename: str
    entries: list[Entry]
    summary: dict[str, Any]
    warnings: list[str]
    metadata: dict[str, Any]
    excluded_entries: list[ExcludedEntry] = field(default_factory=list)
    review_entries: list[ReviewEntry] = field(default_factory=list)

    @property
    def mode(self) -> str:
        return self.metadata.get("mode", "cefr")

    def filtered_frequency(
        self,
        exclude_top: int = 5000,
        include_unlisted: bool = True,
        include_proper: bool = False,
        query: str = "",
        bands: list[str] | None = None,
    ) -> list[Entry]:
        if exclude_top < 0:
            raise ValueError("排除门槛不能为负数。")
        query = query.strip().casefold()
        return [
            entry
            for entry in self.entries
            if (
                (entry.proper and include_proper)
                or (
                    not entry.proper
                    and (
                        (entry.frequency_rank is None and include_unlisted)
                        or (
                            entry.frequency_rank is not None
                            and entry.frequency_rank > exclude_top
                            and (bands is None or entry.frequency_band in bands)
                        )
                    )
                )
            )
            and (
                not query
                or query in entry.lemma.casefold()
                or any(query in form.casefold() for form in entry.forms)
            )
        ]

    def filtered(
        self,
        minimum: str = "B1",
        include_uncertain: bool = True,
        include_proper: bool = False,
        query: str = "",
    ) -> list[Entry]:
        threshold = LEVELS.index(minimum)
        query = query.strip().casefold()
        return [
            entry
            for entry in self.entries
            if (
                (entry.proper and include_proper)
                or (
                    not entry.proper
                    and (
                        (entry.level is None and include_uncertain)
                        or (entry.level is not None and LEVELS.index(entry.level) >= threshold)
                    )
                )
            )
            and (
                not query
                or query in entry.lemma.casefold()
                or any(query in form.casefold() for form in entry.forms)
            )
        ]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
