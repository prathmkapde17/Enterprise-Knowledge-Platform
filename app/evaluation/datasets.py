"""Versioned JSONL golden dataset loader and schema validator."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

SplitKind = Literal["dev", "holdout"]


@dataclass(frozen=True)
class GoldenEvalCase:
    case_id: str
    split: SplitKind
    category: str
    question: str
    answerable: bool
    expected_sources: tuple[str, ...]
    expected_key_points: tuple[str, ...]
    tenant_fixture: str
    user_fixture: str
    expected_abstained: bool
    metadata: dict[str, object] = field(default_factory=dict)


def load_golden_dataset(path: str | Path, *, split: str | None = None) -> list[GoldenEvalCase]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Evaluation dataset not found: {path}")

    cases: list[GoldenEvalCase] = []
    seen_ids: set[str] = set()
    for line_no, raw in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        obj = json.loads(line)
        cid = str(obj["case_id"])
        if cid in seen_ids:
            raise ValueError(f"Duplicate case_id '{cid}' on line {line_no}")
        seen_ids.add(cid)

        case_split = str(obj["split"])
        if case_split not in {"dev", "holdout"}:
            raise ValueError(f"Invalid split '{case_split}' for case '{cid}'")

        answerable = bool(obj["answerable"])
        sources = tuple(str(s) for s in obj.get("expected_sources", []))
        if answerable and not sources:
            raise ValueError(f"Answerable case '{cid}' must specify expected_sources")

        if split and split != "all" and case_split != split:
            continue

        cases.append(
            GoldenEvalCase(
                case_id=cid,
                split=case_split,  # type: ignore[arg-type]
                category=str(obj["category"]),
                question=str(obj["question"]),
                answerable=answerable,
                expected_sources=sources,
                expected_key_points=tuple(str(k) for k in obj.get("expected_key_points", [])),
                tenant_fixture=str(obj["tenant_fixture"]),
                user_fixture=str(obj["user_fixture"]),
                expected_abstained=bool(obj["expected_abstained"]),
            )
        )
    return cases
