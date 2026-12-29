"""ChinaEconOS 生产级 FastMCP 工具服务层（Phase 5）。

面向 AI Agent（Antigravity / Claude Code / Cursor 等）暴露 8 个原子化、防上下文爆炸的
中国实证经管数据治理工具，覆盖全部四大核心引擎：
- ``geo_lineage``：``trace_adcode_lineage``、``align_regional_panel``、``build_spatial_weights``
- ``entity_resolver``：``match_chinese_firms``
- ``survey_harmonizer``：``profile_micro_survey``、``harmonize_micro_survey``
- ``lineage_compiler``：``inspect_lineage_runs``、``compile_reproducible_package``

严格设计不变量：
1. **防上下文爆炸**：绝不将整张大表、完整空间方阵或全量匹配明细塞回 LLM 上下文，
   所有表数据写入磁盘文件，工具仅返回紧凑结构化 JSON 摘要、审计统计、关键告警、
   Top-K 样例与输出文件路径及 SHA-256 指纹；
2. **严格审计零丢弃**：所有转换遵循 ``dropped_rows == 0``，并支持自动写入 DuckDB 血缘账本；
3. **优雅错误处理**：捕获常见文件/参数/账本异常并返回结构化 ``MCPErrorResponse``，不抛出晦涩栈轨迹。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field

from chinaecon_os import __version__
from chinaecon_os.core.db import compute_file_sha256
from chinaecon_os.core.models import AuditSeverity, DataArtifactRef
from chinaecon_os.entity_resolver import EntityMatcher, FirmAliasGraph
from chinaecon_os.geo_lineage import (
    AdcodeLineageGraph,
    SplitPolicy,
    align_panel,
    build_spatial_weight_matrix,
)
from chinaecon_os.lineage_compiler import (
    LineageLedger,
    export_replication_bundle,
)
from chinaecon_os.survey_harmonizer import (
    ContaminationRisk,
    harmonize_from_yaml,
    load_harmonization_spec,
    profile_survey_file,
)

# 防上下文爆炸常量上限
MAX_SAMPLE_ROWS = 5
MAX_ALERTS_RETURNED = 20
MAX_PROFILE_VARIABLES = 50
MAX_VALUE_LABELS_PREVIEW = 8
MAX_VARIABLE_AUDITS = 30
MAX_LEDGER_LIMIT = 50


# ---------------------------------------------------------------------------
# Pydantic v2 响应契约模型（紧凑结构化 JSON 输出）
# ---------------------------------------------------------------------------


class MCPErrorResponse(BaseModel):
    """MCP 工具统一结构化错误响应，供 AI Agent 优雅自诊断与重试。"""

    model_config = ConfigDict(extra="forbid")

    ok: bool = Field(default=False, description="调用是否成功")
    tool: str = Field(..., description="触发异常的 MCP 工具名")
    error_type: str = Field(..., description="异常类型名称")
    message: str = Field(..., description="面向研究者与 Agent 的清晰中文错误说明")
    hint: str = Field(default="", description="可执行排查或参数修正建议")


class ToolDescriptor(BaseModel):
    """MCP 工具静态元数据描述（用于 CLI ``chinaecon mcp status`` 展示）。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., description="MCP 工具名称")
    engine: str = Field(..., description="所属核心引擎")
    summary: str = Field(..., description="工具核心能力简述")
    signature: str = Field(..., description="关键参数签名")


MCP_TOOL_CATALOG: tuple[ToolDescriptor, ...] = (
    ToolDescriptor(
        name="trace_adcode_lineage",
        engine="geo_lineage",
        summary="查询中国行政区划前后向演变血缘路径与一拆多权重",
        signature="(region, from_year, to_year, province=None)",
    ),
    ToolDescriptor(
        name="align_regional_panel",
        engine="geo_lineage",
        summary="执行跨期省市县面板区划对齐、输出 Crosswalk 与严格审计摘要",
        signature="(input_csv, region_col, year_col, target_year, value_cols, output_csv, split_policy='proportional', ledger_db=None)",
    ),
    ToolDescriptor(
        name="build_spatial_weights",
        engine="geo_lineage",
        summary="基于 Haversine 球面距离构建行标准化空间权重矩阵并导出 CSV/Stata",
        signature="(coords_csv, output_csv, method='inverse_distance', row_standardize=True)",
    ),
    ToolDescriptor(
        name="match_chinese_firms",
        engine="entity_resolver",
        summary="执行中文企业三阶实体消歧、总分公司硬隔离并导出灰区复核队列",
        signature="(left_csv, right_csv, left_col, right_col, output_dir, ledger_db=None)",
    ),
    ToolDescriptor(
        name="profile_micro_survey",
        engine="survey_harmonizer",
        summary="剖析 .dta/.csv 微观问卷变量标签、值标签与特殊缺失编码污染风险",
        signature="(file_path)",
    ),
    ToolDescriptor(
        name="harmonize_micro_survey",
        engine="survey_harmonizer",
        summary="按 YAML 规范执行跨期微观调查对齐与四大确定性异常探针诊断",
        signature="(spec_yaml_path, output_dir, ledger_db=None)",
    ),
    ToolDescriptor(
        name="inspect_lineage_runs",
        engine="lineage_compiler",
        summary="查询 DuckDB 不可变血缘账本历史运行记录与质量告警摘要",
        signature="(ledger_db, limit=10)",
    ),
    ToolDescriptor(
        name="compile_reproducible_package",
        engine="lineage_compiler",
        summary="一键编译导出独立 Stata .do、纯 Pandas .py 脚本与离线 HTML 审计报告",
        signature="(ledger_db, run_id, output_dir)",
    ),
)

