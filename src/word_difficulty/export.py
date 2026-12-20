import csv
import io
import json
import sqlite3

from .cleanup import CATEGORY_NAMES, normalize_surface
from .dictionary import DictionaryIndex
from .models import FREQUENCY_BANDS, LEVELS, Analysis, Entry, ExcludedEntry, ReviewEntry
from .paths import data_dir

COLUMNS = [
    "单词",
    "原始形式",
    "词性",
    "CEFR",
    "频次",
    "例句",
    "来源位置",
    "判定来源",
    "最低模型概率",
    "说明",
    "专有名词",
    "来源文件",
    "各文件频次",
]
SOURCE_NAMES = {"wordlist": "词表", "model": "模型", "proper": "专有名词", "uncertain": "待确认"}
FREQUENCY_COLUMNS = [
    "单词",
    "原始形式",
    "词性",
    "语料来源",
    "语料排名",
    "词频分档",
    "文中次数",
    "例句",
    "来源位置",
    "说明",
    "专有名词",
    "来源文件",
    "各文件频次",
]
EXCLUDED_COLUMNS = [
    "原始拼写",
    "识别词元",
    "排除类别",
    "命中规则",
    "文中次数",
    "例句",
    "来源位置",
    "来源文件",
    "各文件频次",
    "核对说明",
]
REVIEW_COLUMNS = [
    "id",
    "word",
    "lemma",
    "pos",
    "count",
    "reasons",
    "definition",
    "translation",
    "wordfreq_zipf",
    "examples",
    "source_files",
    "initial_action",
    "decision",
    "corrected_lemma",
    "corrected_pos",
    "note",
]


def review_rows(entries: list[ReviewEntry]) -> list[dict]:
    return [
        dict(
            zip(
                REVIEW_COLUMNS,
                [
                    entry.id,
                    ", ".join(entry.forms),
                    entry.lemma,
                    entry.pos,
                    entry.count,
                    "; ".join(entry.reasons),
                    "\n".join(
                        f"{record['word']}: {record['definition']}" for record in entry.dictionary
                    ),
                    "\n".join(
                        f"{record['word']}: {record['translation']}" for record in entry.dictionary
                    ),
                    entry.wordfreq_zipf,
                    "\n".join(example["sentence"] for example in entry.examples),
                    "; ".join(entry.file_counts),
                    entry.initial_action,
                    entry.decision,
                    entry.corrected_lemma,
                    entry.corrected_pos,
                    entry.note,
                ],
                strict=True,
            )
        )
        for entry in entries
    ]


def review_csv_bytes(entries: list[ReviewEntry]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=REVIEW_COLUMNS)
    writer.writeheader()
    writer.writerows(
        {key: _literal(value) for key, value in row.items()} for row in review_rows(entries)
    )
    return stream.getvalue().encode("utf-8-sig")


def excluded_rows(entries: list[ExcludedEntry]) -> list[dict]:
    return [
        dict(
            zip(
                EXCLUDED_COLUMNS,
                [
                    ", ".join(e.forms),
                    e.lemma,
                    CATEGORY_NAMES[e.category],
                    e.rule,
                    e.count,
                    "\n".join(x["sentence"] for x in e.examples),
                    "\n".join(x["location"] for x in e.examples),
                    "; ".join(e.file_counts),
                    "; ".join(f"{name}: {count}" for name, count in e.file_counts.items()),
                    e.reason,
                ],
                strict=True,
            )
        )
        for e in entries
    ]


def rows(entries: list[Entry], mode: str = "cefr") -> list[dict]:
    if mode == "frequency":
        return [
            dict(
                zip(
                    FREQUENCY_COLUMNS,
                    [
                        e.lemma,
                        ", ".join(e.forms),
                        e.pos,
                        "wordfreq（近似排名）"
                        if e.frequency_source == "wordfreq"
                        else "COCA（用户导入）",
                        e.frequency_rank,
                        "专有名词" if e.proper else e.frequency_band or "未收录",
                        e.count,
                        "\n".join(x["sentence"] for x in e.examples),
                        "\n".join(x["location"] for x in e.examples),
                        "; ".join(e.reasons),
                        "是" if e.proper else "否",
                        "; ".join(e.file_counts),
                        "; ".join(f"{name}: {count}" for name, count in e.file_counts.items()),
                    ],
                    strict=True,
                )
            )
            for e in entries
        ]
    return [
        dict(
            zip(
                COLUMNS,
                [
                    e.lemma,
                    ", ".join(e.forms),
                    e.pos,
                    e.level or ("专有名词" if e.proper else "待确认"),
                    e.count,
                    "\n".join(x["sentence"] for x in e.examples),
                    "\n".join(x["location"] for x in e.examples),
                    ", ".join(SOURCE_NAMES[s] for s in e.sources),
                    round(e.confidence, 4) if e.confidence is not None else None,
                    "; ".join(e.reasons),
                    "是" if e.proper else "否",
                    "; ".join(e.file_counts),
                    "; ".join(f"{name}: {count}" for name, count in e.file_counts.items()),
                ],
                strict=True,
            )
        )
        for e in entries
    ]


def _literal(value):
    # Source text must remain text when opened in spreadsheet applications.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def csv_bytes(entries: list[Entry], *, mode: str = "cefr") -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(
        stream, fieldnames=FREQUENCY_COLUMNS if mode == "frequency" else COLUMNS
    )
    writer.writeheader()
    writer.writerows(
        {key: _literal(value) for key, value in row.items()} for row in rows(entries, mode)
    )
    return stream.getvalue().encode("utf-8-sig")


