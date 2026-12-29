"""确定性跨期异常探针引擎（``probes.py``）。

在微观调查多波次面板完成对齐拼接后，自动对每个跨期变量运行 4 项确定性统计探针，
输出分级告警（``INFO`` / ``WARN`` / ``CRITICAL``）与可直接落地的 YAML 修复建议：

1. **量级/单位突变探针（``SCALE_JUMP``）**：检测相邻波次中位数或均值比值是否接近
   10x / 100x / 1000x / 10000x（精准捕获“元 vs 万元”口径突变）；
2. **量表方向疑似反转探针（``SCALE_INVERSION``）**：针对有序分类变量（如 1–5 满意度），
   检测跨波次偏度显著变号、高低端占比结构翻转及镜像分布距离收敛；
3. **跨期分布剧烈漂移探针（``DISTRIBUTION_DRIFT``）**：基于 ``scipy.stats.ks_2samp``
   （双样本 Kolmogorov–Smirnov 检验）识别相邻波次分布异常漂移；
4. **残余特殊缺失编码探针（``RESIDUAL_MISSING_CODE``）**：检测清洗后的数值变量中
   是否仍残留 ``-8 / -9 / -1 / -2 / -7 / 88 / 99 / 9999`` 等疑似跳答/拒答编码。
"""

from __future__ import annotations

import math
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from scipy import stats

from chinaecon_os.survey_harmonizer.profiler import (
    DEFAULT_NEGATIVE_MISSING_CODES,
    DEFAULT_POSITIVE_MISSING_CODES,
    SPECIAL_MISSING_SEMANTICS,
)


class ProbeSeverity(str, Enum):
    """跨期异常探针分级告警枚举。"""

    INFO = "INFO"
    WARN = "WARN"
    CRITICAL = "CRITICAL"


class ProbeType(str, Enum):
    """四类确定性跨期异常探针标识。"""

    SCALE_JUMP = "scale_jump"
    SCALE_INVERSION = "scale_inversion"
    DISTRIBUTION_DRIFT = "distribution_drift"
    RESIDUAL_MISSING_CODE = "residual_missing_code"


_PROBE_LABELS: dict[ProbeType, str] = {
    ProbeType.SCALE_JUMP: "量级/单位突变探针",
    ProbeType.SCALE_INVERSION: "量表方向疑似反转探针",
    ProbeType.DISTRIBUTION_DRIFT: "跨期分布剧烈漂移探针",
    ProbeType.RESIDUAL_MISSING_CODE: "残余特殊缺失编码探针",
}


class ProbeAlert(BaseModel):
    """单条跨期异常探针诊断告警契约。"""

    model_config = ConfigDict(extra="forbid")

    alert_id: str = Field(..., min_length=1, description="告警唯一编号")
    variable: str = Field(..., min_length=1, description="触发告警的目标统一变量名")
    probe_type: ProbeType = Field(..., description="探针类型标识")
    probe_name: str = Field(..., min_length=1, description="探针中文名称")
    severity: ProbeSeverity = Field(..., description="告警级别（INFO / WARN / CRITICAL）")
    wave_pair: str = Field(..., min_length=1, description="涉及波次或相邻波次对（如 '2018 -> 2022'）")
    metric_name: str = Field(..., min_length=1, description="核心诊断统计量名称")
    metric_value: float = Field(..., description="核心诊断统计量数值")
    details: dict[str, Any] = Field(default_factory=dict, description="可复核结构化统计证据")
    message: str = Field(..., min_length=1, description="面向研究者的中文异常诊断说明")
    recommendation: str = Field(..., min_length=1, description="可执行的 YAML 配置修复建议")


def _fmt_bound(val: float) -> int | float:
    """将整数型浮点边界（如 1.0, 5.0）格式化为整型便于 YAML 展示。"""
    return int(round(val)) if float(val).is_integer() else round(float(val), 4)


