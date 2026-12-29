"""``survey_harmonizer``：微观调查数据跨期语义对齐与确定性异常探针引擎。

核心能力：
- 多格式元数据剖析（``profiler.py``）：支持 ``.csv`` 与 Stata ``.dta``（原生提取变量标签与值标签），
  自动扫描 CFPS/CHFS/CGSS/CHARLS/农户调研常见特殊缺失编码并评估污染风险；
- 声明式跨期规范与拼接引擎（``spec.py`` & ``harmonizer.py``）：基于 Pydantic v2 + YAML，
  支持逐波次特殊缺失码置空、单位换算倍率、有序量表方向反转与离散重编码，严格遵守 ``dropped_rows == 0``；
- 确定性跨期异常探针（``probes.py``）：量级/单位突变探针、量表方向疑似反转探针、
  KS 分布漂移探针与残余特殊缺失编码探针，输出分级告警（INFO/WARN/CRITICAL）与修复建议。
"""

from chinaecon_os.survey_harmonizer.harmonizer import (
    HarmonizationAudit,
    HarmonizationResult,
    WaveSampleSummary,
    WaveVariableAudit,
    harmonize_from_yaml,
    harmonize_survey,
)
from chinaecon_os.survey_harmonizer.probes import (
    ProbeAlert,
    ProbeSeverity,
    ProbeType,
    probe_distribution_drift,
    probe_residual_missing_codes,
    probe_scale_inversion,
    probe_scale_jump,
    run_cross_wave_probes,
)
from chinaecon_os.survey_harmonizer.profiler import (
    DEFAULT_SPECIAL_MISSING_CODES,
    SPECIAL_MISSING_SEMANTICS,
    ContaminationRisk,
    DatasetProfile,
    SpecialMissingHit,
    VariableProfile,
    profile_survey_file,
    read_survey_file,
)
from chinaecon_os.survey_harmonizer.spec import (
    HarmonizationSpec,
    VariableHarmonizationRule,
    WaveFileConfig,
    WaveVariableMapping,
    load_harmonization_spec,
)

__all__ = [
    "ContaminationRisk",
    "DEFAULT_SPECIAL_MISSING_CODES",
    "DatasetProfile",
    "HarmonizationAudit",
    "HarmonizationResult",
    "HarmonizationSpec",
    "ProbeAlert",
    "ProbeSeverity",
    "ProbeType",
    "SPECIAL_MISSING_SEMANTICS",
    "SpecialMissingHit",
    "VariableHarmonizationRule",
    "VariableProfile",
    "WaveFileConfig",
    "WaveSampleSummary",
    "WaveVariableAudit",
    "WaveVariableMapping",
    "harmonize_from_yaml",
    "harmonize_survey",
    "load_harmonization_spec",
    "probe_distribution_drift",
    "probe_residual_missing_codes",
    "probe_scale_inversion",
    "probe_scale_jump",
    "profile_survey_file",
    "read_survey_file",
    "run_cross_wave_probes",
]
