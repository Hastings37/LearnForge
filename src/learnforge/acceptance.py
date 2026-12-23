"""Operator-owned behavior probes; the coding model cannot define its acceptance oracle."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from learnforge.codegraph import is_test_path
from learnforge.planning import StrictModel
from learnforge.repository import git, resolve_file, run_check


class Probe(StrictModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    kind: Literal["improvement", "invariant"]
    argv: list[str] = Field(min_length=1, max_length=40)


class Acceptance(StrictModel):
    version: Literal[1] = 1
    cases: list[Probe] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("Acceptance case IDs must be unique")
        if any(any(not arg or "\0" in arg for arg in c.argv) for c in self.cases):
            raise ValueError("Acceptance argv must contain nonempty strings without NUL")
        return self


def validate_acceptance(value: dict) -> dict:
    return Acceptance.model_validate(value).model_dump()


def manifest_hash(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def test_snapshot(workspace: Path, base: str) -> dict[str, str]:
    # Hash committed bytes, not possibly modified files left by a retried task.
    paths = git(workspace, "ls-tree", "-r", "--name-only", base).splitlines()
    return {p: git(workspace, "rev-parse", f"{base}:{p}") for p in paths if is_test_path(p)}


def check_test_integrity(workspace: Path, baseline: dict[str, str]) -> None:
    for relative, expected_blob in baseline.items():
        path = resolve_file(workspace, relative)
        if not path.is_file() or git(workspace, "hash-object", "--", relative) != expected_blob:
            raise ValueError(f"Existing test changed or was deleted: {relative}")


async def run_probes(
    workspace: Path, manifest: dict, settings, ensure_unchanged: Callable[[], None] | None = None
) -> list[dict]:
    rows = []
    for case in Acceptance.model_validate(manifest).cases:
        result = await run_check(workspace, case.argv, settings)
        if ensure_unchanged:
            ensure_unchanged()
        row = {"id": case.id, "kind": case.kind, **result}
        if result["exit_code"] != 0:
            raise ValueError(f"Acceptance probe {case.id} infrastructure failed: {result['output'][:500]}")
        try:
            payload = json.loads(result["output"])
            if not isinstance(payload, dict) or type(payload.get("passed")) is not bool:
                raise ValueError("Expected JSON object with boolean passed")
            metrics = payload.get("metrics", {})
            if not isinstance(metrics, dict) or any(
                not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v)
                for v in metrics.values()
            ):
                raise ValueError("Metrics must be finite numbers")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Acceptance probe {case.id} returned invalid JSON protocol: {exc}") from exc
        row.update({"passed": payload["passed"], "metrics": metrics})
        rows.append(row)
    return rows


def validate_baseline(rows: list[dict]) -> None:
    for row in rows:
        expected = row["kind"] == "invariant"
        if row["passed"] != expected:
            raise ValueError(
                f"Acceptance baseline {row['id']} must be {'passing' if expected else 'failing'}; "
                "the probe must discriminate the intended improvement before coding"
            )


def compare_probes(baseline: list[dict], candidate: list[dict]) -> dict:
    if [(r["id"], r["kind"]) for r in baseline] != [(r["id"], r["kind"]) for r in candidate]:
        raise ValueError("Acceptance baseline/candidate cases differ")
    validate_baseline(baseline)
    failures = [r["id"] for r in candidate if not r["passed"]]
    verified = not failures and any(r["kind"] == "improvement" for r in candidate)
    return {
        "status": "behavior_verified" if verified else ("failed" if failures else "invariants_passed"),
        "failed_cases": failures,
        "cases": [
            {
                "id": a["id"],
                "kind": a["kind"],
                "baseline_passed": a["passed"],
                "candidate_passed": b["passed"],
                "baseline_metrics": a["metrics"],
                "candidate_metrics": b["metrics"],
                "metric_delta": {
                    k: b["metrics"][k] - a["metrics"][k] for k in a["metrics"].keys() & b["metrics"].keys()
                },
            }
            for a, b in zip(baseline, candidate)
        ],
        "limits": "Operator-defined behavioral probes only; no proof of generalization or paper reproduction.",
    }
