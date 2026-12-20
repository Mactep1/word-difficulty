from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[1]
    (tmp_path / "words.csv").write_text(
        "word,type,CEFR\ninvestigate,verb,B1\nmechanism,noun,B2\nabolish,verb,C2\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path))
    return AppTest.from_file(str(root / "src/word_difficulty/app.py"), default_timeout=60).run()


def test_demo_analyze_filter_and_export(app):
    assert not app.exception
    next(button for button in app.button if button.label == "使用示例文本").click().run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    assert len(app.metric) == 4
    assert app.dataframe
    assert any(button.label == "下载 TXT" for button in app.get("download_button"))
    app.sidebar.selectbox[0].select("C2").run()
    assert not app.exception
    assert "abolish" in app.dataframe[0].value["单词"].tolist()
    assert "investigate" not in app.dataframe[0].value["单词"].tolist()


def test_multiple_uploads_merge_counts_and_invalidate_results_on_remove_or_change(app):
    text = ("book.txt", b"We investigate mechanisms.", "text/plain")
    subtitle = (
        "movie.srt",
        b"1\n00:00:01,000 --> 00:00:02,000\nWe investigate mechanisms.\n",
        "text/plain",
    )
    assert app.file_uploader[0].accept_multiple_files
    app.file_uploader[0].set_value([text, subtitle]).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    entry = next(entry for entry in result.entries if entry.lemma == "investigate")
    assert entry.count == 2
    assert entry.file_counts == {"book.txt": 1, "movie.srt": 1}
    assert result.summary["file_count"] == 2
    assert result.metadata["input_file_count"] == 2
    assert any(button.label == "下载 TXT" for button in app.get("download_button"))
    app.file_uploader[0].set_value(
        [
            text,
            (
                "movie.srt",
                b"1\n00:00:01,000 --> 00:00:02,000\nWe abolish mechanisms.\n",
                "text/plain",
            ),
        ]
    ).run()
    assert not app.metric
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    assert (
        next(
            entry for entry in app.session_state["analysis"].entries if entry.lemma == "investigate"
        ).count
        == 1
    )
    app.file_uploader[0].set_value([text]).run()
    assert not app.metric
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert app.session_state["analysis"].filename == "book.txt"
    app.file_uploader[0].clear().run()
    assert not app.metric
    assert not app.exception


def test_corrupt_upload_does_not_block_valid_files_or_silently_disappear(app):
    app.file_uploader[0].set_value(
        [
            ("good.txt", b"We investigate mechanisms.", "text/plain"),
            ("broken.epub", b"not an epub", "application/epub+zip"),
        ]
    ).run()
    assert any("broken.epub" in error.value for error in app.error)
    assert any("仅分析其余 1 个成功文件" in warning.value for warning in app.warning)
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    assert result.metadata["source_files"] == ["good.txt"]
    assert result.metadata["input_file_count"] == 2
    assert len(result.metadata["parse_errors"]) == 1
    assert any("broken.epub" in warning for warning in result.warnings)


def test_all_failed_uploads_disable_analysis_and_remove_previous_results(app):
    app.file_uploader[0].set_value(("good.txt", b"We investigate mechanisms.", "text/plain")).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert app.metric
    app.file_uploader[0].set_value(
        [
            ("broken.epub", b"broken", "application/epub+zip"),
            ("empty.txt", b"", "text/plain"),
        ]
    ).run()
    assert not app.exception
    assert len(app.error) == 2
    assert not app.metric
    assert not any(button.label == "开始分析" for button in app.button)


def test_frequency_without_cefr_data_filters_and_invalidates_when_source_changes(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path))
    root = Path(__file__).resolve().parents[1]
    app = AppTest.from_file(str(root / "src/word_difficulty/app.py"), default_timeout=60).run()
    app.sidebar.radio(key="analysis_mode").set_value("frequency").run()
    assert not app.exception
    assert not any("请先配置 CEFR" in item.value for item in app.info)
    assert not app.toggle  # No model setting is needed.
    next(item for item in app.file_uploader if item.accept_multiple_files).set_value(
        [
            ("book.txt", b"We investigate mechanisms.", "text/plain"),
            ("movie.txt", b"We investigate mechanisms.", "text/plain"),
        ]
    ).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    assert result.mode == "frequency"
    assert result.metadata["frequency"]["source"] == "wordfreq"
    assert result.summary["file_count"] == 2
    assert next(e for e in result.entries if e.lemma == "mechanism").count == 2
    assert len(app.get("download_button")) == 4
    app.sidebar.select_slider(key="exclude_top").set_value(0).run()
    assert app.session_state["analysis"] is result
    assert "investigate" in app.dataframe[0].value["单词"].tolist()
    app.sidebar.selectbox(key="frequency_source").select("coca").run()
    assert not app.metric
    assert next(button for button in app.button if button.label == "开始分析").disabled
    reference = next(item for item in app.file_uploader if item.key == "coca_reference")
    reference.set_value(("ranks.csv", b"rank,lemma\n5001,mechanism\n", "text/csv")).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    assert result.metadata["frequency"]["source"] == "coca"
    assert next(e for e in result.entries if e.lemma == "mechanism").frequency_rank == 5001
    assert next(e for e in result.entries if e.lemma == "investigate").frequency_rank is None
    next(item for item in app.file_uploader if item.key == "coca_reference").set_value(
        ("ranks.csv", b"rank,lemma\n1001,mechanism\n", "text/csv")
    ).run()
    assert not app.metric
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert (
        next(
            e for e in app.session_state["analysis"].entries if e.lemma == "mechanism"
        ).frequency_rank
        == 1001
    )
    app.sidebar.radio(key="analysis_mode").set_value("cefr").run()
    assert not app.metric
    assert any("请先配置 CEFR" in item.value for item in app.info)


