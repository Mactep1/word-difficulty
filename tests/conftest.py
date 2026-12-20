import csv

import pytest

from word_difficulty.dictionary import DictionaryIndex, install_dictionary
from word_difficulty.lexicon import Lexicon
from word_difficulty.nlp import EnglishAnalyzer


@pytest.fixture(scope="session")
def analyzer():
    return EnglishAnalyzer()


@pytest.fixture
def lexicon(tmp_path):
    path = tmp_path / "words.csv"
    path.write_text(
        "word,type,CEFR\n"
        "the,determiner,A1\nchild,noun,A1\nbook,noun,A1\nread,verb,A1\n"
        "investigate,verb,B1\nmechanism,noun,B2\nabolish,verb,C2\n"
        "address,noun,A1\naddress,verb,B1\n",
        encoding="utf-8",
    )
    return Lexicon(path)


@pytest.fixture
def dictionary(tmp_path):
    source = tmp_path / "dictionary-source.csv"
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["word", "pos", "definition", "translation", "exchange"])
        writer.writerows(
            [
                ["mechanism", "n", "a device", "机械装置", "p:mechanisms"],
                ["mechanisms", "n", "plural of mechanism", "机械装置的复数", "0:mechanism"],
                ["investigate", "v", "study carefully", "调查", "p:investigated/3:investigates"],
                ["investigated", "v", "past tense of investigate", "调查的过去式", "0:investigate"],
                ["omen", "n", "a sign", "预兆", "p:omens"],
                ["oman", "n", "a country", "阿曼", ""],
                ["muggle", "n", "fictional Harry Potter term", "麻瓜", "p:muggles"],
                ["dunno", "x", "non-standard form of do not know", "[口] 不知道", ""],
                ["quiddity", "n", "the essence of something", "本质", ""],
                ["terminal", "n", "a transport station", "终点站", ""],
            ]
        )
    destination = tmp_path / "dictionary" / "ecdict.sqlite3"
    install_dictionary(source, destination)
    return DictionaryIndex(destination)
