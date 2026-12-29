"""双语言透明代码编译器（``compiler.py`` · Jinja2 -> Stata ``.do`` & 纯 Pandas ``.py``）。

杜绝黑盒数据文件！本模块将不可变血缘账本中的任意运行记录（单引擎或串联三大引擎的综合流水线）
编译为两套**完全独立、附带详尽中文注释与 SHA-256 核验、脱离 ChinaEconOS 也可直接运行**的学术复现脚本：
1. ``reproduce_pipeline.do``：标准 Stata 17/18 ``.do`` 脚本文档（含 ``version 17``、``capture log close``、
   区划 Crosswalk ``merge`` 与一拆多按权重加权、企业复核表合并、微观问卷 ``mvdecode`` + 单位换算 + 量表反转 + ``summarize``）；
2. ``reproduce_pipeline.py``：独立纯 Pandas/NumPy 复现脚本（零 ``chinaecon_os`` 依赖），
   可在任意标准 Python 环境中直接执行并复现出与原引擎完全一致的清洗结果。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Environment

from chinaecon_os.core.db import compute_file_sha256
from chinaecon_os.lineage_compiler.ledger import RunRecord, StepRecord


def _stata_path(path_str: str | None) -> str:
    """将 Windows/POSIX 路径规范化为 Stata 兼容的正斜杠路径字符串。"""
    if not path_str:
        return ""
    return str(path_str).replace("\\", "/")


def _py_repr(value: Any) -> str:
    """安全序列化 Python 字面量供 Jinja2 模板嵌入独立脚本。"""
    return repr(value)


def _build_jinja_env() -> Environment:
    """构建带路径与字面量过滤器的 Jinja2 编译环境。"""
    env = Environment(
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["stata_path"] = _stata_path
    env.filters["py_repr"] = _py_repr
    return env


_STATA_DO_TEMPLATE = r"""* ==============================================================================
* ChinaEconOS 学术级透明复现脚本（Stata 17/18 .do）
* ------------------------------------------------------------------------------
* 流水线名称 : {{ run.pipeline_name }}
* Run ID     : {{ run.run_id }}
* 生成时间   : {{ run.created_at.strftime("%Y-%m-%d %H:%M:%S UTC") }}
* 审计不变量 : dropped_rows == {{ run.total_dropped_rows }}（严格禁止静默丢弃观测）
* 说明       : 本脚本由 ChinaEconOS lineage_compiler 自动编译，脱离 ChinaEconOS
*              即可在标准 Stata 17/18 环境中透明审阅与逐步复现。
* ==============================================================================

version 17
clear all
set more off
capture log close
log using "reproduce_pipeline.log", replace text

* 创建独立复现产物目录
capture mkdir "reproduced_outputs"

* ------------------------------------------------------------------------------
* 0. 原始输入数据 SHA-256 指纹核验清单（投稿/审稿核对基准）
* ------------------------------------------------------------------------------
{% for art in unique_inputs %}
*   [INPUT] {{ art.name }} | rows={{ art.row_count }} | sha256={{ art.sha256 }}
*           path: {{ art.path | stata_path }}
{% endfor %}

{% for step in run.steps %}
* ==============================================================================
* Step {{ step.step_order }} [{{ step.engine }}]: {{ step.step_name }}
* Step ID    : {{ step.step_id }}
* 输入/输出  : {{ step.input_rows }} 行 -> {{ step.output_rows }} 行（dropped_rows = {{ step.dropped_rows }}）
* ==============================================================================
{% if step.engine == "geo_lineage" %}
* 1) 导入原始面板与确定性行政区划 Crosswalk 映射表（基准年: {{ step.parameters.target_year }}）
{% set cw_file = step.parameters.crosswalk_file or "crosswalk.csv" %}
{% set in_file = step.parameters.input_file or "input_panel.csv" %}
import delimited using "{{ cw_file | stata_path }}", clear encoding("utf-8") stringcols(_all)
destring source_row_index year weight, replace force
tempfile geo_crosswalk_{{ step.step_order }}
save `geo_crosswalk_{{ step.step_order }}', replace

import delimited using "{{ in_file | stata_path }}", clear encoding("utf-8")
gen long source_row_index = _n - 1
merge 1:m source_row_index using `geo_crosswalk_{{ step.step_order }}', keep(master match) nogenerate

