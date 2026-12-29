"""``geo_lineage``：中国历史行政区划时序血缘图谱、面板对齐与空间权重引擎。

提供：
- ``AdcodeLineageGraph``：1995–2025 中国行政区划变迁有向图、前后向追踪与脏地名消歧；
- ``align_panel``：面板跨年基准口径对齐、Crosswalk 映射与严格审计报告；
- ``build_spatial_weight_matrix``：基于 Haversine 球面大圆距离的空间权重矩阵与 CSV/Stata 导出。
"""

from chinaecon_os.geo_lineage.aligner import PanelAlignmentResult, align_panel
from chinaecon_os.geo_lineage.graph import AdcodeLineageGraph
from chinaecon_os.geo_lineage.models import (
    AdcodeCatalogEntry,
    AdcodeTransitionRule,
    CardinalityType,
    ChangeType,
    LineageTraceResult,
    PanelAlignmentAudit,
    SplitPolicy,
    SplitWarningRecord,
    TraceBranch,
    TraceStep,
)
from chinaecon_os.geo_lineage.spatial import (
    SpatialWeightMetadata,
    SpatialWeightMethod,
    SpatialWeightResult,
    build_spatial_weight_matrix,
    export_spatial_weights_csv,
    export_spatial_weights_stata,
    haversine_distance_matrix,
)

__all__ = [
    "AdcodeCatalogEntry",
    "AdcodeLineageGraph",
    "AdcodeTransitionRule",
    "CardinalityType",
    "ChangeType",
    "LineageTraceResult",
    "PanelAlignmentAudit",
    "PanelAlignmentResult",
    "SpatialWeightMetadata",
    "SpatialWeightMethod",
    "SpatialWeightResult",
    "SplitPolicy",
    "SplitWarningRecord",
    "TraceBranch",
    "TraceStep",
    "align_panel",
    "build_spatial_weight_matrix",
    "export_spatial_weights_csv",
    "export_spatial_weights_stata",
    "haversine_distance_matrix",
]