REGISTERED_TOOL_NAMES: tuple[str, ...] = tuple(item.name for item in MCP_TOOL_CATALOG)


def _error_payload(tool: str, exc: Exception, hint: str = "") -> dict[str, Any]:
    """将异常封装为紧凑可序列化的 ``MCPErrorResponse`` 字典。"""
    return MCPErrorResponse(
        ok=False,
        tool=tool,
        error_type=type(exc).__name__,
        message=str(exc),
        hint=hint,
    ).model_dump(mode="json")


def _clean_record_for_json(record: dict[str, Any]) -> dict[str, Any]:
    """将 DataFrame 行字典中的 NaN/NA 转换为 JSON 安全的 None。"""
    cleaned: dict[str, Any] = {}
    for k, v in record.items():
        if v is None or pd.isna(v):
            cleaned[str(k)] = None
        elif isinstance(v, (bool, int, float, str)):
            cleaned[str(k)] = v
        else:
            cleaned[str(k)] = str(v)
    return cleaned


def _parse_value_cols(value_cols: list[str] | str | None) -> list[str]:
    """兼容列表或逗号分隔字符串形式的数值列名参数。"""
    if value_cols is None:
        return []
    if isinstance(value_cols, str):
        return [c.strip() for c in value_cols.split(",") if c.strip()]
    return [str(c).strip() for c in value_cols if str(c).strip()]


# ---------------------------------------------------------------------------
# 8 个原子化、防上下文爆炸 MCP 工具实现
# ---------------------------------------------------------------------------


def trace_adcode_lineage(
    region: str,
    from_year: int,
    to_year: int,
    province: str | None = None,
) -> dict[str, Any]:
    """查询中国行政区划前后向演变血缘路径（支持 6 位国标码或中文脏地名）。

    Args:
        region: 6 位行政区划代码或中文地名（如 ``"巢湖市"``、``"长安区"``、``"110104"``）。
        from_year: 源口径年份（例如 ``2005``）。
        to_year: 目标口径年份（例如 ``2020``）。
        province: 可选省份上下文（如 ``"陕西省"`` 或 ``"61"``），用于同名县区消歧。

    Returns:
        紧凑结构化 JSON 血缘路径摘要（含变迁步骤、基数类型与一拆多权重分布）。
    """
    try:
        if not region or not str(region).strip():
            raise ValueError("参数 region 不能为空，请提供 6 位行政区划代码或中文地名。")
        graph = AdcodeLineageGraph.from_seeds()
        res = graph.trace(
            code_or_name=str(region),
            source_year=int(from_year),
            target_year=int(to_year),
            province=province,
        )

        branches_summary: list[dict[str, Any]] = []
        for idx, b in enumerate(res.branches, start=1):
            steps_summary = [
                {
                    "effective_year": s.effective_year,
                    "change_type": s.change_type.value,
                    "direction": s.direction,
                    "from_code": s.from_code,
                    "from_name": s.from_name,
                    "to_code": s.to_code,
                    "to_name": s.to_name,
                    "weight": round(float(s.weight), 6),
                    "source_doc": s.source_doc,
                    "notes": s.notes,
                }
                for s in b.steps
            ]
            branches_summary.append(
                {
                    "branch_index": idx,
                    "target_code": b.target_code,
                    "target_name": b.target_name,
                    "cumulative_weight": round(float(b.cumulative_weight), 6),
                    "is_ambiguous_split": b.is_ambiguous_split,
                    "status": b.status.value,
                    "change_types": [ct.value for ct in b.change_types],
                    "step_count": len(steps_summary),
                    "steps": steps_summary,
                }
            )

        has_split = any(b.is_ambiguous_split for b in res.branches)
        total_weight = round(sum(b.cumulative_weight for b in res.branches), 6)

        return {
            "ok": True,
            "query": res.query,
            "from_year": res.source_year,
            "to_year": res.target_year,
            "direction": res.direction,
            "status": res.status.value,
            "cardinality": res.cardinality.value,
            "resolved_source_code": res.resolved_source_code,
            "resolved_source_name": res.resolved_source_name,
            "resolved_province": res.resolved_province,
            "disambiguation_note": res.disambiguation_note,
            "branch_count": len(branches_summary),
            "has_ambiguous_split": has_split,
            "total_weight": total_weight,
            "branches": branches_summary,
        }
    except Exception as exc:
        return _error_payload(
            "trace_adcode_lineage",
            exc,
            hint="请确认 region 为合法 6 位国标码或中文区划名，年份为 1980–2030 整数；同名区县请补充 province 参数。",
        )