def test_invalid_coca_disables_analysis(app):
    app.sidebar.radio(key="analysis_mode").set_value("frequency").run()
    app.sidebar.selectbox(key="frequency_source").select("coca").run()
    next(item for item in app.file_uploader if item.key == "coca_reference").set_value(
        ("bad.csv", b"rank,lemma\n-1,word\n", "text/csv")
    ).run()
    next(button for button in app.button if button.label == "使用示例文本").click().run()
    assert app.error
    assert not app.exception
    assert next(button for button in app.button if button.label == "开始分析").disabled


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_cleanup_profile_custom_lists_and_result_invalidation(app, mode):
    if mode == "frequency":
        app.sidebar.radio(key="analysis_mode").set_value(mode).run()
    next(item for item in app.file_uploader if item.accept_multiple_files).set_value(
        [
            ("book.txt", b"Lumos! Muggles investigate mechanisms.", "text/plain"),
            ("movie.txt", b"Lumos! Muggles investigate mechanisms.", "text/plain"),
        ]
    ).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    original = app.session_state["analysis"]
    assert not original.excluded_entries
    app.sidebar.selectbox(key="cleanup_profile").select("harry-potter").run()
    assert not app.metric
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    assert result.summary["excluded_occurrences"] == 4
    assert {form.lower() for e in result.entries for form in e.forms}.isdisjoint(
        {"lumos", "muggles"}
    )
    assert any(item.label.startswith("已排除记录") for item in app.expander)
    assert any("已排除 4 次" in item.value for item in app.caption)
    assert len(app.get("download_button")) == 4
    app.sidebar.checkbox(key="cleanup_custom_enabled").check().run()
    app.sidebar.text_area(key="cleanup_words").input("mechanisms").run()
    assert not app.metric
    next(item for item in app.file_uploader if item.key == "cleanup_file").set_value(
        ("exclude.txt", b"\xef\xbb\xbfinvestigate\nLUMOS\n", "text/plain")
    ).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    assert result.summary["occurrences"] == result.summary["excluded_occurrences"] == 8
    assert result.summary["retained_occurrences"] == 0
    assert not result.entries
    assert len(app.get("download_button")) == 4
    assert {e.category for e in result.excluded_entries} == {"spell", "fictional", "custom"}
    next(item for item in app.file_uploader if item.key == "cleanup_file").clear().run()
    assert not app.metric
    app.sidebar.checkbox(key="cleanup_custom_enabled").uncheck().run()
    app.sidebar.selectbox(key="cleanup_profile").select(None).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    assert app.session_state["analysis"].entries == original.entries