* 2) 处理一拆多（1-to-N）与多合一（N-to-1）口径（策略: {{ step.parameters.split_policy }}）
{% if step.parameters.split_policy == "proportional" %}
{% for vcol in step.parameters.value_cols %}
replace {{ vcol }} = {{ vcol }} * weight if !missing(target_adcode) & !missing(weight)
{% endfor %}
{% elif step.parameters.split_policy == "drop" %}
* 显式隔离剔除一拆多样本（完整记录已留存于审计报告，绝非静默丢弃）
preserve
keep if ambiguous_split == "True" | ambiguous_split == "1"
export delimited using "reproduced_outputs/{{ step.step_id }}_excluded_splits.csv", replace
restore
drop if ambiguous_split == "True" | ambiguous_split == "1"
{% endif %}

{% if step.parameters.aggregate and step.parameters.value_cols %}
* 3) 按目标基准口径 (target_adcode, {{ step.parameters.year_col }}) 汇总合并区域并保留未匹配观测
preserve
keep if !missing(target_adcode) & target_adcode != ""
collapse (sum) {{ step.parameters.value_cols | join(" ") }} (first) target_name match_status, by(target_adcode {{ step.parameters.year_col }})
tempfile geo_matched_{{ step.step_order }}
save `geo_matched_{{ step.step_order }}', replace
restore

keep if missing(target_adcode) | target_adcode == ""
append using `geo_matched_{{ step.step_order }}'
{% endif %}

summarize {{ step.parameters.value_cols | join(" ") }}
tabulate match_status, missing
export delimited using "reproduced_outputs/{{ step.step_id }}_geo_aligned.csv", replace
display as result "✓ Step {{ step.step_order }} (geo_lineage) 复现完成"

{% elif step.engine == "entity_resolver" %}
* 1) 导入左表企业样本、确定性/三阶消歧映射表与灰区复核队列
{% set left_f = step.parameters.left_file or "left_firms.csv" %}
{% set matches_f = step.parameters.matches_file or "matches.csv" %}
{% set review_f = step.parameters.review_queue_file or "" %}
import delimited using "{{ matches_f | stata_path }}", clear encoding("utf-8") stringcols(_all)
tempfile entity_matches_{{ step.step_order }}
save `entity_matches_{{ step.step_order }}', replace

import delimited using "{{ left_f | stata_path }}", clear encoding("utf-8") stringcols(_all)
{% if step.parameters.left_id_col %}
rename {{ step.parameters.left_id_col }} left_id
{% else %}
gen str16 left_id = "L_" + string(_n, "%04.0f")
{% endif %}
merge 1:1 left_id using `entity_matches_{{ step.step_order }}', keep(master match) nogenerate

* 2) 检查三阶仲裁分布与总分公司硬隔离 / 跨省同名冲突标记
*    注：Tier 3 灰区样本复核表见 {{ review_f | stata_path }}
tabulate match_tier match_status, missing
export delimited using "reproduced_outputs/{{ step.step_id }}_entity_matched.csv", replace
display as result "✓ Step {{ step.step_order }} (entity_resolver) 复现完成"

{% elif step.engine == "survey_harmonizer" %}
{% set spec = step.parameters.spec %}
* 1) 逐波次加载原始微观调查数据，执行特殊缺失置空(mvdecode)、重编码、量表反转与单位换算
{% for w in spec.waves %}
* --- Wave {{ w.wave }}: {{ w.path | stata_path }} ---
{% if w.path.lower().endswith(".dta") %}
use "{{ w.path | stata_path }}", clear
{% else %}
import delimited using "{{ w.path | stata_path }}", clear encoding("utf-8")
{% endif %}
gen int {{ spec.wave_col }} = {{ w.wave }}
{% set wave_id = w.id_col or spec.id_col %}
{% set eff_id = spec.target_id_col or spec.id_col %}
{% if wave_id != eff_id %}
rename {{ wave_id }} {{ eff_id }}
{% endif %}
tostring {{ eff_id }}, replace force

