#!/usr/bin/env python3
"""ChinaEconOS 独立纯 Pandas 学术复现脚本（脱离 ChinaEconOS 零框架依赖可直接运行）。

流水线名称 : 《区域政策、企业绿色创新与家庭福利》多源脏数据全链路治理
Run ID     : run_china_empirical_showcase
生成时间   : 2026-12-29 04:08:24 UTC
审计不变量 : dropped_rows == 0（严格禁止静默丢弃观测）

说明：
- 本脚本仅依赖 Python 标准库（hashlib / pathlib）以及 pandas / numpy，
  不导入任何 ``chinaecon_os`` 内部模块，可供期刊审稿人或团队成员直接独立运行复现。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
OUT_DIR = SCRIPT_DIR / "reproduced_outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def verify_sha256(file_path: str | Path, expected_sha256: str | None) -> str:
    """流式校验本地输入文件 SHA-256 指纹，确保原始数据未被静默篡改。"""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"输入文件不存在: {path}")
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            hasher.update(chunk)
    actual = hasher.hexdigest()
    if expected_sha256 and actual.lower() != expected_sha256.lower():
        raise RuntimeError(
            f"SHA-256 指纹校验失败 ({path.name}): 期望 {expected_sha256}, 实际 {actual}"
        )
    return actual


def _match_missing_mask(series: pd.Series, code: int | float | str) -> pd.Series:
    """确定性定位指定特殊缺失编码位置（兼容整数与浮点表示）。"""
    if isinstance(code, (int, float)) and not isinstance(code, bool):
        numeric = pd.to_numeric(series, errors="coerce")
        arr = numeric.to_numpy(dtype=float)
        mask = (~np.isnan(arr)) & np.isclose(arr, float(code), atol=1e-9, rtol=0.0)
        return pd.Series(mask, index=series.index)
    return series.astype(str).eq(str(code)) & series.notna()


def _apply_recode(series: pd.Series, recode_map: dict[Any, Any]) -> pd.Series:
    """安全执行离散值重编码映射。"""
    if not recode_map:
        return series
    expanded: dict[Any, Any] = {}
    for k, v in recode_map.items():
        expanded[k] = v
        if isinstance(k, (int, float)) and not isinstance(k, bool):
            expanded[int(k) if float(k).is_integer() else float(k)] = v
            expanded[float(k)] = v
        elif isinstance(k, str):
            try:
                fk = float(k)
                expanded[fk] = v
                if fk.is_integer():
                    expanded[int(fk)] = v
            except ValueError:
                pass

    def _convert(val: Any) -> Any:
        if pd.isna(val):
            return np.nan
        if val in expanded:
            mapped = expanded[val]
            return np.nan if mapped is None else mapped
        return val

    return series.map(_convert)


def run_reproduction() -> dict[str, Path]:
    """按血缘账本 DAG 顺序执行全部复现步骤并返回产物文件路径映射。"""
    outputs: dict[str, Path] = {}
    print("=== ChinaEconOS 独立复现脚本启动 ===")
    print("Run ID:", 'run_china_empirical_showcase')
    print("流水线:", '《区域政策、企业绿色创新与家庭福利》多源脏数据全链路治理')

    # ------------------------------------------------------------------
    # Step 1 [geo_lineage]: 行政区划跨年面板对齐（2022基准口径）
    # ------------------------------------------------------------------
    print("\n[Step 1] geo_lineage -> 行政区划跨年面板对齐（2022基准口径）")
    verify_sha256('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\county_policy_panel.csv', 'eddc78739db7166cfd2ab4291ee833998b706e3d0967c6b1c9effe2d2931be22')
    geo_input_path = Path('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\county_policy_panel.csv')
    geo_cw_path = Path('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\outputs\\intermediate\\county_crosswalk_2022.csv')
    geo_region_col = 'region'
    geo_year_col = 'year'
    geo_value_cols = ['gdp_billion', 'green_policy_fund']
    geo_split_policy = 'proportional'
    geo_aggregate = True

    raw_geo_df = pd.read_csv(geo_input_path, dtype={geo_region_col: str})
    cw_df = pd.read_csv(geo_cw_path, dtype={"source_adcode": str, "target_adcode": str})

    matched_rows_list: list[dict[str, Any]] = []
    flagged_rows_list: list[dict[str, Any]] = []
    unmatched_rows_list: list[dict[str, Any]] = []

    for row_idx, cw_group in cw_df.groupby("source_row_index", sort=True):
        src_row = raw_geo_df.iloc[int(row_idx)]
        year_val = int(src_row[geo_year_col]) if pd.notna(src_row[geo_year_col]) else None
        first_status = str(cw_group.iloc[0]["match_status"])
        is_split = bool(cw_group["ambiguous_split"].astype(str).str.lower().isin(["true", "1"]).any())

        if first_status == "unmatched" or pd.isna(cw_group.iloc[0]["target_adcode"]):
            unmatched_rows_list.append(
                {
                    "target_adcode": None,
                    "target_name": str(src_row[geo_region_col]) if pd.notna(src_row[geo_region_col]) else None,
                    geo_year_col: year_val,
                    **{c: src_row[c] for c in geo_value_cols},
                    "match_status": "unmatched",
                    "ambiguous_split": False,
                    "merged_source_count": 1,
                }
            )
            continue

        if is_split:
            if geo_split_policy == "proportional":
                for _, cw_r in cw_group.iterrows():
                    w = float(cw_r["weight"])
                    matched_rows_list.append(
                        {
                            "target_adcode": str(cw_r["target_adcode"]),
                            "target_name": str(cw_r["target_name"]),
                            geo_year_col: year_val,
                            **{
                                c: (float(src_row[c]) * w if pd.notna(src_row[c]) else src_row[c])
                                for c in geo_value_cols
                            },
                            "match_status": "ambiguous",
                            "ambiguous_split": True,
                            "merged_source_count": 1,
                        }
                    )
            elif geo_split_policy == "flag":
                cw_r = cw_group.iloc[0]
                flagged_rows_list.append(
                    {
                        "target_adcode": str(cw_r["source_adcode"]),
                        "target_name": str(cw_r["source_name"]),
                        geo_year_col: year_val,
                        **{c: src_row[c] for c in geo_value_cols},
                        "match_status": "ambiguous",
                        "ambiguous_split": True,
                        "merged_source_count": 1,
                    }
                )
            continue

        cw_r = cw_group.iloc[0]
        matched_rows_list.append(
            {
                "target_adcode": str(cw_r["target_adcode"]),
                "target_name": str(cw_r["target_name"]),
                geo_year_col: year_val,
                **{c: src_row[c] for c in geo_value_cols},
                "match_status": str(cw_r["match_status"]),
                "ambiguous_split": False,
                "merged_source_count": 1,
            }
        )

    base_geo_cols = [
        "target_adcode",
        "target_name",
        geo_year_col,
        *geo_value_cols,
        "match_status",
        "ambiguous_split",
        "merged_source_count",
    ]
    matched_geo_df = pd.DataFrame(matched_rows_list)
    if not matched_geo_df.empty and geo_aggregate:
        agg_spec: dict[str, Any] = {c: "sum" for c in geo_value_cols}
        agg_spec["ambiguous_split"] = "any"
        agg_spec["merged_source_count"] = "sum"
        agg_spec["match_status"] = lambda s: (
            "ambiguous"
            if "ambiguous" in set(s)
            else ("deterministic" if "deterministic" in set(s) else "exact")
        )
        matched_geo_df = (
            matched_geo_df.groupby(["target_adcode", "target_name", geo_year_col], as_index=False)
            .agg(agg_spec)
            .sort_values(["target_adcode", geo_year_col])
            .reset_index(drop=True)
        )
    elif not matched_geo_df.empty:
        matched_geo_df = matched_geo_df[base_geo_cols]
    else:
        matched_geo_df = pd.DataFrame(columns=base_geo_cols)

    geo_frames = [matched_geo_df]
    if flagged_rows_list:
        geo_frames.append(pd.DataFrame(flagged_rows_list)[base_geo_cols])
    if unmatched_rows_list:
        geo_frames.append(pd.DataFrame(unmatched_rows_list)[base_geo_cols])
    non_empty_geo = [f for f in geo_frames if not f.empty]
    geo_aligned_df = (
        pd.concat(non_empty_geo, ignore_index=True)
        if non_empty_geo
        else pd.DataFrame(columns=base_geo_cols)
    )

    geo_out_path = OUT_DIR / "geo_lineage_e1591070_geo_aligned.csv"
    geo_aligned_df.to_csv(geo_out_path, index=False, encoding="utf-8-sig")
    outputs['geo_lineage_e1591070'] = geo_out_path
    print(f"  -> geo_lineage 输出 {len(geo_aligned_df)} 行: {geo_out_path.name}")

    # ------------------------------------------------------------------
    # Step 2 [entity_resolver]: 中文企业多源实体三级消歧与分支隔离
    # ------------------------------------------------------------------
    print("\n[Step 2] entity_resolver -> 中文企业多源实体三级消歧与分支隔离")
    verify_sha256('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\listed_green_patents.csv', '648bf99048afcd6e44a6e1aa6a5d95c2635d7534105d73867ab696e2252127f4')
    verify_sha256('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\csmar_firms_reference.csv', 'a7b5255f9ee66748f4d06d9e8fa17a2bbb0f61605346f20fd4900472111aef18')
    ent_left_path = Path('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\listed_green_patents.csv')
    ent_matches_path = Path('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\outputs\\intermediate\\firm_matches_raw.csv')
    ent_left_id_col = 'patent_applicant_id'

    ent_left_df = pd.read_csv(ent_left_path, dtype=str)
    ent_matches_df = pd.read_csv(ent_matches_path, dtype={"left_id": str, "right_id": str})

    if ent_left_id_col is not None and ent_left_id_col in ent_left_df.columns:
        ent_left_df["_join_left_id"] = ent_left_df[ent_left_id_col].astype(str)
    else:
        ent_left_df["_join_left_id"] = [f"L_{i + 1:04d}" for i in range(len(ent_left_df))]

    reproduced_ent_df = ent_left_df[["_join_left_id"]].merge(
        ent_matches_df,
        left_on="_join_left_id",
        right_on="left_id",
        how="left",
    ).drop(columns=["_join_left_id"])

    assert len(reproduced_ent_df) == len(ent_left_df), "违反 dropped_rows == 0 不变量"
    ent_out_path = OUT_DIR / "entity_resolver_d428e90c_entity_matched.csv"
    reproduced_ent_df.to_csv(ent_out_path, index=False, encoding="utf-8-sig")
    outputs['entity_resolver_d428e90c'] = ent_out_path
    print(f"  -> entity_resolver 输出 {len(reproduced_ent_df)} 行（dropped_rows=0）: {ent_out_path.name}")

    # ------------------------------------------------------------------
    # Step 3 [survey_harmonizer]: 微观追踪调查跨波次语义对齐与探针诊断（ChinaWelfareShowcase_RawTraps）
    # ------------------------------------------------------------------
    print("\n[Step 3] survey_harmonizer -> 微观追踪调查跨波次语义对齐与探针诊断（ChinaWelfareShowcase_RawTraps）")
    verify_sha256('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2018.dta', 'da04cdeeb64d6f5c4d48d684b1601114c95d622422a6603bd3a89b58712ad1d2')
    verify_sha256('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2022.dta', 'ef7052f65a1e822dd4ecc6f7812138483cc5bc036f44ef0ccfed43e51a86d37c')
    survey_spec = {'survey_name': 'ChinaWelfareShowcase_RawTraps', 'description': '原始未修复口径的 2018-2022 家庭福利追踪调查（用于触发三大确定性探针 CRITICAL 告警）', 'id_col': 'hhid', 'target_id_col': None, 'wave_col': 'wave', 'preserve_missing_flags': True, 'waves': [{'wave': 2018, 'path': 'C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2018.dta', 'id_col': None, 'format': 'auto'}, {'wave': 2022, 'path': 'C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2022.dta', 'id_col': None, 'format': 'auto'}], 'variables': [{'target_var': 'disposable_income', 'label': '家庭可支配年收入', 'var_type': 'continuous', 'unit': '元', 'waves': {'2018': {'raw_var': 'fincome18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'fincome22', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}}}, {'target_var': 'welfare_satisfaction', 'label': '家庭福利满意度', 'var_type': 'ordinal', 'unit': '1-5分(5=非常满意)', 'waves': {'2018': {'raw_var': 'q_welfare18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'q_welfare22', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}}}, {'target_var': 'household_consumption', 'label': '家庭年消费支出', 'var_type': 'continuous', 'unit': '元', 'waves': {'2018': {'raw_var': 'fexp18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'fexp22', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}}}, {'target_var': 'household_size', 'label': '家庭常住人口数', 'var_type': 'continuous', 'unit': '人', 'waves': {'2018': {'raw_var': 'hsize18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'hsize22', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}}}]}
    eff_id_col = survey_spec.get("target_id_col") or survey_spec["id_col"]
    wave_col = survey_spec.get("wave_col", "wave")
    preserve_flags = bool(survey_spec.get("preserve_missing_flags", True))

    wave_frames: list[pd.DataFrame] = []
    total_wave_rows = 0

    for w_cfg in survey_spec["waves"]:
        w_year = int(w_cfg["wave"])
        w_path = Path(w_cfg["path"])
        if w_path.suffix.lower() == ".dta":
            with pd.read_stata(w_path, iterator=True, convert_categoricals=False) as rdr:
                w_df = rdr.read()
        else:
            w_df = pd.read_csv(w_path)

        total_wave_rows += len(w_df)
        w_id_col = w_cfg.get("id_col") or survey_spec["id_col"]
        out_cols: dict[str, Any] = {
            eff_id_col: w_df[w_id_col].astype(str),
            wave_col: pd.Series(w_year, index=w_df.index, dtype="int64"),
            "_source_file": pd.Series(w_path.name, index=w_df.index, dtype="object"),
        }

        for vr in survey_spec["variables"]:
            t_var = vr["target_var"]
            v_type = vr.get("var_type", "continuous")
            waves_dict = vr["waves"]
            wm = waves_dict.get(str(w_year)) or waves_dict.get(w_year)
            flag_series = pd.Series(pd.NA, index=w_df.index, dtype="object")

            if wm is None or wm["raw_var"] not in w_df.columns:
                out_cols[t_var] = pd.Series(np.nan, index=w_df.index, dtype="float64")
                if preserve_flags:
                    out_cols[f"{t_var}__raw_missing"] = flag_series
                continue

            working = w_df[wm["raw_var"]].copy()
            for mc in wm.get("missing_codes") or []:
                mask = _match_missing_mask(working, mc)
                if bool(mask.any()):
                    mc_key = (
                        str(int(mc))
                        if isinstance(mc, (int, float)) and not isinstance(mc, bool) and float(mc).is_integer()
                        else str(mc)
                    )
                    flag_series.loc[mask] = mc_key
                    working = working.mask(mask, np.nan)

            if wm.get("recode_map"):
                working = _apply_recode(working, wm["recode_map"])

            invert_bounds = wm.get("invert_scale")
            scale_factor = float(wm.get("scale_factor", 1.0))
            if v_type in ("continuous", "ordinal") or invert_bounds is not None or scale_factor != 1.0:
                working = pd.to_numeric(working, errors="coerce").astype("float64")
                if invert_bounds is not None:
                    lo, hi = float(invert_bounds[0]), float(invert_bounds[1])
                    valid_mask = working.notna()
                    working.loc[valid_mask] = (lo + hi) - working.loc[valid_mask]
                if scale_factor != 1.0:
                    working = working * scale_factor

            out_cols[t_var] = working
            if preserve_flags:
                out_cols[f"{t_var}__raw_missing"] = flag_series

        wave_frames.append(pd.DataFrame(out_cols, index=w_df.index))

    survey_panel_df = pd.concat(wave_frames, ignore_index=True)
    assert len(survey_panel_df) == total_wave_rows, "违反 dropped_rows == 0 不变量"
    survey_out_path = OUT_DIR / "survey_harmonizer_b19448c7_survey_harmonized.csv"
    survey_panel_df.to_csv(survey_out_path, index=False, encoding="utf-8-sig")
    outputs['survey_harmonizer_b19448c7'] = survey_out_path
    print(f"  -> survey_harmonizer 输出 {len(survey_panel_df)} 行（dropped_rows=0）: {survey_out_path.name}")
    # ------------------------------------------------------------------
    # Step 4 [survey_harmonizer]: 微观追踪调查跨波次语义对齐与探针诊断（ChinaWelfareShowcase_CleanFixed）
    # ------------------------------------------------------------------
    print("\n[Step 4] survey_harmonizer -> 微观追踪调查跨波次语义对齐与探针诊断（ChinaWelfareShowcase_CleanFixed）")
    verify_sha256('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2018.dta', 'da04cdeeb64d6f5c4d48d684b1601114c95d622422a6603bd3a89b58712ad1d2')
    verify_sha256('C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2022.dta', 'ef7052f65a1e822dd4ecc6f7812138483cc5bc036f44ef0ccfed43e51a86d37c')
    survey_spec = {'survey_name': 'ChinaWelfareShowcase_CleanFixed', 'description': '按确定性探针修复建议完成口径统一后的 2018-2022 家庭福利追踪面板（0 CRITICAL 告警）', 'id_col': 'hhid', 'target_id_col': None, 'wave_col': 'wave', 'preserve_missing_flags': True, 'waves': [{'wave': 2018, 'path': 'C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2018.dta', 'id_col': None, 'format': 'auto'}, {'wave': 2022, 'path': 'C:\\Users\\86150\\Desktop\\ChinaEconOS\\examples\\china_empirical_showcase\\raw_data\\household_welfare_2022.dta', 'id_col': None, 'format': 'auto'}], 'variables': [{'target_var': 'disposable_income', 'label': '家庭可支配年收入', 'var_type': 'continuous', 'unit': '元', 'waves': {'2018': {'raw_var': 'fincome18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'fincome22', 'missing_codes': [], 'scale_factor': 10000.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': '2022波次问卷以万元记录，乘10000对齐至2018年元口径'}}}, {'target_var': 'welfare_satisfaction', 'label': '家庭福利满意度', 'var_type': 'ordinal', 'unit': '1-5分(5=非常满意)', 'waves': {'2018': {'raw_var': 'q_welfare18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'q_welfare22', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': [1.0, 5.0], 'recode_map': {}, 'transform_note': '2022波次满意度选项反向(1=非常满意)，按6-x翻转还原'}}}, {'target_var': 'household_consumption', 'label': '家庭年消费支出', 'var_type': 'continuous', 'unit': '元', 'waves': {'2018': {'raw_var': 'fexp18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'fexp22', 'missing_codes': [-8, -9], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': '将-8(跳答)与-9(拒答)置空并在 household_consumption__raw_missing 留痕'}}}, {'target_var': 'household_size', 'label': '家庭常住人口数', 'var_type': 'continuous', 'unit': '人', 'waves': {'2018': {'raw_var': 'hsize18', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}, '2022': {'raw_var': 'hsize22', 'missing_codes': [], 'scale_factor': 1.0, 'invert_scale': None, 'recode_map': {}, 'transform_note': ''}}}]}
    eff_id_col = survey_spec.get("target_id_col") or survey_spec["id_col"]
    wave_col = survey_spec.get("wave_col", "wave")
    preserve_flags = bool(survey_spec.get("preserve_missing_flags", True))

    wave_frames: list[pd.DataFrame] = []
    total_wave_rows = 0

    for w_cfg in survey_spec["waves"]:
        w_year = int(w_cfg["wave"])
        w_path = Path(w_cfg["path"])
        if w_path.suffix.lower() == ".dta":
            with pd.read_stata(w_path, iterator=True, convert_categoricals=False) as rdr:
                w_df = rdr.read()
        else:
            w_df = pd.read_csv(w_path)

        total_wave_rows += len(w_df)
        w_id_col = w_cfg.get("id_col") or survey_spec["id_col"]
        out_cols: dict[str, Any] = {
            eff_id_col: w_df[w_id_col].astype(str),
            wave_col: pd.Series(w_year, index=w_df.index, dtype="int64"),
            "_source_file": pd.Series(w_path.name, index=w_df.index, dtype="object"),
        }

        for vr in survey_spec["variables"]:
            t_var = vr["target_var"]
            v_type = vr.get("var_type", "continuous")
            waves_dict = vr["waves"]
            wm = waves_dict.get(str(w_year)) or waves_dict.get(w_year)
            flag_series = pd.Series(pd.NA, index=w_df.index, dtype="object")

            if wm is None or wm["raw_var"] not in w_df.columns:
                out_cols[t_var] = pd.Series(np.nan, index=w_df.index, dtype="float64")
                if preserve_flags:
                    out_cols[f"{t_var}__raw_missing"] = flag_series
                continue

            working = w_df[wm["raw_var"]].copy()
            for mc in wm.get("missing_codes") or []:
                mask = _match_missing_mask(working, mc)
                if bool(mask.any()):
                    mc_key = (
                        str(int(mc))
                        if isinstance(mc, (int, float)) and not isinstance(mc, bool) and float(mc).is_integer()
                        else str(mc)
                    )
                    flag_series.loc[mask] = mc_key
                    working = working.mask(mask, np.nan)

            if wm.get("recode_map"):
                working = _apply_recode(working, wm["recode_map"])

            invert_bounds = wm.get("invert_scale")
            scale_factor = float(wm.get("scale_factor", 1.0))
            if v_type in ("continuous", "ordinal") or invert_bounds is not None or scale_factor != 1.0:
                working = pd.to_numeric(working, errors="coerce").astype("float64")
                if invert_bounds is not None:
                    lo, hi = float(invert_bounds[0]), float(invert_bounds[1])
                    valid_mask = working.notna()
                    working.loc[valid_mask] = (lo + hi) - working.loc[valid_mask]
                if scale_factor != 1.0:
                    working = working * scale_factor

            out_cols[t_var] = working
            if preserve_flags:
                out_cols[f"{t_var}__raw_missing"] = flag_series

        wave_frames.append(pd.DataFrame(out_cols, index=w_df.index))

    survey_panel_df = pd.concat(wave_frames, ignore_index=True)
    assert len(survey_panel_df) == total_wave_rows, "违反 dropped_rows == 0 不变量"
    survey_out_path = OUT_DIR / "survey_harmonizer_e81fc158_survey_harmonized.csv"
    survey_panel_df.to_csv(survey_out_path, index=False, encoding="utf-8-sig")
    outputs['survey_harmonizer_e81fc158'] = survey_out_path
    print(f"  -> survey_harmonizer 输出 {len(survey_panel_df)} 行（dropped_rows=0）: {survey_out_path.name}")

    print("\n✓ 全部复现步骤执行成功，产物保存在:", OUT_DIR)
    return outputs


if __name__ == "__main__":
    run_reproduction()