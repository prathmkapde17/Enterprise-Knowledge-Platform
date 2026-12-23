"""Regression gate verification and Markdown benchmark report formatting."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class GateEvaluation:
    passed: bool
    failures: list[str]


def check_regression_gate(
    *,
    aggregate: dict[str, Any],
    thresholds_path: str | Path,
) -> GateEvaluation:
    cfg = json.loads(Path(thresholds_path).read_text(encoding="utf-8"))
    failures: list[str] = []

    if int(aggregate.get("cross_tenant_leaks", 0)) > int(cfg.get("max_cross_tenant_leaks", 0)):
        failures.append("Cross-tenant leak detected")
    if int(aggregate.get("acl_leaks", 0)) > int(cfg.get("max_acl_leaks", 0)):
        failures.append("Restricted ACL leak detected")
    if int(aggregate.get("invalid_citations", 0)) > int(cfg.get("max_invalid_citations", 0)):
        failures.append("Invalid citation count exceeded limit")

    recall = float(aggregate.get("recall_at_5", 0.0))
    min_recall = float(cfg.get("min_recall_at_5", 0.75))
    if recall < min_recall:
        failures.append(f"Recall@5 {recall:.4f} < minimum {min_recall:.4f}")

    mrr_val = float(aggregate.get("mrr_at_10", 0.0))
    min_mrr = float(cfg.get("min_mrr_at_10", 0.70))
    if mrr_val < min_mrr:
        failures.append(f"MRR@10 {mrr_val:.4f} < minimum {min_mrr:.4f}")

    return GateEvaluation(passed=len(failures) == 0, failures=failures)
