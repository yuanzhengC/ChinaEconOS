"""``survey_harmonizer`` 引擎全覆盖单元测试。

重点覆盖：
1. Stata ``.dta`` 与 ``.csv`` 多格式元数据剖析（``variable_labels``、``value_labels`` 自动提取与特殊缺失编码风险扫描）；
2. 声明式 YAML 规范加载、Pydantic v2 校验与冻结核心契约 ``SurveyVariableSpec`` 映射；
3. 三大实证跨期陷阱（单位元→万元突变、1-5 量表方向反转、残留 -8/-9 跳答缺失）100% 精准触发预期探针告警；
4. 应用修复 YAML（``spec_fixed.yaml``）后全部告警消除、核心跨期均值/中位数恢复一致、原始缺失码留痕完整；
5. 离散值重编码（``recode_map``）、缺失源列容错与 ``AuditReport.dropped_rows == 0`` 严格审计不变量；
6. ``chinaecon survey status / profile / harmonize`` CLI 端到端通过（含 ``--export-dta`` 验证）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from chinaecon_os.cli import app
from chinaecon_os.survey_harmonizer import (
    ContaminationRisk,
    HarmonizationSpec,
    ProbeSeverity,
    ProbeType,
    harmonize_from_yaml,
    harmonize_survey,
    load_harmonization_spec,
    profile_survey_file,
)

DEMO_DIR = Path(__file__).resolve().parent.parent / "examples" / "survey_demo"


def test_dta_and_csv_metadata_profiling_and_missing_scan(tmp_path: Path) -> None:
    """验证 .dta 变量标签/值标签提取、特殊缺失编码污染扫描与 .csv 兼容剖析。"""
    # 1. Stata .dta 元数据与缺失编码污染剖析
    profile_2022 = profile_survey_file(DEMO_DIR / "survey_2022.dta")
    assert profile_2022.file_format == "dta"
    assert profile_2022.row_count == 240
    assert profile_2022.column_count == 6
    assert profile_2022.has_variable_labels is True
    assert profile_2022.has_value_labels is True
    assert profile_2022.contaminated_variable_count >= 1

    vars_by_name = {v.name: v for v in profile_2022.variables}
    assert "万元" in (vars_by_name["fincome22"].variable_label or "")
    assert vars_by_name["q_sat22"].value_labels["1"] == "非常满意"
    assert vars_by_name["q_sat22"].value_labels["5"] == "非常不满意"

    # fexp22 必须高风险识别 -8 与 -9
    fexp_profile = vars_by_name["fexp22"]
    assert fexp_profile.contamination_risk == ContaminationRisk.HIGH
    detected_codes = {h.code: h.count for h in fexp_profile.suspected_missing_codes}
    assert detected_codes[-8] == 18
    assert detected_codes[-9] == 14
    assert fexp_profile.suspected_missing_total_count == 32
    assert fexp_profile.value_labels["-8"] == "不适用/问卷跳答"

    # 2. CSV 剖析（含正值离群缺失编码 88 / 99）
    csv_path = tmp_path / "mini_cgss.csv"
    pd.DataFrame(
        {
            "pid": [f"P{i}" for i in range(1, 51)],
            "trust": [4, 3, 5, 4, 2] * 9 + [88, 99, 88, -8, -1],
            "age": list(range(20, 70)),
        }
    ).to_csv(csv_path, index=False)

    csv_profile = profile_survey_file(csv_path)
    assert csv_profile.file_format == "csv"
    assert csv_profile.row_count == 50
    csv_vars = {v.name: v for v in csv_profile.variables}
    assert csv_vars["trust"].contamination_risk == ContaminationRisk.HIGH
    trust_codes = {h.code for h in csv_vars["trust"].suspected_missing_codes}
    assert {-8, -1, 88, 99}.issubset(trust_codes)


def test_raw_traps_trigger_all_expected_probes_and_zero_drops() -> None:
    """验证未修复 YAML 100% 触发三大陷阱对应的 4 类确定性探针，且 dropped_rows == 0。"""
    spec = load_harmonization_spec(DEMO_DIR / "spec_raw_traps.yaml")
    core_specs = spec.to_core_variable_specs()
    assert len(core_specs) == 8  # 4 变量 × 2 波次

    result = harmonize_from_yaml(DEMO_DIR / "spec_raw_traps.yaml")

    # 严格审计不变量：输入 240+240=480 行，输出 480 行，dropped_rows == 0
    assert len(result.panel_df) == 480
    assert result.audit.audit_report.total_input_rows == 480
    assert result.audit.audit_report.total_output_rows == 480
    assert result.audit.audit_report.dropped_rows == 0
    assert result.audit.total_unique_entities == 270
    assert result.audit.balanced_entities == 210

    # 验证三大陷阱分别命中对应的 CRITICAL 确定性探针
    alerts_by_key = {(a.variable, a.probe_type): a for a in result.audit.probe_alerts}

    # 陷阱 1：income 元→万元突变 -> SCALE_JUMP + DISTRIBUTION_DRIFT
    assert ("income", ProbeType.SCALE_JUMP) in alerts_by_key
    scale_alert = alerts_by_key[("income", ProbeType.SCALE_JUMP)]
    assert scale_alert.severity == ProbeSeverity.CRITICAL
    assert "scale_factor: 10000" in scale_alert.recommendation
    assert ("income", ProbeType.DISTRIBUTION_DRIFT) in alerts_by_key

    # 陷阱 2：satisfaction 1-5 量表反转 -> SCALE_INVERSION + DISTRIBUTION_DRIFT
    assert ("satisfaction", ProbeType.SCALE_INVERSION) in alerts_by_key
    invert_alert = alerts_by_key[("satisfaction", ProbeType.SCALE_INVERSION)]
    assert invert_alert.severity == ProbeSeverity.CRITICAL
    assert "invert_scale: [1, 5]" in invert_alert.recommendation
    assert ("satisfaction", ProbeType.DISTRIBUTION_DRIFT) in alerts_by_key

    # 陷阱 3：consumption 残留 -8/-9 -> RESIDUAL_MISSING_CODE
    assert ("consumption", ProbeType.RESIDUAL_MISSING_CODE) in alerts_by_key
    miss_alert = alerts_by_key[("consumption", ProbeType.RESIDUAL_MISSING_CODE)]
    assert miss_alert.severity == ProbeSeverity.CRITICAL
    assert "-8" in miss_alert.recommendation and "-9" in miss_alert.recommendation

    # 对照干净变量 household_size 不应产生任何误报
    assert all(a.variable != "household_size" for a in result.audit.probe_alerts)


def test_fixed_spec_eliminates_all_alerts_and_restores_mean_consistency() -> None:
    """验证应用修复 YAML 后所有探针告警清零、核心均值恢复一致且原始缺失码完整留痕。"""
    result = harmonize_from_yaml(DEMO_DIR / "spec_fixed.yaml")

    # 1. 严格审计不变量：样本一行不丢
    assert len(result.panel_df) == 480
    assert result.audit.audit_report.dropped_rows == 0

    # 2. 全部跨期探针告警彻底消除
    assert result.audit.critical_alert_count == 0
    assert result.audit.warn_alert_count == 0
    assert result.audit.info_alert_count == 0
    assert len(result.audit.probe_alerts) == 0

    # 3. 核验核心变量跨波次均值恢复高度一致
    panel = result.panel_df
    w18 = panel[panel["wave"] == 2018]
    w22 = panel[panel["wave"] == 2022]

    # 收入统一至元口径（差异在 ±10% 合理区间内）
    inc_ratio = float(w22["income"].mean()) / float(w18["income"].mean())
    assert 0.90 <= inc_ratio <= 1.15

    # 满意度方向统一（2018 与 2022 均约 3.7-3.9，差距 < 0.3）
    assert abs(float(w22["satisfaction"].mean()) - float(w18["satisfaction"].mean())) < 0.30

    # 消费支出剔除 -8/-9 后均值恢复一致，且原编码完整保存在 consumption__raw_missing 审计列
    cons_ratio = float(w22["consumption"].mean()) / float(w18["consumption"].mean())
    assert 0.95 <= cons_ratio <= 1.15
    assert int(w22["consumption"].isna().sum()) == 32
    assert int((w22["consumption__raw_missing"] == "-8").sum()) == 18
    assert int((w22["consumption__raw_missing"] == "-9").sum()) == 14


def test_recode_map_and_missing_column_preservation(tmp_path: Path) -> None:
    """验证离散值重编码（recode_map）、缺列波次容错与 Pydantic 契约边界校验。"""
    w1_csv = tmp_path / "w2016.csv"
    w2_csv = tmp_path / "w2020.csv"

    pd.DataFrame(
        {
            "pid": ["P1", "P2", "P3", "P4"],
            "hukou16": [1, 2, 1, -8],  # 1=农业, 2=非农
            "extra16": [10.0, 20.0, 30.0, 40.0],
        }
    ).to_csv(w1_csv, index=False)

    pd.DataFrame(
        {
            "pid": ["P1", "P2", "P3"],
            "hukou20": [1, 0, 1],  # 1=农业, 0=非农（重编码口径不同）
        }
    ).to_csv(w2_csv, index=False)

    spec = HarmonizationSpec.model_validate(
        {
            "survey_name": "RecodeTestSurvey",
            "id_col": "pid",
            "waves": [
                {"wave": 2016, "path": str(w1_csv)},
                {"wave": 2020, "path": str(w2_csv)},
            ],
            "variables": [
                {
                    "target_var": "is_rural_hukou",
                    "var_type": "categorical",
                    "waves": {
                        2016: {
                            "raw_var": "hukou16",
                            "missing_codes": [-8],
                            "recode_map": {1: 1, 2: 0},
                        },
                        2020: {
                            "raw_var": "hukou20",
                        },
                    },
                },
                {
                    "target_var": "optional_metric",
                    "var_type": "continuous",
                    "waves": {
                        2016: {"raw_var": "extra16"},
                        2020: {"raw_var": "non_existent_col"},
                    },
                },
            ],
        }
    )

    res = harmonize_survey(spec)
    assert res.audit.audit_report.dropped_rows == 0
    assert len(res.panel_df) == 7

    w16 = res.panel_df[res.panel_df["wave"] == 2016].reset_index(drop=True)
    assert w16["is_rural_hukou"].iloc[:3].tolist() == [1.0, 0.0, 1.0]
    assert pd.isna(w16["is_rural_hukou"].iloc[3])
    assert w16["is_rural_hukou__raw_missing"].iloc[3] == "-8"

    # 缺失源列应记录 WARNING 审计事件而不丢行
    assert any(e.action == "missing_source_column" for e in res.audit.audit_report.events)

    # 非法 invert_scale 边界应被 Pydantic 拦截
    with pytest.raises(ValueError, match="invert_scale"):
        HarmonizationSpec.model_validate(
            {
                "survey_name": "BadSpec",
                "id_col": "pid",
                "waves": [{"wave": 2016, "path": str(w1_csv)}],
                "variables": [
                    {
                        "target_var": "x",
                        "waves": {2016: {"raw_var": "hukou16", "invert_scale": [5, 1]}},
                    }
                ],
            }
        )


def test_cli_survey_profile_and_harmonize_end_to_end(tmp_path: Path) -> None:
    """验证 chinaecon survey status / profile / harmonize CLI 命令端到端通过。"""
    runner = CliRunner()

    status_res = runner.invoke(app, ["survey", "status"])
    assert status_res.exit_code == 0
    assert "survey_harmonizer" in status_res.stdout

    profile_json = tmp_path / "profile_2022.json"
    prof_res = runner.invoke(
        app,
        [
            "survey",
            "profile",
            str(DEMO_DIR / "survey_2022.dta"),
            "--json-out",
            str(profile_json),
        ],
    )
    assert prof_res.exit_code == 0, prof_res.stdout
    assert profile_json.exists()
    assert "fexp22" in prof_res.stdout
    assert "HIGH" in prof_res.stdout

    raw_out = tmp_path / "raw_out"
    raw_res = runner.invoke(
        app,
        [
            "survey",
            "harmonize",
            "--spec",
            str(DEMO_DIR / "spec_raw_traps.yaml"),
            "--output",
            str(raw_out),
        ],
    )
    assert raw_res.exit_code == 0, raw_res.stdout
    assert (raw_out / "harmonized_panel.csv").exists()
    assert (raw_out / "probe_alerts.csv").exists()
    assert (raw_out / "variable_audit.csv").exists()
    assert (raw_out / "audit_report.json").exists()
    assert "CRITICAL" in raw_res.stdout
    assert len(pd.read_csv(raw_out / "probe_alerts.csv")) >= 3

    fixed_out = tmp_path / "fixed_out"
    fixed_res = runner.invoke(
        app,
        [
            "survey",
            "harmonize",
            "--spec",
            str(DEMO_DIR / "spec_fixed.yaml"),
            "--output",
            str(fixed_out),
            "--export-dta",
        ],
    )
    assert fixed_res.exit_code == 0, fixed_res.stdout
    assert (fixed_out / "harmonized_panel.dta").exists()
    assert len(pd.read_csv(fixed_out / "probe_alerts.csv")) == 0
    assert "探针诊断通过" in fixed_res.stdout