def align_regional_panel(
    input_csv: str,
    region_col: str,
    year_col: str,
    target_year: int,
    value_cols: list[str] | str,
    output_csv: str,
    split_policy: str = "proportional",
    ledger_db: str | None = None,
    province_col: str | None = None,
) -> dict[str, Any]:
    """执行跨期中国行政区划面板对齐与严格审计，结果写入磁盘并返回紧凑摘要。

    绝不向 LLM 上下文返回完整对齐大表；所有对齐主表与 Crosswalk 映射表写入磁盘文件，
    若传入 ``ledger_db`` 则同步写入 DuckDB 不可变血缘账本并返回 ``run_id``。
    """
    try:
        in_path = Path(input_csv).expanduser().resolve()
        if not in_path.exists():
            raise FileNotFoundError(f"输入面板 CSV 不存在: {in_path}")

        policy = SplitPolicy(split_policy)
        parsed_val_cols = _parse_value_cols(value_cols)
        df = pd.read_csv(in_path, dtype={region_col: str})

        result = align_panel(
            df=df,
            region_col=region_col,
            year_col=year_col,
            target_year=int(target_year),
            value_cols=parsed_val_cols,
            split_policy=policy,
            province_col=province_col,
        )

        out_path = Path(output_csv).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cw_path = out_path.with_name(f"{out_path.stem}_crosswalk.csv")

        result.aligned_df.to_csv(out_path, index=False, encoding="utf-8-sig")
        result.crosswalk_df.to_csv(cw_path, index=False, encoding="utf-8-sig")

        in_sha = compute_file_sha256(in_path)
        out_sha = compute_file_sha256(out_path)
        cw_sha = compute_file_sha256(cw_path)

        run_id: str | None = None
        resolved_ledger: str | None = None
        if ledger_db is not None and str(ledger_db).strip():
            ledger = LineageLedger(ledger_db)
            resolved_ledger = str(ledger.db_path)
            run_id = ledger.start_run(
                pipeline_name=f"MCP 区域面板对齐（{target_year}基准口径）",
                description=f"通过 MCP align_regional_panel 对齐 {in_path.name} 至 {target_year} 年口径（策略={policy.value}）。",
            )
            audit = result.audit
            alerts = [
                {
                    "alert_id": evt.event_id,
                    "severity": evt.severity.value.upper(),
                    "action": evt.action,
                    "message": evt.message,
                    "affected_rows": evt.affected_rows,
                }
                for evt in audit.audit_report.events
                if evt.severity != AuditSeverity.INFO
            ]
            ledger.record_step(
                run_id=run_id,
                engine="geo_lineage",
                step_name=f"行政区划跨年面板对齐（{target_year}基准口径）",
                input_artifacts=[
                    DataArtifactRef.from_file(
                        artifact_id="geo_input_panel",
                        file_path=in_path,
                        sha256=in_sha,
                        row_count=audit.total_input_rows,
                    )
                ],
                output_artifacts=[
                    DataArtifactRef.from_file(
                        artifact_id="geo_aligned_panel",
                        file_path=out_path,
                        sha256=out_sha,
                        row_count=len(result.aligned_df),
                    ),
                    DataArtifactRef.from_file(
                        artifact_id="geo_crosswalk",
                        file_path=cw_path,
                        sha256=cw_sha,
                        row_count=len(result.crosswalk_df),
                    ),
                ],
                input_rows=audit.total_input_rows,
                output_rows=len(result.aligned_df),
                dropped_rows=0,
                parameters={
                    "region_col": region_col,
                    "year_col": year_col,
                    "target_year": int(target_year),
                    "value_cols": parsed_val_cols,
                    "split_policy": policy.value,
                    "province_col": province_col,
                    "aggregate": True,
                    "input_file": str(in_path),
                    "crosswalk_file": str(cw_path),
                },
                audit_metrics={
                    "target_year": int(target_year),
                    "split_policy": policy.value,
                    "matched_rows": audit.matched_rows,
                    "match_rate": audit.match_rate,
                    "changed_region_rows": audit.changed_region_rows,
                    "split_event_rows": audit.split_event_rows,
                    "excluded_split_rows": audit.excluded_split_rows,
                    "unmatched_rows": audit.unmatched_row_count,
                    "split_details": [
                        w.model_dump(mode="json") for w in audit.ambiguous_split_details[:15]
                    ],
                },
                alerts_summary=alerts,
            )
            ledger.finish_run(run_id, status="completed")

        audit = result.audit
        preview_rows = [
            _clean_record_for_json(r)
            for r in result.aligned_df.head(MAX_SAMPLE_ROWS).to_dict(orient="records")
        ]
        split_warnings = [
            w.model_dump(mode="json")
            for w in audit.ambiguous_split_details[:MAX_SAMPLE_ROWS]
        ]
        unmatched_samples = audit.unmatched_records[:MAX_SAMPLE_ROWS]

        return {
            "ok": True,
            "input_csv": str(in_path),
            "output_csv": str(out_path),
            "crosswalk_csv": str(cw_path),
            "input_sha256": in_sha,
            "output_sha256": out_sha,
            "crosswalk_sha256": cw_sha,
            "ledger_db": resolved_ledger,
            "run_id": run_id,
            "target_year": audit.target_year,
            "split_policy": audit.split_policy.value,
            "audit_summary": {
                "total_input_rows": audit.total_input_rows,
                "total_output_rows": len(result.aligned_df),
                "matched_rows": audit.matched_rows,
                "match_rate": audit.match_rate,
                "changed_region_rows": audit.changed_region_rows,
                "split_event_rows": audit.split_event_rows,
                "excluded_split_rows": audit.excluded_split_rows,
                "unmatched_row_count": audit.unmatched_row_count,
                "dropped_rows": audit.audit_report.dropped_rows,
            },
            "split_warnings_top_k": split_warnings,
            "split_warnings_total": len(audit.ambiguous_split_details),
            "unmatched_samples_top_k": unmatched_samples,
            "unmatched_total": len(audit.unmatched_records),
            "preview_rows_top_k": preview_rows,
            "preview_truncated": len(result.aligned_df) > MAX_SAMPLE_ROWS,
        }
    except Exception as exc:
        return _error_payload(
            "align_regional_panel",
            exc,
            hint="请检查 input_csv 路径、region_col/year_col/value_cols 列名是否存在，以及 split_policy 是否为 proportional/drop/flag。",
        )


