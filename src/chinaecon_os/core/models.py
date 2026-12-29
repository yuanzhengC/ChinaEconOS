"""ChinaEconOS 通用 Pydantic v2 数据契约定义。

本模块定义跨引擎共享的基础审计模型与四大核心引擎的冻结数据契约，
严格遵循“确定性优先、可审计、禁止静默丢弃数据”的工程准则。
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


def _utc_now() -> datetime:
    """返回带 UTC 时区信息的当前时间戳。"""
    return datetime.now(timezone.utc)


class AuditSeverity(str, Enum):
    """审计事件严重级别。"""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class MatchStatus(str, Enum):
    """区划映射与实体匹配结果状态。"""

    EXACT = "exact"
    DETERMINISTIC = "deterministic"
    PROBABILISTIC = "probabilistic"
    AMBIGUOUS = "ambiguous"
    UNMATCHED = "unmatched"


class DataArtifactRef(BaseModel):
    """可验证的数据制品引用（输入原始表或输出清洗表）。"""

    model_config = ConfigDict(extra="forbid")

    artifact_id: str = Field(..., min_length=1, description="制品唯一标识符")
    name: str = Field(..., min_length=1, description="制品人类可读名称")
    path: str = Field(..., min_length=1, description="制品路径或 URI")
    sha256: str = Field(
        ...,
        pattern=r"^[a-fA-F0-9]{64}$",
        description="64 位十六进制 SHA-256 文件指纹",
    )
    row_count: int | None = Field(
        default=None,
        ge=0,
        description="制品行数（如为结构化表格）",
    )
    schema_version: str = Field(default="0.1.0", description="数据契约版本号")
    created_at: datetime = Field(default_factory=_utc_now, description="登记时间（UTC）")

    @classmethod
    def from_file(
        cls,
        artifact_id: str,
        file_path: str | Path,
        sha256: str,
        row_count: int | None = None,
        name: str | None = None,
    ) -> DataArtifactRef:
        """由本地文件路径与预先计算的 SHA-256 构建制品引用。"""
        resolved = Path(file_path)
        return cls(
            artifact_id=artifact_id,
            name=name or resolved.name,
            path=str(resolved),
            sha256=sha256,
            row_count=row_count,
        )


class AuditEvent(BaseModel):
    """单条可追踪的清洗/映射/匹配审计事件。"""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(..., min_length=1, description="事件唯一 ID")
    module: str = Field(..., min_length=1, description="产生事件的模块名")
    action: str = Field(..., min_length=1, description="执行动作标识")
    severity: AuditSeverity = Field(default=AuditSeverity.INFO, description="事件严重级别")
    message: str = Field(..., min_length=1, description="面向研究者的中文审计说明")
    affected_rows: int = Field(default=0, ge=0, description="受影响的记录行数")
    details: dict[str, Any] = Field(default_factory=dict, description="结构化补充证据")
    timestamp: datetime = Field(default_factory=_utc_now, description="事件记录时间（UTC）")


class AuditReport(BaseModel):
    """模块级执行审计报告。

    核心不变量：严禁静默丢弃数据；若存在未匹配记录，必须显式计入
    ``unmatched_rows`` 或隔离表，而非从输出中无声消失。
    """

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(..., min_length=1, description="本次运行唯一 ID")
    module: str = Field(..., min_length=1, description="所属核心引擎名称")
    input_artifacts: list[DataArtifactRef] = Field(
        default_factory=list,
        description="输入数据制品清单",
    )
    output_artifacts: list[DataArtifactRef] = Field(
        default_factory=list,
        description="输出数据制品清单",
    )
    total_input_rows: int = Field(default=0, ge=0, description="输入总记录数")
    total_output_rows: int = Field(default=0, ge=0, description="输出总记录数")
    unmatched_rows: int = Field(default=0, ge=0, description="未匹配但显式保留/隔离的记录数")
    dropped_rows: int = Field(
        default=0,
        ge=0,
        description="被丢弃记录数；在严格审计模式下必须为 0",
    )
    strict_audit_mode: bool = Field(default=True, description="是否启用禁止静默丢弃校验")
    events: list[AuditEvent] = Field(default_factory=list, description="审计事件明细列表")
    created_at: datetime = Field(default_factory=_utc_now, description="报告生成时间（UTC）")

    @model_validator(mode="after")
    def _enforce_no_silent_drop(self) -> AuditReport:
        if self.strict_audit_mode and self.dropped_rows > 0:
            raise ValueError(
                f"违反严格审计原则：模块 {self.module!r} 报告了 {self.dropped_rows} 条被丢弃记录，"
                "请将未匹配记录显式保留并标记状态，禁止静默丢弃数据。"
            )
        return self


class GeoMappingRecord(BaseModel):
    """``geo_lineage`` 引擎输出契约：单条行政区划跨年谱系映射记录。"""

    model_config = ConfigDict(extra="forbid")

    source_code: str = Field(..., min_length=6, max_length=12, description="源行政区划代码")
    source_year: int = Field(..., ge=1949, le=2100, description="源口径年份")
    target_year: int = Field(..., ge=1949, le=2100, description="目标基准年份")
    target_code: str | None = Field(
        default=None,
        min_length=6,
        max_length=12,
        description="目标基准年份行政区划代码（未匹配时可为 None）",
    )
    weight: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="拆分或合并重分配权重（默认 1.0，拆分时权重之和应为 1.0）",
    )
    lineage_type: str = Field(
        default="unchanged",
        description="变更类型（unchanged/renamed/merged/split/reclassified/unmatched）",
    )
    status: MatchStatus = Field(default=MatchStatus.EXACT, description="匹配确定性状态")


class EntityMatchCandidate(BaseModel):
    """``entity_resolver`` 引擎输出契约：跨库微观实体对齐候选记录。"""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(..., min_length=1, description="源数据集实体主键")
    target_id: str | None = Field(default=None, description="目标数据集实体主键")
    match_rule: str = Field(..., min_length=1, description="命中的匹配规则标识")
    confidence: float = Field(..., ge=0.0, le=1.0, description="匹配置信度 [0, 1]")
    status: MatchStatus = Field(..., description="匹配状态（确定性/概率/歧义/未匹配）")
    evidence: dict[str, Any] = Field(
        default_factory=dict,
        description="可复核匹配证据（如统一社会信用代码、清洗后企业名、地址相似度）",
    )


class SurveyVariableSpec(BaseModel):
    """``survey_harmonizer`` 引擎契约：微观调查跨波次变量协调规范。"""

    model_config = ConfigDict(extra="forbid")

    survey_name: str = Field(..., min_length=1, description="调查项目名（如 CFPS/CHFS/CHARLS）")
    wave_year: int = Field(..., ge=1978, le=2100, description="调查波次年份")
    raw_var: str = Field(..., min_length=1, description="原始问卷变量名")
    harmonized_var: str = Field(..., min_length=1, description="标准化协调后变量名")
    unit: str | None = Field(default=None, description="标准化计量单位")
    transform_note: str = Field(default="", description="编码重映射或口径调整说明")


class LineageNode(BaseModel):
    """``lineage_compiler`` 引擎契约：数据血缘图节点。"""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(..., min_length=1, description="节点唯一 ID")
    node_type: str = Field(..., min_length=1, description="节点类型（dataset/transform/report）")
    label: str = Field(..., min_length=1, description="节点展示名称")
    artifact: DataArtifactRef | None = Field(default=None, description="关联的数据制品指纹")
    metadata: dict[str, Any] = Field(default_factory=dict, description="节点附加元数据")


class LineageEdge(BaseModel):
    """``lineage_compiler`` 引擎契约：数据血缘有向边。"""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(..., min_length=1, description="上游节点 ID")
    target_id: str = Field(..., min_length=1, description="下游节点 ID")
    relation: str = Field(..., min_length=1, description="边关系类型（derived_from/mapped_by 等）")


class ReproducibilityManifest(BaseModel):
    """``lineage_compiler`` 引擎输出契约：学术复现包清单（Replication Manifest）。"""

    model_config = ConfigDict(extra="forbid")

    manifest_version: str = Field(default="0.1.0", description="复现清单格式版本")
    project_name: str = Field(default="ChinaEconOS", description="项目名称")
    run_id: str = Field(..., min_length=1, description="编译批次唯一 ID")
    nodes: list[LineageNode] = Field(default_factory=list, description="血缘节点集合")
    edges: list[LineageEdge] = Field(default_factory=list, description="血缘关系边集合")
    audit_reports: list[AuditReport] = Field(default_factory=list, description="关联审计报告列表")
    created_at: datetime = Field(default_factory=_utc_now, description="清单生成时间（UTC）")
