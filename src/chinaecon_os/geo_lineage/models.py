"""``geo_lineage`` 引擎领域数据契约（Pydantic v2）。

所有模型严格向后兼容 ``chinaecon_os.core.models`` 中已冻结的
``GeoMappingRecord``、``AuditReport``、``AuditEvent`` 与 ``MatchStatus``。
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from chinaecon_os.core.models import AuditReport, GeoMappingRecord, MatchStatus


class ChangeType(str, Enum):
    """中国行政区划历史变迁核心类型。"""

    RENAME = "RENAME"          # 更名（如襄樊市→襄阳市）
    UPGRADE = "UPGRADE"        # 撤县设区/撤县设市/撤地设市（如长安县→长安区）
    MERGE = "MERGE"            # 多合一合并（如宣武区→西城区）
    SPLIT = "SPLIT"            # 一拆多拆分（如地级巢湖市→合肥/芜湖/马鞍山）
    REASSIGN = "REASSIGN"      # 跨地级市划转（如简阳市：资阳→成都）
    UNCHANGED = "UNCHANGED"    # 无区划变更（保持延续）


class SplitPolicy(str, Enum):
    """面板对齐时针对“一拆多（1-to-N）”观测值的处理策略。"""

    PROPORTIONAL = "proportional"  # 按拆分权重 weight 比例分摊数值列，保持总量守恒
    DROP = "drop"                  # 显式剔除出对齐主表，但完整记录至隔离审计明细（禁止静默丢弃）
    FLAG = "flag"                  # 保留原记录不改写数值，并显式标注 ambiguous_split 告警


class CardinalityType(str, Enum):
    """区划跨年映射基数类型。"""

    ONE_TO_ONE = "1-to-1"
    MANY_TO_ONE = "N-to-1"
    ONE_TO_MANY = "1-to-N"
    UNMATCHED = "unmatched"


class AdcodeCatalogEntry(BaseModel):
    """标准行政区划目录记录（对应 ``adcode_catalog.csv``）。"""

    model_config = ConfigDict(extra="forbid")

    adcode: str = Field(..., pattern=r"^\d{6}$", description="6 位 GB/T 2260 行政区划代码")
    name: str = Field(..., min_length=1, description="标准行政区划全称")
    short_name: str = Field(..., min_length=1, description="常用简称（用于脏地名消歧）")
    province_code: str = Field(..., pattern=r"^\d{2}$", description="2 位省级代码")
    province_name: str = Field(..., min_length=1, description="所属省级行政区名称")
    level: str = Field(..., description="行政层级（province/prefecture/county）")
    valid_from: int = Field(..., ge=1949, le=2100, description="该名称/代码生效起始年份")
    valid_to: int | None = Field(
        default=None,
        ge=1949,
        le=2100,
        description="失效或变更年份（为空表示现行有效）",
    )
    lat: float | None = Field(default=None, ge=-90.0, le=90.0, description="行政中心纬度")
    lon: float | None = Field(default=None, ge=-180.0, le=180.0, description="行政中心经度")
    notes: str = Field(default="", description="历史沿革备注")

    def is_active_in(self, year: int) -> bool:
        """判断当前目录条目在指定年份是否处于有效存续期。"""
        if year < self.valid_from:
            return False
        if self.valid_to is not None and year >= self.valid_to:
            return False
        return True


class AdcodeTransitionRule(BaseModel):
    """单条行政区划历史变迁规则（对应 ``adcode_transitions.csv``）。"""

    model_config = ConfigDict(extra="forbid")

    transition_id: str = Field(..., min_length=1, description="变迁规则唯一 ID")
    from_code: str = Field(..., pattern=r"^\d{6}$", description="变更前 6 位国标码")
    from_name: str = Field(..., min_length=1, description="变更前区划名称")
    to_code: str = Field(..., pattern=r"^\d{6}$", description="变更后 6 位国标码")
    to_name: str = Field(..., min_length=1, description="变更后区划名称")
    effective_year: int = Field(..., ge=1949, le=2100, description="批复生效年份")
    change_type: ChangeType = Field(..., description="变迁类型（RENAME/UPGRADE/MERGE/SPLIT/REASSIGN）")
    weight: float = Field(default=1.0, gt=0.0, le=1.0, description="重分配权重（SPLIT 时同组之和须为 1）")
    source_doc: str = Field(default="", description="国务院或民政部批复文号")
    notes: str = Field(default="", description="变迁说明")


class TraceStep(BaseModel):
    """血缘路径中的单跳变迁步骤。"""

    model_config = ConfigDict(extra="forbid")

    transition_id: str | None = Field(default=None, description="对应规则 ID（延续节点为 None）")
    effective_year: int = Field(..., ge=1949, le=2100, description="变迁生效年份")
    from_code: str = Field(..., pattern=r"^\d{6}$", description="本跳起点代码")
    from_name: str = Field(..., min_length=1, description="本跳起点名称")
    to_code: str = Field(..., pattern=r"^\d{6}$", description="本跳终点代码")
    to_name: str = Field(..., min_length=1, description="本跳终点名称")
    change_type: ChangeType = Field(..., description="本跳变迁类型")
    weight: float = Field(default=1.0, gt=0.0, le=1.0, description="本跳权重")
    direction: str = Field(default="forward", description="追踪方向（forward/backward）")
    source_doc: str = Field(default="", description="批复文号")
    notes: str = Field(default="", description="变迁说明")


class TraceBranch(BaseModel):
    """血缘追踪的一条终端分支结果。"""

    model_config = ConfigDict(extra="forbid")

    target_code: str = Field(..., pattern=r"^\d{6}$", description="目标年份行政区划代码")
    target_name: str = Field(..., min_length=1, description="目标年份行政区划名称")
    cumulative_weight: float = Field(default=1.0, gt=0.0, le=1.0, description="沿路径累乘权重")
    steps: list[TraceStep] = Field(default_factory=list, description="完整变迁步骤链")
    change_types: list[ChangeType] = Field(default_factory=list, description="路径涉及的变迁类型链")
    cardinality: CardinalityType = Field(default=CardinalityType.ONE_TO_ONE, description="分支映射基数")
    status: MatchStatus = Field(default=MatchStatus.EXACT, description="分支匹配确定性状态")
    is_ambiguous_split: bool = Field(default=False, description="是否涉及一拆多（1-to-N）拆分")


class LineageTraceResult(BaseModel):
    """完整行政区划时空血缘追踪结果。"""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, description="原始查询输入（国标码或地名）")
    resolved_source_code: str | None = Field(default=None, description="消歧解析后的源 6 位国标码")
    resolved_source_name: str | None = Field(default=None, description="消歧解析后的源标准区划名")
    resolved_province: str | None = Field(default=None, description="解析后的所属省级名称")
    source_year: int = Field(..., ge=1949, le=2100, description="源口径年份")
    target_year: int = Field(..., ge=1949, le=2100, description="目标口径年份")
    direction: str = Field(..., description="追踪方向（forward/backward/same_year）")
    cardinality: CardinalityType = Field(..., description="整体映射基数（1-to-1/N-to-1/1-to-N/unmatched）")
    status: MatchStatus = Field(..., description="整体匹配确定性状态")
    branches: list[TraceBranch] = Field(default_factory=list, description="全部终端血缘分支")
    geo_records: list[GeoMappingRecord] = Field(
        default_factory=list,
        description="兼容核心冻结契约的 GeoMappingRecord 列表",
    )
    disambiguation_note: str = Field(default="", description="脏地名消歧或未匹配/歧义说明")


class SplitWarningRecord(BaseModel):
    """面板对齐中的一拆多（1-to-N）显式告警明细。"""

    model_config = ConfigDict(extra="forbid")

    source_row_index: int = Field(..., ge=0, description="原始面板行号")
    source_region: str = Field(..., description="原始区划标识")
    source_adcode: str = Field(..., pattern=r"^\d{6}$", description="解析后的源国标码")
    source_name: str = Field(..., description="源区划名称")
    year: int = Field(..., description="观测年份")
    target_codes: list[str] = Field(default_factory=list, description="拆分后的目标国标码列表")
    target_names: list[str] = Field(default_factory=list, description="拆分后的目标名称列表")
    weights: list[float] = Field(default_factory=list, description="对应拆分权重列表")
    policy_applied: SplitPolicy = Field(..., description="实际执行的一拆多处理策略")
    note: str = Field(default="", description="审计处理说明")


class PanelAlignmentAudit(BaseModel):
    """面板对齐严格审计摘要（封装已冻结的 ``AuditReport``）。"""

    model_config = ConfigDict(extra="forbid")

    audit_report: AuditReport = Field(..., description="底层冻结 AuditReport 审计报告")
    target_year: int = Field(..., ge=1949, le=2100, description="对齐目标基准年份")
    split_policy: SplitPolicy = Field(..., description="采用的一拆多处理策略")
    total_input_rows: int = Field(..., ge=0, description="输入面板总行数")
    matched_rows: int = Field(..., ge=0, description="成功解析匹配的输入行数")
    match_rate: float = Field(..., ge=0.0, le=1.0, description="成功匹配率")
    changed_region_rows: int = Field(..., ge=0, description="涉及历史行政区划变迁的记录数")
    split_event_rows: int = Field(..., ge=0, description="涉及一拆多（1-to-N）的记录数")
    excluded_split_rows: int = Field(
        default=0,
        ge=0,
        description="在 split_policy='drop' 下显式隔离剔除的一拆多记录数（均已入账，非静默丢弃）",
    )
    unmatched_row_count: int = Field(..., ge=0, description="无法解析或存在未消歧多义性的输入记录数")
    ambiguous_split_details: list[SplitWarningRecord] = Field(
        default_factory=list,
        description="全部一拆多告警明细清单",
    )
    unmatched_records: list[dict[str, Any]] = Field(
        default_factory=list,
        description="全部未匹配/歧义记录明细清单（严禁静默丢弃）",
    )
