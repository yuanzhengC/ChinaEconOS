"""不可变数据血缘账本模块（``ledger.py`` · DuckDB 持久化）。

基于 ``DuckDBManager`` 实现追加写入式（Append-Only）数据血缘账本，记录：
- 每次流水线运行（``run_id``、创建时间、完成时间、流水线名称与聚合审计状态）；
- 每个处理步骤的 DAG 拓扑关系（``parent_step_ids``）、所属引擎（``geo_lineage`` /
  ``entity_resolver`` / ``survey_harmonizer``）、输入/输出数据制品 SHA-256 指纹、
  输入/输出行数、严格不变量 ``dropped_rows == 0``、完整参数快照 JSON、引擎审计指标与告警摘要；
- 一键导出已冻结核心契约 ``ReproducibilityManifest``（含 ``LineageNode`` / ``LineageEdge`` / ``AuditReport``）。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Sequence
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from chinaecon_os.core.config import get_settings
from chinaecon_os.core.db import DuckDBManager
from chinaecon_os.core.models import (
    AuditEvent,
    AuditReport,
    AuditSeverity,
    DataArtifactRef,
    LineageEdge,
    LineageNode,
    ReproducibilityManifest,
)


def _utc_now() -> datetime:
    """返回带 UTC 时区信息的当前时间戳。"""
    return datetime.now(timezone.utc)


EngineType = Literal["geo_lineage", "entity_resolver", "survey_harmonizer", "custom"]
RunStatus = Literal["running", "completed", "failed"]


class StepRecord(BaseModel):
    """单条不可变血缘步骤记录契约。"""

    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(..., min_length=1, description="步骤唯一 ID")
    run_id: str = Field(..., min_length=1, description="所属运行批次 ID")
    step_order: int = Field(..., ge=1, description="步骤在流水线中的顺序编号（从 1 开始）")
    step_name: str = Field(..., min_length=1, description="面向研究者的步骤中文名称")
    engine: EngineType = Field(..., description="执行该步骤的核心引擎名称")
    parent_step_ids: list[str] = Field(
        default_factory=list,
        description="上游依赖步骤 ID 列表（用于构建血缘 DAG）",
    )
    input_artifacts: list[DataArtifactRef] = Field(
        default_factory=list,
        description="输入数据制品及 SHA-256 指纹清单",
    )
    output_artifacts: list[DataArtifactRef] = Field(
        default_factory=list,
        description="输出数据制品及 SHA-256 指纹清单",
    )
    input_rows: int = Field(default=0, ge=0, description="输入总行数")
    output_rows: int = Field(default=0, ge=0, description="输出总行数")
    dropped_rows: int = Field(
        default=0,
        ge=0,
        description="静默丢弃行数；严格审计模式下恒为 0",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="该步骤的完整参数快照（用于透明脚本编译复现）",
    )
    audit_metrics: dict[str, Any] = Field(
        default_factory=dict,
        description="引擎产出的关键质量与匹配审计指标",
    )
    alerts_summary: list[dict[str, Any]] = Field(
        default_factory=list,
        description="结构化告警与探针诊断摘要列表",
    )
    created_at: datetime = Field(default_factory=_utc_now, description="步骤入账时间（UTC）")

    @model_validator(mode="after")
    def _enforce_no_silent_drop(self) -> StepRecord:
        if self.dropped_rows > 0:
            raise ValueError(
                f"违反严格血缘审计不变量：步骤 {self.step_id!r} ({self.engine}) "
                f"报告了 dropped_rows={self.dropped_rows}，禁止静默丢弃数据。"
            )
        return self


class RunRecord(BaseModel):
    """一次完整数据处理流水线的不可变血缘运行记录。"""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(..., min_length=1, description="运行唯一 ID")
    pipeline_name: str = Field(..., min_length=1, description="流水线名称")
    description: str = Field(default="", description="流水线业务与研究背景说明")
    status: RunStatus = Field(default="running", description="运行状态（running/completed/failed）")
    created_at: datetime = Field(default_factory=_utc_now, description="启动时间（UTC）")
    finished_at: datetime | None = Field(default=None, description="完成时间（UTC）")
    total_input_rows: int = Field(default=0, ge=0, description="各步骤输入行数累计")
    total_output_rows: int = Field(default=0, ge=0, description="各步骤输出行数累计")
    total_dropped_rows: int = Field(default=0, ge=0, description="全链路静默丢弃行数（应恒为 0）")
    critical_alerts: int = Field(default=0, ge=0, description="CRITICAL / ERROR 级别告警总数")
    warn_alerts: int = Field(default=0, ge=0, description="WARN / WARNING 级别告警总数")
    steps: list[StepRecord] = Field(default_factory=list, description="按执行顺序排列的步骤明细列表")

    def to_manifest(self) -> ReproducibilityManifest:
        """将血缘运行记录转换为已冻结核心契约 ``ReproducibilityManifest``。"""
        nodes: list[LineageNode] = []
        edges: list[LineageEdge] = []
        audit_reports: list[AuditReport] = []
        seen_node_ids: set[str] = set()

        for step in self.steps:
            step_node_id = f"step:{step.step_id}"
            if step_node_id not in seen_node_ids:
                nodes.append(
                    LineageNode(
                        node_id=step_node_id,
                        node_type="transform",
                        label=f"{step.engine} · {step.step_name}",
                        artifact=None,
                        metadata={
                            "engine": step.engine,
                            "step_order": step.step_order,
                            "input_rows": step.input_rows,
                            "output_rows": step.output_rows,
                            "dropped_rows": step.dropped_rows,
                        },
                    )
                )
                seen_node_ids.add(step_node_id)

            for parent_id in step.parent_step_ids:
                edges.append(
                    LineageEdge(
                        source_id=f"step:{parent_id}",
                        target_id=step_node_id,
                        relation="precedes",
                    )
                )

            for art in step.input_artifacts:
                art_node_id = f"artifact:{art.sha256[:12]}:{art.name}"
                if art_node_id not in seen_node_ids:
                    nodes.append(
                        LineageNode(
                            node_id=art_node_id,
                            node_type="dataset",
                            label=art.name,
                            artifact=art,
                            metadata={"role": "input", "artifact_id": art.artifact_id},
                        )
                    )
                    seen_node_ids.add(art_node_id)
                edges.append(
                    LineageEdge(
                        source_id=art_node_id,
                        target_id=step_node_id,
                        relation="input_to",
                    )
                )

            for art in step.output_artifacts:
                art_node_id = f"artifact:{art.sha256[:12]}:{art.name}"
                if art_node_id not in seen_node_ids:
                    nodes.append(
                        LineageNode(
                            node_id=art_node_id,
                            node_type="dataset",
                            label=art.name,
                            artifact=art,
                            metadata={"role": "output", "artifact_id": art.artifact_id},
                        )
                    )
                    seen_node_ids.add(art_node_id)
                edges.append(
                    LineageEdge(
                        source_id=step_node_id,
                        target_id=art_node_id,
                        relation="produced",
                    )
                )

            events: list[AuditEvent] = []
            for idx, alert in enumerate(step.alerts_summary, start=1):
                sev_raw = str(alert.get("severity", "INFO")).upper()
                if sev_raw in ("CRITICAL", "ERROR"):
                    sev = AuditSeverity.ERROR
                elif sev_raw in ("WARN", "WARNING"):
                    sev = AuditSeverity.WARNING
                else:
                    sev = AuditSeverity.INFO
                events.append(
                    AuditEvent(
                        event_id=str(alert.get("alert_id") or f"{step.step_id}_evt_{idx}"),
                        module=step.engine,
                        action=str(alert.get("probe_type") or alert.get("action") or "audit_notice"),
                        severity=sev,
                        message=str(alert.get("message") or alert.get("title") or "审计记录"),
                        affected_rows=int(alert.get("affected_rows", 0)),
                        details={
                            k: v
                            for k, v in alert.items()
                            if k not in ("alert_id", "severity", "message", "affected_rows")
                        },
                    )
                )

            audit_reports.append(
                AuditReport(
                    run_id=step.step_id,
                    module=step.engine,
                    input_artifacts=step.input_artifacts,
                    output_artifacts=step.output_artifacts,
                    total_input_rows=step.input_rows,
                    total_output_rows=step.output_rows,
                    unmatched_rows=int(step.audit_metrics.get("unmatched_rows", 0)),
                    dropped_rows=step.dropped_rows,
                    strict_audit_mode=True,
                    events=events,
                )
            )

        return ReproducibilityManifest(
            run_id=self.run_id,
            nodes=nodes,
            edges=edges,
            audit_reports=audit_reports,
            created_at=self.created_at,
        )


def default_ledger_db_path() -> Path:
    """返回默认 DuckDB 血缘账本持久化路径（``<data_dir>/lineage_ledger.duckdb``）。"""
    settings = get_settings()
    if settings.db_path is not None:
        return settings.db_path
    assert settings.data_dir is not None
    return settings.data_dir / "lineage_ledger.duckdb"


def _count_alerts(alerts_summary: Sequence[dict[str, Any]]) -> tuple[int, int]:
    """统计告警列表中的 (CRITICAL/ERROR 数, WARN/WARNING 数)。"""
    crit = 0
    warn = 0
    for item in alerts_summary:
        sev = str(item.get("severity", "")).upper()
        if sev in ("CRITICAL", "ERROR"):
            crit += 1
        elif sev in ("WARN", "WARNING"):
            warn += 1
    return crit, warn


class LineageLedger:
    """基于 DuckDB 的不可变数据血缘账本管理器。

    设计要点：
    - 持久化文件模式下按次打开/关闭连接，避免 Windows 文件锁冲突；
    - 内存模式（``":memory:"``）复用单连接，适合快速隔离单元测试；
    - 所有步骤均为追加写入（Append-Only），禁止覆盖已有 ``step_id``。
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        if db_path is None:
            self.db_path: str | Path = default_ledger_db_path()
        elif str(db_path) == ":memory:":
            self.db_path = ":memory:"
        else:
            self.db_path = Path(db_path).expanduser().resolve()

        self._is_memory = str(self.db_path) == ":memory:"
        self._mem_db: DuckDBManager | None = (
            DuckDBManager(":memory:") if self._is_memory else None
        )
        self._init_schema()

    def _run_with_db(self, fn: Any) -> Any:
        """在受控 DuckDB 连接上下文中执行数据库读写操作。"""
        if self._is_memory:
            assert self._mem_db is not None
            self._mem_db.connect()
            return fn(self._mem_db)
        with DuckDBManager(self.db_path) as db:
            return fn(db)

    def _init_schema(self) -> None:
        """初始化血缘运行表与步骤表（幂等建表）。"""

        def _create(db: DuckDBManager) -> None:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS lineage_runs (
                    run_id VARCHAR PRIMARY KEY,
                    pipeline_name VARCHAR NOT NULL,
                    description VARCHAR NOT NULL,
                    status VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL,
                    finished_at VARCHAR,
                    total_input_rows BIGINT NOT NULL,
                    total_output_rows BIGINT NOT NULL,
                    total_dropped_rows BIGINT NOT NULL,
                    critical_alerts BIGINT NOT NULL,
                    warn_alerts BIGINT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS lineage_steps (
                    step_id VARCHAR PRIMARY KEY,
                    run_id VARCHAR NOT NULL,
                    step_order INTEGER NOT NULL,
                    step_name VARCHAR NOT NULL,
                    engine VARCHAR NOT NULL,
                    parent_step_ids_json VARCHAR NOT NULL,
                    input_artifacts_json VARCHAR NOT NULL,
                    output_artifacts_json VARCHAR NOT NULL,
                    input_rows BIGINT NOT NULL,
                    output_rows BIGINT NOT NULL,
                    dropped_rows BIGINT NOT NULL,
                    parameters_json VARCHAR NOT NULL,
                    audit_metrics_json VARCHAR NOT NULL,
                    alerts_summary_json VARCHAR NOT NULL,
                    created_at VARCHAR NOT NULL
                )
                """
            )

        self._run_with_db(_create)

    def close(self) -> None:
        """关闭内存模式下的 DuckDB 连接（文件模式自动按次关闭）。"""
        if self._mem_db is not None:
            self._mem_db.close()

    def __enter__(self) -> LineageLedger:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    def start_run(
        self,
        pipeline_name: str,
        description: str = "",
        run_id: str | None = None,
    ) -> str:
        """开启一次新的血缘流水线运行记录并返回 ``run_id``。"""
        actual_run_id = run_id or f"run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
        now_iso = _utc_now().isoformat()

        def _insert(db: DuckDBManager) -> None:
            exists = db.fetchall(
                "SELECT COUNT(*) FROM lineage_runs WHERE run_id = ?",
                [actual_run_id],
            )[0][0]
            if exists > 0:
                raise ValueError(f"血缘运行 ID 已存在（账本不可覆写）: {actual_run_id!r}")
            db.execute(
                """
                INSERT INTO lineage_runs (
                    run_id, pipeline_name, description, status, created_at, finished_at,
                    total_input_rows, total_output_rows, total_dropped_rows,
                    critical_alerts, warn_alerts
                ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0)
                """,
                [actual_run_id, pipeline_name, description, "running", now_iso, None],
            )

        self._run_with_db(_insert)
        return actual_run_id

    def record_step(
        self,
        run_id: str,
        *,
        engine: EngineType,
        step_name: str,
        input_artifacts: Sequence[DataArtifactRef] = (),
        output_artifacts: Sequence[DataArtifactRef] = (),
        input_rows: int = 0,
        output_rows: int = 0,
        dropped_rows: int = 0,
        parameters: dict[str, Any] | None = None,
        audit_metrics: dict[str, Any] | None = None,
        alerts_summary: Sequence[dict[str, Any]] = (),
        parent_step_ids: Sequence[str] = (),
        step_id: str | None = None,
    ) -> StepRecord:
        """向指定运行批次不可变追加一条引擎执行步骤记录，并实时刷新运行汇总计数。"""
        actual_step_id = step_id or f"{engine}_{uuid4().hex[:8]}"

        def _append(db: DuckDBManager) -> StepRecord:
            run_exists = db.fetchall(
                "SELECT COUNT(*) FROM lineage_runs WHERE run_id = ?",
                [run_id],
            )[0][0]
            if run_exists == 0:
                raise KeyError(f"未找到血缘运行记录 run_id={run_id!r}，请先调用 start_run()。")

            step_exists = db.fetchall(
                "SELECT COUNT(*) FROM lineage_steps WHERE step_id = ?",
                [actual_step_id],
            )[0][0]
            if step_exists > 0:
                raise ValueError(f"步骤 ID 已存在（账本不可覆写）: {actual_step_id!r}")

            max_order_row = db.fetchall(
                "SELECT COALESCE(MAX(step_order), 0) FROM lineage_steps WHERE run_id = ?",
                [run_id],
            )
            next_order = int(max_order_row[0][0]) + 1

            record = StepRecord(
                step_id=actual_step_id,
                run_id=run_id,
                step_order=next_order,
                step_name=step_name,
                engine=engine,
                parent_step_ids=list(parent_step_ids),
                input_artifacts=list(input_artifacts),
                output_artifacts=list(output_artifacts),
                input_rows=input_rows,
                output_rows=output_rows,
                dropped_rows=dropped_rows,
                parameters=dict(parameters or {}),
                audit_metrics=dict(audit_metrics or {}),
                alerts_summary=list(alerts_summary),
            )

            db.execute(
                """
                INSERT INTO lineage_steps (
                    step_id, run_id, step_order, step_name, engine,
                    parent_step_ids_json, input_artifacts_json, output_artifacts_json,
                    input_rows, output_rows, dropped_rows,
                    parameters_json, audit_metrics_json, alerts_summary_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    record.step_id,
                    record.run_id,
                    record.step_order,
                    record.step_name,
                    record.engine,
                    json.dumps(record.parent_step_ids, ensure_ascii=False),
                    json.dumps(
                        [a.model_dump(mode="json") for a in record.input_artifacts],
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        [a.model_dump(mode="json") for a in record.output_artifacts],
                        ensure_ascii=False,
                    ),
                    record.input_rows,
                    record.output_rows,
                    record.dropped_rows,
                    json.dumps(record.parameters, ensure_ascii=False, default=str),
                    json.dumps(record.audit_metrics, ensure_ascii=False, default=str),
                    json.dumps(record.alerts_summary, ensure_ascii=False, default=str),
                    record.created_at.isoformat(),
                ],
            )

            crit_inc, warn_inc = _count_alerts(record.alerts_summary)
            db.execute(
                """
                UPDATE lineage_runs
                SET total_input_rows = total_input_rows + ?,
                    total_output_rows = total_output_rows + ?,
                    total_dropped_rows = total_dropped_rows + ?,
                    critical_alerts = critical_alerts + ?,
                    warn_alerts = warn_alerts + ?
                WHERE run_id = ?
                """,
                [
                    record.input_rows,
                    record.output_rows,
                    record.dropped_rows,
                    crit_inc,
                    warn_inc,
                    run_id,
                ],
            )
            return record

        return self._run_with_db(_append)

    def finish_run(
        self,
        run_id: str,
        status: Literal["completed", "failed"] = "completed",
    ) -> RunRecord:
        """封账结束指定运行批次并返回包含全部步骤的 ``RunRecord``。"""
        finished_iso = _utc_now().isoformat()

        def _finish(db: DuckDBManager) -> None:
            exists = db.fetchall(
                "SELECT COUNT(*) FROM lineage_runs WHERE run_id = ?",
                [run_id],
            )[0][0]
            if exists == 0:
                raise KeyError(f"未找到血缘运行记录 run_id={run_id!r}。")
            db.execute(
                "UPDATE lineage_runs SET status = ?, finished_at = ? WHERE run_id = ?",
                [status, finished_iso, run_id],
            )

        self._run_with_db(_finish)
        return self.get_run(run_id)

    def _hydrate_steps(self, db: DuckDBManager, run_id: str) -> list[StepRecord]:
        """从 DuckDB 还原指定运行的全部有序步骤记录。"""
        rows = db.fetchall(
            """
            SELECT step_id, run_id, step_order, step_name, engine,
                   parent_step_ids_json, input_artifacts_json, output_artifacts_json,
                   input_rows, output_rows, dropped_rows,
                   parameters_json, audit_metrics_json, alerts_summary_json, created_at
            FROM lineage_steps
            WHERE run_id = ?
            ORDER BY step_order ASC
            """,
            [run_id],
        )
        steps: list[StepRecord] = []
        for r in rows:
            steps.append(
                StepRecord(
                    step_id=str(r[0]),
                    run_id=str(r[1]),
                    step_order=int(r[2]),
                    step_name=str(r[3]),
                    engine=r[4],
                    parent_step_ids=json.loads(r[5]),
                    input_artifacts=[DataArtifactRef.model_validate(a) for a in json.loads(r[6])],
                    output_artifacts=[DataArtifactRef.model_validate(a) for a in json.loads(r[7])],
                    input_rows=int(r[8]),
                    output_rows=int(r[9]),
                    dropped_rows=int(r[10]),
                    parameters=json.loads(r[11]),
                    audit_metrics=json.loads(r[12]),
                    alerts_summary=json.loads(r[13]),
                    created_at=datetime.fromisoformat(str(r[14])),
                )
            )
        return steps

    def get_run(self, run_id: str) -> RunRecord:
        """按 ``run_id`` 查询完整血缘运行记录及其全部 DAG 步骤。"""

        def _query(db: DuckDBManager) -> RunRecord:
            rows = db.fetchall(
                """
                SELECT run_id, pipeline_name, description, status, created_at, finished_at,
                       total_input_rows, total_output_rows, total_dropped_rows,
                       critical_alerts, warn_alerts
                FROM lineage_runs
                WHERE run_id = ?
                """,
                [run_id],
            )
            if not rows:
                raise KeyError(f"未找到血缘运行记录 run_id={run_id!r}。")
            r = rows[0]
            steps = self._hydrate_steps(db, run_id)
            return RunRecord(
                run_id=str(r[0]),
                pipeline_name=str(r[1]),
                description=str(r[2]),
                status=r[3],
                created_at=datetime.fromisoformat(str(r[4])),
                finished_at=datetime.fromisoformat(str(r[5])) if r[5] else None,
                total_input_rows=int(r[6]),
                total_output_rows=int(r[7]),
                total_dropped_rows=int(r[8]),
                critical_alerts=int(r[9]),
                warn_alerts=int(r[10]),
                steps=steps,
            )

        return self._run_with_db(_query)

    def list_runs(self, limit: int = 10) -> list[RunRecord]:
        """按创建时间倒序查询历史血缘运行记录。"""

        def _query(db: DuckDBManager) -> list[RunRecord]:
            rows = db.fetchall(
                """
                SELECT run_id, pipeline_name, description, status, created_at, finished_at,
                       total_input_rows, total_output_rows, total_dropped_rows,
                       critical_alerts, warn_alerts
                FROM lineage_runs
                ORDER BY created_at DESC
                LIMIT ?
                """,
                [limit],
            )
            runs: list[RunRecord] = []
            for r in rows:
                rid = str(r[0])
                steps = self._hydrate_steps(db, rid)
                runs.append(
                    RunRecord(
                        run_id=rid,
                        pipeline_name=str(r[1]),
                        description=str(r[2]),
                        status=r[3],
                        created_at=datetime.fromisoformat(str(r[4])),
                        finished_at=datetime.fromisoformat(str(r[5])) if r[5] else None,
                        total_input_rows=int(r[6]),
                        total_output_rows=int(r[7]),
                        total_dropped_rows=int(r[8]),
                        critical_alerts=int(r[9]),
                        warn_alerts=int(r[10]),
                        steps=steps,
                    )
                )
            return runs

        return self._run_with_db(_query)
