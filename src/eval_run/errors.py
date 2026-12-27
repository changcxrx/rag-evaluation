"""Domain errors for EvalRun creation, execution and querying."""

from __future__ import annotations


class RunError(Exception):
    code = "run_error"
    status_code = 400

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class RunNotFound(RunError):
    code = "run_not_found"
    status_code = 404


class CaseNotFound(RunError):
    code = "case_not_found"
    status_code = 404


class InvalidRun(RunError):
    code = "invalid_run"
    status_code = 422


class RunConflict(RunError):
    code = "run_conflict"
    status_code = 409


class RunTargetUnavailable(RunError):
    code = "target_unavailable"
    status_code = 409


class RunDatasetUnavailable(RunError):
    code = "dataset_unavailable"
    status_code = 409


class RunChatUnavailable(RunError):
    code = "chat_unavailable"
    status_code = 409


class JudgeModelError(RunError):
    code = "judge_model_error"
    status_code = 400


class JudgeModelNotFound(JudgeModelError):
    code = "judge_model_not_found"
    status_code = 404


class JudgeModelNameExists(JudgeModelError):
    code = "judge_model_name_exists"
    status_code = 409


class InvalidJudgeModel(JudgeModelError):
    code = "invalid_judge_model"
    status_code = 422
