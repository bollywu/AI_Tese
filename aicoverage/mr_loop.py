"""MR incremental-loop orchestrator (design doc §2 overall architecture).

A dual-track pipeline (all input comes from the local git diff; **no access to any code
hosting/review platform**, works for GitHub / GitLab / any private-repo local clone -- fully
sanitized):

    [M0] diff extraction (diffextract: git diff -U0 + CodeGraph line-range attribution)
    [M1] call-chain batching (callgraph.split_batches, chain strategy preferred)
    [M2] coverage track: per-batch reuse of run_loop(target_functions=batch),
         with the denominator narrowed to this batch's changed functions, pursuing
         incremental func/cond threshold
    [M3] scan track: scanverify.run_scan_track (scan-agent focused scan ->
         gen repro cases (positive assertions) -> verify -> execute -> four-state adjudication)
    [M4] aggregate the MR final report (mr_final_report.md)

Generalization design points:
- zero platform dependency: the diff only comes from a local git ref (GitHub/GitLab/private
  repos are treated equally once cloned)
- the coverage track reuses AIcoverage's own run_loop via the target_functions/skip_build
  params; it does not copy the state machine
- each batch has its own run_id (LOOP_ prefix); the MR master dir (MR_ prefix) only stores
  the aggregate artifacts
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import callgraph
from . import diffextract
from . import observability as obs
from . import state as st
from .config import ProjectConfig
from .loop import run_loop
from .sandbox import get_sandbox, is_isolated
from .scanverify import render_scan_markdown, run_scan_track


def review_reasons(scan, quality, unresolved):
    reasons = []
    if unresolved:
        reasons.append("unresolved_changes")
    if quality is not None and quality.get("status") != "passed":
        reasons.append("quality_not_passed")
    if scan is None or scan.get("incomplete"):
        reasons.append("scan_incomplete")
    elif any(scan.get("verdicts", {}).get(issue["issue_id"], {}).get("verdict") != "false_positive"
             for issue in scan["issues"]):
        reasons.append("scan_needs_review")
    return reasons


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


#: 一批未达标时最多二分几层（1 批 -> 2 -> 4）：把"毒丸函数"隔离到最小单元，
#: 避免单个难覆盖函数拖垮整批（批内其它函数的成果也要保住）。
MAX_SPLIT_DEPTH = 2


def _last_coverage(runs_dir: Path, run_id: str | None) -> Path | None:
    """取该 run 已完成最后一轮的 coverage.json（作为下一批的基线）。"""
    if not run_id:
        return None
    run_dir = runs_dir / run_id
    if not run_dir.exists():
        return None
    covs = sorted(run_dir.glob("iter_*/coverage.json"),
                  key=lambda p: int(p.parent.name.split("_")[1]))
    return covs[-1] if covs else None


async def _run_batch(
    cfg: ProjectConfig,
    batch: list[tuple[str, str]],
    *,
    batch_index: str,
    func_target: float,
    cond_target: float,
    max_iter: int,
    target_context: str,
    skip_build: bool,
    baseline_from: Path | None,
    quiet: bool,
    depth: int,
) -> list[dict]:
    """跑一个批次；未达标且批内多于 1 个函数时**二分拆批重跑**。

    拆批的动机：批里只要有一个"毒丸函数"（gen 一直空产出 / 永远覆盖不到），
    整批就被判失败，同批其它函数的成果白白丢掉。二分可以把毒丸隔离到最小单元，
    其余子批照常达标。父记录保留（split=True）以便报告里看到"拆过批"。
    """
    state = await run_loop(
        cfg,
        func_target=func_target, cond_target=cond_target,
        max_iter=max_iter,
        skip_analyze=True,          # MR mode doesn't need whole-project requirement parsing
        skip_build=skip_build,      # first batch builds; later batches reuse the instrumented artifacts
        target_functions=batch,
        target_context=target_context,
        baseline_from=baseline_from,
        quiet=quiet,
    )
    rec: dict = {"batch": batch, "batch_index": batch_index, "state": state,
                 "depth": depth, "split": False}
    if state.get("status") == "done" or depth >= MAX_SPLIT_DEPTH or len(batch) < 2:
        return [rec]

    mid = len(batch) // 2
    rec["split"] = True
    print(f"  ⚠️ 批次 {batch_index} 未达标（{state.get('exit_reason')}）→ 二分拆批重跑"
          f"（{len(batch)} → {mid} + {len(batch) - mid}），隔离难覆盖函数")
    children = []
    for sub_i, sub in ((1, batch[:mid]), (2, batch[mid:])):
        children.extend(await _run_batch(
            cfg, sub, batch_index=f"{batch_index}.{sub_i}",
            func_target=func_target, cond_target=cond_target,
            max_iter=max_iter, target_context=target_context,
            skip_build=True,            # 父批已构建过，子批复用产物
            baseline_from=baseline_from, quiet=quiet, depth=depth + 1,
        ))
    return [rec, *children]


async def run_mr_loop(
    cfg: ProjectConfig,
    *,
    base_ref: str,
    head_ref: str = "HEAD",
    func_target: float | None = None,
    cond_target: float | None = None,
    max_iter: int | None = None,
    split_by: str | None = None,
    skip_scan: bool = False,
    skip_coverage: bool = False,
    quality_summary: dict | None = None,
    quiet: bool = False,
) -> dict:
    """MR incremental-loop main entry.

    Args:
        base_ref/head_ref: local git refs (commit/branch/tag). head_ref's code must already
            be the current workspace content (this loop does not checkout -- it instruments
            the workspace).
        split_by: file | chain | size; None = auto (chain when CodeGraph is available, else file)
        skip_scan / skip_coverage: skip the corresponding track (for debugging)
    """
    func_target = func_target if func_target is not None else cfg.func_target
    cond_target = cond_target if cond_target is not None else cfg.cond_target
    max_iter = max_iter or cfg.max_iter

    master_run_id = st.gen_run_id("MR")
    master_dir = cfg.runs_dir / master_run_id
    master_dir.mkdir(parents=True, exist_ok=True)
    print(f"▶ MR 增量闭环启动 run_id={master_run_id} "
          f"base={base_ref} head={head_ref}")
    obs.emit("loop.start", master_run_id, runs_dir=cfg.runs_dir,
             data={"trigger": "mr", "base": base_ref, "head": head_ref})
    os.environ.update(cfg.to_env(run_dir=master_dir))
    sandbox = get_sandbox(cfg)
    if is_isolated(sandbox):
        print(f"  🛡️ 执行沙箱：{sandbox.name}（image={getattr(cfg, 'sandbox_image', '')}）")

    summary: dict = {
        "master_run_id": master_run_id, "base_ref": base_ref, "head_ref": head_ref,
        "thresholds": {"func_pct": func_target, "cond_pct": cond_target},
        "coverage_batches": [], "scan": None,
    }
    if quality_summary is not None:
        summary["quality"] = quality_summary


    # ── [M0] diff extraction ───────────────────────────────────
    print("▶ [M0] diff 提取（CodeGraph 行区间归因）")
    if cfg.codegraph_enabled:
        if not callgraph.is_indexed(cfg.source_path, cfg.codegraph_index_dir):
            print(f"  ❌ CodeGraph 索引不存在（{cfg.source_path / cfg.codegraph_index_dir}）。"
                  f"请先执行: cd {cfg.source_path} && codegraph init")
            summary["status"] = "error"
            summary["exit_reason"] = "codegraph_not_indexed"
            _write_json(master_dir / "mr_summary.json", summary)
            return summary
    else:
        print("  ⚠️ [codegraph].enabled=false：diff 函数归因与调用链分批不可用，"
              "MR 闭环需要它——请开启并建立索引后重试。")
        summary["status"] = "error"
        summary["exit_reason"] = "codegraph_disabled"
        _write_json(master_dir / "mr_summary.json", summary)
        return summary

    ex = diffextract.extract(cfg.source_path, base_ref, head_ref,
                             index_dir=cfg.codegraph_index_dir)
    (master_dir / "code_diff.txt").write_text(ex.diff_text, encoding="utf-8")
    _write_json(master_dir / "changed_functions.json", ex.to_dict())
    trusted = ex.trusted_functions
    print(f"  变更：{len(ex.file_diffs)} 文件 / {len(ex.functions)} 函数"
          f"（可信 {len(trusted)} / conflict {len(ex.conflict_functions)} / "
          f"unresolved_files {len(ex.unresolved_files)}）")

    if not trusted and not ex.conflict_functions and not ex.unresolved_files:
        print("  [M0] diff 中无可信变更函数（可能是非 C/C++ 改动/纯格式化）")
        summary.update({"status": "skipped", "exit_reason": "no_changed_functions",
                        "counts": ex.to_dict()["counts"]})
        _write_json(master_dir / "mr_summary.json", summary)
        return summary

    if not trusted:
        summary.update(status="partial", exit_reason="unresolved_changes",
                       counts=ex.to_dict()["counts"])
        _write_json(master_dir / "mr_summary.json", summary)
        return summary

    # ── [M1] call-chain batching ───────────────────────────────
    print("▶ [M1] 调用链分批")
    targets = [f.as_target() for f in trusted]
    strategy = split_by or "chain"
    try:
        batches, unreachable = callgraph.split_batches(
            targets, strategy, batch_size=5,
            source_path=cfg.source_path,
            entrypoints=cfg.codegraph_entrypoints,
            index_dir=cfg.codegraph_index_dir,
        )
    except Exception as e:  # noqa: BLE001 -- chain depends on index health; fall back to file
        print(f"  ⚠️ {strategy} 分批失败（{e}），回退 file 策略")
        strategy = "file"
        batches, unreachable = callgraph.split_batches(targets, "file"), []
    # unreachable (likely dead code) forms its own batch but still enters the loop:
    # gen gives a real verdict, while the report clearly marks "entry unreachable,
    # likely dead code / not wired"
    if unreachable:
        batches = batches + [unreachable]
    _write_json(master_dir / "diff_batches.json", {
        "split_by": strategy, "batches": [[list(t) for t in b] for b in batches],
        "unreachable": [list(t) for t in unreachable],
    })
    print(f"  分批：{len(batches)} 批（策略={strategy}，unreachable {len(unreachable)} 个）")
    summary["split_by"] = strategy
    summary["unreachable"] = [list(t) for t in unreachable]

    # ── [M2] coverage track: per-batch run_loop (narrowed scope) ──
    if not skip_coverage and batches:
        print(f"▶ [M2] 覆盖轨（{len(batches)} 批，每批独立达标闭环）")
        first = True
        # 基线在批间复用：上一批最后一轮的覆盖率就是"本批开始前"的真实状态，
        # 语义正确且省掉每批一次全量 pytest（N 批 ⇒ 从 N 次降到 1 次）。
        baseline_from: Path | None = None
        for i, batch in enumerate(batches, 1):
            batch_funcs = [f for f in trusted if f.as_target() in batch]
            ctx_lines = []
            for f in batch_funcs:
                ctx_lines.append(
                    f"- `{f.file}:{f.start_line}-{f.end_line}` {f.qualified_name}"
                    f"（本次改动行 {f.changed_lines[:8]}{'...' if len(f.changed_lines) > 8 else ''}）")
            if batch == unreachable:
                ctx_lines.append("\n⚠️ 本批函数经 CodeGraph 反向追溯**无法到达配置的入口**"
                                 f"（entrypoints={cfg.codegraph_entrypoints}），"
                                 "疑似死代码或未接线的新增函数。若确认死代码请在 manifest "
                                 "verdict_noop 里给出证据链，不要伪造用例。")
            target_context = "\n".join(ctx_lines)
            print(f"\n{'=' * 60}\n[MR 覆盖轨 批次 {i}/{len(batches)}] "
                  f"{len(batch)} 个函数\n{'=' * 60}")
            records = await _run_batch(
                cfg, batch, batch_index=str(i),
                func_target=func_target, cond_target=cond_target,
                max_iter=max_iter, target_context=target_context,
                skip_build=not first, baseline_from=baseline_from,
                quiet=quiet, depth=0,
            )
            first = False
            for rec in records:
                fm = rec["state"].get("final_metrics", {}) or {}
                summary["coverage_batches"].append({
                    "batch_index": rec["batch_index"],
                    "functions": [list(t) for t in rec["batch"]],
                    "run_id": rec["state"].get("run_id"),
                    "status": rec["state"].get("status"),
                    "exit_reason": rec["state"].get("exit_reason"),
                    "func_pct": fm.get("func_pct"), "cond_pct": fm.get("cond_pct"),
                    "split_depth": rec["depth"],
                    "split": bool(rec.get("split")),
                })
            last_run = records[-1]["state"].get("run_id") if records else None
            baseline_from = (_last_coverage(cfg.runs_dir, last_run)
                             if records and records[-1]["state"].get("status") == "done" else None)
        leaves = [b for b in summary["coverage_batches"] if not b.get("split")]
        done = sum(1 for b in leaves if b.get("status") == "done")
        print(f"\n[M2] 覆盖轨完成：{done}/{len(leaves)} 批达标"
              + (f"（{len(summary['coverage_batches']) - len(leaves)} 个父批已拆批重跑）"
                 if len(summary["coverage_batches"]) != len(leaves) else ""))

    # ── [M3] scan track ─────────────────────────────────────────
    scan_result = None
    if not skip_scan and summary.get("exit_reason") != "codegraph_disabled":
        print("▶ [M3] 扫描轨（open-code-review 优先 / scan-agent 兜底 → 复现验证 → 四态裁决）")
        scan_result = await run_scan_track(
            cfg, master_run_id, master_dir,
            changed_functions=[f.to_dict() for f in ex.functions],
            diff_text=ex.diff_text, quiet=quiet,
            base_ref=base_ref, head_ref=head_ref,
            sandbox=sandbox,
        )
        summary["scan"] = {
            "issues": len(scan_result.get("issues", [])),
            "verdicts": {k: v["verdict"] for k, v in
                         (scan_result.get("verdicts") or {}).items()},
        }

    # ── [M4] aggregate report ───────────────────────────────────
    batches_meta = summary.get("coverage_batches", [])
    # 父批（split=True）只是"拆批前的一次尝试"，最终结论由拆出来的子批决定
    leaves = [b for b in batches_meta if not b.get("split")]
    done_count = sum(1 for b in leaves if b.get("status") == "done")
    summary["status"] = ("done" if leaves and done_count == len(leaves)
                         else ("partial" if leaves else "skipped"))
    summary["exit_reason"] = ("all_batches_met" if summary["status"] == "done"
                              else "partial_batches_not_met")
    blockers = review_reasons(scan_result, quality_summary, bool(ex.conflict_functions or ex.unresolved_files))
    if blockers:
        summary.update(status="partial", exit_reason=blockers[0], review_reasons=blockers)
    _write_json(master_dir / "mr_summary.json", summary)
    report_path = master_dir / "mr_final_report.md"
    _write_mr_report(cfg, summary, ex, scan_result, report_path)
    obs.emit("loop.exit", master_run_id, runs_dir=cfg.runs_dir,
             data={"status": summary["status"], "report": str(report_path)})
    print(f"\n▶ MR 闭环结束：{summary['status']}")
    print(f"  最终报告：{report_path}")
    summary["report_path"] = str(report_path)
    return summary


def _write_mr_report(cfg: ProjectConfig, summary: dict, ex: diffextract.DiffExtraction,
                     scan_result: dict | None, path: Path) -> None:
    """MR final report (dual-track summary)."""
    counts = ex.to_dict()["counts"]
    L = [
        f"# AIcoverage MR 增量闭环报告 — {summary['master_run_id']}",
        "",
        f"- **基准**：`{summary['base_ref']}` → `{summary['head_ref']}`"
        f"（全部输入来自本地 git diff，零外部平台依赖）",
        f"- **变更**：{counts['files']} 文件 / {counts['functions']} 函数"
        f"（可信 {counts['trusted']} · conflict {counts['conflict']} · "
        f"unresolved_files {counts['unresolved_files']}）",
        f"- **分批策略**：{summary.get('split_by', '—')}",
        f"- **达标线**：函数 ≥ {summary['thresholds']['func_pct']}% 且 "
        f"分支 ≥ {summary['thresholds']['cond_pct']}%（增量 scope 分母）",
        "",
    ]
    if ex.conflict_functions:
        L.append("## ⚠️ 归因冲突（不入覆盖轨分母，需人工确认）")
        for f in ex.conflict_functions:
            L.append(f"- `{f.file}` {f.qualified_name}: {f.note[:200]}")
        L.append("")
    if ex.unresolved_files:
        L.append("## ⚠️ 改动行不在任何已索引函数内（需人工确认）")
        L.append("".join(f"- `{f}`\n" for f in ex.unresolved_files))

    # coverage track
    batches = summary.get("coverage_batches", [])
    if batches:
        leaves = [b for b in batches if not b.get("split")]
        done = sum(1 for b in leaves if b.get("status") == "done")
        L += ["## 覆盖轨结果（增量覆盖率）", "",
              f"{done}/{len(leaves)} 批达标。", "",
              "| # | 函数数 | run_id | status | exit_reason | 增量func% | 增量cond% | 备注 |",
              "|---|-------|--------|--------|-------------|----------|----------|------|"]
        for b in batches:
            note = "已拆批重跑（结论见子批）" if b.get("split") else (
                f"拆自批次 {b['batch_index'].rsplit('.', 1)[0]}"
                if "." in str(b["batch_index"]) else "")
            L.append(
                f"| {b['batch_index']} | {len(b['functions'])} | `{b.get('run_id', '-')}` | "
                f"{b.get('status', '-')} | {b.get('exit_reason', '-')} | "
                f"{b.get('func_pct', '-')} | {b.get('cond_pct', '-')} | {note} |")
        L.append("")
        unreachable = summary.get("unreachable") or []
        if unreachable:
            L += ["### 入口不可达（疑似死代码/未接线）", ""]
            for f, fn in unreachable:
                L.append(f"- `{f}` :: `{fn}`（CodeGraph 反向追溯无法到达 "
                         f"`entrypoints`，已在对应批次的 gen 上下文里明确提示）")
            L.append("")
    elif summary.get("exit_reason") == "no_changed_functions":
        L += ["## 覆盖轨结果", "", "无可信变更函数，未运行。", ""]

    if summary.get("quality"):
        from .quality import render
        L += ["关联的独立质量记录（不改变覆盖率判定）", summary["quality"]["run_id"],
              render(summary["quality"])]

    # scan track
    if scan_result is not None:
        L += [render_scan_markdown(scan_result), ""]

    L += ["## 产物索引", "",
          f"- 变更函数清单：`{path.parent / 'changed_functions.json'}`",
          f"- diff 原文：`{path.parent / 'code_diff.txt'}`",
          f"- 分批明细：`{path.parent / 'diff_batches.json'}`",
          f"- 汇总状态：`{path.parent / 'mr_summary.json'}`"]
    for b in summary.get("coverage_batches", []):
        if b.get("run_id"):
            L.append(f"- 覆盖轨批次 {b['batch_index']}："
                     f"`{cfg.runs_dir / b['run_id'] / 'loop_final_report.md'}`")
    if scan_result is not None:
        L.append(f"- 扫描轨裁决：`{path.parent / 'scan' / 'bug_verification.json'}`")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(L), encoding="utf-8")
