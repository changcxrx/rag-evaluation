"""Domain errors for dataset management and file import."""

from __future__ import annotations


class DatasetError(Exception):
    code = "dataset_error"
    status_code = 400

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class DatasetNotFound(DatasetError):
    code = "not_found"
    status_code = 404


class DatasetNameExists(DatasetError):
    code = "dataset_exists"
    status_code = 409


class InvalidDataset(DatasetError):
    code = "invalid_dataset"
    status_code = 422


class UnsupportedFileFormat(DatasetError):
    code = "unsupported_file_format"
    status_code = 422


class FileTooLarge(DatasetError):
    code = "file_too_large"
    status_code = 413


class StorageError(DatasetError):
    code = "storage_error"
    status_code = 502


class CaseIssue(Exception):
    __slots__ = ("line", "field", "reason")

    def __init__(self, line: int, field: str, reason: str) -> None:
        self.line = line
        self.field = field
        self.reason = reason
        super().__init__(reason)


class DatasetImportError(DatasetError):
    code = "invalid_dataset_import"
    status_code = 422

    def __init__(self, issues: list[CaseIssue]) -> None:
        self.issues = issues
        super().__init__(self.code)

    def as_detail(self) -> dict:
        return {
            "import_status": "failed",
            "errors": [
                {"line": item.line, "field": item.field, "reason": item.reason}
                for item in self.issues
            ],
        }
