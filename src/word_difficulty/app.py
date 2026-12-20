"""Run with: python -m streamlit run src/word_difficulty/app.py"""

from pathlib import Path

import streamlit as st

from word_difficulty.batch import batch_identity, combine_documents
from word_difficulty.cache import PredictionCache
from word_difficulty.classifier import ContextClassifier
from word_difficulty.cleanup import CleanupConfig, parse_exclude_list
from word_difficulty.dictionary import DictionaryIndex, setup_dictionary
from word_difficulty.export import (
    csv_bytes,
    excluded_rows,
    json_bytes,
    review_csv_bytes,
    rows,
    txt_bytes,
    xlsx_bytes,
)
from word_difficulty.frequency import import_coca, load_wordfreq, save_coca
from word_difficulty.learning import LearningStore
from word_difficulty.learning_ui import render_library, render_preparation
from word_difficulty.lexicon import Lexicon
from word_difficulty.models import FREQUENCY_BANDS, LEVELS
from word_difficulty.nlp import EnglishAnalyzer
from word_difficulty.parsers import SUPPORTED, parse_document
from word_difficulty.paths import data_dir
from word_difficulty.pipeline import analyze, analyze_frequency
from word_difficulty.review import (
    DECISIONS,
    POSITIONS,
    ReplayAnalyzer,
    ReviewRun,
    ReviewStore,
    import_review_csv,
)

st.set_page_config(page_title="词阶 · 英文词汇分级", page_icon="📖", layout="wide")
st.markdown(
    """
<style>
 .stApp { background: #f7f8f3; }
 h1, h2, h3 { color: #174f4a; letter-spacing: -.025em; }
 [data-testid="stSidebar"] { background: #eaf0e9; }
 [data-testid="stMetric"] { background: white; border: 1px solid #e3e8de;
   padding: 16px; border-radius: 12px; }
 .book-label { color: #658178; font-size: .8rem; letter-spacing: .16em; }
</style>
""",
    unsafe_allow_html=True,
)


@st.cache_resource
def load_analyzer():
    return EnglishAnalyzer()


@st.cache_resource
def load_lexicon(path: str, modified: int):
    return Lexicon(Path(path))


@st.cache_resource
def load_classifier(path: str, device: str):
    return ContextClassifier(Path(path), device)


@st.cache_data
def parse_upload(name: str, content: bytes):
    return parse_document(name, content)


@st.cache_resource
def load_coca_upload(name: str, content: bytes):
    return import_coca(name, content)


@st.cache_resource
def load_dictionary(path: str, modified: int):
    return DictionaryIndex(Path(path))


@st.cache_data
def review_occurrences(document, version: str):
    return list(load_analyzer().occurrences(document))


