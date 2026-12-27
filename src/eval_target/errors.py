"""Domain errors for Target management and adapters."""

from __future__ import annotations


class TargetError(Exception):
    code = "target_error"
    status_code = 400

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class TargetNotFound(TargetError):
    code = "target_not_found"
    status_code = 404


class TargetNameExists(TargetError):
    code = "target_exists"
    status_code = 409


class InvalidTarget(TargetError):
    code = "invalid_target"
    status_code = 422


class TargetCredentialMissing(TargetError):
    code = "target_credential_missing"
    status_code = 424


class TargetMasterKeyMissing(TargetError):
    code = "target_master_key_missing"
    status_code = 503


class TargetAuthFailed(TargetError):
    code = "target_auth_failed"
    status_code = 424


class TargetUnreachable(TargetError):
    code = "target_unreachable"
    status_code = 502


class TargetTimeout(TargetError):
    code = "target_timeout"
    status_code = 504


class TargetUpstreamError(TargetError):
    code = "target_upstream_error"
    status_code = 502


class TargetEmptyAnswer(TargetError):
    code = "target_empty_answer"
    status_code = 502


class TargetHttpError(TargetError):
    code = "target_http_error"
    status_code = 502

    def __init__(self, status: int) -> None:
        self.status = status
        self.code = f"target_http_{status}"
        super().__init__(self.code)


class TargetCapabilityUnsupported(TargetError):
    code = "capability_unsupported"
    status_code = 422


class UnsupportedContract(TargetError):
    code = "unsupported_contract"
    status_code = 422
