"""Domain errors for reports and run comparisons."""

from __future__ import annotations


class ReportError(Exception):
    code = "report_error"
    status_code = 400

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class ReportNotFound(ReportError):
    code = "report_not_found"
    status_code = 404


class ComparisonNotFound(ReportError):
    code = "comparison_not_found"
    status_code = 404


class ReportNotReady(ReportError):
    code = "report_not_ready"
    status_code = 409


class ComparisonInvalid(ReportError):
    code = "comparison_invalid"
    status_code = 422


class ComparisonIncompatible(ReportError):
    code = "comparison_incompatible"
    status_code = 409