def build_spatial_weights(
    coords_csv: str,
    output_csv: str,
    method: str = "inverse_distance",
    row_standardize: bool = True,
    id_col: str = "adcode",
    lat_col: str = "lat",
    lon_col: str = "lon",
    k: int = 5,
    bandwidth_km: float | None = None,
    power: float = 1.0,
    export_stata: bool = True,
) -> dict[str, Any]:
    """基于经纬度坐标表构建行标准化空间权重矩阵，并导出 CSV 与 Stata 兼容文件。

    绝不将完整的 N×N 权重矩阵返回给 LLM 上下文；仅返回输出路径、SHA-256、
    矩阵元数据（区域数、非零边数、孤立点、最大行和误差）与 Top-5 最强邻接边样例。
    """
    try:
        in_path = Path(coords_csv).expanduser().resolve()
        if not in_path.exists():
            raise FileNotFoundError(f"经纬度坐标 CSV 不存在: {in_path}")

        coords_df = pd.read_csv(in_path, dtype={id_col: str})
        res = build_spatial_weight_matrix(
            coords_df=coords_df,
            method=method,
            row_standardize=bool(row_standardize),
            id_col=id_col,
            lat_col=lat_col,
            lon_col=lon_col,
            k=int(k),
            bandwidth_km=bandwidth_km,
            power=float(power),
        )

        out_csv_path = res.to_csv(output_csv)
        csv_sha = compute_file_sha256(out_csv_path)

        stata_dta_path: str | None = None
        stata_dta_sha: str | None = None
        stata_spmat_path: str | None = None
        if export_stata:
            dta_file = res.to_stata(out_csv_path.with_suffix(".dta"), format_type="dta")
            spmat_file = res.to_stata(
                out_csv_path.with_name(f"{out_csv_path.stem}_spmat.txt"),
                format_type="spmat",
            )
            stata_dta_path = str(dta_file)
            stata_dta_sha = compute_file_sha256(dta_file)
            stata_spmat_path = str(spmat_file)

        top_edges_df = (
            res.edge_list_df.sort_values(by=["weight", "distance_km"], ascending=[False, True])
            .head(MAX_SAMPLE_ROWS)
        )
        top_edges = [_clean_record_for_json(r) for r in top_edges_df.to_dict(orient="records")]

        return {
            "ok": True,
            "coords_csv": str(in_path),
            "output_csv": str(out_csv_path),
            "output_csv_sha256": csv_sha,
            "stata_dta_path": stata_dta_path,
            "stata_dta_sha256": stata_dta_sha,
            "stata_spmat_path": stata_spmat_path,
            "metadata": res.metadata.model_dump(mode="json"),
            "top_edges_sample": top_edges,
            "edges_truncated": len(res.edge_list_df) > MAX_SAMPLE_ROWS,
        }
    except Exception as exc:
        return _error_payload(
            "build_spatial_weights",
            exc,
            hint="请确认 coords_csv 包含无缺失值的 id_col/lat_col/lon_col 列（默认 adcode/lat/lon），且 method 为 inverse_distance/knn/band。",
        )


