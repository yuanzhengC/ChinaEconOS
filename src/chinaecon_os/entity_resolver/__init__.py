"""``entity_resolver``：中文企业与机构多源实体消歧引擎。

提供：
- ``normalize_firm_name`` / ``normalize_firm_text`` / ``normalize_uscc``：确定性归一化与结构化拆解；
- ``FirmAliasGraph``：企业曾用名、证券简称与 USCC 谱系图（支持外部大型企业名录 CSV 一键叠加）；
- ``EntityMatcher`` 与 ``apply_review_decisions``：三阶置信度混合匹配、总分公司硬隔离、
  跨省同名惩罚及灰区人工/Agent 仲裁闭环。
"""

from chinaecon_os.entity_resolver.alias_graph import FirmAliasGraph
from chinaecon_os.entity_resolver.matcher import (
    EntityMatcher,
    EntityMatchResult,
    apply_review_decisions,
    compute_char_tfidf_cosine_matrix,
    levenshtein_distance,
    levenshtein_similarity,
)
from chinaecon_os.entity_resolver.models import (
    EntityMatchAudit,
    FirmAliasRecord,
    MatchTier,
    NormalizedFirmName,
    ReviewQueueItem,
)
from chinaecon_os.entity_resolver.normalizer import (
    fullwidth_to_halfwidth,
    normalize_firm_name,
    normalize_firm_text,
    normalize_uscc,
)

__all__ = [
    "EntityMatchAudit",
    "EntityMatchResult",
    "EntityMatcher",
    "FirmAliasGraph",
    "FirmAliasRecord",
    "MatchTier",
    "NormalizedFirmName",
    "ReviewQueueItem",
    "apply_review_decisions",
    "compute_char_tfidf_cosine_matrix",
    "fullwidth_to_halfwidth",
    "levenshtein_distance",
    "levenshtein_similarity",
    "normalize_firm_name",
    "normalize_firm_text",
    "normalize_uscc",
]
