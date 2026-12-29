"""``entity_resolver`` 引擎全覆盖单元测试。

重点覆盖：
1. 全角转半角、异体括号清洗、结构化拆解与分支机构后缀严格识别；
2. 35+ 条真实企业曾用名/简称/USCC 种子库与外部扩展 CSV 一键加载；
3. Tier 1 精确匹配（USCC / 归一化全称 / 曾用名谱系如青岛海尔→海尔智家）；
4. 总公司 vs 分公司严格硬隔离（中国银行股份有限公司 vs 北京分行）；
5. 跨省同名无关联企业防误配（陕西宏达科技有限公司 vs 广东宏达科技有限公司）；
6. Tier 2 高置信匹配、Tier 3 灰区进入 ``review_queue.csv`` 与 ``apply_review_decisions`` 闭环；
7. ``AuditReport.dropped_rows == 0`` 严格审计不变量及 ``chinaecon entity`` CLI 端到端测试。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from chinaecon_os.cli import app
from chinaecon_os.core.models import MatchStatus
from chinaecon_os.entity_resolver import (
    EntityMatcher,
    FirmAliasGraph,
    MatchTier,
    apply_review_decisions,
    normalize_firm_name,
    normalize_firm_text,
    normalize_uscc,
)


def test_normalizer_cleaning_and_structural_parsing() -> None:
    """验证全角/异体括号清洗、地域/字号/行业/组织后缀拆解及分支机构识别。"""
    # 1. 全角字符、全角空格与异体括号统一
    cleaned = normalize_firm_text("　腾讯科技【深圳】　有限公司　")
    assert cleaned == "腾讯科技(深圳)有限公司"
    assert normalize_firm_text("中国平安保险（集团）股份有限公司") == "中国平安保险(集团)股份有限公司"
    assert normalize_uscc(" 91370200264574251e ") == "91370200264574251E"
    assert normalize_uscc("INVALID_CODE") is None

    # 2. 普通企业结构化拆解
    p1 = normalize_firm_name("陕西宏达科技有限公司")
    assert p1.province_city == "陕西"
    assert p1.province_code == "61"
    assert p1.brand_core == "宏达"
    assert p1.industry_desc == "科技"
    assert p1.org_suffix == "有限公司"
    assert p1.is_branch is False
    assert p1.branch_label is None

    # 3. 括号内地域提取
    p2 = normalize_firm_name("腾讯科技（深圳）有限公司")
    assert p2.province_city == "深圳"
    assert p2.province_code == "44"
    assert p2.brand_core == "腾讯"
    assert p2.org_suffix == "有限公司"
    assert p2.is_branch is False

    # 4. 分支机构严格识别（分行/分公司/营业部/办事处/支行/分厂/门店）
    branch_cases = [
        ("中国银行股份有限公司北京分行", "北京分行", "中国银行股份有限公司"),
        ("华为技术有限公司上海分公司", "上海分公司", "华为技术有限公司"),
        ("中国平安保险(集团)股份有限公司深圳营业部", "深圳营业部", "中国平安保险(集团)股份有限公司"),
        ("招商银行股份有限公司朝阳支行", "朝阳支行", "招商银行股份有限公司"),
        ("比亚迪股份有限公司西安办事处", "西安办事处", "比亚迪股份有限公司"),
        ("贵州茅台酒股份有限公司第二分厂", "第二分厂", "贵州茅台酒股份有限公司"),
        ("万科企业股份有限公司旗舰门店", "旗舰门店", "万科企业股份有限公司"),
    ]
    for raw, expected_branch, expected_parent in branch_cases:
        parsed = normalize_firm_name(raw)
        assert parsed.is_branch is True, f"未能识别分支机构: {raw}"
        assert parsed.branch_label == expected_branch
        assert parsed.parent_normalized_name == expected_parent

    # 总行/总公司不得误判为分支机构
    hq = normalize_firm_name("中国银行股份有限公司")
    assert hq.is_branch is False
    assert hq.branch_label is None


def test_firm_alias_seed_library_and_extension(tmp_path: Path) -> None:
    """验证内置 35+ 条真实企业曾用名种子库与外部扩展 CSV 一键叠加。"""
    graph = FirmAliasGraph.from_seeds()
    assert graph.record_count >= 35
    assert graph.canonical_entity_count >= 30

    # 验证经典更名与简称映射：青岛海尔 -> 海尔智家；隆基股份 -> 隆基绿能
    haier_old = graph.resolve_canonical("青岛海尔股份有限公司")
    haier_new = graph.resolve_canonical("海尔智家股份有限公司")
    assert haier_old is not None and haier_new is not None
    assert haier_old.canonical_id == haier_new.canonical_id

    longi_short = graph.resolve_canonical("隆基股份")
    longi_old = graph.resolve_canonical("西安隆基硅材料股份有限公司")
    assert longi_short is not None and longi_old is not None
    assert longi_short.canonical_id == longi_old.canonical_id

    # 分支机构绝不借用总行别名记录
    assert graph.resolve_canonical("中国银行股份有限公司北京分行") is None

    # 外部大型企业别名 CSV 一键叠加
    ext_csv = tmp_path / "ext_aliases.csv"
    ext_csv.write_text(
        "canonical_id,canonical_name,alias_name,alias_type,uscc,stock_code,effective_year,province,notes\n"
        "EXT_001,未来能源科技股份有限公司,原星辰能源有限公司,historical_name,91310000123456789A,,2024,上海市,外部扩展示例\n",
        encoding="utf-8",
    )
    assert graph.load_aliases_csv(ext_csv) == 1
    assert graph.resolve_canonical("原星辰能源有限公司") is not None


def test_entity_matcher_tiers_branch_isolation_and_cross_province() -> None:
    """验证三阶匹配、总分公司硬隔离、跨省同名防误配与灰区复核闭环。"""
    left_df = pd.DataFrame(
        {
            "lid": ["L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8"],
            "name": [
                "青岛海尔股份有限公司",                # Tier 1 曾用名谱系 -> 海尔智家股份有限公司
                "贵州茅台",                          # Tier 1 简称谱系 -> 贵州茅台酒股份有限公司
                "隆基股份",                          # Tier 1 USCC 精确命中
                "苏州星河智能装备有限公司",            # Tier 2 高置信混合匹配
                "杭州云帆数据科技有限公司",            # Tier 3 灰区待复核（行业差异）
                "中国银行股份有限公司北京分行",        # 分支机构 vs 总公司 -> 硬隔离！
                "陕西宏达科技有限公司",                # 跨省同名 -> 显著惩罚防止误配！
                "未知孤立实业有限公司",                # 未匹配 -> 严禁静默丢弃！
            ],
            "uscc": [
                None,
                None,
                "916101327197551292",
                None,
                None,
                None,
                None,
                None,
            ],
        }
    )
    right_df = pd.DataFrame(
        {
            "rid": ["R1", "R2", "R3", "R4", "R5", "R6", "R7"],
            "name": [
                "海尔智家股份有限公司",
                "贵州茅台酒股份有限公司",
                "隆基绿能科技股份有限公司",
                "苏州星河智能装备科技股份有限公司",
                "杭州云帆信息服务有限公司",
                "中国银行股份有限公司",
                "广东宏达科技有限公司",
            ],
            "uscc": [
                "91370200264574251E",
                "9152000071430580XT",
                "916101327197551292",
                None,
                None,
                "911000001000013428",
                None,
            ],
        }
    )

    matcher = EntityMatcher()
    result = matcher.match_dataframes(
        left_df,
        right_df,
        left_col="name",
        right_col="name",
        left_id_col="lid",
        right_id_col="rid",
        left_uscc_col="uscc",
        right_uscc_col="uscc",
    )

    # 严格审计不变量：左表 8 条全部完整保留，dropped_rows == 0
    assert len(result.matches_df) == 8
    assert result.audit.audit_report.dropped_rows == 0
    assert result.audit.total_left_records == 8

    rows_by_id = result.matches_df.set_index("left_id")

    # Tier 1 校验
    assert rows_by_id.loc["L1", "right_id"] == "R1"
    assert rows_by_id.loc["L1", "match_tier"] == MatchTier.TIER1_ALIAS.value
    assert rows_by_id.loc["L2", "right_id"] == "R2"
    assert rows_by_id.loc["L2", "match_tier"] == MatchTier.TIER1_ALIAS.value
    assert rows_by_id.loc["L3", "right_id"] == "R3"
    assert rows_by_id.loc["L3", "match_tier"] == MatchTier.TIER1_USCC.value
    assert result.audit.tier1_exact_count == 3

    # Tier 2 高置信匹配校验
    assert rows_by_id.loc["L4", "right_id"] == "R4"
    assert rows_by_id.loc["L4", "match_tier"] == MatchTier.TIER2_PROBABILISTIC.value
    assert float(rows_by_id.loc["L4", "confidence"]) >= matcher.high_threshold
    assert result.audit.tier2_high_conf_count == 1

    # Tier 3 灰区复核队列校验
    assert rows_by_id.loc["L5", "right_id"] == "R5"
    assert rows_by_id.loc["L5", "match_tier"] == MatchTier.TIER3_REVIEW.value
    assert rows_by_id.loc["L5", "match_status"] == MatchStatus.AMBIGUOUS.value
    assert result.audit.tier3_review_count == 1
    assert len(result.review_queue_df) == 1
    review_id = str(result.review_queue_df.iloc[0]["review_id"])
    assert "行业描述差异" in str(result.review_queue_df.iloc[0]["conflict_reason"])

    # 总公司 vs 分公司严格硬隔离
    assert pd.isna(rows_by_id.loc["L6", "right_id"])
    assert rows_by_id.loc["L6", "match_tier"] == MatchTier.BRANCH_ISOLATED.value
    assert rows_by_id.loc["L6", "match_status"] == MatchStatus.UNMATCHED.value
    assert result.audit.branch_isolation_count == 1

    # 跨省同名企业绝不误配
    assert pd.isna(rows_by_id.loc["L7", "right_id"])
    assert rows_by_id.loc["L7", "match_status"] == MatchStatus.UNMATCHED.value
    assert "cross_province_conflict" in str(rows_by_id.loc["L7", "conflict_reason"])
    assert result.audit.cross_province_penalty_count >= 1

    # 未匹配记录保留
    assert pd.isna(rows_by_id.loc["L8", "right_id"])
    assert rows_by_id.loc["L8", "match_status"] == MatchStatus.UNMATCHED.value

    # --- 人工 / Agent 仲裁闭环测试（approve 与 reject 两条路径） ---
    approve_df = pd.DataFrame(
        [{"review_id": review_id, "decision": "approve", "reviewer_note": "工商变更核实为同一主体"}]
    )
    approved_res = apply_review_decisions(result, approve_df)
    assert approved_res.audit.tier3_approved_count == 1
    assert approved_res.audit.tier3_review_count == 0
    assert approved_res.audit.audit_report.dropped_rows == 0
    l5_approved = approved_res.matches_df.set_index("left_id").loc["L5"]
    assert l5_approved["match_tier"] == MatchTier.TIER3_APPROVED.value
    assert l5_approved["match_status"] == MatchStatus.DETERMINISTIC.value
    assert l5_approved["right_id"] == "R5"

    reject_df = pd.DataFrame(
        [{"review_id": review_id, "decision": "reject", "reviewer_note": "核实为不同法人主体"}]
    )
    rejected_res = apply_review_decisions(result, reject_df)
    assert rejected_res.audit.tier3_rejected_count == 1
    assert rejected_res.audit.audit_report.dropped_rows == 0
    l5_rejected = rejected_res.matches_df.set_index("left_id").loc["L5"]
    assert l5_rejected["match_tier"] == MatchTier.TIER3_REJECTED.value
    assert l5_rejected["match_status"] == MatchStatus.UNMATCHED.value
    assert pd.isna(l5_rejected["right_id"])


def test_cli_entity_normalize_and_match(tmp_path: Path) -> None:
    """验证 chinaecon entity status / normalize / match 命令端到端可用。"""
    runner = CliRunner()

    status_res = runner.invoke(app, ["entity", "status"])
    assert status_res.exit_code == 0
    assert "entity_resolver" in status_res.stdout

    norm_res = runner.invoke(app, ["entity", "normalize", "中国银行股份有限公司北京分行"])
    assert norm_res.exit_code == 0
    assert "北京分行" in norm_res.stdout
    assert "中国银行股份有限公司" in norm_res.stdout

    out_dir = tmp_path / "entity_out"
    match_res = runner.invoke(
        app,
        [
            "entity",
            "match",
            "examples/entity_demo/left_firms.csv",
            "examples/entity_demo/right_firms.csv",
            "--left-col",
            "firm_name",
            "--right-col",
            "target_name",
            "--left-uscc-col",
            "uscc",
            "--right-uscc-col",
            "uscc",
            "--output",
            str(out_dir),
        ],
    )
    assert match_res.exit_code == 0, match_res.stdout
    assert (out_dir / "matches.csv").exists()
    assert (out_dir / "review_queue.csv").exists()
    assert (out_dir / "audit_report.json").exists()

    matches = pd.read_csv(out_dir / "matches.csv")
    review_q = pd.read_csv(out_dir / "review_queue.csv")
    assert len(matches) == 7
    assert len(review_q) == 1