def match_chinese_firms(
    left_csv: str,
    right_csv: str,
    left_col: str,
    right_col: str,
    output_dir: str,
    ledger_db: str | None = None,
    left_id_col: str | None = None,
    right_id_col: str | None = None,
    left_uscc_col: str | None = None,
    right_uscc_col: str | None = None,
    high_threshold: float = 0.82,
    low_threshold: float = 0.58,
) -> dict[str, Any]:
    """执行中文企业三阶实体消歧（总/分公司硬隔离 + 跨省同名惩罚）并导出灰区复核队列。

    完整结果写入 ``output_dir`` 下的 ``matches.csv``、``review_queue.csv`` 与
    ``audit_report.json``；仅返回紧凑三级审计统计、灰区 Top-K 样例与文件路径。
    """
    try:
        l_path = Path(left_csv).expanduser().resolve()
        r_path = Path(right_csv).expanduser().resolve()
        if not l_path.exists():
            raise FileNotFoundError(f"左表企业 CSV 不存在: {l_path}")
        if not r_path.exists():
            raise FileNotFoundError(f"右表企业 CSV 不存在: {r_path}")

        left_df = pd.read_csv(l_path, dtype=str)
        right_df = pd.read_csv(r_path, dtype=str)

        matcher = EntityMatcher(
            alias_graph=FirmAliasGraph.from_seeds(),
            high_threshold=float(high_threshold),
            low_threshold=float(low_threshold),
        )
        result = matcher.match_dataframes(
            left_df=left_df,
            right_df=right_df,
            left_col=left_col,
            right_col=right_col,
            left_id_col=left_id_col,
            right_id_col=right_id_col,
            left_uscc_col=left_uscc_col,
            right_uscc_col=right_uscc_col,
        )

        out_path = Path(output_dir).expanduser().resolve()
        out_path.mkdir(parents=True, exist_ok=True)
        matches_csv = out_path / "matches.csv"
        review_csv = out_path / "review_queue.csv"
        audit_json = out_path / "audit_report.json"

        result.matches_df.to_csv(matches_csv, index=False, encoding="utf-8-sig")
        result.review_queue_df.to_csv(review_csv, index=False, encoding="utf-8-sig")
        audit_json.write_text(result.audit.model_dump_json(indent=2), encoding="utf-8")

        l_sha = compute_file_sha256(l_path)
        r_sha = compute_file_sha256(r_path)
        m_sha = compute_file_sha256(matches_csv)
        rq_sha = compute_file_sha256(review_csv)

        run_id: str | None = None
        resolved_ledger: str | None = None
        audit = result.audit
        if ledger_db is not None and str(ledger_db).strip():
            ledger = LineageLedger(ledger_db)
            resolved_ledger = str(ledger.db_path)
            run_id = ledger.start_run(
                pipeline_name="MCP 中文企业三阶实体消歧",
                description=f"通过 MCP match_chinese_firms 匹配 {l_path.name} 与 {r_path.name}。",
            )
            alerts = [
                {
                    "alert_id": evt.event_id,
                    "severity": evt.severity.value.upper(),
                    "action": evt.action,
                    "message": evt.message,
                    "affected_rows": evt.affected_rows,
                }
                for evt in audit.audit_report.events
                if evt.severity != AuditSeverity.INFO
            ]
            match_rate = (
                round((audit.tier1_exact_count + audit.tier2_high_conf_count) / audit.total_left_records, 6)
                if audit.total_left_records > 0
                else 1.0
            )
            ledger.record_step(
                run_id=run_id,
                engine="entity_resolver",
                step_name="中文企业多源实体三阶消歧与分支硬隔离",
                input_artifacts=[
                    DataArtifactRef.from_file(
                        artifact_id="entity_left_table",
                        file_path=l_path,
                        sha256=l_sha,
                        row_count=audit.total_left_records,
                    ),
                    DataArtifactRef.from_file(
                        artifact_id="entity_right_table",
                        file_path=r_path,
                        sha256=r_sha,
                        row_count=audit.total_right_records,
                    ),
                ],
                output_artifacts=[
                    DataArtifactRef.from_file(
                        artifact_id="entity_matches",
                        file_path=matches_csv,
                        sha256=m_sha,
                        row_count=len(result.matches_df),
                    ),
                    DataArtifactRef.from_file(
                        artifact_id="entity_review_queue",
                        file_path=review_csv,
                        sha256=rq_sha,
                        row_count=len(result.review_queue_df),
                    ),
                ],
                input_rows=audit.total_left_records,
                output_rows=len(result.matches_df),
                dropped_rows=0,
                parameters={
                    "left_col": left_col,
                    "right_col": right_col,
                    "left_id_col": left_id_col,
                    "right_id_col": right_id_col,
                    "left_uscc_col": left_uscc_col,
                    "right_uscc_col": right_uscc_col,
                    "high_threshold": float(high_threshold),
                    "low_threshold": float(low_threshold),
                    "left_file": str(l_path),
                    "right_file": str(r_path),
                    "matches_file": str(matches_csv),
                    "review_queue_file": str(review_csv),
                },
                audit_metrics={
                    "total_left_records": audit.total_left_records,
                    "total_right_records": audit.total_right_records,
                    "tier1_exact_count": audit.tier1_exact_count,
                    "tier2_high_conf_count": audit.tier2_high_conf_count,
                    "tier3_review_count": audit.tier3_review_count,
                    "branch_isolation_count": audit.branch_isolation_count,
                    "cross_province_penalty_count": audit.cross_province_penalty_count,
                    "unmatched_rows": audit.unmatched_count,
                    "match_rate": match_rate,
                    "review_preview": [item.model_dump(mode="json") for item in result.review_items[:10]],
                },
                alerts_summary=alerts,
            )
            ledger.finish_run(run_id, status="completed")

        review_top_k = [item.model_dump(mode="json") for item in result.review_items[:MAX_SAMPLE_ROWS]]
        branch_rows = result.matches_df[result.matches_df["match_tier"] == "branch_isolated"].head(
            MAX_SAMPLE_ROWS
        )
        branch_samples = [_clean_record_for_json(r) for r in branch_rows.to_dict(orient="records")]
        sample_matches = [
            _clean_record_for_json(r)
            for r in result.matches_df.head(MAX_SAMPLE_ROWS).to_dict(orient="records")
        ]

        return {
            "ok": True,
            "output_dir": str(out_path),
            "matches_csv": str(matches_csv),
            "review_queue_csv": str(review_csv),
            "audit_json": str(audit_json),
            "matches_sha256": m_sha,
            "review_queue_sha256": rq_sha,
            "ledger_db": resolved_ledger,
            "run_id": run_id,
            "audit_summary": {
                "total_left_records": audit.total_left_records,
                "total_right_records": audit.total_right_records,
                "tier1_exact_count": audit.tier1_exact_count,
                "tier2_high_conf_count": audit.tier2_high_conf_count,
                "tier3_review_count": audit.tier3_review_count,
                "branch_isolation_count": audit.branch_isolation_count,
                "cross_province_penalty_count": audit.cross_province_penalty_count,
                "unmatched_count": audit.unmatched_count,
                "dropped_rows": audit.audit_report.dropped_rows,
                "match_status_breakdown": audit.match_status_breakdown,
            },
            "review_queue_top_k": review_top_k,
            "review_queue_truncated": len(result.review_items) > MAX_SAMPLE_ROWS,
            "branch_isolation_samples": branch_samples,
            "sample_matches_top_k": sample_matches,
            "matches_truncated": len(result.matches_df) > MAX_SAMPLE_ROWS,
        }
    except Exception as exc:
        return _error_payload(
            "match_chinese_firms",
            exc,
            hint="请检查 left_csv/right_csv 路径与 left_col/right_col 列名；若表含统一社会信用代码可传入 left_uscc_col/right_uscc_col。",
        )