def test_invalid_custom_cleanup_clears_results_and_blocks_analysis(app):
    next(button for button in app.button if button.label == "使用示例文本").click().run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    app.sidebar.checkbox(key="cleanup_custom_enabled").check().run()
    app.sidebar.text_area(key="cleanup_words").input("two words").run()
    assert not app.exception
    assert not app.metric
    assert any("排除名单第 1 行" in item.value for item in app.error)
    assert next(button for button in app.button if button.label == "开始分析").disabled
    app.sidebar.text_area(key="cleanup_words").input("word").run()
    next(item for item in app.file_uploader if item.key == "cleanup_file").set_value(
        ("bad.txt", b"\xff\xfe", "text/plain")
    ).run()
    assert any("UTF-8" in item.value for item in app.error)
    assert next(button for button in app.button if button.label == "开始分析").disabled


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_dictionary_review_keep_exclude_correct_and_reuse_in_ui(app, dictionary, mode):
    if mode == "frequency":
        app.sidebar.radio(key="analysis_mode").set_value(mode).run()
    app.sidebar.checkbox(key="dictionary_review").check().run()
    assert not app.exception
    next(item for item in app.file_uploader if item.accept_multiple_files).set_value(
        ("book.txt", b"Lumos! A xyzzword appeared. We investigate mechanisms.", "text/plain")
    ).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    unknown = next(entry for entry in result.review_entries if "xyzzword" in entry.forms)
    assert any(entry.lemma == "xyzzword" for entry in result.entries)
    assert len(app.get("download_button")) == 5
    app.selectbox(key="review_selection").select(unknown.id).run()
    app.radio(key=f"decision_{unknown.id}").set_value("exclude").run()
    app.text_input(key=f"note_{unknown.id}").input("人工确认排除").run()
    app.button(key="save_review").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    assert result.summary["excluded_occurrences"] == 1
    assert not any(entry.lemma == "xyzzword" for entry in result.entries)
    assert result.excluded_entries[0].reason == "人工确认排除"
    lumos = next(entry for entry in result.review_entries if "Lumos" in entry.forms)
    app.selectbox(key="review_selection").select(lumos.id).run()
    app.radio(key=f"decision_{lumos.id}").set_value("correct").run()
    app.text_input(key=f"lemma_{lumos.id}").input("mechanism").run()
    app.selectbox(key=f"pos_{lumos.id}").select("NOUN").run()
    app.button(key="save_review").click().run()
    assert not app.exception
    result = app.session_state["analysis"]
    mechanism = next(entry for entry in result.entries if entry.lemma == "mechanism")
    assert mechanism.count == 2
    assert {"Lumos", "mechanisms"} == set(mechanism.forms)
    app.checkbox(key="review_pending_only").uncheck().run()
    app.selectbox(key="review_selection").select(unknown.id).run()
    app.radio(key=f"decision_{unknown.id}").set_value("keep").run()
    app.button(key="save_review").click().run()
    assert not app.exception
    assert app.session_state["analysis"].summary["excluded_occurrences"] == 0
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    assert (
        next(
            entry for entry in app.session_state["analysis"].entries if entry.lemma == "mechanism"
        ).count
        == 2
    )
    app.sidebar.checkbox(key="dictionary_review").uncheck().run()
    assert not app.metric
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    assert not app.session_state["analysis"].review_entries
    assert (
        next(
            entry for entry in app.session_state["analysis"].entries if entry.lemma == "mechanism"
        ).count
        == 1
    )


def test_missing_dictionary_requires_setup_without_blocking_other_modes(app):
    app.sidebar.checkbox(key="dictionary_review").check().run()
    assert not app.exception
    assert app.button(key="setup_dictionary")
    next(button for button in app.button if button.label == "使用示例文本").click().run()
    assert next(button for button in app.button if button.label == "开始分析").disabled
    app.sidebar.checkbox(key="dictionary_review").uncheck().run()
    assert not next(button for button in app.button if button.label == "开始分析").disabled
