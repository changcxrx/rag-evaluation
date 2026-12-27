"""In-process P3.1 RAG execution engine for one EvalRun."""

from __future__ import annotations

import logging
import time
from typing import Any

from eval_auth.identity import Identity
from eval_auth.permissions import Role
from eval_platform.config import Settings
from eval_target.errors import TargetError, TargetHttpError, TargetTimeout
from eval_target.models import ExecuteRequest
from eval_target.service import TargetService

from .models import BatchRecord, CaseRecord, RunRecord
from .scoring_queue import enqueue_run
from .service import RunService

logger = logging.getLogger("eval_worker")


class RunExecutor:
    def __init__(self, settings: Settings, runs: RunService | None = None,
                 targets: TargetService | None = None) -> None:
        self.settings = settings
        self.runs = runs or RunService(settings)
        self.targets = targets or TargetService(settings)

    def execute_run(self, run_id: str, workspace_id: str) -> None:
        run, _, batches, _ = self.runs.get_run(
            Identity(workspace_id=workspace_id, user_id="system",
                     role=Role.ADMIN, auth_type="system"), run_id
        )
        if run.status in {"completed", "partial", "failed", "canceled"}:
            return
        self.runs.mark_running(workspace_id, run_id)
        for batch in batches:
            if self._cancelled(workspace_id, run_id):
                break
            self.runs.mark_batch_running(workspace_id, batch.batch_id)
            for case_id in batch.case_ids:
                if self._cancelled(workspace_id, run_id):
                    break
                case = self.runs.get_case(
                    Identity(workspace_id=workspace_id, user_id="system",
                             role=Role.ADMIN, auth_type="system"),
                    run_id, case_id,
                )
                if case.execution_status in {"completed", "failed", "canceled"}:
                    continue
                self._execute_case(run, case, workspace_id)
            self.runs.finish_batch(workspace_id, batch)
        final = self.runs.finalize_run(workspace_id, run_id)
        if (final.status in {"completed", "partial"} and final.metric_names
                and self.settings.worker_token_value):
            try:
                enqueue_run(self.settings, run_id, workspace_id)
            except Exception:
                logger.exception("scoring_enqueue_failed", extra={"run_id": run_id})

    def _execute_case(self, run: RunRecord, case: CaseRecord, workspace_id: str) -> None:
        self.runs.start_case(workspace_id, run.run_id, case.case_id)
        started = time.perf_counter()
        request = ExecuteRequest(
            request_id=f"p3_{run.run_id[:12]}_{case.case_id}"[:128],
            chat_id=run.chat_id,
            question=case.question,
            include_evidence=True,
            timeout_ms=(run.extra or {}).get("timeout_ms"),
        )
        identity = Identity(workspace_id=workspace_id, user_id=run.created_by,
                            role=Role.ADMIN, auth_type="system")
        try:
            result = self.targets.execute(identity, run.target_id, request, None, None)
        except TargetError as exc:
            elapsed = int((time.perf_counter() - started) * 1000)
            kind = "timeout" if isinstance(exc, TargetTimeout) else "error"
            status = exc.status if isinstance(exc, TargetHttpError) else None
            self.runs.fail_case(workspace_id, case, str(exc), kind, elapsed, status)
            return
        except Exception as exc:
            elapsed = int((time.perf_counter() - started) * 1000)
            self.runs.fail_case(workspace_id, case, f"{type(exc).__name__}: {exc}",
                                "error", elapsed, None)
            return
        self.runs.complete_case(workspace_id, case, result, run.target_snapshot_id)

    def _cancelled(self, workspace_id: str, run_id: str) -> bool:
        run, _, _, _ = self.runs.get_run(
            Identity(workspace_id=workspace_id, user_id="system",
                     role=Role.ADMIN, auth_type="system"), run_id
        )
        return bool(run.cancel_requested_at) or run.status == "canceled"