def render_review(result, store):
    st.markdown("#### 词典筛查与人工核对")
    st.caption(
        f"筛出 {len(result.review_entries):,} 个核对词条，其中 {result.summary['pending_review_entries']:,} 个待核对。"
        "词典与词频只提供线索；未确认的词继续保留，已启用的排除名单照常生效。"
    )
    st.download_button(
        "下载核对表 CSV",
        review_csv_bytes(result.review_entries),
        f"{Path(result.filename).stem}.review.csv",
        "text/csv",
    )
    st.caption(
        "批量核对可修改 CSV 的 decision 列：keep 保留、exclude 排除、correct 修正、pending 待核对，再从侧栏导入。"
    )
    pending_only = st.checkbox("只看待核对词", value=True, key="review_pending_only")
    candidates = [
        entry for entry in result.review_entries if not pending_only or entry.decision == "pending"
    ]
    if not candidates:
        st.info("当前没有待核对词。取消“只看待核对词”可查看或更改已保存的决定。")
        return
    by_id = {entry.id: entry for entry in candidates}
    key = st.selectbox(
        "选择核对词条",
        list(by_id),
        format_func=lambda key: (
            f"{', '.join(by_id[key].forms)} · {by_id[key].pos} · {by_id[key].count} 次"
        ),
        key="review_selection",
    )
    entry = by_id[key]
    st.caption(f"本次决定应用于该词条全部 {entry.count:,} 次出现；下方展示最多三个例句。")
    st.write("核对原因：" + "；".join(entry.reasons))
    st.caption(
        f"识别词元：{entry.lemma} · wordfreq Zipf：{entry.wordfreq_zipf:g}（仅表示语料常见程度，0 不证明词不存在）"
    )
    current = entry.decision if entry.decision != "pending" else entry.initial_action
    current_label = (
        "移出主表"
        if current == "exclude"
        else (
            f"已修正为 {entry.corrected_lemma} / {entry.corrected_pos}"
            if current == "correct"
            else "保留在主结果，显示仍受等级及专名筛选影响"
        )
    )
    st.caption("当前处理：" + current_label)
    if entry.dictionary:
        for record in entry.dictionary:
            st.text(
                f"{record['word']} [{record['pos']}]\n{record['translation']}\n{record['definition']}"
            )
    else:
        st.info("本地词典没有匹配释义，请结合原句判断。")
    for example in entry.examples:
        st.text(f"{example['source_file']} · {example['location']}\n{example['sentence']}")
    choice = st.radio(
        "核对决定",
        tuple(DECISIONS),
        index=list(DECISIONS).index(entry.decision),
        format_func=DECISIONS.get,
        key=f"decision_{key}",
        horizontal=True,
    )
    lemma, pos = "", ""
    if choice == "correct":
        lemma = st.text_input(
            "修正后的原型词", value=entry.corrected_lemma or entry.lemma, key=f"lemma_{key}"
        )
        initial = entry.corrected_pos or entry.pos
        pos = st.selectbox(
            "修正后的词性",
            POSITIONS,
            index=POSITIONS.index(initial) if initial in POSITIONS else len(POSITIONS) - 1,
            key=f"pos_{key}",
        )
    note = st.text_input("核对备注（可选）", value=entry.note, key=f"note_{key}")
    st.caption("决定优先于排除名单，适用于当前词条的相同拼写、词性和上下文；保存后自动更新结果。")
    if st.button("保存并应用核对决定", key="save_review"):
        try:
            store.save_many(
                [
                    {
                        "id": key,
                        "decision": choice,
                        "corrected_lemma": lemma,
                        "corrected_pos": pos,
                        "note": note,
                    }
                ]
            )
            st.session_state["review_reanalyze"] = True
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))


