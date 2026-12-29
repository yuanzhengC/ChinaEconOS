"""``geo_lineage`` 引擎全覆盖单元测试。

覆盖：
1. 内置 1995–2025 中国行政区划种子库完整性、5 类变迁全覆盖与外部 CSV 扩展加载；
2. 前向对齐、后向回溯、多跳链式变迁与 1-to-1 / N-to-1 / 1-to-N 基数区分；
3. 脏地名消歧（年份窗口 + 省份上下文 + 同名多义告警）；
4. 面板对齐 ``align_panel`` 三种一拆多策略（``proportional`` / ``drop`` / ``flag``）与严禁静默丢弃；
5. Haversine 空间权重矩阵（``inverse_distance`` / ``knn`` / ``band``）行和为 1 与 CSV/Stata 导出；
6. ``chinaecon geo trace`` 与 ``chinaecon geo align`` CLI 集成验证。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from chinaecon_os.cli import app
from chinaecon_os.core.models import MatchStatus
from chinaecon_os.geo_lineage import (
    AdcodeLineageGraph,
    CardinalityType,
    ChangeType,
    SplitPolicy,
    align_panel,
    build_spatial_weight_matrix,
)


@pytest.fixture(scope="module")
def graph() -> AdcodeLineageGraph:
    """加载默认种子库血缘图实例。"""
    return AdcodeLineageGraph.from_seeds()


def test_seed_library_coverage_and_external_extension(
    graph: AdcodeLineageGraph,
    tmp_path: Path,
) -> None:
    """验证种子库覆盖 40+ 条变迁与全部 5 种类型，且支持一键叠加外部 CSV。"""
    assert graph.transition_count >= 40
    assert graph.catalog_count >= 80

    present_types = {rule.change_type for rule in graph.transitions}
    expected_types = {
        ChangeType.RENAME,
        ChangeType.UPGRADE,
        ChangeType.MERGE,
        ChangeType.SPLIT,
        ChangeType.REASSIGN,
    }
    assert expected_types.issubset(present_types)

    # 验证所有 SPLIT 分组权重之和严格为 1.0
    split_groups: dict[tuple[str, int], float] = {}
    for rule in graph.transitions:
        if rule.change_type == ChangeType.SPLIT:
            key = (rule.from_code, rule.effective_year)
            split_groups[key] = split_groups.get(key, 0.0) + rule.weight
    assert len(split_groups) >= 3
    for key, total_w in split_groups.items():
        assert total_w == pytest.approx(1.0, abs=1e-6), f"拆分分组 {key} 权重之和异常: {total_w}"

    # 验证外部扩展 CSV 一键加载接口
    ext_catalog = tmp_path / "ext_catalog.csv"
    ext_catalog.write_text(
        "adcode,name,short_name,province_code,province_name,level,valid_from,valid_to,lat,lon,notes\n"
        "990121,测试县,测试,99,测试省,county,1990,2022,30.0,110.0,外部扩展旧县\n"
        "990102,测试区,测试,99,测试省,county,2022,,30.0,110.0,外部扩展新区\n",
        encoding="utf-8",
    )
    ext_trans = tmp_path / "ext_transitions.csv"
    ext_trans.write_text(
        "transition_id,from_code,from_name,to_code,to_name,effective_year,change_type,weight,source_doc,notes\n"
        "EXT001,990121,测试县,990102,测试区,2022,UPGRADE,1.0,测试函〔2022〕1号,外部扩展撤县设区\n",
        encoding="utf-8",
    )
    ext_graph = AdcodeLineageGraph.from_seeds()
    assert ext_graph.load_catalog_csv(ext_catalog) == 2
    assert ext_graph.load_transitions_csv(ext_trans) == 1
    tr = ext_graph.trace("990121", source_year=2010, target_year=2024)
    assert tr.branches[0].target_code == "990102"
    assert tr.branches[0].change_types == [ChangeType.UPGRADE]

    # 验证非法 SPLIT 权重和（不为 1.0）被严格拦截
    bad_split = tmp_path / "bad_split.csv"
    bad_split.write_text(
        "transition_id,from_code,from_name,to_code,to_name,effective_year,change_type,weight,source_doc,notes\n"
        "BAD1,990102,测试区,990103,测试东区,2024,SPLIT,0.6,,bad\n"
        "BAD2,990102,测试区,990104,测试西区,2024,SPLIT,0.2,,bad\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="权重和"):
        ext_graph.load_transitions_csv(bad_split)


def test_five_change_types_forward_and_multihop(graph: AdcodeLineageGraph) -> None:
    """验证 5 类核心变迁前向追踪及多跳级联演变路径。"""
    # 1. RENAME：襄樊市 -> 襄阳市（同码更名无死循环）
    res_rename = graph.trace("420600", source_year=2000, target_year=2020)
    assert res_rename.cardinality == CardinalityType.ONE_TO_ONE
    assert res_rename.resolved_source_name == "襄樊市"
    assert res_rename.branches[0].target_code == "420600"
    assert res_rename.branches[0].target_name == "襄阳市"
    assert res_rename.branches[0].change_types == [ChangeType.RENAME]

    # 2. UPGRADE：长安县 -> 长安区 / 双流县 -> 双流区 / 吴江市 -> 吴江区
    res_up = graph.trace("610121", source_year=2000, target_year=2020)
    assert res_up.cardinality == CardinalityType.ONE_TO_ONE
    assert res_up.branches[0].target_code == "610116"
    assert res_up.branches[0].target_name == "长安区"
    assert res_up.branches[0].change_types == [ChangeType.UPGRADE]

    res_shuangliu = graph.trace("510122", source_year=2010, target_year=2020)
    assert res_shuangliu.branches[0].target_code == "510116"

    # 3. MERGE：北京宣武区 -> 西城区；山东莱芜市 -> 济南市
    res_merge = graph.trace("110104", source_year=2005, target_year=2020)
    assert res_merge.cardinality == CardinalityType.MANY_TO_ONE
    assert res_merge.branches[0].target_code == "110102"
    assert res_merge.branches[0].target_name == "西城区"
    assert res_merge.branches[0].change_types == [ChangeType.MERGE]

    res_laiwu = graph.trace("371200", source_year=2015, target_year=2022)
    assert res_laiwu.cardinality == CardinalityType.MANY_TO_ONE
    assert res_laiwu.branches[0].target_code == "370100"

    # 4. SPLIT：安徽巢湖市 (341400) -> 合肥(0.45) + 芜湖(0.30) + 马鞍山(0.25)
    res_split = graph.trace("341400", source_year=2005, target_year=2020)
    assert res_split.cardinality == CardinalityType.ONE_TO_MANY
    assert res_split.status == MatchStatus.AMBIGUOUS
    assert len(res_split.branches) == 3
    weight_map = {b.target_code: b.cumulative_weight for b in res_split.branches}
    assert weight_map == {"340100": 0.45, "340200": 0.30, "340500": 0.25}
    assert sum(weight_map.values()) == pytest.approx(1.0)
    assert all(b.is_ambiguous_split for b in res_split.branches)

    # 5. REASSIGN：四川简阳市 512081（资阳）-> 510185（成都）
    res_reassign = graph.trace("512081", source_year=2010, target_year=2020)
    assert res_reassign.cardinality == CardinalityType.ONE_TO_ONE
    assert res_reassign.branches[0].target_code == "510185"
    assert res_reassign.branches[0].change_types == [ChangeType.REASSIGN]

    # 6. 多跳级联：中甸县(1998) -> 香格里拉县(2001 RENAME) -> 香格里拉市(2014 UPGRADE)
    res_chain = graph.trace("中甸县", source_year=1998, target_year=2020)
    assert res_chain.branches[0].target_code == "533401"
    assert res_chain.branches[0].target_name == "香格里拉市"
    assert res_chain.branches[0].change_types == [ChangeType.RENAME, ChangeType.UPGRADE]

    # 7. 多跳级联含拆分：余杭市(1998) -> 余杭区(2001 UPGRADE) -> 余杭区(0.55) + 临平区(0.45) (2021 SPLIT)
    res_yuhang = graph.trace("330184", source_year=1998, target_year=2023)
    assert res_yuhang.cardinality == CardinalityType.ONE_TO_MANY
    yuhang_targets = {b.target_code: b.cumulative_weight for b in res_yuhang.branches}
    assert yuhang_targets == {"330110": 0.55, "330113": 0.45}


def test_backward_tracing(graph: AdcodeLineageGraph) -> None:
    """验证后向回溯（如 2020→2000）覆盖 1-to-1、吸收式合并、新设式合并与多跳。"""
    # 1. 吸收式合并回溯：西城区 (2020->2000) 应同时回溯到西城区自身延续与原宣武区
    back_xicheng = graph.trace("110102", source_year=2020, target_year=2000)
    assert back_xicheng.direction == "backward"
    assert back_xicheng.cardinality == CardinalityType.MANY_TO_ONE
    back_codes = {b.target_code for b in back_xicheng.branches}
    assert back_codes == {"110102", "110104"}

    # 2. 新设式三区合并回溯：姑苏区 (2020->2000) 应回溯到沧浪、平江、金阊三区
    back_gusu = graph.trace("320508", source_year=2020, target_year=2000)
    assert {b.target_code for b in back_gusu.branches} == {"320502", "320503", "320504"}

    # 3. 多跳吸收式回溯：浦东新区 (2020->1998) -> 浦东新区自身 + 南汇区(2009) -> 南汇县(2001)
    back_pudong = graph.trace("310115", source_year=2020, target_year=1998)
    assert {b.target_code for b in back_pudong.branches} == {"310115", "310225"}

    # 4. 更名回溯：襄阳市 (2020->2000) -> 襄樊市
    back_xiangyang = graph.trace("襄阳市", source_year=2020, target_year=2000)
    assert len(back_xiangyang.branches) == 1
    assert back_xiangyang.branches[0].target_code == "420600"
    assert back_xiangyang.branches[0].target_name == "襄樊市"


def test_dirty_name_disambiguation(graph: AdcodeLineageGraph) -> None:
    """验证缺国标码脏地名解析、年份消歧、省份上下文消歧及未消歧多义拦截。"""
    # 简称“宣武”在 2005 年解析为 110104 并前向对齐至西城区 110102
    r1 = graph.trace("宣武", source_year=2005, target_year=2020)
    assert r1.resolved_source_code == "110104"
    assert r1.branches[0].target_code == "110102"

    # 年份消歧：“巢湖市”在 2005 年是地级市 341400，在 2015 年是县级市 340181
    r_ch_2005 = graph.trace("巢湖市", source_year=2005, target_year=2020)
    assert r_ch_2005.resolved_source_code == "341400"
    assert r_ch_2005.cardinality == CardinalityType.ONE_TO_MANY

    r_ch_2015 = graph.trace("巢湖市", source_year=2015, target_year=2020)
    assert r_ch_2015.resolved_source_code == "340181"
    assert r_ch_2015.cardinality == CardinalityType.ONE_TO_ONE

    # 同名多义检测：“长安区”在 2020 年同时存在于石家庄(130102)与西安(610116)
    r_ambig = graph.trace("长安区", source_year=2020, target_year=2020)
    assert r_ambig.status == MatchStatus.AMBIGUOUS
    assert r_ambig.cardinality == CardinalityType.UNMATCHED
    assert "130102" in r_ambig.disambiguation_note and "610116" in r_ambig.disambiguation_note

    # 补充省份上下文或带省前缀即可精确消歧
    r_sn = graph.trace("长安区", source_year=2020, target_year=2000, province="陕西")
    assert r_sn.resolved_source_code == "610116"
    assert r_sn.branches[0].target_code == "610121"

    r_hb = graph.trace("河北省长安区", source_year=2020, target_year=2020)
    assert r_hb.resolved_source_code == "130102"

    # 不存在的地名返回 UNMATCHED，严禁静默失败
    r_unknown = graph.trace("火星试验区", source_year=2020, target_year=2020)
    assert r_unknown.status == MatchStatus.UNMATCHED
    assert r_unknown.cardinality == CardinalityType.UNMATCHED


def test_align_panel_three_split_policies_and_audit(graph: AdcodeLineageGraph) -> None:
    """验证面板对齐三大一拆多策略、多合一合并汇总及严禁静默丢弃不变量。"""
    panel = pd.DataFrame(
        {
            "region": ["宣武区", "西城区", "长安县", "巢湖市", "不存在县"],
            "year": [2005, 2005, 2000, 2005, 2010],
            "gdp": [100.0, 250.0, 80.0, 200.0, 50.0],
        }
    )

    # 策略 1：proportional（按权重分摊巢湖市 GDP=200 -> 90/60/50，总量严格守恒）
    res_prop = align_panel(
        panel,
        region_col="region",
        year_col="year",
        target_year=2020,
        value_cols=["gdp"],
        split_policy=SplitPolicy.PROPORTIONAL,
        graph=graph,
    )
    assert res_prop.audit.total_input_rows == 5
    assert res_prop.audit.matched_rows == 4
    assert res_prop.audit.unmatched_row_count == 1
    assert res_prop.audit.changed_region_rows == 3  # 宣武区(MERGE)、长安县(UPGRADE)、巢湖市(SPLIT)
    assert res_prop.audit.split_event_rows == 1
    assert res_prop.audit.audit_report.dropped_rows == 0
    assert len(res_prop.audit.ambiguous_split_details) == 1
    assert len(res_prop.unmatched_df) == 1

    # 验证多合一合并汇总：宣武(100) + 西城(250) -> 西城区 110102 (350)
    xicheng_row = res_prop.aligned_df[res_prop.aligned_df["target_adcode"] == "110102"]
    assert float(xicheng_row["gdp"].iloc[0]) == pytest.approx(350.0)
    assert int(xicheng_row["merged_source_count"].iloc[0]) == 2

    # 验证一拆多比例分摊 + 总量严格守恒（含保留的未匹配行 50.0）
    hefei_gdp = float(res_prop.aligned_df.loc[res_prop.aligned_df["target_adcode"] == "340100", "gdp"].iloc[0])
    wuhu_gdp = float(res_prop.aligned_df.loc[res_prop.aligned_df["target_adcode"] == "340200", "gdp"].iloc[0])
    mas_gdp = float(res_prop.aligned_df.loc[res_prop.aligned_df["target_adcode"] == "340500", "gdp"].iloc[0])
    assert (hefei_gdp, wuhu_gdp, mas_gdp) == pytest.approx((90.0, 60.0, 50.0))
    assert float(res_prop.aligned_df["gdp"].sum()) == pytest.approx(float(panel["gdp"].sum()))

    # 策略 2：drop（巢湖市显式隔离至 excluded_split_df，非静默丢弃，dropped_rows 仍为 0）
    res_drop = align_panel(
        panel,
        region_col="region",
        year_col="year",
        target_year=2020,
        value_cols=["gdp"],
        split_policy="drop",
        graph=graph,
    )
    assert res_drop.audit.excluded_split_rows == 1
    assert res_drop.audit.audit_report.dropped_rows == 0
    assert len(res_drop.excluded_split_df) == 1
    assert "340100" not in set(res_drop.aligned_df["target_adcode"].dropna())
    assert float(res_drop.aligned_df["gdp"].sum()) + float(res_drop.excluded_split_df["gdp"].sum()) == pytest.approx(
        float(panel["gdp"].sum())
    )

    # 策略 3：flag（保留巢湖市原记录与原始 GDP=200，标注 ambiguous_split=True）
    res_flag = align_panel(
        panel,
        region_col="region",
        year_col="year",
        target_year=2020,
        value_cols=["gdp"],
        split_policy="flag",
        graph=graph,
    )
    flagged = res_flag.aligned_df[res_flag.aligned_df["ambiguous_split"]]
    assert len(flagged) == 1
    assert flagged["target_adcode"].iloc[0] == "341400"
    assert float(flagged["gdp"].iloc[0]) == pytest.approx(200.0)
    assert float(res_flag.aligned_df["gdp"].sum()) == pytest.approx(float(panel["gdp"].sum()))


def test_spatial_weight_matrix_and_exports(tmp_path: Path) -> None:
    """验证 Haversine 球面距离、三类空间权重矩阵行标准化（行和=1）与 CSV/Stata 导出。"""
    coords = pd.DataFrame(
        {
            "adcode": ["110101", "120116", "310115", "330110", "440104"],
            "lat": [39.9289, 39.0033, 31.2215, 30.2741, 23.1292],
            "lon": [116.4164, 117.7109, 121.5444, 119.9788, 113.2668],
        }
    )

    # 1. inverse_distance 行标准化验证（北京-上海球面距离约 1068 km）
    inv_res = build_spatial_weight_matrix(coords, method="inverse_distance", row_standardize=True)
    bj_sh_km = float(inv_res.distance_km_df.loc["110101", "310115"])
    assert 1040.0 < bj_sh_km < 1100.0
    assert np.allclose(np.diag(inv_res.weights_df.to_numpy()), 0.0)
    assert np.allclose(inv_res.weights_df.sum(axis=1).to_numpy(), 1.0, atol=1e-9)
    assert inv_res.metadata.isolated_regions == []
    assert inv_res.metadata.max_row_sum_error < 1e-12

    # 2. knn (k=2) 行标准化验证（每行恰好 2 个权重均为 0.5，行和为 1）
    knn_res = build_spatial_weight_matrix(coords, method="knn", k=2, row_standardize=True)
    w_knn = knn_res.weights_df.to_numpy()
    assert np.all((w_knn > 0).sum(axis=1) == 2)
    assert np.allclose(w_knn.sum(axis=1), 1.0, atol=1e-9)

    # 3. band (bandwidth_km=250)：京津互邻、沪杭互邻，广州孤立（显式入账不产生 NaN）
    band_res = build_spatial_weight_matrix(coords, method="band", bandwidth_km=250.0, row_standardize=True)
    assert band_res.metadata.isolated_regions == ["440104"]
    assert not band_res.weights_df.isna().any().any()
    assert float(band_res.weights_df.loc["110101"].sum()) == pytest.approx(1.0)
    assert float(band_res.weights_df.loc["440104"].sum()) == pytest.approx(0.0)

    # 4. 导出标准 CSV 与 Stata（.dta 与 spmat .txt）
    csv_out = inv_res.to_csv(tmp_path / "W_inv.csv")
    assert csv_out.exists()
    reloaded_csv = pd.read_csv(csv_out, index_col=0)
    assert reloaded_csv.shape == (5, 5)

    dta_out = inv_res.to_stata(tmp_path / "W_inv.dta", format_type="dta")
    assert dta_out.exists()
    reloaded_dta = pd.read_stata(dta_out)
    assert "adcode" in reloaded_dta.columns
    assert "w_110101" in reloaded_dta.columns
    assert len(reloaded_dta) == 5

    spmat_out = inv_res.to_stata(tmp_path / "W_inv.txt", format_type="spmat")
    assert spmat_out.exists()
    spmat_lines = spmat_out.read_text(encoding="utf-8").strip().splitlines()
    assert spmat_lines[0] == "5"
    assert len(spmat_lines) == 6


def test_cli_geo_trace_and_align(tmp_path: Path) -> None:
    """验证 chinaecon geo status / trace / align 命令端到端可用。"""
    runner = CliRunner()

    status_res = runner.invoke(app, ["geo", "status"])
    assert status_res.exit_code == 0
    assert "geo_lineage" in status_res.stdout

    trace_res = runner.invoke(
        app,
        ["geo", "trace", "巢湖市", "--from-year", "2005", "--to-year", "2020"],
    )
    assert trace_res.exit_code == 0
    assert "341400" in trace_res.stdout
    assert "合肥市" in trace_res.stdout
    assert "芜湖市" in trace_res.stdout
    assert "马鞍山市" in trace_res.stdout

    in_csv = tmp_path / "sample_panel.csv"
    out_csv = tmp_path / "aligned_panel.csv"
    cw_csv = tmp_path / "crosswalk.csv"
    audit_json = tmp_path / "audit.json"
    pd.DataFrame(
        {
            "region": ["宣武区", "西城区", "巢湖市"],
            "year": [2005, 2005, 2005],
            "gdp": [100.0, 200.0, 100.0],
        }
    ).to_csv(in_csv, index=False, encoding="utf-8")

    align_res = runner.invoke(
        app,
        [
            "geo",
            "align",
            str(in_csv),
            "--region-col",
            "region",
            "--year-col",
            "year",
            "--target-year",
            "2020",
            "--value-cols",
            "gdp",
            "--output",
            str(out_csv),
            "--crosswalk-out",
            str(cw_csv),
            "--audit-json",
            str(audit_json),
        ],
    )
    assert align_res.exit_code == 0, align_res.stdout
    assert out_csv.exists()
    assert cw_csv.exists()
    assert audit_json.exists()
    out_df = pd.read_csv(out_csv, dtype={"target_adcode": str})
    assert float(out_df["gdp"].sum()) == pytest.approx(400.0)
