"""Canonical Case parsing and hashing for JSONL, JSON and CSV imports."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import CaseIssue, DatasetImportError, UnsupportedFileFormat

FORMAT_BY_SUFFIX = {".jsonl": "jsonl", ".ndjson": "jsonl", ".json": "json", ".csv": "csv"}


@dataclass(frozen=True)
class ParsedCase:
    sample_id: str
    input: str
    expected_output: str | None
    context: list[Any] | None
    additional_metadata: dict[str, Any] | None
    raw_json: str
    content_hash: str


@dataclass(frozen=True)
class ParsedFile:
    file_format: str
    cases: list[ParsedCase]
    dataset_hash: str


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sample_key(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in folded if not unicodedata.combining(char))


def detect_format(file_name: str) -> str:
    suffix = Path(file_name or "").suffix.lower()
    file_format = FORMAT_BY_SUFFIX.get(suffix)
    if file_format is None:
        raise UnsupportedFileFormat()
    return file_format


def parse_file(file_name: str, data: bytes) -> ParsedFile:
    file_format = detect_format(file_name)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DatasetImportError(
            [CaseIssue(1, "file", "file must be valid UTF-8 text")]
        ) from exc

    if file_format == "jsonl":
        raw_cases = _jsonl_rows(text)
    elif file_format == "json":
        raw_cases = _json_cases(text)
    else:
        raw_cases = _csv_rows(text)

    issues: list[CaseIssue] = []
    cases: list[ParsedCase] = []
    seen_ids: set[str] = set()
    for line, raw in raw_cases:
        try:
            case = normalize_case(raw, line)
        except CaseIssue as issue:
            issues.append(issue)
            continue
        sample_key = _sample_key(case.sample_id)
        if sample_key in seen_ids:
            issues.append(
                CaseIssue(line, "sample_id", f"duplicate sample_id {case.sample_id!r}")
            )
            continue
        seen_ids.add(sample_key)
        cases.append(case)
    if issues:
        raise DatasetImportError(issues)
    if not cases:
        raise DatasetImportError([CaseIssue(1, "file", "file contains no cases")])

    canonical_cases = [case_as_dict(case) for case in cases]
    dataset_hash = "sha256:" + sha256_hex(
        canonical_json(canonical_cases).encode("utf-8")
    )
    return ParsedFile(
        file_format=file_format,
        cases=cases,
        dataset_hash=dataset_hash,
    )


def case_as_dict(case: ParsedCase) -> dict[str, Any]:
    return {
        "sample_id": case.sample_id,
        "input": case.input,
        "expected_output": case.expected_output,
        "context": case.context,
        "additional_metadata": case.additional_metadata,
    }


def _jsonl_rows(text: str) -> list[tuple[int, Any]]:
    rows: list[tuple[int, Any]] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        try:
            raw = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise DatasetImportError(
                [CaseIssue(line_no, "json", f"invalid JSON: {exc.msg}")]
            ) from exc
        rows.append((line_no, raw))
    return rows


def _json_cases(text: str) -> list[tuple[int, Any]]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DatasetImportError(
            [CaseIssue(1, "json", f"invalid JSON: {exc.msg}")]
        ) from exc
    if isinstance(payload, list):
        return list(enumerate(payload, start=1))
    if isinstance(payload, dict):
        for key in ("cases", "samples"):
            value = payload.get(key)
            if isinstance(value, list):
                return list(enumerate(value, start=1))
            if value is not None:
                raise DatasetImportError(
                    [CaseIssue(1, key, f"{key} must be an array")]
                )
        if "input" in payload or "question" in payload:
            return [(1, payload)]
    raise DatasetImportError(
        [CaseIssue(1, "json", "expected an array, cases array or single case object")]
    )


def _csv_rows(text: str) -> list[tuple[int, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DatasetImportError([CaseIssue(1, "header", "CSV header is required")])
    headers = [name.strip() for name in reader.fieldnames]
    if "input" not in headers and "question" not in headers:
        raise DatasetImportError(
            [CaseIssue(1, "input", "CSV must contain input or question column")]
        )
    rows: list[tuple[int, Any]] = []
    for line_no, row in enumerate(reader, start=2):
        if not any((value or "").strip() for value in row.values()):
            continue
        rows.append((line_no, {str(key).strip(): value for key, value in row.items()}))
    return rows


def normalize_case(raw: Any, line: int) -> ParsedCase:
    if not isinstance(raw, dict):
        raise CaseIssue(line, "case", "case must be an object")
    input_value = _first_present(raw, "input", "question")
    if not isinstance(input_value, str) or not input_value.strip():
        raise CaseIssue(line, "input", "input must be a non-empty string")

    sample_id = raw.get("sample_id")
    if sample_id is None:
        sample_id = f"case-{line}"
    if not isinstance(sample_id, (str, int)) or not str(sample_id).strip():
        raise CaseIssue(line, "sample_id", "sample_id must be a non-empty string")
    sample_id = str(sample_id).strip()
    if len(sample_id) > 255:
        raise CaseIssue(line, "sample_id", "sample_id must be at most 255 characters")

    expected_output = _first_present(raw, "expected_output", "answer")
    if expected_output is not None and not isinstance(expected_output, str):
        raise CaseIssue(
            line, "expected_output", "expected_output must be a string or null"
        )

    context = _optional_json_value(raw.get("context"), line, "context", list)
    metadata = _metadata_value(raw, line)

    raw_json = canonical_json(raw)
    normalized = {
        "sample_id": sample_id,
        "input": input_value.strip(),
        "expected_output": expected_output,
        "context": context,
        "additional_metadata": metadata,
    }
    return ParsedCase(
        sample_id=sample_id,
        input=input_value.strip(),
        expected_output=expected_output,
        context=context,
        additional_metadata=metadata,
        raw_json=raw_json,
        content_hash=sha256_hex(canonical_json(normalized).encode("utf-8")),
    )


def _first_present(raw: dict[str, Any], primary: str, legacy: str) -> Any:
    if primary in raw:
        return raw[primary]
    return raw.get(legacy)


_FLAT_METADATA = ("gold_chunk_ids", "key_facts", "evidence_groups",
                  "expected_behavior", "answer_constraints")


def _metadata_value(raw: dict[str, Any], line: int) -> dict[str, Any] | None:
    value = raw.get("additional_metadata")
    if value is None:
        value = raw.get("metadata")
    if value is not None:
        metadata = _optional_json_value(value, line, "additional_metadata", dict)
    else:
        metadata = None
    flat = {key: raw[key] for key in _FLAT_METADATA if raw.get(key) is not None}
    if not flat:
        return metadata
    merged = dict(metadata or {})
    for key, item in flat.items():
        merged.setdefault(key, item)
    return merged


def _optional_json_value(
    value: Any,
    line: int,
    field: str,
    expected_type: type,
) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise CaseIssue(line, field, f"{field} must be valid JSON: {exc.msg}") from exc
    if not isinstance(value, expected_type):
        name = "array" if expected_type is list else "object"
        raise CaseIssue(line, field, f"{field} must be a JSON {name}")
    return value