{% for vr in spec.variables %}
{% set wm = vr.waves.get(w.wave | string) or vr.waves.get(w.wave) %}
{% if wm %}
* 变量 {{ vr.target_var }} <- 原始列 {{ wm.raw_var }} ({{ vr.label }})
capture confirm variable {{ wm.raw_var }}
if _rc == 0 {
    clonevar {{ vr.target_var }} = {{ wm.raw_var }}
    {% if spec.preserve_missing_flags %}
    gen str16 {{ vr.target_var }}__raw_missing = ""
    {% endif %}
    {% if wm.missing_codes %}
    {% for mc in wm.missing_codes %}
    {% if spec.preserve_missing_flags %}
    replace {{ vr.target_var }}__raw_missing = "{{ mc }}" if {{ vr.target_var }} == {{ mc }}
    {% endif %}
    {% endfor %}
    mvdecode {{ vr.target_var }}, mv({{ wm.missing_codes | join(" ") }})
    {% endif %}
    {% if wm.recode_map %}
    recode {{ vr.target_var }}{% for k, v in wm.recode_map.items() %} ({{ k }}={{ v }}){% endfor %}

    {% endif %}
    {% if wm.invert_scale %}
    * 有序量表方向反转 [{{ wm.invert_scale[0] }}, {{ wm.invert_scale[1] }}]
    replace {{ vr.target_var }} = ({{ wm.invert_scale[0] }} + {{ wm.invert_scale[1] }}) - {{ vr.target_var }} if !missing({{ vr.target_var }})
    {% endif %}
    {% if wm.scale_factor != 1.0 %}
    * 单位换算倍率 x{{ wm.scale_factor }}
    replace {{ vr.target_var }} = {{ vr.target_var }} * {{ wm.scale_factor }} if !missing({{ vr.target_var }})
    {% endif %}
}
else {
    gen double {{ vr.target_var }} = .
}
{% endif %}
{% endfor %}

keep {{ eff_id }} {{ spec.wave_col }}{% for vr in spec.variables %} {{ vr.target_var }}{% if spec.preserve_missing_flags %} {{ vr.target_var }}__raw_missing{% endif %}{% endfor %}

