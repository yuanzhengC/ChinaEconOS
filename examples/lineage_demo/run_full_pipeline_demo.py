#!/usr/bin/env python3
"""运行串联三大核心引擎（geo_lineage + entity_resolver + survey_harmonizer）的综合血缘演示并导出 HTML 审计报告。

用于生成 Phase 4 展示级复现包与顶刊附录级离线 HTML 审计报告（供 ``scripts/capture_artifact.py capture-html`` 截图）。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from chinaecon_os.entity_resolver import EntityMatcher
from chinaecon_os.geo_lineage import SplitPolicy, align_panel
from chinaecon_os.lineage_compiler import LineageLedger, export_replication_bundle
from chinaecon_os.survey_harmonizer import harmonize_from_yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def run_demo_pipeline(work_dir: Path | None = None) -> tuple[Path, str]:
    """串联三大引擎入账 DuckDB 血缘账本并导出完整学术复现包。"""
    base = (work_dir or (PROJECT_ROOT / "tmp" / "lineage_demo_bundle")).resolve()
    raw_dir = base / "inputs"
    mid_dir = base / "engine_outputs"
    bundle_dir = base / "replication_package"
    for d in (raw_dir, mid_dir, bundle_dir):
        d.mkdir(parents=True, exist_ok=True)

    ledger_db = base / "lineage_ledger.duckdb"
    if ledger_db.exists():
        ledger_db.unlink()
    ledger = LineageLedger(ledger_db)

    run_id = ledger.start_run(
        pipeline_name="中国宏观区划—微观企业—家户调查全链路实证数据治理流水线",
        description=(
            "串联 geo_lineage（2005–2015 历史区划对齐至 2020 口径）、entity_resolver（多源中文企业三阶消歧与分支硬隔离）"
            "及 survey_harmonizer（2018–2022 家庭微观调查跨期异常探针诊断与口径修复）的端到端可复现工作流。"
        ),
        run_id="run_chinaecon_e2e_demo",
    )

    # ------------------------------------------------------------------
    # Step 1: geo_lineage — 行政区划跨年面板对齐（含巢湖一拆多、宣武合并、宿迁升级）
    # ------------------------------------------------------------------
    geo_input_csv = raw_dir / "county_macro_panel.csv"
    geo_df = pd.DataFrame(
        {
            "region": [
                "巢湖市",
                "宣武区",
                "西城区",
                "宿迁县",
                "长安县",
                "莱芜市",
                "未知测试区县",
            ],
            "year": [2005, 2005, 2005, 1995, 2000, 2015, 2015],
            "gdp": [360.0, 220.0, 480.0, 145.0, 190.0, 620.0, 50.0],
        }
    )
    geo_df.to_csv(geo_input_csv, index=False, encoding="utf-8-sig")

    geo_res = align_panel(
        df=geo_df,
        region_col="region",
        year_col="year",
        target_year=2020,
        value_cols=["gdp"],
        split_policy=SplitPolicy.PROPORTIONAL,
    )
    geo_aligned_csv = mid_dir / "geo_aligned_2020.csv"
    geo_cw_csv = mid_dir / "geo_crosswalk_2020.csv"
    geo_res.aligned_df.to_csv(geo_aligned_csv, index=False, encoding="utf-8-sig")
    geo_res.crosswalk_df.to_csv(geo_cw_csv, index=False, encoding="utf-8-sig")

    # 重新入账带输出制品指纹的 Step 1
    align_panel(
        df=geo_df,
        region_col="region",
        year_col="year",
        target_year=2020,
        value_cols=["gdp"],
        split_policy=SplitPolicy.PROPORTIONAL,
        run_id=run_id,
        ledger=ledger,
        input_file=geo_input_csv,
        output_file=geo_aligned_csv,
        crosswalk_file=geo_cw_csv,
    )
    step1_id = ledger.get_run(run_id).steps[-1].step_id

    # ------------------------------------------------------------------
    # Step 2: entity_resolver — 中文企业多源实体三阶消歧与分支隔离
    # ------------------------------------------------------------------
    left_csv = PROJECT_ROOT / "examples" / "entity_demo" / "left_firms.csv"
    right_csv = PROJECT_ROOT / "examples" / "entity_demo" / "right_firms.csv"
    left_df = pd.read_csv(left_csv, dtype=str)
    right_df = pd.read_csv(right_csv, dtype=str)

    matcher = EntityMatcher()
    ent_res = matcher.match_dataframes(
        left_df,
        right_df,
        left_col="firm_name",
        right_col="target_name",
        left_uscc_col="uscc",
        right_uscc_col="uscc",
    )
    ent_matches_csv = mid_dir / "entity_matches.csv"
    ent_review_csv = mid_dir / "entity_review_queue.csv"
    ent_res.matches_df.to_csv(ent_matches_csv, index=False, encoding="utf-8-sig")
    ent_res.review_queue_df.to_csv(ent_review_csv, index=False, encoding="utf-8-sig")

    matcher.match_dataframes(
        left_df,
        right_df,
        left_col="firm_name",
        right_col="target_name",
        left_uscc_col="uscc",
        right_uscc_col="uscc",
        run_id=run_id,
        ledger=ledger,
        left_file=left_csv,
        right_file=right_csv,
        matches_file=ent_matches_csv,
        review_queue_file=ent_review_csv,
        parent_step_ids=[step1_id],
    )
    step2_id = ledger.get_run(run_id).steps[-1].step_id

    # ------------------------------------------------------------------
    # Step 3: survey_harmonizer — 2018-2022 原始跨期诊断（精准抓出三大陷阱）
    # ------------------------------------------------------------------
    raw_spec = PROJECT_ROOT / "examples" / "survey_demo" / "spec_raw_traps.yaml"
    survey_raw_res = harmonize_from_yaml(raw_spec)
    survey_raw_csv = mid_dir / "survey_panel_raw_diag.csv"
    survey_raw_res.panel_df.to_csv(survey_raw_csv, index=False, encoding="utf-8-sig")

    harmonize_from_yaml(
        raw_spec,
        run_id=run_id,
        ledger=ledger,
        output_file=survey_raw_csv,
        parent_step_ids=[step2_id],
    )
    step3_id = ledger.get_run(run_id).steps[-1].step_id

    # ------------------------------------------------------------------
    # Step 4: survey_harmonizer — 按探针建议应用修复 YAML（0 告警交付版）
    # ------------------------------------------------------------------
    fixed_spec = PROJECT_ROOT / "examples" / "survey_demo" / "spec_fixed.yaml"
    survey_fixed_res = harmonize_from_yaml(fixed_spec)
    survey_fixed_csv = mid_dir / "survey_panel_fixed.csv"
    survey_fixed_res.panel_df.to_csv(survey_fixed_csv, index=False, encoding="utf-8-sig")

    harmonize_from_yaml(
        fixed_spec,
        run_id=run_id,
        ledger=ledger,
        output_file=survey_fixed_csv,
        parent_step_ids=[step3_id],
    )

    finished_run = ledger.finish_run(run_id, status="completed")
    bundle = export_replication_bundle(finished_run, bundle_dir)
    return bundle.html_report_path, run_id


if __name__ == "__main__":
    html_path, rid = run_demo_pipeline()
    print(f"Run ID: {rid}")
    print(f"Audit HTML: {html_path}")