def _is_ordinal_like(series: pd.Series, var_type: str) -> bool:
    """判断变量是否为有序量表型变量（显式声明或自动识别小范围离散整数）。"""
    if var_type == "ordinal":
        return True
    if var_type == "categorical":
        return False

    numeric = pd.to_numeric(series, errors="coerce").dropna()
    # 剔除典型负值哨兵后检查量程
    non_neg = numeric[numeric >= 0]
    if len(non_neg) < 10:
        return False
    arr = non_neg.to_numpy(dtype=float)
    if not bool(np.all(np.isclose(arr, np.round(arr), atol=1e-9))):
        return False
    uniq = np.unique(np.round(arr))
    if not (3 <= len(uniq) <= 10):
        return False
    return float(uniq.max() - uniq.min()) <= 10.0


def probe_scale_jump(
    panel_df: pd.DataFrame,
    variable: str,
    wave_col: str = "wave",
    var_type: str = "continuous",
) -> list[ProbeAlert]:
    """探针 1：量级/单位突变探针（捕获 10x / 100x / 1000x / 10000x 口径突变）。"""
    if var_type in ("ordinal", "categorical"):
        return []
    if variable not in panel_df.columns or wave_col not in panel_df.columns:
        return []

    numeric_all = pd.to_numeric(panel_df[variable], errors="coerce")
    if numeric_all.notna().sum() == 0:
        return []

    waves = sorted(panel_df[wave_col].dropna().unique().tolist())
    alerts: list[ProbeAlert] = []

    for idx in range(len(waves) - 1):
        w1, w2 = waves[idx], waves[idx + 1]
        s1 = numeric_all[panel_df[wave_col] == w1].dropna()
        s2 = numeric_all[panel_df[wave_col] == w2].dropna()
        if len(s1) < 5 or len(s2) < 5:
            continue

        med1 = float(s1.median())
        med2 = float(s2.median())
        mean1 = float(s1.mean())
        mean2 = float(s2.mean())

        med_ratio = abs(med2 / med1) if abs(med1) > 1e-9 and abs(med2) > 1e-9 else None
        mean_ratio = abs(mean2 / mean1) if abs(mean1) > 1e-9 and abs(mean2) > 1e-9 else None
        primary_ratio = med_ratio if med_ratio is not None else mean_ratio
        if primary_ratio is None or primary_ratio <= 0:
            continue

        abs_log10 = abs(math.log10(primary_ratio))
        if abs_log10 < 0.70:  # 比值在 [0.2x, 5.0x] 区间内视为正常量级波动
            continue

        nearest_exp = max(1, int(round(abs_log10)))
        nearest_power10 = 10**nearest_exp
        log_distance = abs(abs_log10 - nearest_exp)

        if log_distance <= 0.30 and nearest_exp >= 2:
            severity = ProbeSeverity.CRITICAL
        elif log_distance <= 0.22 and nearest_exp == 1:
            severity = ProbeSeverity.CRITICAL
        else:
            severity = ProbeSeverity.WARN

        if primary_ratio < 1.0:
            fold = 1.0 / primary_ratio
            unit_hint = "，极可能为“元 → 万元”口径缩水" if nearest_power10 == 10000 else ""
            direction_desc = f"骤降 {fold:,.1f} 倍（接近 1/{nearest_power10:,}{unit_hint}）"
            recommendation = (
                f"核对 {w2} 波次原始变量计量单位，如确为量纲差异，建议在 YAML 的 "
                f"{variable}.waves.{w2} 中配置 `scale_factor: {nearest_power10}`。"
            )
        else:
            unit_hint = "，极可能为“万元 → 元”口径放大" if nearest_power10 == 10000 else ""
            direction_desc = f"骤增 {primary_ratio:,.1f} 倍（接近 {nearest_power10:,}x{unit_hint}）"
            inv_factor = f"{1.0 / nearest_power10:g}"
            recommendation = (
                f"核对 {w1}/{w2} 波次原始变量计量单位，建议在 {variable}.waves.{w2} 中配置 "
                f"`scale_factor: {inv_factor}`（或在 {w1} 波次配置 `scale_factor: {nearest_power10}`）。"
            )

        alerts.append(
            ProbeAlert(
                alert_id=f"PROBE_SCALE_{variable}_{w1}_{w2}",
                variable=variable,
                probe_type=ProbeType.SCALE_JUMP,
                probe_name=_PROBE_LABELS[ProbeType.SCALE_JUMP],
                severity=severity,
                wave_pair=f"{w1} -> {w2}",
                metric_name="median_ratio",
                metric_value=round(primary_ratio, 6),
                details={
                    "wave_from": w1,
                    "wave_to": w2,
                    "median_from": round(med1, 4),
                    "median_to": round(med2, 4),
                    "mean_from": round(mean1, 4),
                    "mean_to": round(mean2, 4),
                    "median_ratio": round(med_ratio, 6) if med_ratio is not None else None,
                    "mean_ratio": round(mean_ratio, 6) if mean_ratio is not None else None,
                    "nearest_power10": nearest_power10,
                },
                message=(
                    f"变量 `{variable}` 在 {w1}→{w2} 间中位数由 {med1:,.2f} 变为 {med2:,.2f}，"
                    f"量级{direction_desc}。"
                ),
                recommendation=recommendation,
            )
        )

    return alerts


