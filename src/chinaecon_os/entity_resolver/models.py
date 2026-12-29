"""``entity_resolver`` 引擎领域数据契约（Pydantic v2）。

所有模型严格向后兼容 ``chinaecon_os.core.models`` 中已冻结的
``EntityMatchCandidate``、``AuditReport``、``AuditEvent`` 与 ``MatchStatus``。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from chinaecon_os.core.models import AuditReport, MatchStatus


class MatchTier(str, Enum):
    """实体匹配三级置信度层级枚举。"""

    TIER1_USCC = "tier1_uscc"
    TIER1_EXACT = "tier1_exact"
    TIER1_ALIAS = "tier1_alias"
    TIER2_PROBABILISTIC = "tier2_probabilistic"
    TIER3_REVIEW = "tier3_review"
    TIER3_APPROVED = "tier3_approved"
    TIER3_REJECTED = "tier3_rejected"
    BRANCH_ISOLATED = "branch_isolated"
    UNMATCHED = "unmatched"


class NormalizedFirmName(BaseModel):
    """中文企业名称归一化与结构化拆解契约。"""

    model_config = ConfigDict(extra="forbid")

    raw_name: str = Field(..., description="原始未清洗企业名")
    normalized_name: str = Field(..., description="全角转半角、统一括号并去噪后的标准名")
    province_city: str | None = Field(default=None, description="识别出的行政区划前缀或括号内地域")
    province_code: str | None = Field(default=None, description="推断的 2 位省级代码（用于跨省冲突校验）")
    brand_core: str = Field(default="", description="剥离地域、行业与组织后缀后的核心字号")
    industry_desc: str = Field(default="", description="识别出的行业描述词")
    org_suffix: str = Field(default="", description="企业法定组织形式后缀（如股份有限公司/有限公司/研究所）")
    is_branch: bool = Field(default=False, description="是否为分支机构（分公司/支行/营业部/办事处/分厂/门店等）")
    branch_label: str | None = Field(default=None, description="提取出的分支机构标识片段")
    parent_normalized_name: str | None = Field(
        default=None,
        description="若为分支机构，剥离分支尾缀后的母公司归一化名（仅用于诊断，严禁自动混同）",
    )
    base_name_no_suffix: str = Field(default="", description="去除法定组织形式后缀后的主体名称")


class FirmAliasRecord(BaseModel):
    """企业曾用名、简称与 USCC 种子记录契约。"""

    model_config = ConfigDict(extra="forbid")

    canonical_id: str = Field(..., min_length=1, description="标准企业统一主键 ID")
    canonical_name: str = Field(..., min_length=1, description="现行法定标准全称")
    alias_name: str = Field(..., min_length=1, description="曾用名、证券简称或常见别名")
    alias_type: str = Field(default="short_name", description="别名类型（canonical/historical_name/short_name）")
    uscc: str | None = Field(
        default=None,
        pattern=r"^[0-9A-HJ-NPQRTUWXY]{18}$",
        description="18 位统一社会信用代码（USCC）",
    )
    stock_code: str | None = Field(default=None, description="证券代码（如 600690）")
    effective_year: int | None = Field(default=None, ge=1949, le=2100, description="名称变更或启用年份")
    province: str | None = Field(default=None, description="企业注册地所属省级行政区")
    notes: str = Field(default="", description="备注说明")


class ReviewQueueItem(BaseModel):
    """Tier 3 灰区复核队列单条记录契约（对应 ``review_queue.csv``）。"""

    model_config = ConfigDict(extra="forbid")

    review_id: str = Field(..., min_length=1, description="复核单唯一 ID")
    left_id: str = Field(..., min_length=1, description="左表实体主键")
    left_name: str = Field(..., description="左表原始企业名")
    right_id: str = Field(..., min_length=1, description="右表候选实体主键")
    right_name: str = Field(..., description="右表候选原始企业名")
    composite_score: float = Field(..., ge=0.0, le=1.0, description="混合匹配综合得分")
    tfidf_score: float = Field(..., ge=0.0, le=1.0, description="字符 N-gram TF-IDF 余弦相似度")
    brand_score: float = Field(..., ge=0.0, le=1.0, description="核心字号编辑距离相似度")
    conflict_reason: str = Field(default="", description="触发灰区复核或惩罚的原因说明")
    recommended_action: str = Field(default="manual_review", description="建议操作")
    decision: str = Field(default="", description="人工或 AI Agent 仲裁结论（approve/reject）")
    reviewer_note: str = Field(default="", description="仲裁人补充说明")


class EntityMatchAudit(BaseModel):
    """企业多源实体消歧严格审计报告（封装已冻结 ``AuditReport``）。"""

    model_config = ConfigDict(extra="forbid")

    audit_report: AuditReport = Field(..., description="底层冻结 AuditReport（严格校验 dropped_rows == 0）")
    total_left_records: int = Field(..., ge=0, description="左表待匹配总记录数")
    total_right_records: int = Field(..., ge=0, description="右表参考实体库总记录数")
    tier1_exact_count: int = Field(..., ge=0, description="Tier 1 确定性命中数（USCC/归一化全称/曾用名谱系）")
    tier2_high_conf_count: int = Field(..., ge=0, description="Tier 2 高置信混合打分自动匹配数")
    tier3_review_count: int = Field(..., ge=0, description="Tier 3 进入 review_queue.csv 的灰区待复核数")
    tier3_approved_count: int = Field(default=0, ge=0, description="经仲裁闭环确认通过的灰区记录数")
    tier3_rejected_count: int = Field(default=0, ge=0, description="经仲裁闭环驳回的灰区记录数")
    branch_isolation_count: int = Field(..., ge=0, description="触发总分公司/跨分支硬隔离预警次数")
    cross_province_penalty_count: int = Field(default=0, ge=0, description="触发跨省同名冲突惩罚次数")
    unmatched_count: int = Field(..., ge=0, description="未匹配并完整保留的记录数")
    high_threshold: float = Field(..., ge=0.0, le=1.0, description="Tier 2 自动匹配阈值")
    low_threshold: float = Field(..., ge=0.0, le=1.0, description="Tier 3 灰区复核下限阈值")
    match_status_breakdown: dict[str, int] = Field(
        default_factory=dict,
        description="按 MatchStatus 统计的分布汇总",
    )
