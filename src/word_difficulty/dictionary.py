"""Install a pinned ECDICT snapshot and query it locally in batches."""

import csv
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .cleanup import normalize_surface

ECDICT_REVISION = "39cfb9672c0906b63569e0453c2e6abfb9ab182a"
ECDICT_SHA256 = "d1ecbdf9ee2b920afb6f430ca6b6bb9f559588cf0dff86e04bd255f9390843cc"
ECDICT_BASE = f"https://raw.githubusercontent.com/skywind3000/ECDICT/{ECDICT_REVISION}"
FIELDS = ("word", "pos", "definition", "translation", "tag", "exchange")


def install_dictionary(source: Path, destination: Path, *, revision: str = "user-supplied") -> dict:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with tempfile.NamedTemporaryFile(
        dir=destination.parent, suffix=".sqlite3", delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
    connection = None
    try:
        connection = sqlite3.connect(temporary_path)
        connection.execute("CREATE TABLE entries (word TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        with source.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not {"word", "definition", "translation"} <= set(reader.fieldnames or []):
                raise ValueError("词典 CSV 需要 word、definition、translation 列。")
            for row in reader:
                word = normalize_surface(row.get("word") or "")
                if not word or not (
                    (row.get("definition") or "").strip() or (row.get("translation") or "").strip()
                ):
                    continue
                payload = {field: row.get(field) or "" for field in FIELDS}
                for field in ("definition", "translation"):
                    payload[field] = payload[field].replace("\\n", "\n")
                connection.execute(
                    "INSERT OR REPLACE INTO entries VALUES (?, ?)",
                    (word, json.dumps(payload, ensure_ascii=False)),
                )
        count = connection.execute("SELECT count(*) FROM entries").fetchone()[0]
        if not count:
            raise ValueError("词典没有含释义的有效词条。")
        metadata = {
            "source": "ECDICT" if revision != "user-supplied" else "ECDICT-compatible CSV",
            "revision": revision,
            "sha256": digest,
            "entries": count,
            "url": "https://github.com/skywind3000/ECDICT",
            "schema_version": 1,
        }
        connection.execute("CREATE TABLE metadata (payload TEXT NOT NULL)")
        connection.execute("INSERT INTO metadata VALUES (?)", (json.dumps(metadata),))
        connection.commit()
        connection.close()
        connection = None
        temporary_path.replace(destination)
        return metadata
    except (csv.Error, UnicodeError, sqlite3.Error) as exc:
        raise ValueError(f"词典导入失败：{exc}") from exc
    finally:
        if connection is not None:
            connection.close()
        temporary_path.unlink(missing_ok=True)


def setup_dictionary(root: Path, source: Path | None = None, *, force: bool = False) -> dict:
    directory = root / "dictionary"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / "ecdict.sqlite3"
    if source is not None:
        return install_dictionary(source, destination)
    if destination.exists() and not force:
        return DictionaryIndex(destination).metadata
    from .setup_data import _download

    source = directory / "ecdict.csv"
    _download(f"{ECDICT_BASE}/ecdict.csv", source)
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ECDICT_SHA256:
            raise ValueError("下载的词典校验未通过，请重试。")
    _download(f"{ECDICT_BASE}/LICENSE", directory / "LICENSE.txt")
    return install_dictionary(source, destination, revision=ECDICT_REVISION)


class DictionaryIndex:
    def __init__(self, path: Path):
        self.path = path.resolve()
        if not self.path.is_file():
            raise ValueError(
                "缺少本地词典，请点击“下载并配置词典”或运行 word-difficulty setup-dictionary。"
            )
        try:
            with closing(self._connect()) as connection:
                self.metadata = json.loads(
                    connection.execute("SELECT payload FROM metadata").fetchone()[0]
                )
                connection.execute("SELECT word FROM entries LIMIT 1")
                if self.metadata.get("schema_version") != 1 or not self.metadata.get("sha256"):
                    raise ValueError("Invalid dictionary metadata")
        except (sqlite3.Error, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("本地词典损坏，请重新配置词典。") from exc
        self.fingerprint = self.metadata["sha256"]

    def _connect(self):
        return sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)

    def lookup_many(self, words) -> dict[str, dict]:
        words = sorted({normalize_surface(word) for word in words if word})
        result = {}
        with closing(self._connect()) as connection:
            for start in range(0, len(words), 500):
                batch = words[start : start + 500]
                placeholders = ",".join("?" for _ in batch)
                for word, payload in connection.execute(
                    f"SELECT word, payload FROM entries WHERE word IN ({placeholders})", batch
                ):
                    result[word] = json.loads(payload)
        return result
