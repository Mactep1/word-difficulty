from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from word_difficulty.learning import LearningStore


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path))
    (tmp_path / "words.csv").write_text(
        "word,type,CEFR\ninvestigate,verb,B1\nmechanism,noun,B2\n", encoding="utf-8"
    )
    root = Path(__file__).resolve().parents[1]
    return AppTest.from_file(str(root / "src/word_difficulty/app.py"), default_timeout=60).run()


def analyze_subtitles(app, mode):
    if mode == "frequency":
        app.sidebar.radio(key="analysis_mode").set_value(mode).run()
        app.sidebar.select_slider(key="exclude_top").set_value(0).run()
    content = b"1\n00:00:01,000 --> 00:00:02,000\nWe investigate mechanisms.\n\n2\n00:10:01,000 --> 00:10:02,000\nWe investigate mechanisms.\n\n3\n00:20:01,000 --> 00:20:02,000\nWe investigate mechanisms near FUTURE_SECRET.\n"
    next(item for item in app.file_uploader if item.accept_multiple_files).set_value(
        ("movie.srt", content, "text/plain")
    ).run()
    next(button for button in app.button if button.label == "开始分析").click().run()
    assert not app.exception
    return app.session_state["analysis"]


@pytest.mark.parametrize("mode", ["cefr", "frequency"])
def test_preparation_filters_without_reanalysis_and_saves_progress(app, tmp_path, mode):
    original = analyze_subtitles(app, mode)
    app.radio(key="result_view").set_value("阅读准备").run()
    assert not app.exception
    assert app.session_state["analysis"] is original
    assert any(button.label == "预习 JSON" for button in app.get("download_button"))
    assert not any("FUTURE_SECRET" in item.value for item in app.text)
    assert not any(
        "例句" in frame.value and frame.value["例句"].str.contains("FUTURE_SECRET").any()
        for frame in app.dataframe
    )
    assert "mechanism" in app.dataframe[-1].value["单词"].tolist()
    app.multiselect(key="prep_mark_words").select(("mechanism", "NOUN")).run()
    app.button(key="prep_mark_save").click().run()
    assert not app.exception
    assert app.session_state["analysis"] is original
    assert LearningStore(tmp_path / "learning.sqlite3").words()[("mechanism", "NOUN")] == "known"
    assert "mechanism" not in app.dataframe[-1].value["单词"].tolist()
    app.checkbox(key="prep_hide_known").uncheck().run()
    assert "mechanism" in app.dataframe[-1].value["单词"].tolist()
    app.checkbox(key="prep_reveal").check().run()
    assert app.dataframe[-1].value["例句"].str.contains("We investigate").any()
    assert not app.dataframe[-1].value["例句"].str.contains("FUTURE_SECRET").any()
    progress = next(item for item in app.selectbox if item.label == "已读到")
    progress.select(1).run()
    app.button(key="prep_save_progress").click().run()
    units = original.metadata["reading"]["units"]
    assert LearningStore(tmp_path / "learning.sqlite3").progress(units) == 1
    assert any("00:10–00:20" in caption.value for caption in app.caption)
    app.selectbox(key="prep_scope").select("连续单元").run()
    assert not app.exception
    app.radio(key="prep_goal").set_value("general").run()
    app.selectbox(key="prep_size").select("自定义").run()
    app.number_input(key="prep_budget").set_value(1).run()
    assert len(app.dataframe[-1].value) == 1
    assert app.session_state["analysis"] is original
    app.radio(key="result_view").set_value("全文词表").run()
    assert not app.exception
    assert any(button.label == "下载 Excel" for button in app.get("download_button"))
    assert any(entry.lemma == "mechanism" for entry in original.entries)


def test_personal_library_available_before_upload_and_keeps_analysis(app, tmp_path):
    app.sidebar.checkbox(key="manage_library").check().run()
    app.text_input(key="knowledge_word").input("book").run()
    app.selectbox(key="knowledge_pos").select("NOUN").run()
    app.button(key="knowledge_save").click().run()
    assert not app.exception
    assert LearningStore(tmp_path / "learning.sqlite3").words() == {("book", "NOUN"): "known"}
    next(item for item in app.file_uploader if item.key == "knowledge_import").set_value(
        ("words.csv", b"word,pos,status\nbook,VERB,unknown\n", "text/csv")
    ).run()
    app.button(key="knowledge_import_apply").click().run()
    assert not app.exception
    assert LearningStore(tmp_path / "learning.sqlite3").words()[("book", "VERB")] == "unknown"
    original = analyze_subtitles(app, "cefr")
    app.multiselect(key="knowledge_batch").select(("mechanism", "NOUN")).run()
    app.button(key="knowledge_batch_save").click().run()
    assert app.session_state["analysis"] is original
    assert LearningStore(tmp_path / "learning.sqlite3").words()[("mechanism", "NOUN")] == "known"
    app.sidebar.checkbox(key="manage_library").uncheck().run()
    assert app.session_state["analysis"] is original
    assert not app.exception


def test_legacy_result_says_reanalyze_instead_of_inventing_unit_counts(app):
    analyze_subtitles(app, "cefr")
    app.session_state["analysis"].metadata.pop("reading")
    app.radio(key="result_view").set_value("阅读准备").run()
    assert not app.exception
    assert any("缺少阅读单元统计" in info.value for info in app.info)