def probe_scale_inversion(
    panel_df: pd.DataFrame,
    variable: str,
    wave_col: str = "wave",
    var_type: str = "continuous",
) -> list[ProbeAlert]:
    """探针 2：量表方向疑似反转探针（检测有序量表偏度变号与高低端占比结构翻转）。"""
    if variable not in panel_df.columns or wave_col not in panel_df.columns:
        return []
    if not _is_ordinal_like(panel_df[variable], var_type):
        return []

    numeric_all = pd.to_numeric(panel_df[variable], errors="coerce")
    waves = sorted(panel_df[wave_col].dropna().unique().tolist())
    alerts: list[ProbeAlert] = []

    for idx in range(len(waves) - 1):
        w1, w2 = waves[idx], waves[idx + 1]
        s1 = numeric_all[panel_df[wave_col] == w1].dropna()
        s2 = numeric_all[panel_df[wave_col] == w2].dropna()
        # 剔除可能残留的负值哨兵以免干扰量表边界判断
        s1 = s1[s1 >= 0]
        s2 = s2[s2 >= 0]
        if len(s1) < 15 or len(s2) < 15:
            continue

        lo = float(min(s1.min(), s2.min()))
        hi = float(max(s1.max(), s2.max()))
        if hi - lo < 2.0 or hi - lo > 10.0:
            continue

        mid = (lo + hi) / 2.0
        skew1 = float(stats.skew(s1.to_numpy(dtype=float)))
        skew2 = float(stats.skew(s2.to_numpy(dtype=float)))
        mean1 = float(s1.mean())
        mean2 = float(s2.mean())

        high1 = float((s1 > mid).mean())
        low1 = float((s1 < mid).mean())
        high2 = float((s2 > mid).mean())
        low2 = float((s2 < mid).mean())
        imb1 = high1 - low1
        imb2 = high2 - low2

        ks_raw = float(stats.ks_2samp(s1, s2).statistic)
        s2_mirrored = lo + hi - s2
        ks_mirrored = float(stats.ks_2samp(s1, s2_mirrored).statistic)

        skew_flipped = (skew1 * skew2 < 0) and (abs(skew1) >= 0.20) and (abs(skew2) >= 0.20)
        share_flipped = (imb1 * imb2 < 0) and (abs(imb1 - imb2) >= 0.30)
        mirror_strongly_better = (ks_raw >= 0.20) and (ks_mirrored < ks_raw * 0.50)

        if not (skew_flipped or share_flipped):
            continue

        lo_fmt, hi_fmt = _fmt_bound(lo), _fmt_bound(hi)
        if mirror_strongly_better:
            severity = ProbeSeverity.CRITICAL
        elif skew_flipped and share_flipped:
            severity = ProbeSeverity.WARN
        else:
            continue

        alerts.append(
            ProbeAlert(
                alert_id=f"PROBE_INVERT_{variable}_{w1}_{w2}",
                variable=variable,
                probe_type=ProbeType.SCALE_INVERSION,
                probe_name=_PROBE_LABELS[ProbeType.SCALE_INVERSION],
                severity=severity,
                wave_pair=f"{w1} -> {w2}",
                metric_name="skewness_product",
                metric_value=round(skew1 * skew2, 4),
                details={
                    "wave_from": w1,
                    "wave_to": w2,
                    "scale_bounds": [lo_fmt, hi_fmt],
                    "mean_from": round(mean1, 4),
                    "mean_to": round(mean2, 4),
                    "skew_from": round(skew1, 4),
                    "skew_to": round(skew2, 4),
                    "high_share_from": round(high1, 4),
                    "low_share_from": round(low1, 4),
                    "high_share_to": round(high2, 4),
                    "low_share_to": round(low2, 4),
                    "ks_raw": round(ks_raw, 4),
                    "ks_after_mirror": round(ks_mirrored, 4),
                },
                message=(
                    f"有序量表 `{variable}`（{lo_fmt}–{hi_fmt}）在 {w1}→{w2} 间疑似方向反转："
                    f"偏度由 {skew1:+.2f} 翻转为 {skew2:+.2f}，高端占比由 {high1:.1%} 骤降至 {high2:.1%}，"
                    f"镜像翻转后 KS 距离由 {ks_raw:.3f} 降至 {ks_mirrored:.3f}。"
                ),
                recommendation=(
                    f"核对 {w1} 与 {w2} 问卷选项顺序（例如 1=非常满意 vs 5=非常满意），"
                    f"如确认反转，建议在 YAML 的 {variable}.waves.{w2} 中配置 `invert_scale: [{lo_fmt}, {hi_fmt}]`。"
                ),
            )
        )

    return alerts


