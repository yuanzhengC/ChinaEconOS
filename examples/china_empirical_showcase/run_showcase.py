#!/usr/bin/env python3
"""运行 Phase 6 综合中国经管实证大案例端到端全链路治理与复现校验。

课题模拟：《区域政策、企业绿色创新与家庭福利——多源脏数据全链路治理》

一次性串联全部四大核心引擎与 DuckDB 不可变血缘账本：
1. ``geo_lineage``：2005–2022 县域政策面板对齐（巢湖拆分、宣武/崇文合并、长安撤县设区与跨省同名消歧、简阳划转）
   + Haversine 行标准化空间权重矩阵构建与 CSV/Stata 导出；
2. ``entity_resolver``：上市公司与绿色专利企业三阶消歧（曾用名、全角括号、USCC、总分公司硬隔离、跨省同名惩罚）
   + ``apply_review_decisions`` 灰区复核确定性闭环；
3. ``survey_harmonizer``：2018–2022 微观家庭福利 ``.dta`` 跨期对齐（先捕获 3 大 CRITICAL 陷阱，再修复至 0 告警）；
4. ``lineage_compiler``：导出 ``reproduce_pipeline.do``、``reproduce_pipeline.py``、``audit_report.html`` 与
   ``reproducibility_manifest.json``，并在独立 ``subprocess`` 中验证 ``reproduce_pipeline.py`` 脱离框架运行通过。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

# 确保直接以脚本方式运行时可导入项目源码与同目录数据生成器
SHOWCASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SHOWCASE_DIR.parent.parent
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
if str(SHOWCASE_DIR) not in sys.path:
    sys.path.insert(0, str(SHOWCASE_DIR))

from chinaecon_os.entity_resolver import EntityMatcher, apply_review_decisions
from chinaecon_os.geo_lineage import (
    SplitPolicy,
    align_panel,
    build_spatial_weight_matrix,
)
from chinaecon_os.lineage_compiler import LineageLedger, export_replication_bundle
from chinaecon_os.survey_harmonizer import harmonize_from_yaml
from generate_dirty_research_data import generate_all_dirty_data

OUTPUTS_DIR = SHOWCASE_DIR / "outputs"
console = Console()


def run_showcase(output_dir: Path = OUTPUTS_DIR) -> dict[str, Any]:
    """执行端到端综合实证大案例并校验独立 Python 复现脚本。"""
    raw_dir = SHOWCASE_DIR / "raw_data"
    out_dir = output_dir.expanduser().resolve()
    mid_dir = out_dir / "intermediate"
    repro_check_dir = out_dir / "repro_verify_run"
    for d in (raw_dir, out_dir, mid_dir, repro_check_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 0. 确定性生成原始多源脏数据
    files = generate_all_dirty_data(raw_dir)

    ledger_db = out_dir / "showcase_ledger.duckdb"
    if ledger_db.exists():
        ledger_db.unlink()
    ledger = LineageLedger(ledger_db)

    run_id = ledger.start_run(
        pipeline_name="《区域政策、企业绿色创新与家庭福利》多源脏数据全链路治理",
        description=(
            "端到端串联 geo_lineage（2005–2022 县域政策面板对齐 + 空间权重）、"
            "entity_resolver（上市公司与绿色专利三阶消歧 + 灰区复核闭环）、"
            "survey_harmonizer（2018–2022 家庭福利 .dta 跨期陷阱诊断与 0 告警修复）与 "
            "lineage_compiler（Stata .do / 纯 Pandas .py / 离线 HTML 审计报告编译）。"
        ),
        run_id="run_china_empirical_showcase",
    )

    # ------------------------------------------------------------------
    # Engine 1: geo_lineage — 县域面板对齐 + 空间权重矩阵
    # ------------------------------------------------------------------
    county_df = pd.read_csv(files["county_panel"], dtype={"region": str, "province": str})
    geo_res = align_panel(
        df=county_df,
        region_col="region",
        year_col="year",
        target_year=2022,
        value_cols=["gdp_billion", "green_policy_fund"],
        split_policy=SplitPolicy.PROPORTIONAL,
        province_col="province",
    )
    geo_aligned_csv = mid_dir / "county_panel_aligned_2022.csv"
    geo_cw_csv = mid_dir / "county_crosswalk_2022.csv"
    geo_res.aligned_df.to_csv(geo_aligned_csv, index=False, encoding="utf-8-sig")
    geo_res.crosswalk_df.to_csv(geo_cw_csv, index=False, encoding="utf-8-sig")

    # 入账 Step 1（带输入与输出文件 SHA-256 指纹）
    align_panel(
        df=county_df,
        region_col="region",
        year_col="year",
        target_year=2022,
        value_cols=["gdp_billion", "green_policy_fund"],
        split_policy=SplitPolicy.PROPORTIONAL,
        province_col="province",
        run_id=run_id,
        ledger=ledger,
        input_file=files["county_panel"],
        output_file=geo_aligned_csv,
        crosswalk_file=geo_cw_csv,
    )
    step1_id = ledger.get_run(run_id).steps[-1].step_id

    # 构建 2022 基准区划行标准化空间权重矩阵并导出 CSV & Stata
    coords_df = pd.read_csv(files["county_coords"], dtype={"adcode": str})
    spatial_res = build_spatial_weight_matrix(
        coords_df=coords_df,
        method="inverse_distance",
        row_standardize=True,
    )
    w_csv = mid_dir / "spatial_weights_2022.csv"
    w_dta = mid_dir / "spatial_weights_2022.dta"
    w_spmat = mid_dir / "spatial_weights_2022_spmat.txt"
    spatial_res.to_csv(w_csv)
    spatial_res.to_stata(w_dta, format_type="dta")
    spatial_res.to_stata(w_spmat, format_type="spmat")

    assert geo_res.audit.audit_report.dropped_rows == 0
    assert spatial_res.metadata.max_row_sum_error < 1e-12

    # ------------------------------------------------------------------
    # Engine 2: entity_resolver — 三阶消歧 + apply_review_decisions 闭环
    # ------------------------------------------------------------------
    left_df = pd.read_csv(files["left_firms"], dtype=str)
    right_df = pd.read_csv(files["right_firms"], dtype=str)

    matcher = EntityMatcher()
    ent_res = matcher.match_dataframes(
        left_df=left_df,
        right_df=right_df,
        left_col="firm_name",
        right_col="target_name",
        left_id_col="patent_applicant_id",
        right_id_col="stkcd",
        left_uscc_col="uscc",
        right_uscc_col="uscc",
    )
    ent_matches_csv = mid_dir / "firm_matches_raw.csv"
    ent_review_csv = mid_dir / "firm_review_queue.csv"
    ent_res.matches_df.to_csv(ent_matches_csv, index=False, encoding="utf-8-sig")
    ent_res.review_queue_df.to_csv(ent_review_csv, index=False, encoding="utf-8-sig")

    # 入账 Step 2
    matcher.match_dataframes(
        left_df=left_df,
        right_df=right_df,
        left_col="firm_name",
        right_col="target_name",
        left_id_col="patent_applicant_id",
        right_id_col="stkcd",
        left_uscc_col="uscc",
        right_uscc_col="uscc",
        run_id=run_id,
        ledger=ledger,
        left_file=files["left_firms"],
        right_file=files["right_firms"],
        matches_file=ent_matches_csv,
        review_queue_file=ent_review_csv,
        parent_step_ids=[step1_id],
    )
    step2_id = ledger.get_run(run_id).steps[-1].step_id

    # 基于 review_queue.csv 模拟人工/Agent 灰区复核裁决并确定性合入
    decision_rows: list[dict[str, str]] = []
    for _, rq in ent_res.review_queue_df.iterrows():
        rid = str(rq["review_id"])
        lname = str(rq["left_name"])
        if "云帆" in lname:
            decision_rows.append(
                {
                    "review_id": rid,
                    "decision": "approve",
                    "reviewer_note": "同城同字号云帆，核验工商更名与经营范围扩展后确认同一实体",
                }
            )
        else:
            decision_rows.append(
                {
                    "review_id": rid,
                    "decision": "reject",
                    "reviewer_note": "智能科技与电子商贸主营业务差异显著，核验非同一法人，驳回候选",
                }
            )
    decisions_csv = mid_dir / "firm_review_decisions.csv"
    pd.DataFrame(decision_rows, columns=["review_id", "decision", "reviewer_note"]).to_csv(
        decisions_csv, index=False, encoding="utf-8-sig"
    )
    arbitrated_res = apply_review_decisions(ent_res, decisions_csv)
    ent_final_csv = mid_dir / "firm_matches_arbitrated.csv"
    arbitrated_res.matches_df.to_csv(ent_final_csv, index=False, encoding="utf-8-sig")

    assert ent_res.audit.branch_isolation_count >= 1
    assert ent_res.audit.cross_province_penalty_count >= 1
    assert arbitrated_res.audit.audit_report.dropped_rows == 0

    # ------------------------------------------------------------------
    # Engine 3A: survey_harmonizer — 原始陷阱配置（命中全部三大 CRITICAL 告警）
    # ------------------------------------------------------------------
    survey_raw_res = harmonize_from_yaml(files["spec_raw"])
    survey_raw_csv = mid_dir / "household_panel_raw_diag.csv"
    survey_raw_res.panel_df.to_csv(survey_raw_csv, index=False, encoding="utf-8-sig")

    harmonize_from_yaml(
        files["spec_raw"],
        run_id=run_id,
        ledger=ledger,
        output_file=survey_raw_csv,
        parent_step_ids=[step2_id],
    )
    step3_id = ledger.get_run(run_id).steps[-1].step_id
    assert survey_raw_res.audit.critical_alert_count >= 3
    assert survey_raw_res.audit.audit_report.dropped_rows == 0

    # ------------------------------------------------------------------
    # Engine 3B: survey_harmonizer — 修复版配置（0 告警交付 + 均值一致性核验）
    # ------------------------------------------------------------------
    survey_fixed_res = harmonize_from_yaml(files["spec_fixed"])
    survey_fixed_csv = mid_dir / "household_panel_clean.csv"
    survey_fixed_res.panel_df.to_csv(survey_fixed_csv, index=False, encoding="utf-8-sig")

    harmonize_from_yaml(
        files["spec_fixed"],
        run_id=run_id,
        ledger=ledger,
        output_file=survey_fixed_csv,
        parent_step_ids=[step3_id],
    )
    assert survey_fixed_res.audit.critical_alert_count == 0
    assert survey_fixed_res.audit.warn_alert_count == 0
    assert survey_fixed_res.audit.audit_report.dropped_rows == 0

    # ------------------------------------------------------------------
    # Engine 4: lineage_compiler — 一键导出 Stata .do / 纯 Pandas .py / HTML 报告
    # ------------------------------------------------------------------
    finished_run = ledger.finish_run(run_id, status="completed")
    bundle = export_replication_bundle(finished_run, out_dir)

    # ------------------------------------------------------------------
    # 脱离 ChinaEconOS 独立 subprocess 复现检验
    # ------------------------------------------------------------------
    clean_env = os.environ.copy()
    clean_env.pop("PYTHONPATH", None)
    clean_env["PYTHONUTF8"] = "1"
    repro_proc = subprocess.run(
        [sys.executable, str(bundle.python_py_path)],
        cwd=str(repro_check_dir),
        env=clean_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if repro_proc.returncode != 0:
        raise RuntimeError(
            f"独立复现脚本 reproduce_pipeline.py 执行失败 (exit={repro_proc.returncode}):\n"
            f"STDOUT:\n{repro_proc.stdout}\nSTDERR:\n{repro_proc.stderr}"
        )

    # 汇总关键实证统计快照 JSON，供文档与打包脚本直接读取引用
    clean_df = survey_fixed_res.panel_df
    inc_18_mean = float(clean_df.loc[clean_df["wave"] == 2018, "disposable_income"].mean())
    inc_22_mean = float(clean_df.loc[clean_df["wave"] == 2022, "disposable_income"].mean())
    sat_18_mean = float(clean_df.loc[clean_df["wave"] == 2018, "welfare_satisfaction"].mean())
    sat_22_mean = float(clean_df.loc[clean_df["wave"] == 2022, "welfare_satisfaction"].mean())

    summary: dict[str, Any] = {
        "run_id": run_id,
        "outputs_dir": str(out_dir),
        "geo_lineage": {
            "input_rows": geo_res.audit.total_input_rows,
            "output_rows": len(geo_res.aligned_df),
            "matched_rows": geo_res.audit.matched_rows,
            "changed_region_rows": geo_res.audit.changed_region_rows,
            "split_event_rows": geo_res.audit.split_event_rows,
            "unmatched_or_ambiguous_preserved": geo_res.audit.unmatched_row_count,
            "dropped_rows": geo_res.audit.audit_report.dropped_rows,
            "spatial_regions": spatial_res.metadata.num_regions,
            "spatial_nonzero_edges": spatial_res.metadata.nonzero_edges,
            "spatial_max_row_sum_error": spatial_res.metadata.max_row_sum_error,
        },
        "entity_resolver": {
            "total_left_records": ent_res.audit.total_left_records,
            "tier1_exact_count": ent_res.audit.tier1_exact_count,
            "tier2_high_conf_count": ent_res.audit.tier2_high_conf_count,
            "tier3_review_initial": ent_res.audit.tier3_review_count,
            "tier3_approved_after_loop": arbitrated_res.audit.tier3_approved_count,
            "tier3_rejected_after_loop": arbitrated_res.audit.tier3_rejected_count,
            "branch_isolation_count": ent_res.audit.branch_isolation_count,
            "cross_province_penalty_count": ent_res.audit.cross_province_penalty_count,
            "dropped_rows": arbitrated_res.audit.audit_report.dropped_rows,
        },
        "survey_harmonizer": {
            "raw_critical_alerts": survey_raw_res.audit.critical_alert_count,
            "fixed_critical_alerts": survey_fixed_res.audit.critical_alert_count,
            "fixed_warn_alerts": survey_fixed_res.audit.warn_alert_count,
            "total_rows": len(clean_df),
            "balanced_households": survey_fixed_res.audit.balanced_entities,
            "income_mean_2018": round(inc_18_mean, 2),
            "income_mean_2022_fixed": round(inc_22_mean, 2),
            "satisfaction_mean_2018": round(sat_18_mean, 3),
            "satisfaction_mean_2022_fixed": round(sat_22_mean, 3),
            "dropped_rows": survey_fixed_res.audit.audit_report.dropped_rows,
        },
        "lineage_compiler": {
            "step_count": len(finished_run.steps),
            "total_dropped_rows": finished_run.total_dropped_rows,
            "stata_do_path": str(bundle.stata_do_path),
            "stata_do_sha256": bundle.stata_do_sha256,
            "python_py_path": str(bundle.python_py_path),
            "python_py_sha256": bundle.python_py_sha256,
            "html_report_path": str(bundle.html_report_path),
            "html_report_sha256": bundle.html_report_sha256,
            "manifest_json_path": str(bundle.manifest_json_path),
            "standalone_python_repro_verified": True,
        },
    }
    (out_dir / "showcase_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Rich 终端美观输出总览
    table = Table(
        title="ChinaEconOS · 综合中国经管实证大案例全链路治理结果",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("核心引擎", style="bold magenta", no_wrap=True)
    table.add_column("治理任务与关键实证指标", style="white")
    table.add_column("零丢弃审计", justify="center", style="bold green", no_wrap=True)

    table.add_row(
        "geo_lineage",
        (
            f"2005–2022 县域面板对齐至 2022 口径：{geo_res.audit.matched_rows}/{geo_res.audit.total_input_rows} 匹配，"
            f"历史变迁 {geo_res.audit.changed_region_rows} 行，一拆多 {geo_res.audit.split_event_rows} 行，"
            f"多义保留 {geo_res.audit.unmatched_row_count} 行；10×10 行标准化空间权重误差={spatial_res.metadata.max_row_sum_error:.1e}"
        ),
        "dropped=0 ✓",
    )
    table.add_row(
        "entity_resolver",
        (
            f"上市公司×绿色专利消歧：Tier1={ent_res.audit.tier1_exact_count} · Tier2={ent_res.audit.tier2_high_conf_count} · "
            f"分支硬隔离={ent_res.audit.branch_isolation_count} · 跨省同名惩罚={ent_res.audit.cross_province_penalty_count}；"
            f"灰区闭环 通过={arbitrated_res.audit.tier3_approved_count}/驳回={arbitrated_res.audit.tier3_rejected_count}"
        ),
        "dropped=0 ✓",
    )
    table.add_row(
        "survey_harmonizer",
        (
            f"2018–2022 家庭福利 .dta（{len(clean_df)} 行，{survey_fixed_res.audit.balanced_entities} 平衡户）："
            f"原始 CRITICAL={survey_raw_res.audit.critical_alert_count} → 修复后 CRITICAL={survey_fixed_res.audit.critical_alert_count}；"
            f"收入均值 {inc_18_mean:,.0f} vs {inc_22_mean:,.0f} 元，满意度 {sat_18_mean:.2f} vs {sat_22_mean:.2f}"
        ),
        "dropped=0 ✓",
    )
    table.add_row(
        "lineage_compiler",
        (
            f"Run `{run_id}`（{len(finished_run.steps)} 步 DAG）已导出 reproduce_pipeline.do / .py / audit_report.html；"
            "独立 subprocess 执行 reproduce_pipeline.py 100% 通过"
        ),
        "verified ✓",
    )

    console.print(table)
    console.print(
        Panel.fit(
            f"Stata 复现脚本: [cyan]{bundle.stata_do_path}[/cyan]\n"
            f"Python 复现脚本: [cyan]{bundle.python_py_path}[/cyan]\n"
            f"离线 HTML 审计报告: [cyan]{bundle.html_report_path}[/cyan]",
            title="Phase 6 大案例复现包产物",
            border_style="green",
        )
    )
    return summary


if __name__ == "__main__":
    run_showcase()
