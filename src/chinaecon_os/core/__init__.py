"""ChinaEconOS 核心基础设施层。

提供统一配置管理、DuckDB 连接与文件哈希审计工具，以及跨引擎通用 Pydantic 数据契约。
"""

from chinaecon_os.core.config import Settings, get_settings
from chinaecon_os.core.db import (
    DuckDBManager,
    compute_bytes_sha256,
    compute_file_sha256,
    compute_text_sha256,
)
from chinaecon_os.core.models import (
    AuditEvent,
    AuditReport,
    AuditSeverity,
    DataArtifactRef,
    EntityMatchCandidate,
    GeoMappingRecord,
    LineageEdge,
    LineageNode,
    MatchStatus,
    ReproducibilityManifest,
    SurveyVariableSpec,
)

__all__ = [
    "AuditEvent",
    "AuditReport",
    "AuditSeverity",
    "DataArtifactRef",
    "DuckDBManager",
    "EntityMatchCandidate",
    "GeoMappingRecord",
    "LineageEdge",
    "LineageNode",
    "MatchStatus",
    "ReproducibilityManifest",
    "Settings",
    "SurveyVariableSpec",
    "compute_bytes_sha256",
    "compute_file_sha256",
    "compute_text_sha256",
    "get_settings",
]
