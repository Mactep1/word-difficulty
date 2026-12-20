"""Streamlit views; storage and recommendation logic live in learning.py."""

import streamlit as st

from .export import csv_bytes, json_bytes, rows, txt_bytes, xlsx_bytes
from .learning import POSITIONS, STATUSES, LearningStore, build_plan
from .reading import partition_fingerprint


def render_library(store: LearningStore, analysis=None):
    with st.expander("个人词库管理", expanded=True):
        st.caption(
            "按原型词＋词性记录，暂不区分同词性的不同词义。认识 book 的名词，不会自动标记它的动词。"
        )
        words = store.words()
        query = st.text_input("搜索个人词库", key="knowledge_query").strip().casefold()
        st.dataframe(
            [
                {"单词": word, "词性": pos, "掌握状态": STATUSES[status]}
                for (word, pos), status in words.items()
                if not query or query in word
            ],
            hide_index=True,
            width="stretch",
        )
        word_col, pos_col, status_col = st.columns([2, 1, 1])
        word = word_col.text_input("原型词", key="knowledge_word")
        pos = pos_col.selectbox("个人词库词性", POSITIONS, key="knowledge_pos")
        status = status_col.selectbox(
            "掌握状态", list(STATUSES), index=1, format_func=STATUSES.get, key="knowledge_status"
        )
        if st.button("保存单词状态", key="knowledge_save"):
            try:
                store.save_words([{"word": word, "pos": pos, "status": status}])
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        if analysis is not None:
            options = sorted({(entry.lemma, entry.pos) for entry in analysis.entries})
            selected = st.multiselect(
                "批量标记本次分析的词",
                options,
                format_func=lambda item: f"{item[0]} / {item[1]}",
                key="knowledge_batch",
            )
            if st.button("应用所选掌握状态", key="knowledge_batch_save", disabled=not selected):
                store.save_words(
                    [{"word": word, "pos": pos, "status": status} for word, pos in selected]
                )
                st.rerun()
        uploaded = st.file_uploader("导入个人词库 CSV", type=["csv"], key="knowledge_import")
        st.caption(
            "UTF-8 CSV：word,pos,status；status 使用 known、fuzzy、unknown 或 unmarked（撤销）。导入词条会覆盖相同原型与词性的旧状态。"
        )
        if st.button("应用个人词库 CSV", key="knowledge_import_apply", disabled=uploaded is None):
            try:
                store.import_csv(uploaded.getvalue())
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        st.download_button("导出个人词库 CSV", store.export_csv(), "个人词库.csv", "text/csv")


