import json

from word_difficulty.cli import main


def test_cli_preserves_outputs_for_same_name_different_formats(tmp_path, monkeypatch):
    resources = tmp_path / "resources"
    resources.mkdir()
    (resources / "words.csv").write_text(
        "word,type,CEFR\ninvestigate,verb,B1\nmechanism,noun,B2\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(resources))
    text = tmp_path / "story.txt"
    text.write_text("We investigate mechanisms.", encoding="utf-8")
    subtitle = tmp_path / "story.srt"
    subtitle.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\nWe investigate mechanisms.\n", encoding="utf-8"
    )
    output = tmp_path / "output"
    assert main(["analyze", str(text), "-o", str(output)]) == 0
    assert main(["analyze", str(subtitle), "-o", str(output)]) == 0
    assert (output / "story.txt.csv").exists()
    assert (output / "story.srt.csv").exists()
    text_analysis = json.loads((output / "story.txt.complete.json").read_bytes())
    subtitle_analysis = json.loads((output / "story.srt.complete.json").read_bytes())
    assert text_analysis["filename"] == "story.txt"
    assert subtitle_analysis["filename"] == "story.srt"
    for name in ("story.txt", "story.srt"):
        words = (output / f"{name}.txt").read_text(encoding="utf-8").splitlines()
        assert {"investigate", "mechanism"} <= set(words)
        assert len(words) == len(set(words))
        assert "mechanisms" not in words


def test_frequency_cli_runs_without_cefr_resources_and_keeps_modes_separate(tmp_path, monkeypatch):
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path / "no-cefr"))
    text = tmp_path / "story.txt"
    text.write_text("We investigate mechanisms.", encoding="utf-8")
    reference = tmp_path / "reference.tsv"
    reference.write_text("rank\tlemma\n5000\tinvestigate\n5001\tmechanism\n", encoding="utf-8")
    output = tmp_path / "output"
    args = ["analyze", str(text), "-o", str(output), "--mode", "frequency"]
    assert main(args) == 0
    assert (
        main(
            args
            + [
                "--frequency-source",
                "coca",
                "--frequency-list",
                str(reference),
                "--exclude-unlisted",
            ]
        )
        == 0
    )
    assert (output / "story.txt.frequency-wordfreq.csv").exists()
    assert (output / "story.txt.frequency-coca.txt").read_text(encoding="utf-8") == "mechanism\n"
    payload = json.loads((output / "story.txt.frequency-coca.complete.json").read_bytes())
    assert payload["metadata"]["frequency"]["source"] == "coca"
    assert {e["lemma"]: e["frequency_rank"] for e in payload["entries"]}["investigate"] == 5000
    assert not (output / "story.txt.csv").exists()
    assert list((tmp_path / "no-cefr" / "frequency").glob("*.json"))


def test_frequency_cli_rejects_missing_reference_or_negative_threshold(tmp_path):
    text = tmp_path / "story.txt"
    text.write_text("A story.", encoding="utf-8")
    args = ["analyze", str(text), "--mode", "frequency"]
    assert main(args + ["--frequency-source", "coca"]) == 1
    assert main(args + ["--exclude-top", "-1"]) == 1


def test_cleanup_cli_exports_clean_main_list_and_separate_audit(tmp_path, monkeypatch):
    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path / "data"))
    source = tmp_path / "story.txt"
    source.write_text("Lumos! Muggles investigate mechanisms.", encoding="utf-8")
    exclude = tmp_path / "exclude.txt"
    exclude.write_text("\ufeffmechanisms\n", encoding="utf-8")
    output = tmp_path / "output"
    args = [
        "analyze",
        str(source),
        "--mode",
        "frequency",
        "--exclude-top",
        "0",
        "--include-proper",
        "-o",
        str(output),
    ]
    assert main(args + ["--cleanup-profile", "harry-potter", "--exclude-list", str(exclude)]) == 0
    payload = json.loads((output / "story.txt.frequency-wordfreq.complete.json").read_bytes())
    assert payload["summary"]["excluded_occurrences"] == 3
    assert {e["category"] for e in payload["excluded_entries"]} == {"spell", "fictional", "custom"}
    assert (output / "story.txt.frequency-wordfreq.txt").read_text(
        encoding="utf-8"
    ) == "investigate\n"
    assert main(args + ["--exclude-list", str(tmp_path / "missing.txt")]) == 1


def test_cli_dictionary_review_import_and_reanalysis(dictionary, tmp_path, monkeypatch):
    import csv
    import io

    monkeypatch.setenv("WORD_DIFFICULTY_DATA", str(tmp_path))
    assert main(["setup-dictionary", "--source", str(tmp_path / "dictionary-source.csv")]) == 0
    source = tmp_path / "story.txt"
    source.write_text("A xyzzword appeared. We investigate mechanisms.", encoding="utf-8")
    output = tmp_path / "output"
    args = ["analyze", str(source), "--mode", "frequency", "--dictionary-review", "-o", str(output)]
    assert main(args) == 0
    table = output / "story.txt.frequency-wordfreq.review.csv"
    records = list(csv.DictReader(io.StringIO(table.read_text(encoding="utf-8-sig"))))
    next(record for record in records if record["word"] == "xyzzword")["decision"] = "exclude"
    with table.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=records[0])
        writer.writeheader()
        writer.writerows(records)
    assert main(["import-review", str(table)]) == 0
    assert main(args) == 0
    payload = json.loads((output / "story.txt.frequency-wordfreq.complete.json").read_bytes())
    assert not any(entry["lemma"] == "xyzzword" for entry in payload["entries"])
    assert payload["summary"]["excluded_occurrences"] == 1