tempfile survey_wave_{{ step.step_order }}_{{ w.wave }}
save `survey_wave_{{ step.step_order }}_{{ w.wave }}', replace
{% endfor %}

* 2) 纵向拼接跨波次长面板（严守 dropped_rows == 0）并分波次输出描述性统计核查
use `survey_wave_{{ step.step_order }}_{{ spec.waves[0].wave }}', clear
{% for w in spec.waves[1:] %}
append using `survey_wave_{{ step.step_order }}_{{ w.wave }}'
{% endfor %}

bysort {{ spec.wave_col }}: summarize{% for vr in spec.variables %} {{ vr.target_var }}{% endfor %}

export delimited using "reproduced_outputs/{{ step.step_id }}_survey_harmonized.csv", replace
save "reproduced_outputs/{{ step.step_id }}_survey_harmonized.dta", replace
display as result "✓ Step {{ step.step_order }} (survey_harmonizer) 复现完成"
{% else %}
* 自定义步骤 {{ step.step_name }}（参数快照见审计报告 JSON）
{% endif %}

{% endfor %}
* ==============================================================================
* 全流程复现结束
* ==============================================================================
display as result "✓ ChinaEconOS 全链路 Stata 复现脚本执行完毕（Run ID: {{ run.run_id }}）"
log close
"""


_PYTHON_REPRODUCE_TEMPLATE = r'''#!/usr/bin/env python3
"""ChinaEconOS 独立纯 Pandas 学术复现脚本（脱离 ChinaEconOS 零框架依赖可直接运行）。

流水线名称 : {{ run.pipeline_name }}
Run ID     : {{ run.run_id }}
生成时间   : {{ run.created_at.strftime("%Y-%m-%d %H:%M:%S UTC") }}
审计不变量 : dropped_rows == {{ run.total_dropped_rows }}（严格禁止静默丢弃观测）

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
    print("Run ID:", {{ run.run_id | py_repr }})
    print("流水线:", {{ run.pipeline_name | py_repr }})

{% for step in run.steps %}
    # ------------------------------------------------------------------
    # Step {{ step.step_order }} [{{ step.engine }}]: {{ step.step_name }}
    # ------------------------------------------------------------------
    print("\n[Step {{ step.step_order }}] {{ step.engine }} -> {{ step.step_name }}")
{% for art in step.input_artifacts %}
    verify_sha256({{ art.path | py_repr }}, {{ art.sha256 | py_repr }})
{% endfor %}
{% if step.engine == "geo_lineage" %}
    geo_input_path = Path({{ step.parameters.input_file | py_repr }})
    geo_cw_path = Path({{ step.parameters.crosswalk_file | py_repr }})
    geo_region_col = {{ step.parameters.region_col | py_repr }}
    geo_year_col = {{ step.parameters.year_col | py_repr }}
    geo_value_cols = {{ step.parameters.value_cols | py_repr }}
    geo_split_policy = {{ step.parameters.split_policy | py_repr }}
    geo_aggregate = {{ step.parameters.aggregate | py_repr }}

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

    geo_out_path = OUT_DIR / "{{ step.step_id }}_geo_aligned.csv"
    geo_aligned_df.to_csv(geo_out_path, index=False, encoding="utf-8-sig")
    outputs[{{ step.step_id | py_repr }}] = geo_out_path
    print(f"  -> geo_lineage 输出 {len(geo_aligned_df)} 行: {geo_out_path.name}")

{% elif step.engine == "entity_resolver" %}
    ent_left_path = Path({{ step.parameters.left_file | py_repr }})
    ent_matches_path = Path({{ step.parameters.matches_file | py_repr }})
    ent_left_id_col = {{ step.parameters.left_id_col | py_repr }}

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
    ent_out_path = OUT_DIR / "{{ step.step_id }}_entity_matched.csv"
    reproduced_ent_df.to_csv(ent_out_path, index=False, encoding="utf-8-sig")
    outputs[{{ step.step_id | py_repr }}] = ent_out_path
    print(f"  -> entity_resolver 输出 {len(reproduced_ent_df)} 行（dropped_rows=0）: {ent_out_path.name}")

{% elif step.engine == "survey_harmonizer" %}
    survey_spec = {{ step.parameters.spec | py_repr }}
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
    survey_out_path = OUT_DIR / "{{ step.step_id }}_survey_harmonized.csv"
    survey_panel_df.to_csv(survey_out_path, index=False, encoding="utf-8-sig")
    outputs[{{ step.step_id | py_repr }}] = survey_out_path
    print(f"  -> survey_harmonizer 输出 {len(survey_panel_df)} 行（dropped_rows=0）: {survey_out_path.name}")
{% else %}
    print("  -> 自定义步骤跳过脚本代码生成")
{% endif %}
{% endfor %}

    print("\n✓ 全部复现步骤执行成功，产物保存在:", OUT_DIR)
    return outputs


if __name__ == "__main__":
    run_reproduction()
'''


@dataclass(slots=True)
class CompiledScriptsResult:
    """双语言透明复现脚本编译结果容器。"""

    stata_do_path: Path
    stata_do_sha256: str
    python_py_path: Path
    python_py_sha256: str


def _collect_unique_inputs(run: RunRecord) -> list[Any]:
    """收集运行记录中全部不重复的输入数据制品（按路径与 SHA-256 去重）。"""
    seen: set[tuple[str, str]] = set()
    unique: list[Any] = []
    for step in run.steps:
        for art in step.input_artifacts:
            key = (art.path, art.sha256)
            if key not in seen:
                seen.add(key)
                unique.append(art)
    return unique


def render_stata_do(run: RunRecord) -> str:
    """将血缘运行记录编译为标准 Stata 17/18 ``.do`` 脚本源码。"""
    env = _build_jinja_env()
    template = env.from_string(_STATA_DO_TEMPLATE)
    return template.render(
        run=run,
        unique_inputs=_collect_unique_inputs(run),
    )


def render_python_script(run: RunRecord) -> str:
    """将血缘运行记录编译为独立纯 Pandas ``.py`` 复现脚本源码。"""
    env = _build_jinja_env()
    template = env.from_string(_PYTHON_REPRODUCE_TEMPLATE)
    return template.render(
        run=run,
        unique_inputs=_collect_unique_inputs(run),
    )


def compile_replication_scripts(
    run: RunRecord,
    output_dir: str | Path,
) -> CompiledScriptsResult:
    """将血缘运行记录编译并写出 ``reproduce_pipeline.do`` 与 ``reproduce_pipeline.py``。"""
    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    stata_code = render_stata_do(run)
    python_code = render_python_script(run)

    stata_path = out_dir / "reproduce_pipeline.do"
    python_path = out_dir / "reproduce_pipeline.py"

    stata_path.write_text(stata_code, encoding="utf-8")
    python_path.write_text(python_code, encoding="utf-8")

    return CompiledScriptsResult(
        stata_do_path=stata_path,
        stata_do_sha256=compute_file_sha256(stata_path),
        python_py_path=python_path,
        python_py_sha256=compute_file_sha256(python_path),
    )