def profile_micro_survey(file_path: str) -> dict[str, Any]:
    """剖析 ``.dta`` 或 ``.csv`` 微观问卷变量标签、值标签与特殊缺失编码污染风险。

    为防止数百列大型微观库（如 CFPS/CHFS）撑爆 LLM 上下文，高风险变量优先排列，
    单次最多返回 50 个变量的紧凑画像摘要并标注 ``variables_truncated``。
    """
    try:
        path = Path(file_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"微观调查数据文件不存在: {path}")

        profile = profile_survey_file(path)

        risk_rank = {
            ContaminationRisk.HIGH: 0,
            ContaminationRisk.MEDIUM: 1,
            ContaminationRisk.LOW: 2,
            ContaminationRisk.NONE: 3,
        }
        sorted_vars = sorted(
            profile.variables,
            key=lambda v: (risk_rank[v.contamination_risk], -len(v.suspected_missing_codes)),
        )

        compact_vars: list[dict[str, Any]] = []
        for v in sorted_vars[:MAX_PROFILE_VARIABLES]:
            val_label_items = list(v.value_labels.items())[:MAX_VALUE_LABELS_PREVIEW]
            compact_vars.append(
                {
                    "name": v.name,
                    "dtype": v.dtype,
                    "variable_label": v.variable_label,
                    "value_labels_preview": dict(val_label_items),
                    "value_labels_truncated": len(v.value_labels) > MAX_VALUE_LABELS_PREVIEW,
                    "non_null_count": v.non_null_count,
                    "null_rate": v.null_rate,
                    "unique_count": v.unique_count,
                    "is_numeric": v.is_numeric,
                    "min_val": v.min_val,
                    "median_val": v.median_val,
                    "mean_val": v.mean_val,
                    "max_val": v.max_val,
                    "contamination_risk": v.contamination_risk.value,
                    "contamination_note": v.contamination_note,
                    "suspected_missing_codes": [
                        {
                            "code": h.code,
                            "semantic_hint": h.semantic_hint,
                            "value_label": h.value_label,
                            "count": h.count,
                            "ratio": h.ratio,
                        }
                        for h in v.suspected_missing_codes[:6]
                    ],
                }
            )

        high_risk_vars = [
            v.name for v in profile.variables if v.contamination_risk == ContaminationRisk.HIGH
        ]
        medium_risk_vars = [
            v.name for v in profile.variables if v.contamination_risk == ContaminationRisk.MEDIUM
        ]

        return {
            "ok": True,
            "file_path": profile.file_path,
            "file_name": profile.file_name,
            "file_format": profile.file_format,
            "sha256": profile.sha256,
            "row_count": profile.row_count,
            "column_count": profile.column_count,
            "has_variable_labels": profile.has_variable_labels,
            "has_value_labels": profile.has_value_labels,
            "contaminated_variable_count": profile.contaminated_variable_count,
            "high_risk_variables": high_risk_vars,
            "medium_risk_variables": medium_risk_vars,
            "variables": compact_vars,
            "variables_truncated": len(profile.variables) > MAX_PROFILE_VARIABLES,
        }
    except Exception as exc:
        return _error_payload(
            "profile_micro_survey",
            exc,
            hint="请确认 file_path 指向有效的 .csv 或 Stata .dta 文件且可读。",
        )