def probe_distribution_drift(
    panel_df: pd.DataFrame,
    variable: str,
    wave_col: str = "wave",
    var_type: str = "continuous",
) -> list[ProbeAlert]:
    """探针 3：跨期分布剧烈漂移探针（基于 ``scipy.stats.ks_2samp`` 双样本 KS 检验）。"""
    if var_type == "categorical":
        return []
    if variable not in panel_df.columns or wave_col not in panel_df.columns:
        return []

    numeric_all = pd.to_numeric(panel_df[variable], errors="coerce")
    waves = sorted(panel_df[wave_col].dropna().unique().tolist())
    alerts: list[ProbeAlert] = []

    for idx in range(len(waves) - 1):
        w1, w2 = waves[idx], waves[idx + 1]
        s1 = numeric_all[panel_df[wave_col] == w1].dropna()
        s2 = numeric_all[panel_df[wave_col] == w2].dropna()
        if len(s1) < 10 or len(s2) < 10:
            continue

        ks_res = stats.ks_2samp(s1.to_numpy(dtype=float), s2.to_numpy(dtype=float))
        ks_stat = float(ks_res.statistic)
        p_value = float(ks_res.pvalue)

        if ks_stat >= 0.35 and p_value < 0.001:
            severity = ProbeSeverity.CRITICAL
            drift_desc = "剧烈漂移"
            rec = (
                f"分布发生剧烈结构性偏移（KS={ks_stat:.3f}, p={p_value:.2e}），"
                f"请立即排查 {w1}/{w2} 间的计量单位、量表方向、口径变更或极端异常值。"
            )
        elif ks_stat >= 0.20 and p_value < 0.01:
            severity = ProbeSeverity.WARN
            drift_desc = "显著漂移"
            rec = (
                f"相邻波次分布出现显著偏移（KS={ks_stat:.3f}, p={p_value:.2e}），"
                f"建议核查抽样框变动、价格平减或缺失编码污染。"
            )
        elif ks_stat >= 0.14 and p_value < 0.01:
            severity = ProbeSeverity.INFO
            drift_desc = "轻度偏移"
            rec = (
                f"检测到轻度跨期分布偏移（KS={ks_stat:.3f}），可能源于正常经济增长或通胀，"
                f"建议在实证模型中纳入波次固定效应或 CPI 平减。"
            )
        else:
            continue

        alerts.append(
            ProbeAlert(
                alert_id=f"PROBE_KS_{variable}_{w1}_{w2}",
                variable=variable,
                probe_type=ProbeType.DISTRIBUTION_DRIFT,
                probe_name=_PROBE_LABELS[ProbeType.DISTRIBUTION_DRIFT],
                severity=severity,
                wave_pair=f"{w1} -> {w2}",
                metric_name="ks_statistic",
                metric_value=round(ks_stat, 4),
                details={
                    "wave_from": w1,
                    "wave_to": w2,
                    "ks_statistic": round(ks_stat, 4),
                    "p_value": p_value,
                    "n_from": int(len(s1)),
                    "n_to": int(len(s2)),
                    "mean_from": round(float(s1.mean()), 4),
                    "mean_to": round(float(s2.mean()), 4),
                },
                message=(
                    f"变量 `{variable}` 在 {w1}→{w2} 间发生跨期分布{drift_desc}："
                    f"KS 统计量 D={ks_stat:.3f}（p={p_value:.2e}），"
                    f"均值由 {float(s1.mean()):,.2f} 变为 {float(s2.mean()):,.2f}。"
                ),
                recommendation=rec,
            )
        )

    return alerts


