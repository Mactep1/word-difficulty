"""Explicit surface-word exclusions; never infer invented words from missing ranks."""

import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .models import ExcludedEntry, Occurrence

if TYPE_CHECKING:
    from .review import ReviewRun

RULE_VERSION = "1"
# Small, explicit first-book seed list, checked against the user's existing
# surface-form records. Variants are listed separately rather than guessed.
HARRY_POTTER_WORDS = {
    "spell": (
        "lumos",
        "alohomora",
        "wingardium",
        "leviosa",
        "locomotor",
        "mortis",
        "petrificus",
        "totalus",
    ),
    "fictional": ("muggle", "muggles", "quidditch", "wizarding"),
    "dialect": (
        "yeh",
        "yer",
        "ter",
        "fer",
        "summat",
        "dunno",
        "s'pose",
        "s'ppose",
        "s'pposed",
        "fattenin",
        "bidin",
        "staggerin",
        "swarmin",
        "thumpin",
        "undred",
        "wizardin",
    ),
}
CATEGORY_NAMES = {
    "spell": "咒语",
    "fictional": "虚构词汇",
    "dialect": "口语拼写",
    "custom": "自定义排除",
    "reviewed": "人工核对排除",
}


def normalize_surface(word: str) -> str:
    return word.strip().casefold().replace("’", "'").replace("‘", "'")


def parse_exclude_list(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("排除名单需要 UTF-8 编码的 TXT 文件，每行一个原文单词。") from exc


@dataclass(frozen=True)
class CleanupConfig:
    profile: str | None = None
    custom_words: tuple[str, ...] = ()

    def __post_init__(self):
        if self.profile not in (None, "harry-potter"):
            raise ValueError("未知的作品词汇清理预设。")
        words = set()
        for number, raw in enumerate(self.custom_words, 1):
            word = normalize_surface(raw)
            if not word:
                continue
            if not re.fullmatch(r"'?[a-z]+(?:'[a-z]+)*'?", word):
                raise ValueError(f"排除名单第 {number} 行需要一个英文单词，不能包含空格或分隔符。")
            words.add(word)
        object.__setattr__(self, "custom_words", tuple(sorted(words)))

    @classmethod
    def from_text(cls, profile: str | None = None, text: str = "") -> "CleanupConfig":
        return cls(profile, tuple(text.splitlines()))

    @property
    def rules(self) -> dict[str, tuple[str, str]]:
        rules = {}
        if self.profile == "harry-potter":
            for category, words in HARRY_POTTER_WORDS.items():
                for word in words:
                    rules[word] = (category, f"harry-potter:{category}:{word}")
        for word in self.custom_words:
            # A duplicate keeps the more informative built-in category.
            rules.setdefault(word, ("custom", f"custom:{word}"))
        return rules

    @property
    def metadata(self) -> dict:
        payload = {
            "version": RULE_VERSION,
            "profile": self.profile,
            "custom_words": list(self.custom_words),
            "rules": self.rules,
        }
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        return {
            "enabled": bool(self.rules),
            "profile": self.profile,
            "rule_version": RULE_VERSION,
            "fingerprint": fingerprint,
            "custom_words": list(self.custom_words),
            "rule_count": len(self.rules),
            "matching": "exact normalized surface; no lemma or fuzzy match",
        }


class CleanupFilter:
    """One analysis run's filter and bounded-example audit trail."""

    def __init__(
        self, config: CleanupConfig | None, document_name: str, review: "ReviewRun | None" = None
    ):
        self.config = config or CleanupConfig()
        self.rules = self.config.rules
        self.document_name = document_name
        self.review = review
        self.total = 0
        self.retained = 0
        self._excluded: dict[tuple[str, str, str], ExcludedEntry] = {}

    def occurrences(self, items: Iterable[Occurrence]) -> Iterator[Occurrence]:
        pairs = (
            self.review.prepare(items, self.config, self.document_name)
            if self.review
            else ((item, None) for item in items)
        )
        for item, decision in pairs:
            self.total += 1
            surface = normalize_surface(item.surface)
            match = self.rules.get(surface)
            if decision:
                if decision["decision"] == "exclude":
                    match = ("reviewed", f"review:{decision['id']}")
                elif decision["decision"] in ("keep", "correct"):
                    match = None
            if match is None:
                self.retained += 1
                yield item
                continue
            category, rule = match
            key = (surface, item.lemma, rule)
            entry = self._excluded.setdefault(key, ExcludedEntry(item.lemma, [], category, rule))
            if decision:
                entry.reason = decision["note"] or "已由用户结合词典与原句核对排除。"
            entry.count += 1
            if item.surface not in entry.forms:
                entry.forms.append(item.surface)
            source = item.source_file or self.document_name
            entry.file_counts[source] = entry.file_counts.get(source, 0) + 1
            example = {"sentence": item.sentence, "location": item.location, "source_file": source}
            if len(entry.examples) < 3 and example not in entry.examples:
                entry.examples.append(example)

    @property
    def excluded_entries(self) -> list[ExcludedEntry]:
        return sorted(
            self._excluded.values(), key=lambda e: (-e.count, e.forms[0].casefold(), e.lemma)
        )

    @property
    def summary(self) -> dict:
        return {
            "occurrences": self.total,
            "retained_occurrences": self.retained,
            "excluded_occurrences": self.total - self.retained,
            "excluded_entries": len(self._excluded),
        }
