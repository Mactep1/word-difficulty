import argparse
import json
import sys
from pathlib import Path

from .models import LEVELS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="英文书籍与字幕 → CEFR 或语料库词频词汇表")
    subparsers = parser.add_subparsers(dest="command", required=True)
    setup = subparsers.add_parser("setup", help="下载词表，可选下载本地上下文模型")
    setup.add_argument("--with-model", action="store_true")
    dictionary_setup = subparsers.add_parser("setup-dictionary", help="下载并配置本地 ECDICT 词典")
    dictionary_setup.add_argument("--source", type=Path, help="改为导入本机 ECDICT 格式 CSV")
    dictionary_setup.add_argument("--force", action="store_true", help="重新下载并配置官方词典")
    review_import = subparsers.add_parser("import-review", help="导入已填写决定的核对 CSV")
    review_import.add_argument("input", type=Path)
    analyze = subparsers.add_parser("analyze", help="分析文件并导出 TXT、CSV、XLSX 和 JSON")
    analyze.add_argument("input", type=Path)
    analyze.add_argument("--output", "-o", type=Path, default=Path("output"))
    analyze.add_argument("--min-level", choices=LEVELS, default="B1")
    analyze.add_argument("--include-proper", action="store_true")
    analyze.add_argument(
        "--exclude-uncertain",
        "--exclude-unlisted",
        action="store_true",
        help="CEFR 模式排除待确认词；词频模式排除未收录词",
    )
    analyze.add_argument("--model", action="store_true", help="启用已下载的上下文模型")
    analyze.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    analyze.add_argument("--min-confidence", type=float, default=0.6)
    analyze.add_argument("--batch-size", type=int, default=16)
    analyze.add_argument("--mode", choices=("cefr", "frequency"), default="cefr")
    analyze.add_argument("--frequency-source", choices=("wordfreq", "coca"), default="wordfreq")
    analyze.add_argument("--frequency-list", type=Path, help="COCA 排名表：CSV、TSV/TXT 或 XLSX")
    analyze.add_argument("--exclude-top", type=int, default=5000, help="词频模式排除前 N 名常用词")
    analyze.add_argument(
        "--cleanup-profile", choices=("harry-potter",), help="排除作品的咒语、虚构词和口语拼写"
    )
    analyze.add_argument("--exclude-list", type=Path, help="UTF-8 TXT 排除名单，每行一个原文单词")
    analyze.add_argument(
        "--dictionary-review", action="store_true", help="启用本地词典筛查和已保存的人工核对决定"
    )
    args = parser.parse_args(argv)
    try:
        from .paths import data_dir

        root = data_dir()
        if args.command == "setup-dictionary":
            from .dictionary import setup_dictionary

            print(
                json.dumps(
                    setup_dictionary(root, args.source, force=args.force),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if args.command == "import-review":
            from .review import ReviewStore, import_review_csv

            count = import_review_csv(args.input.read_bytes(), ReviewStore(root / "review.sqlite3"))
            print(f"已导入 {count} 条核对决定，下次分析时应用。")
            return 0
        if args.command == "setup":
            from .setup_data import setup_data

            metadata = setup_data(root, args.with_model)
            print(json.dumps(metadata, ensure_ascii=False, indent=2))
            return 0
        from .cleanup import CleanupConfig, parse_exclude_list
        from .export import csv_bytes, json_bytes, review_csv_bytes, txt_bytes, xlsx_bytes
        from .nlp import EnglishAnalyzer
        from .parsers import parse_document

        document = parse_document(args.input.name, args.input.read_bytes())
        cleanup = CleanupConfig.from_text(
            args.cleanup_profile,
            parse_exclude_list(args.exclude_list.read_bytes()) if args.exclude_list else "",
        )
        analyzer = EnglishAnalyzer()
        review = None
        if args.dictionary_review:
            from .dictionary import DictionaryIndex
            from .review import ReviewRun, ReviewStore

            review = ReviewRun(
                DictionaryIndex(root / "dictionary" / "ecdict.sqlite3"),
                ReviewStore(root / "review.sqlite3"),
                analyzer.version,
            )

        def progress(fraction, message):
            print(message, file=sys.stderr, flush=True)

        if args.mode == "frequency":
            from .frequency import import_coca, load_wordfreq, save_coca
            from .pipeline import analyze_frequency

            if args.exclude_top < 0:
                raise ValueError("--exclude-top 不能为负数。")
            if args.frequency_source == "coca":
                if args.frequency_list is None:
                    raise ValueError("COCA 模式需要 --frequency-list 指定排名表。")
                index = import_coca(args.frequency_list.name, args.frequency_list.read_bytes())
                save_coca(index, root)
            else:
                index = load_wordfreq()
            analysis = analyze_frequency(
                document, analyzer, index, progress, cleanup=cleanup, review=review
            )
            entries = analysis.filtered_frequency(
                args.exclude_top, not args.exclude_uncertain, args.include_proper
            )
            analysis.metadata["exclude_top"] = args.exclude_top
        else:
            from .cache import PredictionCache
            from .classifier import ContextClassifier
            from .lexicon import Lexicon
            from .pipeline import analyze as run_analysis

            classifier = ContextClassifier(root / "model", args.device) if args.model else None
            analysis = run_analysis(
                document,
                analyzer,
                Lexicon(root / "words.csv"),
                classifier,
                PredictionCache(root / "predictions.sqlite3") if classifier else None,
                args.min_confidence,
                args.batch_size,
                progress=progress,
                cleanup=cleanup,
                review=review,
            )
            entries = analysis.filtered(
                args.min_level, not args.exclude_uncertain, args.include_proper
            )
        args.output.mkdir(parents=True, exist_ok=True)
        # Keep source format in output names so book.txt and book.srt do not collide.
        stem = args.input.name
        if args.mode == "frequency":
            stem += f".frequency-{args.frequency_source}"
        (args.output / f"{stem}.txt").write_bytes(txt_bytes(entries))
        (args.output / f"{stem}.csv").write_bytes(csv_bytes(entries, mode=args.mode))
        (args.output / f"{stem}.xlsx").write_bytes(xlsx_bytes(analysis, entries))
        (args.output / f"{stem}.json").write_bytes(json_bytes(analysis, entries))
        (args.output / f"{stem}.complete.json").write_bytes(json_bytes(analysis))
        if review:
            (args.output / f"{stem}.review.csv").write_bytes(
                review_csv_bytes(analysis.review_entries)
            )
        print(json.dumps(analysis.summary, ensure_ascii=False, indent=2))
        for warning in analysis.warnings:
            print(f"提示：{warning}", file=sys.stderr)
        print(f"已导出 {len(entries)} 个词条到 {args.output.resolve()}")
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