def probe_residual_missing_codes(
    panel_df: pd.DataFrame,
    variable: str,
    wave_col: str = "wave",
    var_type: str = "continuous",
) -> list[ProbeAlert]:
    """探针 4：残余特殊缺失编码探针（检测清洗后仍残留的 -8/-9/-1 等跳答/拒答码）。"""
    if variable not in panel_df.columns or wave_col not in panel_df.columns:
        return []

    numeric_all = pd.to_numeric(panel_df[variable], errors="coerce")
    if numeric_all.notna().sum() == 0:
        return []

    waves = sorted(panel_df[wave_col].dropna().unique().tolist())
    alerts: list[ProbeAlert] = []

    for w in waves:
        s = numeric_all[panel_df[wave_col] == w].dropna()
        if len(s) == 0:
            continue
        arr = s.to_numpy(dtype=float)
        non_neg_share = float((arr >= 0).mean())

        # 1. 检测负值特殊缺失编码 (-999, -99, -9, -8, -7, -2, -1)
        neg_hits: dict[int, int] = {}
        for code in DEFAULT_NEGATIVE_MISSING_CODES:
            cnt = int(np.isclose(arr, float(code), atol=1e-9, rtol=0.0).sum())
            if cnt > 0:
                neg_hits[code] = cnt

        if neg_hits:
            total_neg = sum(neg_hits.values())
            ratio = total_neg / len(arr)
            if non_neg_share >= 0.50 or ratio >= 0.02:
                severity = ProbeSeverity.CRITICAL if non_neg_share >= 0.50 else ProbeSeverity.WARN
                codes_sorted = sorted(neg_hits.keys())
                detail_str = "、".join(
                    f"{c}({neg_hits[c]}条,{neg_hits[c] / len(arr):.1%})"
                    for c in codes_sorted
                )
                alerts.append(
                    ProbeAlert(
                        alert_id=f"PROBE_MISSING_NEG_{variable}_{w}",
                        variable=variable,
                        probe_type=ProbeType.RESIDUAL_MISSING_CODE,
                        probe_name=_PROBE_LABELS[ProbeType.RESIDUAL_MISSING_CODE],
                        severity=severity,
                        wave_pair=f"Wave {w}",
                        metric_name="residual_missing_ratio",
                        metric_value=round(ratio, 4),
                        details={
                            "wave": w,
                            "detected_codes": neg_hits,
                            "total_residual_count": total_neg,
                            "non_null_count": int(len(arr)),
                            "ratio": round(ratio, 4),
                            "semantics": {
                                str(c): SPECIAL_MISSING_SEMANTICS.get(c, "疑似特殊缺失码")
                                for c in codes_sorted
                            },
                        },
                        message=(
                            f"变量 `{variable}` 在 {w} 波次清洗后仍残留疑似跳答/拒答负值编码："
                            f"{detail_str}，合计污染 {total_neg} 条样本（占比 {ratio:.1%}）。"
                        ),
                        recommendation=(
                            f"在 YAML 的 {variable}.waves.{w} 中补充 "
                            f"`missing_codes: {codes_sorted}` 将其置空并自动留存审计标记列。"
                        ),
                    )
                )

        # 2. 检测正值离群特殊缺失编码（如量表变量中残留 77/88/98/99，或连续变量中集中残留 9999）
        pos_only = arr[arr >= 0]
        p90 = float(np.quantile(pos_only, 0.90)) if len(pos_only) > 0 else 0.0
        pos_hits: dict[int, int] = {}
        for code in DEFAULT_POSITIVE_MISSING_CODES:
            cnt = int(np.isclose(arr, float(code), atol=1e-9, rtol=0.0).sum())
            if cnt == 0:
                continue
            ratio_c = cnt / len(arr)
            if (var_type == "ordinal" and code >= 77) or (p90 <= 20 and code >= 77):
                pos_hits[code] = cnt
            elif code in (999, 9999) and cnt >= 2 and ratio_c >= 0.01:
                pos_hits[code] = cnt

        if pos_hits:
            total_pos = sum(pos_hits.values())
            ratio = total_pos / len(arr)
            codes_sorted = sorted(pos_hits.keys())
            severity = (
                ProbeSeverity.CRITICAL
                if (var_type == "ordinal" or p90 <= 20)
                else ProbeSeverity.WARN
            )
            detail_str = "、".join(
                f"{c}({pos_hits[c]}条,{pos_hits[c] / len(arr):.1%})"
                for c in codes_sorted
            )
            alerts.append(
                ProbeAlert(
                    alert_id=f"PROBE_MISSING_POS_{variable}_{w}",
                    variable=variable,
                    probe_type=ProbeType.RESIDUAL_MISSING_CODE,
                    probe_name=_PROBE_LABELS[ProbeType.RESIDUAL_MISSING_CODE],
                    severity=severity,
                    wave_pair=f"Wave {w}",
                    metric_name="residual_missing_ratio",
                    metric_value=round(ratio, 4),
                    details={
                        "wave": w,
                        "detected_codes": pos_hits,
                        "total_residual_count": total_pos,
                        "non_null_count": int(len(arr)),
                        "ratio": round(ratio, 4),
                    },
                    message=(
                        f"变量 `{variable}` 在 {w} 波次仍残留疑似正值特殊缺失编码："
                        f"{detail_str}（占比 {ratio:.1%}）。"
                    ),
                    recommendation=(
                        f"核对问卷码表后，在 YAML 的 {variable}.waves.{w} 中配置 "
                        f"`missing_codes: {codes_sorted}`。"
                    ),
                )
            )

    return alerts


def run_cross_wave_probes(
    panel_df: pd.DataFrame,
    variables: list[str],
    wave_col: str = "wave",
    var_types: dict[str, str] | None = None,
) -> list[ProbeAlert]:
    """对跨期面板中的全部目标变量统一运行 4 项确定性统计探针并按严重度排序返回。"""
    type_map = var_types or {}
    all_alerts: list[ProbeAlert] = []

    for var in variables:
        vtype = type_map.get(var, "continuous")
        all_alerts.extend(probe_scale_jump(panel_df, var, wave_col=wave_col, var_type=vtype))
        all_alerts.extend(probe_scale_inversion(panel_df, var, wave_col=wave_col, var_type=vtype))
        all_alerts.extend(probe_distribution_drift(panel_df, var, wave_col=wave_col, var_type=vtype))
        all_alerts.extend(probe_residual_missing_codes(panel_df, var, wave_col=wave_col, var_type=vtype))

    severity_rank = {
        ProbeSeverity.CRITICAL: 0,
        ProbeSeverity.WARN: 1,
        ProbeSeverity.INFO: 2,
    }
    all_alerts.sort(key=lambda a: (severity_rank[a.severity], a.variable, a.probe_type.value))
    return all_alerts
