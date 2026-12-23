from __future__ import annotations

import json
from pathlib import Path


def candidate_review(home: Path, task: dict) -> dict:
    if task["kind"] != "improve":
        raise ValueError("审阅只适用于改码任务。")
    directory = home / "artifacts" / task["id"]
    result = task["result"] or {}

    def read(name, default):
        path = directory / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default

    def check_counts(name):
        rows = read(name, None)
        return (
            None
            if rows is None
            else {"passed": sum(row["exit_code"] == 0 for row in rows), "total": len(rows)}
        )

    # Failed work can have intermediate evidence. The task result is authoritative for accepted candidates.
    verification = result.get("verification") or read("verification.json", {})
    impact = read("change-impact.json", {})
    return {
        "task": task["id"],
        "status": task["status"],
        "stage": task["stage"],
        "error": task["error"],
        "base": result.get("base") or read("base.json", {}).get("revision"),
        "commit": result.get("commit"),
        "branch": result.get("branch"),
        "files": result.get("files", []),
        "plan_summary": (result.get("plan") or read("plan.json", {})).get("summary"),
        "baseline_checks": check_counts("baseline.json"),
        "candidate_checks": check_counts("checks.json"),
        "verification": verification,
        "impact_counts": {
            key: len(impact[key]) for key in ("added", "removed", "modified", "affected") if key in impact
        },
        "patch_available": (directory / "patch.diff").is_file(),
    }


def review_text(review: dict) -> str:
    task = review["task"]
    lines = [f"候选审阅 {task} · {review['status']} / {review['stage']}"]
    if review["base"]:
        lines.append(f"基线 {review['base'][:12]}")
    if review["commit"]:
        lines.append(f"候选提交 {review['commit'][:12]} · {review['branch']}")
    if review["files"]:
        files = review["files"]
        lines.append(f"变更文件 {len(files)} 个 · " + "、".join(files[:5])[:440])
    if review["plan_summary"]:
        lines.append(f"方案 · {review['plan_summary'][:500]}")
    for key, label in (("baseline_checks", "基线"), ("candidate_checks", "候选")):
        if counts := review[key]:
            lines.append(f"{label}常规检查 {counts['passed']}/{counts['total']} 通过")
    if verification := review["verification"]:
        label = "验收状态" if review["status"] == "completed" else "阶段验收记录"
        lines.append(f"{label} · {verification['status']}")
        for case in verification.get("cases", [])[:5]:
            before = "通过" if case["baseline_passed"] else "未通过"
            after = "通过" if case["candidate_passed"] else "未通过"
            lines.append(f"{case['id']} · {before} → {after}")
    if impact := review["impact_counts"]:
        lines.append(f"静态分析 · 修改 {impact['modified']} 个符号，影响 {impact['affected']} 个调用方")
    if review["error"]:
        lines.append(f"失败或取消原因 · {review['error'][:500]}")
    if review["patch_available"]:
        lines.append(f"查看差异 /diff {task}")
    return "\n".join(lines)
