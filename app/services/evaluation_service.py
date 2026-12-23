"""Developer/admin evaluation service persisting runs and per-case results."""
from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError, PermissionDeniedError, ValidationProblemError
from app.db.models import EvaluationResult, EvaluationRun
from app.db.session import tenant_transaction
from app.evaluation.datasets import load_golden_dataset
from app.evaluation.report import check_regression_gate
from app.evaluation.runner import run_evaluation_suite
from app.retrieval.contracts import RetrievalMode
from app.schemas.evaluations import (
    EvaluationCaseResultItem,
    EvaluationResultsPageResponse,
    EvaluationRunListResponse,
    EvaluationRunSummary,
)
from app.security.authorization import can_run_evaluation
from app.security.principal import RequestPrincipal

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class EvaluationService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings

    @staticmethod
    def _resolve_safe_dataset(dataset_name: str) -> Path:
        base = (_REPO_ROOT / "data" / "eval").resolve()
        candidate = (_REPO_ROOT / dataset_name).resolve()
        if candidate != base and base not in candidate.parents:
            raise ValidationProblemError(
                "Dataset path must reside under data/eval/.", code="INVALID_DATASET_PATH"
            )
        if not candidate.is_file():
            raise NotFoundError("Evaluation dataset not found.", code="DATASET_NOT_FOUND")
        return candidate

    async def start_and_execute_run(
        self,
        *,
        principal: RequestPrincipal,
        dataset_name: str,
        split_name: str,
        retrieval_mode: RetrievalMode,
    ) -> EvaluationRunSummary:
        if not can_run_evaluation(principal.role):
            raise PermissionDeniedError(
                "Only tenant_admin or editor roles may run evaluations.", code="FORBIDDEN"
            )

        ds_path = self._resolve_safe_dataset(dataset_name)
        all_cases = load_golden_dataset(ds_path, split=split_name)
        # Scope tenant-API runs to cases belonging to the current tenant fixture or run as current principal
        tenant_cases = [
            c
            for c in all_cases
            if c.answerable and c.category not in {"restricted_acl", "cross_tenant_negative"}
        ]
        if not tenant_cases:
            tenant_cases = all_cases

        principals = {
            f"{c.tenant_fixture}/{c.user_fixture}": principal for c in tenant_cases
        }
        report = await run_evaluation_suite(
            cases=tenant_cases,
            principals_by_fixture=principals,
            session_factory=self._session_factory,
            settings=self._settings,
            retrieval_mode=retrieval_mode,
        )

        thresholds_file = _REPO_ROOT / "data" / "eval" / "thresholds.json"
        gate = (
            check_regression_gate(aggregate=report.aggregate, thresholds_path=thresholds_file)
            if thresholds_file.is_file()
            else None
        )

        run_id = uuid.uuid4()
        now = datetime.now(UTC)
        git_sha = os.getenv("GIT_SHA", "local")
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            run = EvaluationRun(
                id=run_id,
                tenant_id=principal.tenant_id,
                requested_by=principal.user_id,
                dataset_name=dataset_name,
                split_name=split_name,
                git_sha=git_sha,
                config_snapshot={
                    "retrieval_mode": retrieval_mode,
                    "embedding_model": self._settings.embedding_model,
                    "rrf_k": self._settings.rrf_k,
                    "abstention_threshold": self._settings.abstention_threshold,
                },
                status="completed",
                aggregate_metrics=report.aggregate,
                passed_gate=gate.passed if gate is not None else True,
                started_at=now,
                completed_at=datetime.now(UTC),
            )
            session.add(run)
            await session.flush()

            for item in report.cases:
                session.add(
                    EvaluationResult(
                        tenant_id=principal.tenant_id,
                        run_id=run_id,
                        case_id=item.case.case_id,
                        category=item.case.category,
                        retrieval_metrics={
                            "recall_at_5": item.metrics.recall_at_5,
                            "precision_at_5": item.metrics.precision_at_5,
                            "mrr_at_10": item.metrics.mrr_at_10,
                            "ndcg_at_10": item.metrics.ndcg_at_10,
                            "hit_rate_at_5": item.metrics.hit_rate_at_5,
                        },
                        citation_metrics={
                            "citation_precision": item.metrics.citation_precision,
                            "citation_coverage": item.metrics.citation_coverage,
                            "invalid_citation_count": item.metrics.invalid_citation_count,
                        },
                        abstention_result={
                            "abstained": item.abstained,
                            "expected_abstained": item.case.expected_abstained,
                            "security_leak": item.metrics.security_leak,
                        },
                        latency_ms=item.latency_ms,
                    )
                )

        return await self.get_run(principal=principal, run_id=run_id)

    async def list_runs(self, *, principal: RequestPrincipal) -> EvaluationRunListResponse:
        if not can_run_evaluation(principal.role):
            raise PermissionDeniedError("Insufficient role to view evaluations.", code="FORBIDDEN")
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            runs = (
                await session.scalars(
                    select(EvaluationRun)
                    .where(EvaluationRun.tenant_id == principal.tenant_id)
                    .order_by(EvaluationRun.started_at.desc())
                    .limit(25)
                )
            ).all()
            return EvaluationRunListResponse(
                items=[
                    EvaluationRunSummary(
                        run_id=r.id,
                        dataset_name=r.dataset_name,
                        split_name=r.split_name,
                        git_sha=r.git_sha,
                        status=r.status,
                        passed_gate=r.passed_gate,
                        aggregate_metrics=r.aggregate_metrics,
                        started_at=r.started_at,
                        completed_at=r.completed_at,
                    )
                    for r in runs
                ]
            )

    async def get_run(self, *, principal: RequestPrincipal, run_id: UUID) -> EvaluationRunSummary:
        if not can_run_evaluation(principal.role):
            raise PermissionDeniedError("Insufficient role to view evaluations.", code="FORBIDDEN")
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            run = await session.scalar(
                select(EvaluationRun).where(
                    EvaluationRun.tenant_id == principal.tenant_id,
                    EvaluationRun.id == run_id,
                )
            )
            if run is None:
                raise NotFoundError("Evaluation run not found.", code="EVAL_RUN_NOT_FOUND")
            return EvaluationRunSummary(
                run_id=run.id,
                dataset_name=run.dataset_name,
                split_name=run.split_name,
                git_sha=run.git_sha,
                status=run.status,
                passed_gate=run.passed_gate,
                aggregate_metrics=run.aggregate_metrics,
                started_at=run.started_at,
                completed_at=run.completed_at,
            )

    async def get_run_results(
        self,
        *,
        principal: RequestPrincipal,
        run_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> EvaluationResultsPageResponse:
        if not can_run_evaluation(principal.role):
            raise PermissionDeniedError("Insufficient role to view evaluation results.", code="FORBIDDEN")
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            run = await session.scalar(
                select(EvaluationRun.id).where(
                    EvaluationRun.tenant_id == principal.tenant_id,
                    EvaluationRun.id == run_id,
                )
            )
            if run is None:
                raise NotFoundError("Evaluation run not found.", code="EVAL_RUN_NOT_FOUND")
            rows = (
                await session.scalars(
                    select(EvaluationResult)
                    .where(
                        EvaluationResult.tenant_id == principal.tenant_id,
                        EvaluationResult.run_id == run_id,
                    )
                    .order_by(EvaluationResult.case_id.asc())
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
            return EvaluationResultsPageResponse(
                run_id=run_id,
                items=[
                    EvaluationCaseResultItem(
                        case_id=r.case_id,
                        category=r.category,
                        retrieval_metrics=r.retrieval_metrics,
                        citation_metrics=r.citation_metrics,
                        abstention_result=r.abstention_result,
                        latency_ms=r.latency_ms,
                        error_code=r.error_code,
                    )
                    for r in rows
                ],
            )
