"""``lineage_compiler`` 引擎全覆盖单元测试。

重点覆盖：
1. DuckDB 不可变血缘账本（``LineageLedger``）：``start_run`` / ``record_step`` / ``finish_run`` /
   ``list_runs`` / ``get_run``、禁止覆写不可变约束、``dropped_rows == 0`` 强校验与
   ``ReproducibilityManifest`` 冻结契约映射；
2. 串联 ``geo_lineage`` + ``entity_resolver`` + ``survey_harmonizer`` 三大引擎的完整入账流水线；
3. 双语言透明代码编译：导出 ``reproduce_pipeline.do``（Stata 17/18）与 ``reproduce_pipeline.py``（零框架依赖纯 Pandas）；
4. **核心硬核复现验证**：通过 ``subprocess`` 真实执行生成的 ``reproduce_pipeline.py``，
   验证零报错且复现产出的三大引擎清洗结果与原引擎直接产出 100% 一致；
5. 顶刊附录级离线 HTML 审计报告（零外网 CDN、内联 SVG DAG + 质量柱状图 + SHA-256 指纹清单）；
6. ``chinaecon lineage status / history / export`` CLI 端到端测试。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from chinaecon_os.cli import app
from chinaecon_os.entity_resolver import EntityMatcher
from chinaecon_os.geo_lineage import SplitPolicy, align_panel
from chinaecon_os.lineage_compiler import (
    LineageLedger,
    StepRecord,
    export_replication_bundle,
)
from chinaecon_os.survey_harmonizer import harmonize_from_yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENTITY_DEMO_DIR = PROJECT_ROOT / "examples" / "entity_demo"
SURVEY_DEMO_DIR = PROJECT_ROOT / "examples" / "survey_demo"


def test_ledger_immutability_and_strict_drop_invariant(tmp_path: Path) -> None:
    """验证血缘账本不可变性（禁止重复 run_id/step_id）与 dropped_rows == 0 强校验。"""
    ledger = LineageLedger(tmp_path / "test_immut.duckdb")
    rid = ledger.start_run(pipeline_name="不可变约束测试", run_id="run_immut_01")

    with pytest.raises(ValueError, match="已存在"):
        ledger.start_run(pipeline_name="重复运行", run_id="run_immut_01")

    ledger.record_step(
        run_id=rid,
        step_id="step_fixed_01",
        engine="custom",
        step_name="步骤一",
        input_rows=10,
        output_rows=10,
        dropped_rows=0,
    )
    with pytest.raises(ValueError, match="已存在"):
        ledger.record_step(
            run_id=rid,
            step_id="step_fixed_01",
            engine="custom",
            step_name="重复步骤",
            input_rows=10,
            output_rows=10,
            dropped_rows=0,
        )

    with pytest.raises(ValueError, match="dropped_rows"):
        StepRecord(
            step_id="bad_step",
            run_id=rid,
            step_order=2,
            step_name="非法丢行",
            engine="custom",
            input_rows=10,
            output_rows=8,
            dropped_rows=2,
        )


def test_three_engine_pipeline_reproduce_python_execution_and_html_report(tmp_path: Path) -> None:
    """串联三大引擎入账，真实执行编译后的独立 Python 脚本并核验输出 100% 一致。"""
    db_path = tmp_path / "lineage.duckdb"
    work_dir = tmp_path / "work"
    bundle_dir = tmp_path / "replication_bundle"
    work_dir.mkdir(parents=True, exist_ok=True)

    ledger = LineageLedger(db_path)
    run_id = ledger.start_run(
        pipeline_name="三引擎全链路实证复现测试",
        description="串联 geo_lineage + entity_resolver + survey_harmonizer 的综合验证",
        run_id="run_e2e_verify",
    )

    # --- Step 1: geo_lineage ---
    geo_input_csv = work_dir / "raw_geo.csv"
    geo_df = pd.DataFrame(
        {
            "region": ["巢湖市", "宣武区", "西城区", "长安县", "未知县城"],
            "year": [2005, 2005, 2005, 2000, 2015],
            "gdp": [300.0, 200.0, 450.0, 180.0, 40.0],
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
    geo_aligned_csv = work_dir / "geo_aligned.csv"
    geo_cw_csv = work_dir / "geo_crosswalk.csv"
    geo_res.aligned_df.to_csv(geo_aligned_csv, index=False, encoding="utf-8-sig")
    geo_res.crosswalk_df.to_csv(geo_cw_csv, index=False, encoding="utf-8-sig")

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
    step1_id = ledger.get_run(run_id).steps[0].step_id

    # --- Step 2: entity_resolver ---
    left_csv = ENTITY_DEMO_DIR / "left_firms.csv"
    right_csv = ENTITY_DEMO_DIR / "right_firms.csv"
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
    ent_matches_csv = work_dir / "entity_matches.csv"
    ent_review_csv = work_dir / "entity_review_queue.csv"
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
    step2_id = ledger.get_run(run_id).steps[1].step_id

    # --- Step 3: survey_harmonizer (采用 spec_fixed.yaml 完整测试 missing_codes/invert_scale/scale_factor) ---
    fixed_yaml = SURVEY_DEMO_DIR / "spec_fixed.yaml"
    survey_res = harmonize_from_yaml(fixed_yaml)
    survey_out_csv = work_dir / "survey_fixed_panel.csv"
    survey_res.panel_df.to_csv(survey_out_csv, index=False, encoding="utf-8-sig")

    harmonize_from_yaml(
        fixed_yaml,
        run_id=run_id,
        ledger=ledger,
        output_file=survey_out_csv,
        parent_step_ids=[step2_id],
    )
    step3_id = ledger.get_run(run_id).steps[2].step_id

    finished = ledger.finish_run(run_id, status="completed")
    assert finished.status == "completed"
    assert len(finished.steps) == 3
    assert finished.total_dropped_rows == 0

    # 验证冻结 ReproducibilityManifest 映射
    manifest = finished.to_manifest()
    assert manifest.run_id == run_id
    assert len(manifest.audit_reports) == 3
    assert all(r.dropped_rows == 0 for r in manifest.audit_reports)
    assert len(manifest.nodes) >= 6
    assert len(manifest.edges) >= 5

    # 导出复现包（.do / .py / .html / manifest.json）
    bundle = export_replication_bundle(finished, bundle_dir)
    assert bundle.stata_do_path.exists()
    assert bundle.python_py_path.exists()
    assert bundle.html_report_path.exists()
    assert bundle.manifest_json_path.exists()

    # 1) 检查 Stata .do 脚本关键透明结构
    stata_text = bundle.stata_do_path.read_text(encoding="utf-8")
    assert "version 17" in stata_text
    assert "capture log close" in stata_text
    assert "merge 1:m source_row_index" in stata_text
    assert "mvdecode consumption, mv(-8 -9)" in stata_text
    assert "* 10000" in stata_text
    assert "(1.0 + 5.0) - satisfaction" in stata_text or "(1 + 5) - satisfaction" in stata_text
    assert "summarize" in stata_text

    # 2) 检查独立 Python 脚本绝不依赖 chinaecon_os，并通过 subprocess 真实执行！
    py_text = bundle.python_py_path.read_text(encoding="utf-8")
    assert "import chinaecon_os" not in py_text
    assert "from chinaecon_os" not in py_text

    completed = subprocess.run(
        [sys.executable, str(bundle.python_py_path)],
        cwd=str(bundle_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert completed.returncode == 0, f"复现脚本执行失败:\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"

    repro_dir = bundle_dir / "reproduced_outputs"
    repro_geo = pd.read_csv(repro_dir / f"{step1_id}_geo_aligned.csv", dtype={"target_adcode": str})
    repro_ent = pd.read_csv(repro_dir / f"{step2_id}_entity_matched.csv", dtype={"left_id": str, "right_id": str})
    repro_survey = pd.read_csv(repro_dir / f"{step3_id}_survey_harmonized.csv", dtype={"hhid": str, "consumption__raw_missing": str})

    # 核心校验 A：geo_lineage 复现结果与引擎原产出 100% 一致
    orig_geo = pd.read_csv(geo_aligned_csv, dtype={"target_adcode": str})
    assert len(repro_geo) == len(orig_geo)
    assert repro_geo["target_adcode"].fillna("").tolist() == orig_geo["target_adcode"].fillna("").tolist()
    assert repro_geo["year"].tolist() == orig_geo["year"].tolist()
    assert np.allclose(repro_geo["gdp"].to_numpy(dtype=float), orig_geo["gdp"].to_numpy(dtype=float), atol=1e-6)

    # 核心校验 B：entity_resolver 复现结果与引擎原产出 100% 一致
    orig_ent = pd.read_csv(ent_matches_csv, dtype={"left_id": str, "right_id": str})
    assert len(repro_ent) == len(orig_ent) == len(left_df)
    assert repro_ent["left_id"].tolist() == orig_ent["left_id"].tolist()
    assert repro_ent["right_id"].fillna("").tolist() == orig_ent["right_id"].fillna("").tolist()
    assert repro_ent["match_tier"].tolist() == orig_ent["match_tier"].tolist()
    assert repro_ent["match_status"].tolist() == orig_ent["match_status"].tolist()

    # 核心校验 C：survey_harmonizer 复现结果（从原始 .dta 独立重算！）与引擎原产出 100% 一致
    orig_survey = pd.read_csv(survey_out_csv, dtype={"hhid": str, "consumption__raw_missing": str})
    assert len(repro_survey) == len(orig_survey) == 480
    assert repro_survey["hhid"].tolist() == orig_survey["hhid"].tolist()
    assert repro_survey["wave"].tolist() == orig_survey["wave"].tolist()
    for col in ("income", "satisfaction", "consumption", "household_size"):
        assert np.allclose(
            repro_survey[col].to_numpy(dtype=float),
            orig_survey[col].to_numpy(dtype=float),
            equal_nan=True,
            atol=1e-6,
        )
    assert (
        repro_survey["consumption__raw_missing"].fillna("").tolist()
        == orig_survey["consumption__raw_missing"].fillna("").tolist()
    )

    # 3) 检查离线 HTML 审计报告（零外网 CDN 链接、含内联 SVG 与 SHA-256 指纹）
    html_text = bundle.html_report_path.read_text(encoding="utf-8")
    assert not re.search(r'<script[^>]+src=["\']https?://', html_text, re.IGNORECASE)
    assert not re.search(r'<link[^>]+href=["\']https?://', html_text, re.IGNORECASE)
    assert "<svg" in html_text
    assert "dropped_rows == 0" in html_text
    assert bundle.stata_do_sha256 in html_text
    assert bundle.python_py_sha256 in html_text
    assert "geo_lineage" in html_text
    assert "entity_resolver" in html_text
    assert "survey_harmonizer" in html_text


def test_cli_lineage_history_and_export(tmp_path: Path) -> None:
    """验证 chinaecon lineage status / history / export CLI 命令端到端可用。"""
    db_path = tmp_path / "cli_ledger.duckdb"
    ledger = LineageLedger(db_path)
    rid = ledger.start_run(pipeline_name="CLI 端到端血缘验证", run_id="run_cli_001")
    harmonize_from_yaml(SURVEY_DEMO_DIR / "spec_raw_traps.yaml", run_id=rid, ledger=ledger)
    ledger.finish_run(rid, status="completed")

    runner = CliRunner()

    status_res = runner.invoke(app, ["lineage", "status", "--db", str(db_path)])
    assert status_res.exit_code == 0, status_res.stdout
    assert "lineage_compiler" in status_res.stdout

    hist_res = runner.invoke(
        app,
        ["lineage", "history", "--limit", "5", "--db", str(db_path)],
        env={"COLUMNS": "140"},
    )
    assert hist_res.exit_code == 0, hist_res.stdout
    assert "run_cli_001" in hist_res.stdout
    assert "COMPLETED" in hist_res.stdout

    export_dir = tmp_path / "cli_export"
    exp_res = runner.invoke(
        app,
        ["lineage", "export", "run_cli_001", "--output", str(export_dir), "--db", str(db_path)],
    )
    assert exp_res.exit_code == 0, exp_res.stdout
    assert (export_dir / "reproduce_pipeline.do").exists()
    assert (export_dir / "reproduce_pipeline.py").exists()
    assert (export_dir / "audit_report.html").exists()
    assert (export_dir / "reproducibility_manifest.json").exists()