def main():
    root = data_dir()
    wordlist = root / "words.csv"
    model_ready = (root / "model" / "model.safetensors").exists()
    index = None
    minimum, include_uncertain, use_model, threshold, device = "B1", True, False, 0.6, "cpu"
    exclude_top, include_unlisted = 5000, True
    cleanup_error = None
    cleanup = CleanupConfig()
    dictionary = None
    review_store = None
    review_error = None
    with st.sidebar:
        st.markdown("### 词阶 / WORD LEVELS")
        st.caption("把一本书，整理成你的词汇清单。")
        st.divider()
        mode = st.radio(
            "分析模式",
            ("cefr", "frequency"),
            key="analysis_mode",
            format_func=lambda value: "CEFR 分级" if value == "cefr" else "语料库词频",
        )
        if mode == "cefr":
            minimum = st.selectbox("最低显示等级", LEVELS, index=2)
            include_uncertain = st.checkbox("显示待确认词", value=True)
        else:
            source = st.selectbox(
                "词频数据来源",
                ("wordfreq", "coca"),
                key="frequency_source",
                format_func=lambda value: (
                    "wordfreq 通用词频" if value == "wordfreq" else "COCA（导入词表）"
                ),
            )
            try:
                if source == "wordfreq":
                    index = load_wordfreq()
                    st.caption(
                        "英语大型词表的近似排名；同频项沿用原始顺序。这是通用语料估计，非 COCA 排名。"
                    )
                else:
                    reference = st.file_uploader(
                        "导入 COCA 排名表",
                        type=["csv", "tsv", "txt", "xlsx"],
                        key="coca_reference",
                        help="需要 rank 和 word/lemma 列，可选 pos/PoS；支持官方 TXT 表头前的说明行。",
                    )
                    if reference is not None:
                        index = load_coca_upload(reference.name, reference.getvalue())
                    else:
                        st.info("请先导入你有权使用的 COCA 排名表。")
                if index is not None:
                    st.caption(
                        f"词表 {index.metadata['entry_count']:,} 条；最大原始排名 {index.metadata['maximum_rank']:,}。条目数不代表连续覆盖范围。"
                    )
            except ValueError as exc:
                st.error(str(exc))
            exclude_top = st.select_slider(
                "排除前 N 名常用词",
                options=list(range(0, 20001, 1000)),
                value=5000,
                key="exclude_top",
            )
            include_unlisted = st.checkbox("显示未收录词", value=True)
            st.caption("1K = 1–1000，2K = 1001–2000，直到20K；更靠后排名单列20K+。")
        include_proper = st.checkbox("显示专有名词", value=False)
        manage_library = st.checkbox("管理个人词库", value=False, key="manage_library")
        st.divider()
        with st.expander("作品词汇清理"):
            profile = st.selectbox(
                "作品预设",
                (None, "harry-potter"),
                key="cleanup_profile",
                format_func=lambda value: "关闭预设" if value is None else "哈利波特",
            )
            custom_text = ""
            if st.checkbox("启用自定义排除名单", key="cleanup_custom_enabled"):
                custom_text = st.text_area(
                    "排除的原文单词（每行一个）",
                    key="cleanup_words",
                    help="填写原文完整拼写，复数等变体另列一行；不区分大小写。",
                )
                custom_file = st.file_uploader(
                    "导入排除名单 TXT",
                    type=["txt"],
                    key="cleanup_file",
                    help="UTF-8 编码，每行一个原文单词；会与输入框名单合并。",
                )
                if custom_file is not None:
                    try:
                        custom_text += "\n" + parse_exclude_list(custom_file.getvalue())
                    except ValueError as exc:
                        cleanup_error = str(exc)
            if cleanup_error is None:
                try:
                    cleanup = CleanupConfig.from_text(profile, custom_text)
                except ValueError as exc:
                    cleanup_error = str(exc)
            if cleanup_error:
                st.error(cleanup_error)
            else:
                st.caption(f"当前 {len(cleanup.rules)} 条排除拼写；更改规则后需重新分析。")
            st.caption(
                "预设排除咒语、虚构词和口语拼写；只匹配完整原文单词，不会因未收录而删除生僻词。"
            )
            dictionary_review = st.checkbox("启用词典筛查与人工核对", key="dictionary_review")
            if dictionary_review:
                dictionary_path = root / "dictionary" / "ecdict.sqlite3"
                if not dictionary_path.exists():
                    st.info("首次使用需要下载公开词典，之后可离线核对。")
                    if st.button("下载并配置词典", key="setup_dictionary"):
                        try:
                            with st.spinner("正在下载并建立本地词典索引…"):
                                setup_dictionary(root)
                            st.rerun()
                        except (ValueError, OSError) as exc:
                            st.error(f"词典配置未完成：{exc}")
                    review_error = "请先配置本地词典，或关闭词典筛查。"
                else:
                    try:
                        dictionary = load_dictionary(
                            str(dictionary_path), dictionary_path.stat().st_mtime_ns
                        )
                        review_store = ReviewStore(root / "review.sqlite3")
                        st.caption(
                            f"本地 ECDICT：{dictionary.metadata['entries']:,} 个有释义词条。"
                        )
                    except ValueError as exc:
                        review_error = str(exc)
                if review_error:
                    st.error(review_error)
                    if dictionary_path.exists() and st.button(
                        "重新下载配置词典", key="repair_dictionary"
                    ):
                        try:
                            with st.spinner("正在重新配置本地词典…"):
                                setup_dictionary(root, force=True)
                            st.rerun()
                        except (ValueError, OSError) as exc:
                            st.error(f"词典配置未完成：{exc}")
                else:
                    review_file = st.file_uploader(
                        "导入核对后的 CSV", type=["csv"], key="review_import"
                    )
                    if st.button(
                        "应用核对表", disabled=review_file is None, key="apply_review_csv"
                    ):
                        try:
                            count = import_review_csv(review_file.getvalue(), review_store)
                            st.session_state["review_reanalyze"] = "analysis" in st.session_state
                            st.session_state["review_import_message"] = (
                                f"已导入 {count} 条核对决定。"
                            )
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
        st.divider()
        if mode == "cefr":
            use_model = st.toggle("使用上下文模型", value=model_ready, disabled=not model_ready)
            if model_ready:
                st.caption("词表优先；未收录或有歧义的词交由模型判断。")
            else:
                st.caption("当前使用词表分级。模型安装后可进一步补充未评级词。")
            with st.expander("分析设置与本地配置"):
                threshold = st.slider(
                    "最低模型概率",
                    0.0,
                    1.0,
                    0.6,
                    0.05,
                    help="低于阈值时进入待确认；概率不代表准确率。",
                )
                device = st.selectbox("模型运行设备", ("cpu", "cuda"))
                st.caption(f"数据目录：{root}")
                if not model_ready:
                    st.code(".\\setup.ps1 -WithModel", language="powershell")
                st.caption("首次配置需要联网；分析时文件和推理保留在本机。")
        else:
            st.caption("分档只依据语料排名。文中次数仅作参考，不参与分档，无需 CEFR 分类模型。")
            if (
                index is not None
                and index.source == "coca"
                and exclude_top >= index.metadata["maximum_rank"]
            ):
                st.info(
                    "当前排除门槛已覆盖词表全部已知排名；筛选后可能仅剩未收录词。可导入更大的词表或降低门槛。"
                )
        st.divider()
        if mode == "cefr":
            st.caption("A1–A2 初学者 · B1–B2 独立使用者 · C1–C2 熟练使用者")

    reference_identity = (
        mode,
        index.fingerprint if index is not None else None,
        index.metadata.get("filename") if index is not None else None,
        cleanup.metadata["fingerprint"],
        cleanup_error,
        dictionary.fingerprint if dictionary else None,
        review_store.revision if review_store else None,
        review_error,
    )
    if st.session_state.get("reference_identity") != reference_identity:
        st.session_state.pop("analysis", None)
        st.session_state["reference_identity"] = reference_identity

    st.markdown(
        '<div class="book-label">READ MORE · LEARN WITH CONTEXT</div>', unsafe_allow_html=True
    )
    st.title("读懂故事，也读懂生词。")
    st.write(
        "一次上传多本英文书籍或多个字幕，合并词汇，按 CEFR 或语料库通用词频分类，连同原句和出处一起带走。"
    )
    if manage_library:
        render_library(LearningStore(root / "learning.sqlite3"), st.session_state.get("analysis"))
    if mode == "cefr" and not wordlist.exists():
        st.info("请先配置 CEFR 词表，然后刷新页面。")
        st.code(".\\setup.ps1", language="powershell")
        return
    uploads = st.file_uploader(
        "选择书籍或字幕（可多选）",
        type=list(SUPPORTED),
        accept_multiple_files=True,
        help="支持混合上传 TXT、EPUB、SRT、VTT、DOCX、文本 PDF、ASS/SSA；每个文件最多 100 MB。多文件合并分析，文中次数累计。",
    )
    if st.button("使用示例文本", type="secondary"):
        st.session_state["demo"] = True
    if uploads:
        files = [(upload.name, upload.getvalue()) for upload in uploads]
        st.session_state["demo"] = False
    elif st.session_state.get("demo"):
        demo = Path(__file__).resolve().parents[2] / "examples" / "demo.txt"
        files = [(demo.name, demo.read_bytes())]
    else:
        st.session_state.pop("analysis", None)
        st.session_state.pop("file_identity", None)
        st.markdown("#### 从原文到词汇表")
        columns = st.columns(3)
        for column, title, text in zip(
            columns,
            [
                "01 · 保留上下文",
                "02 · 按 CEFR 分组" if mode == "cefr" else "02 · 按语料排名分档",
                "03 · 导出学习清单",
            ],
            [
                "每个词保留原句和出处。",
                "默认展示 B1–C2，未知词保留待确认。"
                if mode == "cefr"
                else "每千词一档，默认排除前5000，保留未收录词。",
                "支持逐行 TXT、CSV、Excel 和完整 JSON。",
            ],
            strict=True,
        ):
            column.markdown(f"**{title}**")
            column.caption(text)
        return
    identity = batch_identity(files)
    if st.session_state.get("file_identity") != identity:
        st.session_state.pop("analysis", None)
        st.session_state["file_identity"] = identity
    documents = []
    errors = []
    with st.spinner(f"正在解析 {len(files)} 个文件…"):
        for name, content in files:
            try:
                documents.append(parse_upload(name, content))
            except ValueError as exc:
                errors.append(f"{name}：{exc}")
    for error in errors:
        st.error(error)
    if not documents:
        st.warning("没有成功解析的文件，请检查上述错误并重新上传。")
        return
    document = combine_documents(documents)
    name = document.name
    st.caption(
        f"已载入 {len(documents)} 个文件；相同原型和词性合并，文中次数累计，出处保留文件名。"
    )
    if errors:
        st.warning(f"有 {len(errors)} 个文件解析失败；本次仅分析其余 {len(documents)} 个成功文件。")
    for source_document in documents if st.session_state.get("result_view") != "阅读准备" else []:
        with st.expander(
            f"文本预览 · {source_document.name} · {len(source_document.segments):,} 个片段"
        ):
            st.text("\n\n".join(f"[{s.location}]\n{s.text}" for s in source_document.segments[:8]))
            for warning in source_document.warnings:
                st.warning(warning)
    configuration = (use_model, threshold, device)
    if message := st.session_state.pop("review_import_message", None):
        st.success(message)
    disabled = bool(cleanup_error or review_error) or (mode == "frequency" and index is None)
    clicked = st.button(
        "开始分析",
        type="primary",
        disabled=disabled,
    )
    reanalyze = st.session_state.pop("review_reanalyze", False)
    if (clicked or reanalyze) and not disabled:
        bar = st.progress(0.0, text="准备分析…")
        try:
            analyzer = load_analyzer()
            review = None
            if dictionary:
                analyzer = ReplayAnalyzer(
                    analyzer.version, review_occurrences(document, analyzer.version)
                )
                review = ReviewRun(dictionary, review_store, analyzer.version)

            def progress(fraction, message):
                bar.progress(fraction, text=message)

            if mode == "frequency":
                if index.source == "coca":
                    save_coca(index, root)
                result = analyze_frequency(
                    document, analyzer, index, progress, cleanup=cleanup, review=review
                )
            else:
                lexicon = load_lexicon(str(wordlist), wordlist.stat().st_mtime_ns)
                classifier = load_classifier(str(root / "model"), device) if use_model else None
                result = analyze(
                    document,
                    analyzer,
                    lexicon,
                    classifier,
                    PredictionCache(root / "predictions.sqlite3") if classifier else None,
                    threshold,
                    progress=progress,
                    cleanup=cleanup,
                    review=review,
                )
            result.warnings.extend(f"未纳入分析的文件：{error}" for error in errors)
            result.metadata["input_file_count"] = len(files)
            result.metadata["parse_errors"] = errors
            st.session_state["analysis"] = result
            st.session_state["analysis_configuration"] = configuration
            if manage_library:
                st.rerun()
        except Exception as exc:
            st.session_state.pop("analysis", None)
            st.error(f"分析未完成：{exc}")
        finally:
            bar.empty()
    result = st.session_state.get("analysis")
    if result is None:
        return
    if st.session_state.get("analysis_configuration") != configuration:
        st.info("分析设置已变更。下面仍为上次结果，点击“开始分析”可应用新设置。")
    st.divider()
    a, b, c, d = st.columns(4)
    a.metric("英文词语出现次数", f"{result.summary['occurrences']:,}")
    b.metric(
        "已分级词条" if mode == "cefr" else "已匹配语料词条",
        f"{result.summary['graded_entries' if mode == 'cefr' else 'ranked_entries']:,}",
    )
    c.metric(
        "待确认词条" if mode == "cefr" else "未收录词条",
        f"{result.summary['uncertain_entries' if mode == 'cefr' else 'unlisted_entries']:,}",
    )
    d.metric("默认隐藏的专有名词", f"{result.summary['proper_entries']:,}")
    st.caption("词条按词形原型和词性合并，CEFR 模式额外区分等级。统计覆盖成功解析的全部文件。")
    if result.metadata.get("cleanup", {}).get("enabled") or "review" in result.metadata:
        st.caption(
            f"作品词汇清理：原文总出现 {result.summary['occurrences']:,} 次 = "
            f"已排除 {result.summary['excluded_occurrences']:,} 次 + "
            f"保留 {result.summary['retained_occurrences']:,} 次。"
        )
    if mode == "frequency":
        st.info(
            f"分档来源：{result.metadata['frequency']['label']}。原文出现次数不影响语料排名；未收录不等于排名超过20K。"
        )
    for warning in result.warnings:
        st.info(warning)
    view = st.radio("结果视图", ("全文词表", "阅读准备"), horizontal=True, key="result_view")
    query_col, sort_col = st.columns([3, 1])
    query = query_col.text_input("搜索单词", placeholder="输入单词或原始词形…")
    sort = sort_col.selectbox(
        "排序",
        ("难度 → 词频", "词频从高到低", "字母顺序")
        if mode == "cefr"
        else ("语料排名（常见→少见）", "文中次数从高到低", "字母顺序"),
    )
    if mode == "frequency":
        bands = st.multiselect(
            "显示频段", FREQUENCY_BANDS, default=list(FREQUENCY_BANDS), key="frequency_bands"
        )
        entries = result.filtered_frequency(
            exclude_top, include_unlisted, include_proper, query, bands
        )
    else:
        entries = result.filtered(minimum, include_uncertain, include_proper, query)
    if sort in ("词频从高到低", "文中次数从高到低"):
        entries.sort(key=lambda entry: (-entry.count, entry.lemma))
    elif sort == "字母顺序":
        entries.sort(key=lambda entry: (entry.lemma, entry.pos))
    st.caption(
        f"当前显示 {len(entries):,} 个词条。"
        + (
            "模型概率列为该词条内最低模型概率；查表结果留空。"
            if mode == "cefr"
            else f"已隐藏语料排名前 {exclude_top:,}；语料排名越小表示越常见。"
        )
    )
    if view == "阅读准备":
        render_preparation(result, entries, LearningStore(root / "learning.sqlite3"))
        return
    if entries and mode == "frequency":
        st.dataframe(
            rows(entries, mode),
            hide_index=True,
            width="stretch",
            column_config={"语料排名": st.column_config.NumberColumn(format="%d")},
        )
    elif entries:
        labels = ["全部"] + list(LEVELS[LEVELS.index(minimum) :]) + ["待确认"]
        subsets = (
            [entries]
            + [
                [e for e in entries if e.level == level]
                for level in LEVELS[LEVELS.index(minimum) :]
            ]
            + [[e for e in entries if e.level is None and not e.proper]]
        )
        if include_proper:
            labels.append("专有名词")
            subsets.append([e for e in entries if e.proper])
        tabs = st.tabs(labels)
        for tab, subset in zip(tabs, subsets, strict=True):
            with tab:
                st.dataframe(
                    rows(subset),
                    hide_index=True,
                    width="stretch",
                    column_config={"最低模型概率": st.column_config.NumberColumn(format="%.2f")},
                )
    else:
        st.info("当前筛选条件下没有词条，可以调整筛选门槛或显示未评级/未收录词。")
    if "review" in result.metadata:
        render_review(result, review_store)
    st.markdown("#### 导出词汇表")
    scope = st.radio(
        "导出范围",
        (
            "当前筛选结果",
            "完整结果（含初学者词和专有名词）"
            if mode == "cefr"
            else "完整结果（含已隐藏的常用词和专有名词）",
        ),
        horizontal=True,
    )
    selected = entries if scope == "当前筛选结果" else result.entries
    prefix = Path(name).stem
    if mode == "frequency":
        prefix += f".frequency-{result.metadata['frequency']['source']}"
    txt_col, csv_col, xlsx_col, json_col = st.columns(4)
    txt_col.download_button("下载 TXT", txt_bytes(selected), f"{prefix}.txt", "text/plain")
    csv_col.download_button("下载 CSV", csv_bytes(selected, mode=mode), f"{prefix}.csv", "text/csv")
    xlsx_col.download_button(
        "下载 Excel",
        xlsx_bytes(result, selected),
        f"{prefix}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    json_col.download_button(
        "下载 JSON",
        json_bytes(result, entries if scope == "当前筛选结果" else None),
        f"{prefix}.json",
        "application/json",
    )
    st.caption("TXT 每行一个词形原型，无标题、无等级；同名单词去重，顺序与导出范围一致。")
    if result.metadata.get("cleanup", {}).get("enabled") or "review" in result.metadata:
        st.caption("主词表的当前筛选和完整结果均不包含清理排除词；Excel 和 JSON 另附完整排除记录。")
        with st.expander(f"已排除记录 · {result.summary['excluded_occurrences']:,} 次"):
            if result.excluded_entries:
                st.dataframe(
                    excluded_rows(result.excluded_entries), hide_index=True, width="stretch"
                )
            else:
                st.info("没有词语命中当前排除名单。")


if __name__ == "__main__":
    main()
