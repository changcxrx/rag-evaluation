from __future__ import annotations

import pytest

from eval_dataset.errors import DatasetImportError, UnsupportedFileFormat
from eval_dataset.importer import normalize_case, parse_file


def test_parse_jsonl_normalizes_legacy_fields():
    parsed = parse_file(
        "cases.jsonl",
        b'{"question":"Q","answer":"A","metadata":{"source":"legacy"}}\n',
    )

    assert parsed.file_format == "jsonl"
    assert len(parsed.cases) == 1
    case = parsed.cases[0]
    assert case.sample_id == "case-1"
    assert case.input == "Q"
    assert case.expected_output == "A"
    assert case.additional_metadata == {"source": "legacy"}
    assert parsed.dataset_hash.startswith("sha256:")
    assert len(parsed.dataset_hash) == 71


def test_parse_json_accepts_single_case_and_context_strings():
    parsed = parse_file(
        "case.json",
        b'{"input":"Q","context":"[\\"chunk\\"]","additional_metadata":"{\\"x\\":1}"}',
    )

    assert parsed.cases[0].context == ["chunk"]
    assert parsed.cases[0].additional_metadata == {"x": 1}


@pytest.mark.parametrize(
    ("content", "field", "reason"),
    [
        (b'{"input":""}\n', "input", "input must be a non-empty string"),
        (b'{"input":"x","context":{}}\n', "context", "context must be a JSON array"),
        (
            b'{"input":"x","additional_metadata":[]}\n',
            "additional_metadata",
            "additional_metadata must be a JSON object",
        ),
        (b'{"input":"x","expected_output":1}\n', "expected_output", "must be a string"),
        (b"[]\n", "case", "case must be an object"),
        (b'{"input":"x"}\nnot-json\n', "json", "invalid JSON"),
    ],
)
def test_parse_rejects_invalid_cases(content, field, reason):
    with pytest.raises(DatasetImportError) as error:
        parse_file("cases.jsonl", content)

    assert error.value.issues[0].field == field
    assert reason in error.value.issues[0].reason


def test_parse_detects_duplicate_sample_ids_and_empty_files():
    with pytest.raises(DatasetImportError) as duplicate:
        parse_file(
            "cases.jsonl",
            b'{"sample_id":"same","input":"a"}\n{"sample_id":"same","input":"b"}\n',
        )
    assert "duplicate sample_id" in duplicate.value.issues[0].reason

    with pytest.raises(DatasetImportError) as case_insensitive:
        parse_file(
            "cases.jsonl",
            b'{"sample_id":"Same","input":"a"}\n{"sample_id":"same","input":"b"}\n',
        )
    assert "duplicate sample_id" in case_insensitive.value.issues[0].reason

    with pytest.raises(DatasetImportError) as accent_insensitive:
        parse_file(
            "cases.jsonl",
            '{"sample_id":"café","input":"a"}\n{"sample_id":"cafe","input":"b"}\n'.encode(),
        )
    assert "duplicate sample_id" in accent_insensitive.value.issues[0].reason

    with pytest.raises(DatasetImportError) as empty:
        parse_file("cases.jsonl", b"\n")
    assert empty.value.issues[0].field == "file"


def test_parse_rejects_unknown_format_and_invalid_utf8():
    with pytest.raises(UnsupportedFileFormat):
        parse_file("cases.txt", b"x")

    with pytest.raises(DatasetImportError) as error:
        parse_file("cases.jsonl", b"\xff\xfe")
    assert error.value.issues[0].field == "file"


def test_normalize_case_generates_deterministic_hash():
    first = normalize_case({"input": "same"}, 7)
    second = normalize_case({"input": "same"}, 7)

    assert first.sample_id == "case-7"
    assert first.content_hash == second.content_hash
    assert len(first.content_hash) == 64