def txt_bytes(entries: list[Entry]) -> bytes:
    words = dict.fromkeys(entry.lemma for entry in entries)
    return "".join(f"{word}\n" for word in words).encode("utf-8")


def json_bytes(analysis: Analysis, entries: list[Entry] | None = None) -> bytes:
    from dataclasses import asdict

    payload = analysis.to_dict()
    if entries is not None:
        payload["entries"] = [asdict(entry) for entry in entries]
    payload["export_scope"] = "complete" if entries is None else "filtered"
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def _xlsx_translations(
    entries: list[Entry], dictionary: DictionaryIndex | None
) -> tuple[dict[str, str], str]:
    try:
        if dictionary is None:
            dictionary = DictionaryIndex(data_dir() / "dictionary" / "ecdict.sqlite3")
        words = {normalize_surface(entry.lemma) for entry in entries}
        records = dictionary.lookup_many(words)
        translations = {
            word: record.get("translation", "").strip() for word, record in records.items()
        }
        return translations, json.dumps(dictionary.metadata, ensure_ascii=False)
    except (ValueError, OSError, sqlite3.Error) as exc:
        return {}, f"本地词典不可用，中文释义留空：{exc}"


def xlsx_bytes(
    analysis: Analysis,
    entries: list[Entry] | None = None,
    *,
    dictionary: DictionaryIndex | None = None,
) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    entries = analysis.entries if entries is None else entries
    translations, translation_source = _xlsx_translations(entries, dictionary)
    columns = FREQUENCY_COLUMNS if analysis.mode == "frequency" else COLUMNS
    xlsx_columns = [columns[0], "中文释义", *columns[1:]]
    workbook = Workbook()
    summary = workbook.active
    summary.title = "摘要"
    summary.append(["文件", _literal(analysis.filename)])
    summary.append(["导出词条数", len(entries)])
    summary.append(["分析模式", analysis.mode])
    if "learning" in analysis.metadata:
        summary.append(
            ["阅读准备范围与收益", json.dumps(analysis.metadata["learning"], ensure_ascii=False)]
        )
    summary.append(["中文释义来源", translation_source])
    summary.append(["释义说明", "按最终单词原型查询的词典通用释义；未收录或无中文释义时留空。"])
    if "cleanup" in analysis.metadata:
        summary.append(
            ["词汇清理规则", json.dumps(analysis.metadata["cleanup"], ensure_ascii=False)]
        )
    if "review" in analysis.metadata:
        summary.append(
            ["词典筛查与人工核对", json.dumps(analysis.metadata["review"], ensure_ascii=False)]
        )
    if analysis.mode == "frequency":
        summary.append(
            ["语料来源与版本", json.dumps(analysis.metadata["frequency"], ensure_ascii=False)]
        )
    summary.append(
        [
            "范围说明",
            "统计覆盖全部输入；分类页仅含本次导出范围；排除和核对记录不受显示筛选影响。",
        ]
    )
    for key, value in analysis.summary.items():
        summary.append(
            [key, json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else value]
        )
    for warning in analysis.warnings:
        summary.append(["提示", _literal(warning)])
    groups = (
        (*FREQUENCY_BANDS, "未收录", "专有名词")
        if analysis.mode == "frequency"
        else (*LEVELS, "待确认", "专有名词")
    )
    for level in groups:
        sheet = workbook.create_sheet(level)
        sheet.append(xlsx_columns)
        for entry in entries:
            target = (
                "专有名词"
                if entry.proper
                else (entry.frequency_band or "未收录")
                if analysis.mode == "frequency"
                else entry.level or "待确认"
            )
            if target == level:
                values = list(rows([entry], analysis.mode)[0].values())
                values.insert(1, translations.get(normalize_surface(entry.lemma), ""))
                sheet.append([_literal(value) for value in values])
    if (
        analysis.metadata.get("cleanup", {}).get("enabled")
        or analysis.excluded_entries
        or "review" in analysis.metadata
    ):
        sheet = workbook.create_sheet("已排除")
        sheet.append(EXCLUDED_COLUMNS)
        for row in excluded_rows(analysis.excluded_entries):
            sheet.append([_literal(value) for value in row.values()])
        for i, width in enumerate((30, 22, 18, 45, 12, 70, 45, 40, 50, 50), 1):
            sheet.column_dimensions[get_column_letter(i)].width = width
    if "review" in analysis.metadata:
        sheet = workbook.create_sheet("词典核对")
        sheet.append(REVIEW_COLUMNS)
        for row in review_rows(analysis.review_entries):
            sheet.append([_literal(value) for value in row.values()])
        for i, width in enumerate(
            (20, 25, 22, 12, 12, 50, 65, 65, 18, 70, 40, 18, 18, 25, 18, 50), 1
        ):
            sheet.column_dimensions[get_column_letter(i)].width = width
    for sheet in workbook.worksheets[1:]:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        widths = (
            (22, 30, 14, 28, 14, 14, 14, 70, 40, 40, 14, 40, 50)
            if analysis.mode == "frequency"
            else (22, 30, 14, 14, 10, 70, 40, 20, 18, 36, 14, 40, 50)
        )
        if sheet.title not in ("已排除", "词典核对"):
            for i, width in enumerate((widths[0], 60, *widths[1:]), 1):
                sheet.column_dimensions[get_column_letter(i)].width = width
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="174F4A")
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    summary.column_dimensions["A"].width = 25
    summary.column_dimensions["B"].width = 100
    result = io.BytesIO()
    workbook.save(result)
    return result.getvalue()
