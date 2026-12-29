"""声明式微观调查跨波次语义对齐与纵向面板拼接引擎（``harmonizer.py``）。

核心职责：
1. 根据 ``HarmonizationSpec`` 读取全部波次的 ``.csv`` / ``.dta`` 原始调查文件，计算输入 SHA-256；
2. 逐波次执行声明式转换：特殊缺失编码置空（同时保留 ``<var>__raw_missing`` 审计标记列）、
   离散值重编码、有序量表方向反转（``invert_scale``）、单位换算倍率（``scale_factor``）；
3. 纵向拼接为标准长面板（Long Panel），严格保持 ``AuditReport.dropped_rows == 0``，
   全部清洗前后的非空样本量变化、缺失码转换量、跨期个体平衡度显式入账；
4. 自动执行 4 项确定性跨期异常探针（``probes.py``），将诊断告警同步写入严格审计报告。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from chinaecon_os.core.db import compute_file_sha256
from chinaecon_os.core.models import (
    AuditEvent,
    AuditReport,
    AuditSeverity,
    DataArtifactRef,
    SurveyVariableSpec,
)
from chinaecon_os.survey_harmonizer.probes import (
    ProbeAlert,
    ProbeSeverity,
    run_cross_wave_probes,
)
from chinaecon_os.survey_harmonizer.profiler import read_survey_file
from chinaecon_os.survey_harmonizer.spec import (
    HarmonizationSpec,
    VariableHarmonizationRule,
    WaveVariableMapping,
    load_harmonization_spec,
)


class WaveSampleSummary(BaseModel):
    """单个波次的样本量与文件指纹审计摘要。"""

    model_config = ConfigDict(extra="forbid")

    wave: int = Field(..., description="波次年份")
    file_path: str = Field(..., description="输入文件绝对路径")
    file_format: str = Field(..., description="文件格式（csv / dta）")
    sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$", description="输入文件 SHA-256 指纹")
    input_rows: int = Field(..., ge=0, description="原始波次样本行数")
    output_rows: int = Field(..., ge=0, description="拼接至输出面板的行数（必须等于 input_rows）")
    unique_entities: int = Field(..., ge=0, description="该波次不重复个体/家庭 ID 数")


class WaveVariableAudit(BaseModel):
    """单个变量在单个波次上清洗前后的样本变化与统计量入账明细。"""

    model_config = ConfigDict(extra="forbid")

    target_var: str = Field(..., description="目标统一变量名")
    wave: int = Field(..., description="波次年份")
    raw_var: str | None = Field(default=None, description="该波次对应的原始变量名")
    raw_var_label: str | None = Field(default=None, description="从 .dta 提取的原始变量标签")
    total_rows: int = Field(..., ge=0, description="该波次总样本行数")
    non_null_before: int = Field(..., ge=0, description="清洗前非空样本数")
    non_null_after: int = Field(..., ge=0, description="清洗后非空样本数")
    converted_missing_count: int = Field(
        default=0,
        ge=0,
        description="按 missing_codes 显式置为空值（并写入审计列）的样本数",
    )
    converted_missing_breakdown: dict[str, int] = Field(
        default_factory=dict,
        description="按原始特殊缺失码分类的置空次数明细",
    )
    applied_transforms: list[str] = Field(
        default_factory=list,
        description="该波次实际执行的变换步骤列表",
    )
    mean_before: float | None = Field(default=None, description="清洗前均值")
    mean_after: float | None = Field(default=None, description="清洗后均值")
    median_after: float | None = Field(default=None, description="清洗后中位数")


class HarmonizationAudit(BaseModel):
    """微观调查跨波次协调严格审计报告（封装已冻结 ``AuditReport``）。"""

    model_config = ConfigDict(extra="forbid")

    audit_report: AuditReport = Field(..., description="底层已冻结 AuditReport（严格强制 dropped_rows == 0）")
    survey_name: str = Field(..., description="调查项目名称")
    waves_processed: list[int] = Field(default_factory=list, description="已处理的波次年份列表")
    wave_summaries: list[WaveSampleSummary] = Field(
        default_factory=list,
        description="分波次样本量与指纹摘要",
    )
    total_unique_entities: int = Field(default=0, ge=0, description="跨全部波次不重复个体/家庭总数")
    balanced_entities: int = Field(
        default=0,
        ge=0,
        description="在全部波次中均出现的平衡面板个体/家庭数",
    )
    variable_audits: list[WaveVariableAudit] = Field(
        default_factory=list,
        description="各变量分波次清洗前后样本量与均值变化入账明细",
    )
    core_variable_specs: list[SurveyVariableSpec] = Field(
        default_factory=list,
        description="映射至已冻结核心契约 SurveyVariableSpec 的清单",
    )
    probe_alerts: list[ProbeAlert] = Field(
        default_factory=list,
        description="跨期确定性异常探针检出的全部告警",
    )
    critical_alert_count: int = Field(default=0, ge=0, description="CRITICAL 级告警数量")
    warn_alert_count: int = Field(default=0, ge=0, description="WARN 级告警数量")
    info_alert_count: int = Field(default=0, ge=0, description="INFO 级告警数量")


@dataclass(slots=True)
class HarmonizationResult:
    """跨波次调查对齐完整执行结果容器。"""

    panel_df: pd.DataFrame
    probe_alerts_df: pd.DataFrame
    variable_audit_df: pd.DataFrame
    audit: HarmonizationAudit


def _match_missing_code_mask(series: pd.Series, code: int | float | str) -> pd.Series:
    """在数值列或混合列中确定性地定位指定特殊缺失编码位置。"""
    if isinstance(code, (int, float)) and not isinstance(code, bool):
        numeric = pd.to_numeric(series, errors="coerce")
        arr = numeric.to_numpy(dtype=float)
        mask_arr = (~np.isnan(arr)) & np.isclose(arr, float(code), atol=1e-9, rtol=0.0)
        return pd.Series(mask_arr, index=series.index)
    return series.astype(str).eq(str(code)) & series.notna()


def _apply_recode_map(
    series: pd.Series,
    recode_map: dict[int | float | str, int | float | str | None],
) -> pd.Series:
    """安全执行离散值重编码映射，兼容整型/浮点键（如 1 与 1.0）。"""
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
                f_k = float(k)
                expanded[f_k] = v
                if f_k.is_integer():
                    expanded[int(f_k)] = v
            except ValueError:
                pass

    def _map_val(val: Any) -> Any:
        if pd.isna(val):
            return np.nan
        if val in expanded:
            mapped = expanded[val]
            return np.nan if mapped is None else mapped
        return val

    return series.map(_map_val)


def _transform_wave_variable(
    wave_df: pd.DataFrame,
    wave_year: int,
    var_rule: VariableHarmonizationRule,
    mapping: WaveVariableMapping | None,
    raw_var_labels: dict[str, str],
) -> tuple[pd.Series, pd.Series, WaveVariableAudit]:
    """对单个波次的单个变量执行声明式清洗并返回（目标列, 缺失标记列, 审计明细）。"""
    total_rows = int(len(wave_df))
    missing_flag_series = pd.Series(pd.NA, index=wave_df.index, dtype="object")

    if mapping is None or mapping.raw_var not in wave_df.columns:
        raw_name = mapping.raw_var if mapping is not None else None
        nan_series = pd.Series(np.nan, index=wave_df.index, dtype="float64")
        return (
            nan_series,
            missing_flag_series,
            WaveVariableAudit(
                target_var=var_rule.target_var,
                wave=wave_year,
                raw_var=raw_name,
                raw_var_label=None,
                total_rows=total_rows,
                non_null_before=0,
                non_null_after=0,
                converted_missing_count=0,
                applied_transforms=["missing_column_filled_na"],
            ),
        )

    raw_series = wave_df[mapping.raw_var].copy()
    non_null_before = int(raw_series.notna().sum())
    numeric_before = pd.to_numeric(raw_series, errors="coerce")
    mean_before = float(numeric_before.mean()) if numeric_before.notna().any() else None

    working = raw_series.copy()
    applied_transforms: list[str] = []
    converted_breakdown: dict[str, int] = {}
    total_converted = 0

    # 1. 特殊缺失编码置空（先将原缺失编码记录至审计标记列，严禁静默丢失原因）
    if mapping.missing_codes:
        applied_transforms.append(f"missing_codes({mapping.missing_codes})")
        for code in mapping.missing_codes:
            mask = _match_missing_code_mask(working, code)
            hit_count = int(mask.sum())
            if hit_count > 0:
                code_key = (
                    str(int(code))
                    if isinstance(code, (int, float)) and not isinstance(code, bool) and float(code).is_integer()
                    else str(code)
                )
                missing_flag_series.loc[mask] = code_key
                working = working.mask(mask, np.nan)
                converted_breakdown[code_key] = converted_breakdown.get(code_key, 0) + hit_count
                total_converted += hit_count

    # 2. 可选离散值重编码
    if mapping.recode_map:
        applied_transforms.append(f"recode_map({len(mapping.recode_map)}项)")
        working = _apply_recode_map(working, mapping.recode_map)

    # 3. 连续/有序变量数值化、量表方向反转与单位倍率换算
    is_numeric_target = var_rule.var_type in ("continuous", "ordinal") or (
        mapping.invert_scale is not None or mapping.scale_factor != 1.0
    )
    if is_numeric_target:
        working = pd.to_numeric(working, errors="coerce").astype("float64")

        if mapping.invert_scale is not None:
            lo, hi = mapping.invert_scale
            applied_transforms.append(f"invert_scale([{lo:g}, {hi:g}])")
            valid_mask = working.notna()
            working.loc[valid_mask] = (lo + hi) - working.loc[valid_mask]

        if mapping.scale_factor != 1.0:
            applied_transforms.append(f"scale_factor(x{mapping.scale_factor:g})")
            working = working * float(mapping.scale_factor)

    non_null_after = int(working.notna().sum())
    numeric_after = pd.to_numeric(working, errors="coerce")
    mean_after = float(numeric_after.mean()) if numeric_after.notna().any() else None
    median_after = float(numeric_after.median()) if numeric_after.notna().any() else None

    audit = WaveVariableAudit(
        target_var=var_rule.target_var,
        wave=wave_year,
        raw_var=mapping.raw_var,
        raw_var_label=raw_var_labels.get(mapping.raw_var),
        total_rows=total_rows,
        non_null_before=non_null_before,
        non_null_after=non_null_after,
        converted_missing_count=total_converted,
        converted_missing_breakdown=converted_breakdown,
        applied_transforms=applied_transforms or ["identity"],
        mean_before=round(mean_before, 4) if mean_before is not None else None,
        mean_after=round(mean_after, 4) if mean_after is not None else None,
        median_after=round(median_after, 4) if median_after is not None else None,
    )
    return working, missing_flag_series, audit


def _probe_severity_to_audit(severity: ProbeSeverity) -> AuditSeverity:
    """将探针分级告警映射为底层冻结 ``AuditSeverity``。"""
    if severity == ProbeSeverity.CRITICAL:
        return AuditSeverity.ERROR
    if severity == ProbeSeverity.WARN:
        return AuditSeverity.WARNING
    return AuditSeverity.INFO


def harmonize_survey(
    spec: HarmonizationSpec,
    base_dir: Path | None = None,
    run_id: str | None = None,
    *,
    ledger: Any | None = None,
    output_file: str | Path | None = None,
    parent_step_ids: list[str] | None = None,
) -> HarmonizationResult:
    """执行声明式多波次微观调查跨期对齐、纵向面板拼接与确定性探针诊断。

    Parameters
    ----------
    spec:
        经 Pydantic v2 校验的 ``HarmonizationSpec`` 跨期规范对象。
    base_dir:
        用于解析规范中相对路径波次文件的基准目录（通常为 YAML 文件所在目录）。
    run_id:
        可选运行批次唯一 ID。
    """
    actual_run_id = run_id or f"survey_{uuid4().hex[:12]}"
    input_artifacts: list[DataArtifactRef] = []
    wave_summaries: list[WaveSampleSummary] = []
    variable_audits: list[WaveVariableAudit] = []
    audit_events: list[AuditEvent] = []
    wave_frames: list[pd.DataFrame] = []
    wave_entity_sets: list[set[str]] = []

    total_input_rows = 0
    id_target = spec.effective_id_col

    for wave_cfg in spec.sorted_waves():
        file_path = spec.resolve_wave_path(wave_cfg, base_dir=base_dir)
        sha256 = compute_file_sha256(file_path)
        raw_df, raw_var_labels, _, detected_fmt = read_survey_file(
            file_path, file_format=wave_cfg.format
        )

        wave_id_col = wave_cfg.id_col or spec.id_col
        if wave_id_col not in raw_df.columns:
            raise KeyError(
                f"波次 {wave_cfg.wave} 文件 {file_path.name} 中缺少主键列 {wave_id_col!r}。"
            )

        wave_rows = int(len(raw_df))
        total_input_rows += wave_rows

        input_artifacts.append(
            DataArtifactRef.from_file(
                artifact_id=f"wave_{wave_cfg.wave}",
                file_path=file_path,
                sha256=sha256,
                row_count=wave_rows,
            )
        )

        entity_ids = raw_df[wave_id_col].astype(str)
        unique_entities = int(entity_ids.nunique(dropna=True))
        wave_entity_sets.append(set(entity_ids.dropna().tolist()))

        out_cols: dict[str, Any] = {
            id_target: entity_ids,
            spec.wave_col: pd.Series(wave_cfg.wave, index=raw_df.index, dtype="int64"),
            "_source_file": pd.Series(file_path.name, index=raw_df.index, dtype="object"),
        }

        for var_rule in spec.variables:
            mapping = var_rule.waves.get(wave_cfg.wave)
            if mapping is not None and mapping.raw_var not in raw_df.columns:
                audit_events.append(
                    AuditEvent(
                        event_id=f"EVT_MISSING_COL_{wave_cfg.wave}_{var_rule.target_var}",
                        module="survey_harmonizer",
                        action="missing_source_column",
                        severity=AuditSeverity.WARNING,
                        message=(
                            f"波次 {wave_cfg.wave} 文件 {file_path.name} 未找到源变量 "
                            f"`{mapping.raw_var}`，已保留全部样本行并填充 NaN。"
                        ),
                        affected_rows=wave_rows,
                        details={"wave": wave_cfg.wave, "raw_var": mapping.raw_var},
                    )
                )

            cleaned_series, missing_flag_series, var_audit = _transform_wave_variable(
                wave_df=raw_df,
                wave_year=wave_cfg.wave,
                var_rule=var_rule,
                mapping=mapping,
                raw_var_labels=raw_var_labels,
            )
            out_cols[var_rule.target_var] = cleaned_series
            if spec.preserve_missing_flags:
                out_cols[f"{var_rule.target_var}__raw_missing"] = missing_flag_series

            variable_audits.append(var_audit)
            if var_audit.converted_missing_count > 0:
                audit_events.append(
                    AuditEvent(
                        event_id=f"EVT_CLEAN_MISSING_{wave_cfg.wave}_{var_rule.target_var}",
                        module="survey_harmonizer",
                        action="convert_special_missing_codes",
                        severity=AuditSeverity.INFO,
                        message=(
                            f"波次 {wave_cfg.wave} 变量 `{var_rule.target_var}` 将 "
                            f"{var_audit.converted_missing_count} 条特殊缺失编码显式置空"
                            f"（原编码已保留于 `{var_rule.target_var}__raw_missing`）。"
                        ),
                        affected_rows=var_audit.converted_missing_count,
                        details={
                            "wave": wave_cfg.wave,
                            "target_var": var_rule.target_var,
                            "breakdown": var_audit.converted_missing_breakdown,
                        },
                    )
                )

        wave_panel = pd.DataFrame(out_cols, index=raw_df.index)
        wave_frames.append(wave_panel)
        wave_summaries.append(
            WaveSampleSummary(
                wave=wave_cfg.wave,
                file_path=str(file_path),
                file_format=detected_fmt,
                sha256=sha256,
                input_rows=wave_rows,
                output_rows=int(len(wave_panel)),
                unique_entities=unique_entities,
            )
        )

    panel_df = pd.concat(wave_frames, ignore_index=True)
    total_output_rows = int(len(panel_df))
    dropped_rows = total_input_rows - total_output_rows  # 严格审计模式下恒为 0

    all_entities: set[str] = set().union(*wave_entity_sets) if wave_entity_sets else set()
    balanced_entities_set: set[str] = (
        set.intersection(*wave_entity_sets) if wave_entity_sets else set()
    )

    # 运行 4 项确定性跨期异常探针
    target_vars = [v.target_var for v in spec.variables]
    var_types = {v.target_var: v.var_type for v in spec.variables}
    probe_alerts = run_cross_wave_probes(
        panel_df=panel_df,
        variables=target_vars,
        wave_col=spec.wave_col,
        var_types=var_types,
    )

    for alert in probe_alerts:
        audit_events.append(
            AuditEvent(
                event_id=alert.alert_id,
                module="survey_harmonizer",
                action=f"probe_{alert.probe_type.value}",
                severity=_probe_severity_to_audit(alert.severity),
                message=alert.message,
                affected_rows=total_output_rows,
                details={
                    "variable": alert.variable,
                    "wave_pair": alert.wave_pair,
                    "probe_type": alert.probe_type.value,
                    "severity": alert.severity.value,
                    "metric_name": alert.metric_name,
                    "metric_value": alert.metric_value,
                    "recommendation": alert.recommendation,
                },
            )
        )

    # 汇总基础审计报告（触发底层 dropped_rows == 0 严格不变量校验）
    core_audit_report = AuditReport(
        run_id=actual_run_id,
        module="survey_harmonizer",
        input_artifacts=input_artifacts,
        output_artifacts=[],
        total_input_rows=total_input_rows,
        total_output_rows=total_output_rows,
        unmatched_rows=0,
        dropped_rows=dropped_rows,
        strict_audit_mode=True,
        events=audit_events,
    )

    critical_count = sum(1 for a in probe_alerts if a.severity == ProbeSeverity.CRITICAL)
    warn_count = sum(1 for a in probe_alerts if a.severity == ProbeSeverity.WARN)
    info_count = sum(1 for a in probe_alerts if a.severity == ProbeSeverity.INFO)

    harmonization_audit = HarmonizationAudit(
        audit_report=core_audit_report,
        survey_name=spec.survey_name,
        waves_processed=[w.wave for w in spec.sorted_waves()],
        wave_summaries=wave_summaries,
        total_unique_entities=len(all_entities),
        balanced_entities=len(balanced_entities_set),
        variable_audits=variable_audits,
        core_variable_specs=spec.to_core_variable_specs(),
        probe_alerts=probe_alerts,
        critical_alert_count=critical_count,
        warn_alert_count=warn_count,
        info_alert_count=info_count,
    )

    # 构建结构化探针告警诊断表与变量清洗审计表
    probe_rows = [
        {
            "alert_id": a.alert_id,
            "severity": a.severity.value,
            "variable": a.variable,
            "probe_type": a.probe_type.value,
            "probe_name": a.probe_name,
            "wave_pair": a.wave_pair,
            "metric_name": a.metric_name,
            "metric_value": a.metric_value,
            "message": a.message,
            "recommendation": a.recommendation,
        }
        for a in probe_alerts
    ]
    probe_alerts_df = pd.DataFrame(
        probe_rows,
        columns=[
            "alert_id",
            "severity",
            "variable",
            "probe_type",
            "probe_name",
            "wave_pair",
            "metric_name",
            "metric_value",
            "message",
            "recommendation",
        ],
    )

    var_audit_rows = [
        {
            "target_var": va.target_var,
            "wave": va.wave,
            "raw_var": va.raw_var,
            "raw_var_label": va.raw_var_label or "",
            "total_rows": va.total_rows,
            "non_null_before": va.non_null_before,
            "non_null_after": va.non_null_after,
            "converted_missing_count": va.converted_missing_count,
            "applied_transforms": "; ".join(va.applied_transforms),
            "mean_before": va.mean_before,
            "mean_after": va.mean_after,
            "median_after": va.median_after,
        }
        for va in variable_audits
    ]
    variable_audit_df = pd.DataFrame(var_audit_rows)

    result = HarmonizationResult(
        panel_df=panel_df,
        probe_alerts_df=probe_alerts_df,
        variable_audit_df=variable_audit_df,
        audit=harmonization_audit,
    )

    if ledger is not None and run_id is not None:
        out_arts: list[DataArtifactRef] = []
        if output_file is not None and Path(output_file).exists():
            out_arts.append(
                DataArtifactRef.from_file(
                    artifact_id="survey_harmonized_panel",
                    file_path=output_file,
                    sha256=compute_file_sha256(output_file),
                    row_count=total_output_rows,
                )
            )

        # 保存带有解析后绝对路径的完整规范快照，确保独立 Python/Stata 脚本可零依赖复现
        resolved_spec_dict = spec.model_dump(mode="json")
        resolved_spec_dict["waves"] = [
            {
                "wave": w.wave,
                "path": str(spec.resolve_wave_path(w, base_dir=base_dir)),
                "id_col": w.id_col,
                "format": w.format,
            }
            for w in spec.sorted_waves()
        ]

        alerts = [
            {
                "alert_id": a.alert_id,
                "severity": a.severity.value,
                "variable": a.variable,
                "probe_type": a.probe_type.value,
                "probe_name": a.probe_name,
                "wave_pair": a.wave_pair,
                "metric_name": a.metric_name,
                "metric_value": a.metric_value,
                "message": a.message,
                "recommendation": a.recommendation,
                "affected_rows": total_output_rows,
            }
            for a in probe_alerts
        ]

        ledger.record_step(
            run_id=run_id,
            engine="survey_harmonizer",
            step_name=f"微观追踪调查跨波次语义对齐与探针诊断（{spec.survey_name}）",
            input_artifacts=input_artifacts,
            output_artifacts=out_arts,
            input_rows=total_input_rows,
            output_rows=total_output_rows,
            dropped_rows=dropped_rows,
            parameters={"spec": resolved_spec_dict},
            audit_metrics={
                "survey_name": spec.survey_name,
                "waves_processed": harmonization_audit.waves_processed,
                "total_unique_entities": harmonization_audit.total_unique_entities,
                "balanced_entities": harmonization_audit.balanced_entities,
                "critical_alert_count": critical_count,
                "warn_alert_count": warn_count,
                "info_alert_count": info_count,
                "variable_audits": [va.model_dump(mode="json") for va in variable_audits],
            },
            alerts_summary=alerts,
            parent_step_ids=list(parent_step_ids or []),
        )

    return result


def harmonize_from_yaml(
    yaml_path: str | Path,
    run_id: str | None = None,
    *,
    ledger: Any | None = None,
    output_file: str | Path | None = None,
    parent_step_ids: list[str] | None = None,
) -> HarmonizationResult:
    """直接由 YAML 规范文件路径加载并执行跨波次微观调查对齐与探针诊断。"""
    resolved_yaml = Path(yaml_path).expanduser().resolve()
    spec = load_harmonization_spec(resolved_yaml)
    return harmonize_survey(
        spec=spec,
        base_dir=resolved_yaml.parent,
        run_id=run_id,
        ledger=ledger,
        output_file=output_file,
        parent_step_ids=parent_step_ids,
    )