def harmonize_micro_survey(
    spec_yaml_path: str,
    output_dir: str,
    ledger_db: str | None = None,
) -> dict[str, Any]:
    """按声明式 YAML 规范执行跨期微观调查对齐与四大确定性异常探针诊断。

    输出文件写入 ``output_dir``；若提供 ``ledger_db`` 则自动入账 DuckDB 血缘账本。
    仅返回紧凑审计摘要、全部探针分级告警（含可执行 YAML 修复建议）与输出路径。
    """
    try:
        spec_path = Path(spec_yaml_path).expanduser().resolve()
        if not spec_path.exists():
            raise FileNotFoundError(f"跨波次对齐 YAML 规范文件不存在: {spec_path}")

        result = harmonize_from_yaml(spec_path)

        out_path = Path(output_dir).expanduser().resolve()
        out_path.mkdir(parents=True, exist_ok=True)
        panel_csv = out_path / "harmonized_panel.csv"
        alerts_csv = out_path / "probe_alerts.csv"
        var_audit_csv = out_path / "variable_audit.csv"
        audit_json = out_path / "audit_report.json"

        result.panel_df.to_csv(panel_csv, index=False, encoding="utf-8-sig")
        result.probe_alerts_df.to_csv(alerts_csv, index=False, encoding="utf-8-sig")
        result.variable_audit_df.to_csv(var_audit_csv, index=False, encoding="utf-8-sig")

        panel_sha = compute_file_sha256(panel_csv)
        alerts_sha = compute_file_sha256(alerts_csv)
        result.audit.audit_report.output_artifacts = [
            DataArtifactRef.from_file(
                artifact_id="harmonized_panel_csv",
                file_path=panel_csv,
                sha256=panel_sha,
                row_count=len(result.panel_df),
            ),
            DataArtifactRef.from_file(
                artifact_id="probe_alerts_csv",
                file_path=alerts_csv,
                sha256=alerts_sha,
                row_count=len(result.probe_alerts_df),
            ),
        ]
        audit_json.write_text(result.audit.model_dump_json(indent=2), encoding="utf-8")

        run_id: str | None = None
        resolved_ledger: str | None = None
        audit = result.audit
        if ledger_db is not None and str(ledger_db).strip():
            spec_obj = load_harmonization_spec(spec_path)
            resolved_spec_dict = spec_obj.model_dump(mode="json")
            resolved_spec_dict["waves"] = [
                {
                    "wave": w.wave,
                    "path": str(spec_obj.resolve_wave_path(w, base_dir=spec_path.parent)),
                    "id_col": w.id_col,
                    "format": w.format,
                }
                for w in spec_obj.sorted_waves()
            ]
            alerts_for_ledger = [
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
                    "affected_rows": audit.audit_report.total_output_rows,
                }
                for a in audit.probe_alerts
            ]
            ledger = LineageLedger(ledger_db)
            resolved_ledger = str(ledger.db_path)
            run_id = ledger.start_run(
                pipeline_name=f"MCP 微观调查跨期对齐（{audit.survey_name}）",
                description=f"通过 MCP harmonize_micro_survey 执行 {spec_path.name} 对齐与四大异常探针诊断。",
            )
            ledger.record_step(
                run_id=run_id,
                engine="survey_harmonizer",
                step_name=f"微观追踪调查跨波次语义对齐与探针诊断（{audit.survey_name}）",
                input_artifacts=list(audit.audit_report.input_artifacts),
                output_artifacts=[
                    DataArtifactRef.from_file(
                        artifact_id="survey_harmonized_panel",
                        file_path=panel_csv,
                        sha256=panel_sha,
                        row_count=audit.audit_report.total_output_rows,
                    )
                ],
                input_rows=audit.audit_report.total_input_rows,
                output_rows=audit.audit_report.total_output_rows,
                dropped_rows=0,
                parameters={"spec": resolved_spec_dict},
                audit_metrics={
                    "survey_name": audit.survey_name,
                    "waves_processed": audit.waves_processed,
                    "total_unique_entities": audit.total_unique_entities,
                    "balanced_entities": audit.balanced_entities,
                    "critical_alert_count": audit.critical_alert_count,
                    "warn_alert_count": audit.warn_alert_count,
                    "info_alert_count": audit.info_alert_count,
                    "variable_audits": [va.model_dump(mode="json") for va in audit.variable_audits],
                },
                alerts_summary=alerts_for_ledger,
            )
            ledger.finish_run(run_id, status="completed")

        probe_alerts_out = [
            a.model_dump(mode="json") for a in audit.probe_alerts[:MAX_ALERTS_RETURNED]
        ]
        var_audits_out = [
            {
                "target_var": va.target_var,
                "wave": va.wave,
                "raw_var": va.raw_var,
                "non_null_before": va.non_null_before,
                "non_null_after": va.non_null_after,
                "converted_missing_count": va.converted_missing_count,
                "mean_after": va.mean_after,
                "median_after": va.median_after,
                "applied_transforms": va.applied_transforms,
            }
            for va in audit.variable_audits[:MAX_VARIABLE_AUDITS]
        ]

        return {
            "ok": True,
            "spec_yaml_path": str(spec_path),
            "output_dir": str(out_path),
            "harmonized_panel_csv": str(panel_csv),
            "harmonized_panel_sha256": panel_sha,
            "probe_alerts_csv": str(alerts_csv),
            "variable_audit_csv": str(var_audit_csv),
            "audit_json": str(audit_json),
            "ledger_db": resolved_ledger,
            "run_id": run_id,
            "survey_name": audit.survey_name,
            "waves_processed": audit.waves_processed,
            "audit_summary": {
                "total_input_rows": audit.audit_report.total_input_rows,
                "total_output_rows": audit.audit_report.total_output_rows,
                "dropped_rows": audit.audit_report.dropped_rows,
                "total_unique_entities": audit.total_unique_entities,
                "balanced_entities": audit.balanced_entities,
                "critical_alert_count": audit.critical_alert_count,
                "warn_alert_count": audit.warn_alert_count,
                "info_alert_count": audit.info_alert_count,
                "ready_for_modeling": audit.critical_alert_count == 0,
            },
            "probe_alerts": probe_alerts_out,
            "probe_alerts_truncated": len(audit.probe_alerts) > MAX_ALERTS_RETURNED,
            "variable_audit_summary": var_audits_out,
            "variable_audit_truncated": len(audit.variable_audits) > MAX_VARIABLE_AUDITS,
        }
    except Exception as exc:
        return _error_payload(
            "harmonize_micro_survey",
            exc,
            hint="请确认 spec_yaml_path 符合 HarmonizationSpec YAML 格式，且各波次数据文件相对/绝对路径均存在。",
        )


