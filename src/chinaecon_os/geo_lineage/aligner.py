"""面板数据跨年行政区划对齐与严格审计模块（``align_panel``）。

遵循“确定性优先、全链路可审计、禁止静默丢弃数据”原则：
- 自动生成逐行可追溯 Crosswalk 映射表；
- 支持三种显式一拆多策略（``proportional`` / ``drop`` / ``flag``）；
- 所有未匹配记录与显式剔除的一拆多记录均完整写入审计报告与明细表，绝不静默消失。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence
from uuid import uuid4

import pandas as pd

from chinaecon_os.core.db import compute_file_sha256
from chinaecon_os.core.models import (
    AuditEvent,
    AuditReport,
    AuditSeverity,
    DataArtifactRef,
    MatchStatus,
)
from chinaecon_os.geo_lineage.graph import AdcodeLineageGraph
from chinaecon_os.geo_lineage.models import (
    CardinalityType,
    PanelAlignmentAudit,
    SplitPolicy,
    SplitWarningRecord,
)


@dataclass(slots=True)
class PanelAlignmentResult:
    """``align_panel`` 返回的完整对齐产物集合。"""

    aligned_df: pd.DataFrame
    crosswalk_df: pd.DataFrame
    unmatched_df: pd.DataFrame
    excluded_split_df: pd.DataFrame
    audit: PanelAlignmentAudit


def align_panel(
    df: pd.DataFrame,
    region_col: str,
    year_col: str,
    target_year: int,
    value_cols: Sequence[str] | None = None,
    split_policy: SplitPolicy | str = SplitPolicy.PROPORTIONAL,
    *,
    province_col: str | None = None,
    graph: AdcodeLineageGraph | None = None,
    aggregate: bool = True,
    run_id: str | None = None,
    ledger: Any | None = None,
    input_file: str | Path | None = None,
    output_file: str | Path | None = None,
    crosswalk_file: str | Path | None = None,
    parent_step_ids: Sequence[str] | None = None,
) -> PanelAlignmentResult:
    """将跨年面板数据统一对齐至 ``target_year`` 行政区划基准口径。

    Args:
        df: 原始面板 DataFrame。
        region_col: 行政区划列名（可为 6 位国标码或含噪声的中文地名）。
        year_col: 观测年份列名。
        target_year: 目标统一基准口径年份。
        value_cols: 需要随合并求和或随一拆多按权重分摊的数值列名列表。
        split_policy: 一拆多（1-to-N）处理策略：
            - ``"proportional"``：按权重比例分摊 ``value_cols`` 并保持总量守恒；
            - ``"drop"``：显式剔除出对齐主表，并完整入账至 ``excluded_split_df`` 与审计告警；
            - ``"flag"``：保留原记录且不改写数值，显式标记 ``ambiguous_split=True``。
        province_col: 可选省份上下文列名，用于同名县区消歧。
        graph: 可选外部注入的 ``AdcodeLineageGraph`` 实例；默认加载内置种子库。
        aggregate: 若为 True，对归入同一 ``(target_adcode, year)`` 的合法匹配观测（如多合一合并）
            按 ``value_cols`` 求和汇总。
        run_id: 可选审计批次 ID。

    Returns:
        包含 ``aligned_df``、``crosswalk_df``、``unmatched_df``、``excluded_split_df``
        与 ``PanelAlignmentAudit`` 的结果对象。
    """
    policy = SplitPolicy(split_policy) if isinstance(split_policy, str) else split_policy
    val_cols = list(value_cols) if value_cols is not None else []

    required_cols = [region_col, year_col, *val_cols]
    if province_col is not None:
        required_cols.append(province_col)
    missing_cols = [col for col in required_cols if col not in df.columns]
    if missing_cols:
        raise ValueError(f"输入面板缺少必要列: {missing_cols}")

    lineage_graph = graph if graph is not None else AdcodeLineageGraph.from_seeds()
    batch_id = run_id or f"geo_align_{uuid4().hex[:10]}"

    crosswalk_rows: list[dict[str, Any]] = []
    matched_records: list[dict[str, Any]] = []
    flagged_split_records: list[dict[str, Any]] = []
    unmatched_preserved_records: list[dict[str, Any]] = []
    excluded_split_records: list[dict[str, Any]] = []

    split_warnings: list[SplitWarningRecord] = []
    unmatched_audit_records: list[dict[str, Any]] = []

    total_input_rows = len(df)
    matched_input_rows = 0
    changed_region_rows = 0
    split_event_rows = 0

    for row_idx, (_, row) in enumerate(df.iterrows()):
        raw_region = row[region_col]
        raw_year = row[year_col]
        raw_province = row[province_col] if province_col is not None else None

        if pd.isna(raw_region) or pd.isna(raw_year):
            reason = "区划或年份字段为空值（NaN）"
            unmatched_audit_records.append(
                {
                    "source_row_index": row_idx,
                    "source_region": None if pd.isna(raw_region) else str(raw_region),
                    "year": None if pd.isna(raw_year) else int(raw_year),
                    "status": MatchStatus.UNMATCHED.value,
                    "reason": reason,
                }
            )
            crosswalk_rows.append(
                {
                    "source_row_index": row_idx,
                    "source_region": None if pd.isna(raw_region) else str(raw_region),
                    "source_adcode": None,
                    "source_name": None,
                    "year": None if pd.isna(raw_year) else int(raw_year),
                    "target_adcode": None,
                    "target_name": None,
                    "weight": 0.0,
                    "cardinality": CardinalityType.UNMATCHED.value,
                    "change_types": "unmatched",
                    "match_status": MatchStatus.UNMATCHED.value,
                    "ambiguous_split": False,
                    "note": reason,
                }
            )
            preserved = {
                "target_adcode": None,
                "target_name": None,
                year_col: None if pd.isna(raw_year) else int(raw_year),
                **{col: row[col] for col in val_cols},
                "source_region": None if pd.isna(raw_region) else str(raw_region),
                "match_status": MatchStatus.UNMATCHED.value,
                "ambiguous_split": False,
                "merged_source_count": 1,
            }
            unmatched_preserved_records.append(preserved)
            continue

        year_int = int(raw_year)
        prov_arg = None if (raw_province is None or pd.isna(raw_province)) else str(raw_province)
        trace_res = lineage_graph.trace(
            code_or_name=str(raw_region),
            source_year=year_int,
            target_year=target_year,
            province=prov_arg,
        )

        # 情况 1：无法解析或脏地名多义未消歧 —— 严禁静默丢弃
        if not trace_res.branches or trace_res.cardinality == CardinalityType.UNMATCHED:
            unmatched_audit_records.append(
                {
                    "source_row_index": row_idx,
                    "source_region": str(raw_region),
                    "year": year_int,
                    "status": trace_res.status.value,
                    "reason": trace_res.disambiguation_note,
                }
            )
            crosswalk_rows.append(
                {
                    "source_row_index": row_idx,
                    "source_region": str(raw_region),
                    "source_adcode": trace_res.resolved_source_code,
                    "source_name": trace_res.resolved_source_name,
                    "year": year_int,
                    "target_adcode": None,
                    "target_name": None,
                    "weight": 0.0,
                    "cardinality": CardinalityType.UNMATCHED.value,
                    "change_types": "unmatched",
                    "match_status": trace_res.status.value,
                    "ambiguous_split": False,
                    "note": trace_res.disambiguation_note,
                }
            )
            unmatched_preserved_records.append(
                {
                    "target_adcode": None,
                    "target_name": None,
                    year_col: year_int,
                    **{col: row[col] for col in val_cols},
                    "source_region": str(raw_region),
                    "match_status": trace_res.status.value,
                    "ambiguous_split": False,
                    "merged_source_count": 1,
                }
            )
            continue

        matched_input_rows += 1
        has_change = any(len(b.steps) > 0 for b in trace_res.branches)
        if has_change:
            changed_region_rows += 1

        is_split = trace_res.cardinality == CardinalityType.ONE_TO_MANY or any(
            b.is_ambiguous_split for b in trace_res.branches
        )

        # 情况 2：涉及一拆多（1-to-N）
        if is_split:
            split_event_rows += 1
            assert trace_res.resolved_source_code is not None
            assert trace_res.resolved_source_name is not None

            target_codes = [b.target_code for b in trace_res.branches]
            target_names = [b.target_name for b in trace_res.branches]
            weights = [b.cumulative_weight for b in trace_res.branches]

            policy_note = {
                SplitPolicy.PROPORTIONAL: "按拆分权重比例分摊数值列，保持总量守恒",
                SplitPolicy.DROP: "按 split_policy='drop' 显式隔离剔除出对齐主表（已入账审计明细）",
                SplitPolicy.FLAG: "按 split_policy='flag' 保留原记录与原始数值并标注 ambiguous_split",
            }[policy]

            split_warnings.append(
                SplitWarningRecord(
                    source_row_index=row_idx,
                    source_region=str(raw_region),
                    source_adcode=trace_res.resolved_source_code,
                    source_name=trace_res.resolved_source_name,
                    year=year_int,
                    target_codes=target_codes,
                    target_names=target_names,
                    weights=weights,
                    policy_applied=policy,
                    note=policy_note,
                )
            )

            for branch in trace_res.branches:
                ct_str = "->".join(ct.value for ct in branch.change_types)
                crosswalk_rows.append(
                    {
                        "source_row_index": row_idx,
                        "source_region": str(raw_region),
                        "source_adcode": trace_res.resolved_source_code,
                        "source_name": trace_res.resolved_source_name,
                        "year": year_int,
                        "target_adcode": branch.target_code,
                        "target_name": branch.target_name,
                        "weight": branch.cumulative_weight,
                        "cardinality": CardinalityType.ONE_TO_MANY.value,
                        "change_types": ct_str,
                        "match_status": (
                            "excluded_split_drop"
                            if policy == SplitPolicy.DROP
                            else MatchStatus.AMBIGUOUS.value
                        ),
                        "ambiguous_split": True,
                        "note": policy_note,
                    }
                )

            if policy == SplitPolicy.PROPORTIONAL:
                for branch in trace_res.branches:
                    scaled_values = {
                        col: (
                            row[col] * branch.cumulative_weight
                            if pd.notna(row[col])
                            else row[col]
                        )
                        for col in val_cols
                    }
                    matched_records.append(
                        {
                            "target_adcode": branch.target_code,
                            "target_name": branch.target_name,
                            year_col: year_int,
                            **scaled_values,
                            "source_region": str(raw_region),
                            "match_status": MatchStatus.AMBIGUOUS.value,
                            "ambiguous_split": True,
                            "merged_source_count": 1,
                        }
                    )
            elif policy == SplitPolicy.FLAG:
                flagged_split_records.append(
                    {
                        "target_adcode": trace_res.resolved_source_code,
                        "target_name": trace_res.resolved_source_name,
                        year_col: year_int,
                        **{col: row[col] for col in val_cols},
                        "source_region": str(raw_region),
                        "match_status": MatchStatus.AMBIGUOUS.value,
                        "ambiguous_split": True,
                        "merged_source_count": 1,
                    }
                )
            else:  # SplitPolicy.DROP（显式隔离入账）
                excluded_split_records.append(
                    {
                        "source_row_index": row_idx,
                        "source_region": str(raw_region),
                        "source_adcode": trace_res.resolved_source_code,
                        "source_name": trace_res.resolved_source_name,
                        year_col: year_int,
                        **{col: row[col] for col in val_cols},
                        "target_candidates": ";".join(target_codes),
                        "reason": "explicit_split_policy_drop",
                    }
                )
            continue

        # 情况 3：确定性 1-to-1 或 N-to-1 映射
        branch = trace_res.branches[0]
        ct_str = "->".join(ct.value for ct in branch.change_types)
        crosswalk_rows.append(
            {
                "source_row_index": row_idx,
                "source_region": str(raw_region),
                "source_adcode": trace_res.resolved_source_code,
                "source_name": trace_res.resolved_source_name,
                "year": year_int,
                "target_adcode": branch.target_code,
                "target_name": branch.target_name,
                "weight": branch.cumulative_weight,
                "cardinality": trace_res.cardinality.value,
                "change_types": ct_str,
                "match_status": branch.status.value,
                "ambiguous_split": False,
                "note": trace_res.disambiguation_note,
            }
        )
        matched_records.append(
            {
                "target_adcode": branch.target_code,
                "target_name": branch.target_name,
                year_col: year_int,
                **{col: row[col] for col in val_cols},
                "source_region": str(raw_region),
                "match_status": branch.status.value,
                "ambiguous_split": False,
                "merged_source_count": 1,
            }
        )

    # 组装对齐后的主面板表
    base_columns = [
        "target_adcode",
        "target_name",
        year_col,
        *val_cols,
        "match_status",
        "ambiguous_split",
        "merged_source_count",
    ]
    matched_df = pd.DataFrame(matched_records)
    if not matched_df.empty and aggregate:
        agg_spec: dict[str, Any] = {col: "sum" for col in val_cols}
        agg_spec["ambiguous_split"] = "any"
        agg_spec["merged_source_count"] = "sum"
        agg_spec["match_status"] = lambda s: (
            MatchStatus.AMBIGUOUS.value
            if MatchStatus.AMBIGUOUS.value in set(s)
            else (
                MatchStatus.DETERMINISTIC.value
                if MatchStatus.DETERMINISTIC.value in set(s)
                else MatchStatus.EXACT.value
            )
        )
        matched_df = (
            matched_df.groupby(["target_adcode", "target_name", year_col], as_index=False)
            .agg(agg_spec)
            .sort_values(["target_adcode", year_col])
            .reset_index(drop=True)
        )
    elif not matched_df.empty:
        matched_df = matched_df[base_columns]
    else:
        matched_df = pd.DataFrame(columns=base_columns)

    extra_frames: list[pd.DataFrame] = [matched_df]
    if flagged_split_records:
        extra_frames.append(pd.DataFrame(flagged_split_records)[base_columns])
    if unmatched_preserved_records:
        # 保留 source_region 便于定位未匹配原值
        unmatched_in_aligned = pd.DataFrame(unmatched_preserved_records)
        unmatched_in_aligned["target_name"] = unmatched_in_aligned["source_region"]
        extra_frames.append(unmatched_in_aligned[base_columns])

    non_empty_frames = [f for f in extra_frames if not f.empty]
    aligned_df = (
        pd.concat(non_empty_frames, ignore_index=True)
        if non_empty_frames
        else pd.DataFrame(columns=base_columns)
    )

    crosswalk_df = pd.DataFrame(crosswalk_rows)
    unmatched_df = pd.DataFrame(unmatched_audit_records)
    excluded_split_df = pd.DataFrame(excluded_split_records)

    # 构造严格审计事件与底层冻结 AuditReport
    events: list[AuditEvent] = [
        AuditEvent(
            event_id=f"{batch_id}_summary",
            module="geo_lineage",
            action="align_panel_completed",
            severity=AuditSeverity.INFO,
            message=(
                f"完成面板区划对齐（基准年={target_year}，一拆多策略={policy.value}）："
                f"输入 {total_input_rows} 行，成功匹配 {matched_input_rows} 行，"
                f"涉及历史区划变迁 {changed_region_rows} 行。"
            ),
            affected_rows=total_input_rows,
            details={
                "target_year": target_year,
                "split_policy": policy.value,
                "changed_region_rows": changed_region_rows,
            },
        )
    ]

    if split_warnings:
        events.append(
            AuditEvent(
                event_id=f"{batch_id}_splits",
                module="geo_lineage",
                action=f"split_policy_{policy.value}",
                severity=AuditSeverity.WARNING,
                message=(
                    f"检测到 {len(split_warnings)} 条记录涉及一拆多（1-to-N）行政区划拆分，"
                    f"已按策略 '{policy.value}' 显式处理并入账告警明细。"
                ),
                affected_rows=len(split_warnings),
                details={
                    "split_rows": [w.source_row_index for w in split_warnings],
                    "excluded_split_rows": len(excluded_split_records),
                },
            )
        )

    if unmatched_audit_records:
        events.append(
            AuditEvent(
                event_id=f"{batch_id}_unmatched",
                module="geo_lineage",
                action="unmatched_preserved",
                severity=AuditSeverity.WARNING,
                message=(
                    f"存在 {len(unmatched_audit_records)} 条未匹配或存在同名歧义的记录，"
                    "已完整保留至 unmatched_df 与对齐输出（禁止静默丢弃）。"
                ),
                affected_rows=len(unmatched_audit_records),
                details={
                    "unmatched_rows": [r["source_row_index"] for r in unmatched_audit_records],
                },
            )
        )

    audit_report = AuditReport(
        run_id=batch_id,
        module="geo_lineage",
        total_input_rows=total_input_rows,
        total_output_rows=len(aligned_df),
        unmatched_rows=len(unmatched_audit_records) + len(excluded_split_records),
        dropped_rows=0,
        strict_audit_mode=True,
        events=events,
    )

    match_rate = (matched_input_rows / total_input_rows) if total_input_rows > 0 else 1.0
    panel_audit = PanelAlignmentAudit(
        audit_report=audit_report,
        target_year=target_year,
        split_policy=policy,
        total_input_rows=total_input_rows,
        matched_rows=matched_input_rows,
        match_rate=round(match_rate, 6),
        changed_region_rows=changed_region_rows,
        split_event_rows=split_event_rows,
        excluded_split_rows=len(excluded_split_records),
        unmatched_row_count=len(unmatched_audit_records),
        ambiguous_split_details=split_warnings,
        unmatched_records=unmatched_audit_records,
    )

    result = PanelAlignmentResult(
        aligned_df=aligned_df,
        crosswalk_df=crosswalk_df,
        unmatched_df=unmatched_df,
        excluded_split_df=excluded_split_df,
        audit=panel_audit,
    )

    if ledger is not None and run_id is not None:
        in_arts: list[DataArtifactRef] = []
        out_arts: list[DataArtifactRef] = []
        if input_file is not None and Path(input_file).exists():
            in_arts.append(
                DataArtifactRef.from_file(
                    artifact_id="geo_input_panel",
                    file_path=input_file,
                    sha256=compute_file_sha256(input_file),
                    row_count=total_input_rows,
                )
            )
        if output_file is not None and Path(output_file).exists():
            out_arts.append(
                DataArtifactRef.from_file(
                    artifact_id="geo_aligned_panel",
                    file_path=output_file,
                    sha256=compute_file_sha256(output_file),
                    row_count=len(aligned_df),
                )
            )
        if crosswalk_file is not None and Path(crosswalk_file).exists():
            out_arts.append(
                DataArtifactRef.from_file(
                    artifact_id="geo_crosswalk",
                    file_path=crosswalk_file,
                    sha256=compute_file_sha256(crosswalk_file),
                    row_count=len(crosswalk_df),
                )
            )

        alerts = [
            {
                "alert_id": evt.event_id,
                "severity": evt.severity.value.upper(),
                "action": evt.action,
                "message": evt.message,
                "affected_rows": evt.affected_rows,
            }
            for evt in events
            if evt.severity != AuditSeverity.INFO
        ]
        ledger.record_step(
            run_id=run_id,
            engine="geo_lineage",
            step_name=f"行政区划跨年面板对齐（{target_year}基准口径）",
            input_artifacts=in_arts,
            output_artifacts=out_arts,
            input_rows=total_input_rows,
            output_rows=len(aligned_df),
            dropped_rows=0,
            parameters={
                "region_col": region_col,
                "year_col": year_col,
                "target_year": target_year,
                "value_cols": val_cols,
                "split_policy": policy.value,
                "province_col": province_col,
                "aggregate": aggregate,
                "input_file": str(Path(input_file).resolve()) if input_file else None,
                "crosswalk_file": str(Path(crosswalk_file).resolve()) if crosswalk_file else None,
            },
            audit_metrics={
                "target_year": target_year,
                "split_policy": policy.value,
                "matched_rows": matched_input_rows,
                "match_rate": round(match_rate, 6),
                "changed_region_rows": changed_region_rows,
                "split_event_rows": split_event_rows,
                "excluded_split_rows": len(excluded_split_records),
                "unmatched_rows": len(unmatched_audit_records),
                "split_details": [w.model_dump(mode="json") for w in split_warnings[:15]],
            },
            alerts_summary=alerts,
            parent_step_ids=list(parent_step_ids or ()),
        )

    return result