def render_preparation(result, candidates, store: LearningStore):
    units = result.metadata.get("reading", {}).get("units", [])
    st.markdown("#### 阅读准备")
    if not units:
        st.info("此结果缺少阅读单元统计，请重新点击“开始分析”。")
        return
    sources = list(dict.fromkeys(unit["source_file"] for unit in units))
    source = st.selectbox("选择预习文件", sources, key="prep_source")
    source_units = [unit for unit in units if unit["source_file"] == source]
    partition = partition_fingerprint(source_units)
    token = source_units[0]["book_id"] + partition
    saved = store.progress(source_units)
    position = st.selectbox(
        "已读到",
        list(range(len(source_units) + 1)),
        index=saved,
        format_func=lambda value: (
            "尚未开始" if value == 0 else f"第 {value} 单元 · {source_units[value - 1]['label']}"
        ),
        key=f"prep_progress_{token}",
    )
    if st.button("保存阅读进度", key="prep_save_progress"):
        store.save_progress(source_units, position)
        st.success("阅读进度已保存在本机。")
    scope = st.selectbox("预习范围", ("下一单元", "连续单元", "整份文件"), key="prep_scope")
    if scope == "下一单元":
        if position >= len(source_units):
            st.info("当前文件已标记为读完，可选择连续单元或整份文件复习。")
            return
        selected_units = [source_units[position]]
    elif scope == "连续单元":
        start = st.selectbox(
            "起始单元",
            list(range(1, len(source_units) + 1)),
            index=min(position, len(source_units) - 1),
            format_func=lambda value: f"{value} · {source_units[value - 1]['label']}",
            key=f"prep_start_{token}",
        )
        count = st.number_input(
            "连续单元数",
            min_value=1,
            max_value=len(source_units) - start + 1,
            value=1,
            step=1,
            key=f"prep_length_{token}_{start}",
        )
        selected_units = source_units[start - 1 : start - 1 + count]
    else:
        selected_units = source_units
    st.caption(
        "本次范围：" + "；".join(f"{unit['index']} · {unit['label']}" for unit in selected_units)
    )
    st.caption(
        "EPUB 按正文文件顺序划分，其他文本约每2000英文词一段，字幕按10分钟窗口。单元不一定等同于书中的正式章节。"
    )
    goal = st.radio(
        "推荐目标",
        ("book", "general"),
        format_func=lambda value: "当前阅读优先" if value == "book" else "通用积累优先",
        horizontal=True,
        key="prep_goal",
    )
    size = st.selectbox("推荐数量", ("前20", "前50", "自定义"), key="prep_size")
    budget = (
        st.number_input("自定义词数", 1, 1000, 20, key="prep_budget")
        if size == "自定义"
        else (20 if size == "前20" else 50)
    )
    hide_known = st.checkbox("隐藏已认识词", value=True, key="prep_hide_known")
    reveal = st.checkbox("显示本次预习范围的未读例句", value=False, key="prep_reveal")
    plan = build_plan(
        result,
        candidates,
        selected_units,
        store.words(),
        read_position=position,
        hide_known=hide_known,
        reveal_examples=reveal,
        goal=goal,
        budget=budget,
    )
    st.caption(
        f"候选 {plan.candidate_count:,} 个原型＋词性，推荐 {len(plan.recommendations):,} 个。通用参考来源：{plan.rank_source}。沿用上方等级、频段及搜索筛选，专名不参与推荐。"
    )
    denominator = plan.ordinary_occurrences
    baseline = 100 * plan.known_occurrences / denominator if denominator else 0
    gain = 100 * plan.selected_occurrences / denominator if denominator else 0
    st.write(
        f"若学会这组词，预计减少 {plan.selected_occurrences:,} 次陌生词出现；普通词语覆盖估计 {baseline:.2f}% → {baseline + gain:.2f}%（+{gain:.2f} 个百分点）。"
    )
    st.caption(
        "仅估算当前范围普通词语的出现次数覆盖；专名和清理排除词另计，不代表理解率。未标记、模糊、不认识暂按未掌握计算。"
    )
    table = rows(plan.analysis.entries, result.mode)
    for row, recommendation in zip(table, plan.recommendations, strict=True):
        row.update(
            {
                "掌握状态": STATUSES[recommendation.status],
                "出现单元数": recommendation.unit_count,
                "本文件次数": recommendation.book_count,
                "推荐理由": recommendation.reason,
            }
        )
    if table:
        st.dataframe(table, hide_index=True, width="stretch")
        keys = [(r.entry.lemma, r.entry.pos) for r in plan.recommendations]
        selected = st.multiselect(
            "标记预习清单中的词",
            keys,
            format_func=lambda item: f"{item[0]} / {item[1]}",
            key="prep_mark_words",
        )
        status = st.selectbox(
            "预习词掌握状态",
            list(STATUSES),
            index=1,
            format_func=STATUSES.get,
            key="prep_mark_status",
        )
        if st.button("保存预习词状态", disabled=not selected, key="prep_mark_save"):
            store.save_words(
                [{"word": word, "pos": pos, "status": status} for word, pos in selected]
            )
            st.rerun()
    else:
        st.info("当前范围与筛选条件下没有推荐词，可调整筛选或显示已认识词。")
    st.caption("预习导出仅含本次清单，例句遵循当前显示设置；完整清理审计仍在全文词表中查看。")
    prefix = plan.analysis.filename
    a, b, c, d = st.columns(4)
    a.download_button("预习 TXT", txt_bytes(plan.analysis.entries), f"{prefix}.txt", "text/plain")
    b.download_button(
        "预习 CSV", csv_bytes(plan.analysis.entries, mode=result.mode), f"{prefix}.csv", "text/csv"
    )
    c.download_button(
        "预习 Excel",
        xlsx_bytes(plan.analysis),
        f"{prefix}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    d.download_button("预习 JSON", json_bytes(plan.analysis), f"{prefix}.json", "application/json")