def inspect_lineage_runs(
    ledger_db: str,
    limit: int = 10,
) -> dict[str, Any]:
    """查询 DuckDB 不可变血缘账本中的历史运行记录与质量审计摘要。"""
    try:
        db_path = Path(ledger_db).expanduser().resolve()
        if not db_path.exists():
            raise FileNotFoundError(f"DuckDB 血缘账本文件不存在: {db_path}")

        clamped_limit = max(1, min(int(limit), MAX_LEDGER_LIMIT))
        ledger = LineageLedger(db_path)
        runs = ledger.list_runs(limit=clamped_limit)

        compact_runs: list[dict[str, Any]] = []
        for run in runs:
            compact_runs.append(
                {
                    "run_id": run.run_id,
                    "pipeline_name": run.pipeline_name,
                    "description": run.description,
                    "status": run.status,
                    "created_at": run.created_at.isoformat(),
                    "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                    "step_count": len(run.steps),
                    "engines": [s.engine for s in run.steps],
                    "total_input_rows": run.total_input_rows,
                    "total_output_rows": run.total_output_rows,
                    "total_dropped_rows": run.total_dropped_rows,
                    "critical_alerts": run.critical_alerts,
                    "warn_alerts": run.warn_alerts,
                    "steps": [
                        {
                            "step_order": s.step_order,
                            "step_id": s.step_id,
                            "engine": s.engine,
                            "step_name": s.step_name,
                            "input_rows": s.input_rows,
                            "output_rows": s.output_rows,
                            "dropped_rows": s.dropped_rows,
                            "alert_count": len(s.alerts_summary),
                        }
                        for s in run.steps
                    ],
                }
            )

        return {
            "ok": True,
            "ledger_db": str(db_path),
            "limit": clamped_limit,
            "total_returned": len(compact_runs),
            "runs": compact_runs,
        }
    except Exception as exc:
        return _error_payload(
            "inspect_lineage_runs",
            exc,
            hint="请确认 ledger_db 路径指向已初始化的 DuckDB 血缘账本文件。",
        )


def compile_reproducible_package(
    ledger_db: str,
    run_id: str,
    output_dir: str,
) -> dict[str, Any]:
    """从 DuckDB 血缘账本一键编译导出 Stata ``.do``、独立 Python 脚本与离线 HTML 审计报告。"""
    try:
        db_path = Path(ledger_db).expanduser().resolve()
        if not db_path.exists():
            raise FileNotFoundError(f"DuckDB 血缘账本文件不存在: {db_path}")

        ledger = LineageLedger(db_path)
        run = ledger.get_run(run_id)
        bundle = export_replication_bundle(run=run, output_dir=output_dir)
        manifest_sha = compute_file_sha256(bundle.manifest_json_path)

        return {
            "ok": True,
            "ledger_db": str(db_path),
            "run_id": run.run_id,
            "pipeline_name": run.pipeline_name,
            "output_dir": str(bundle.output_dir),
            "step_count": len(run.steps),
            "engines": [s.engine for s in run.steps],
            "total_dropped_rows": run.total_dropped_rows,
            "critical_alerts": run.critical_alerts,
            "warn_alerts": run.warn_alerts,
            "artifacts": {
                "stata_do_path": str(bundle.stata_do_path),
                "stata_do_sha256": bundle.stata_do_sha256,
                "python_py_path": str(bundle.python_py_path),
                "python_py_sha256": bundle.python_py_sha256,
                "html_report_path": str(bundle.html_report_path),
                "html_report_sha256": bundle.html_report_sha256,
                "manifest_json_path": str(bundle.manifest_json_path),
                "manifest_json_sha256": manifest_sha,
            },
        }
    except Exception as exc:
        return _error_payload(
            "compile_reproducible_package",
            exc,
            hint="请先调用 inspect_lineage_runs 确认有效的 run_id 与 ledger_db 路径。",
        )


# ---------------------------------------------------------------------------
# 已冻结入口：create_mcp_server() -> FastMCP 与 CLI 入口 main()
# ---------------------------------------------------------------------------


def create_mcp_server() -> FastMCP:
    """构建并返回注册全部 8 个生产级原子工具的 ChinaEconOS FastMCP 服务实例。"""
    server = FastMCP(
        name="ChinaEconOS",
        instructions=(
            f"ChinaEconOS v{__version__}：中国实证研究「时空与实体数据操作系统」MCP 服务。"
            "提供行政区划时空血缘对齐、中文企业三阶实体消歧、微观调查跨期对齐与确定性探针、"
            "以及 DuckDB 血缘账本与双语言复现包编译 8 个原子工具。"
            "严格原则：禁止静默丢弃数据（dropped_rows == 0）、绝不向对话上下文倾倒整张大表。"
        ),
    )

    for fn in (
        trace_adcode_lineage,
        align_regional_panel,
        build_spatial_weights,
        match_chinese_firms,
        profile_micro_survey,
        harmonize_micro_survey,
        inspect_lineage_runs,
        compile_reproducible_package,
    ):
        server.tool()(fn)

    return server


mcp = create_mcp_server()


def main() -> None:
    """运行 ChinaEconOS 本地 stdio FastMCP 服务器（控制台入口 ``chinaecon-mcp``）。"""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
