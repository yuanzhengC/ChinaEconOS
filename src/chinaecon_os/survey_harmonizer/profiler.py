"""多格式微观调查元数据剖析与特殊缺失编码探查器（``profiler.py``）。

支持解析 ``.csv`` 与 Stata ``.dta`` 微观调查数据：
- 对 ``.dta`` 文件通过 ``pandas.read_stata(..., iterator=True, convert_categoricals=False)``
  原生提取全部变量标签（``variable_labels``）与值标签（``value_labels``），保持原始数值编码不失真；
- 自动扫描中国微观调查（CFPS / CHFS / CGSS / CHARLS / 农户调研）常见特殊缺失编码
  （如 ``-8, -9, -1, -2, -7, 77, 88, 98, 99, 999, 9999``），计算频次、占比并评估潜在污染风险。
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from chinaecon_os.core.db import compute_file_sha256

# 中国微观调查常见特殊缺失编码及标准语义提示
SPECIAL_MISSING_SEMANTICS: dict[int, str] = {
    -999: "系统缺失/极端占位码 (-999)",
    -99: "特殊缺失编码 (-99)",
    -9: "缺失 / 系统缺失 (CFPS/CHFS/CGSS)",
    -8: "不适用 / 问卷跳答 (CFPS/CHFS/CGSS)",
    -7: "无法判断 / 其他缺失",
    -2: "拒绝回答 (CFPS/CHARLS)",
    -1: "不知道 / 记不清 (CFPS/CHARLS)",
    77: "疑似特殊缺失 / 拒答编码 (77)",
    88: "疑似特殊缺失 / 不知道编码 (88)",
    98: "疑似特殊缺失 / 不适用编码 (98)",
    99: "疑似特殊缺失 / 缺失或拒答编码 (99)",
    777: "疑似特殊缺失编码 (777)",
    888: "疑似特殊缺失编码 (888)",
    999: "疑似特殊缺失编码 (999)",
    9999: "疑似特殊缺失编码 (9999)",
}

DEFAULT_NEGATIVE_MISSING_CODES: tuple[int, ...] = (-999, -99, -9, -8, -7, -2, -1)
DEFAULT_POSITIVE_MISSING_CODES: tuple[int, ...] = (77, 88, 98, 99, 777, 888, 999, 9999)
DEFAULT_SPECIAL_MISSING_CODES: tuple[int, ...] = (
    *DEFAULT_NEGATIVE_MISSING_CODES,
    *DEFAULT_POSITIVE_MISSING_CODES,
)

_MISSING_LABEL_KEYWORDS: tuple[str, ...] = (
    "缺失",
    "拒答",
    "拒绝",
    "不知",
    "不适用",
    "跳过",
    "跳答",
    "无法",
    "未填",
    "无此项",
    "missing",
    "refus",
    "don't know",
    "not applicable",
    "n/a",
    "skip",
)


class ContaminationRisk(str, Enum):
    """特殊缺失编码潜在污染风险等级。"""

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SpecialMissingHit(BaseModel):
    """单变量中检测到的特殊缺失编码命中明细。"""

    model_config = ConfigDict(extra="forbid")

    code: int | float = Field(..., description="疑似特殊缺失数值编码")
    count: int = Field(..., ge=1, description="出现频次")
    ratio: float = Field(..., ge=0.0, le=1.0, description="占非空观测值的比例")
    total_ratio: float = Field(..., ge=0.0, le=1.0, description="占总样本行数的比例")
    semantic_hint: str = Field(..., description="中国微观调查常见语义提示")
    value_label: str | None = Field(default=None, description="若为 .dta 文件，对应的值标签文本")
    is_negative_sentinel: bool = Field(default=False, description="是否为负值跳答/拒答哨兵编码")


class VariableProfile(BaseModel):
    """单个调查变量的元数据与质量画像契约。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, description="变量名")
    dtype: str = Field(..., description="原始存储数据类型")
    is_numeric: bool = Field(default=False, description="是否为数值型变量")
    variable_label: str | None = Field(default=None, description="Stata 变量标签（如有）")
    value_labels: dict[str, str] = Field(
        default_factory=dict,
        description="Stata 值标签映射表（键统一转为字符串以便 JSON 序列化）",
    )
    total_count: int = Field(..., ge=0, description="样本总行数")
    non_null_count: int = Field(..., ge=0, description="非空观测值数量")
    null_count: int = Field(..., ge=0, description="原生空值（NaN/None）数量")
    null_rate: float = Field(..., ge=0.0, le=1.0, description="原生缺失率")
    unique_count: int = Field(..., ge=0, description="非空唯一值个数")
    min_val: float | None = Field(default=None, description="原始最小值（未剔除特殊缺失码）")
    max_val: float | None = Field(default=None, description="原始最大值（未剔除特殊缺失码）")
    mean_val: float | None = Field(default=None, description="原始均值（未剔除特殊缺失码）")
    median_val: float | None = Field(default=None, description="原始中位数（未剔除特殊缺失码）")
    std_val: float | None = Field(default=None, description="原始标准差（未剔除特殊缺失码）")
    suspected_missing_codes: list[SpecialMissingHit] = Field(
        default_factory=list,
        description="检出的疑似特殊缺失编码明细列表",
    )
    suspected_missing_total_count: int = Field(
        default=0,
        ge=0,
        description="全部疑似特殊缺失编码累计出现次数",
    )
    suspected_missing_ratio: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="全部疑似特殊缺失编码占总样本行数的比例",
    )
    contamination_risk: ContaminationRisk = Field(
        default=ContaminationRisk.NONE,
        description="特殊缺失编码污染风险等级",
    )
    contamination_note: str = Field(default="", description="面向研究者的中文污染风险诊断说明")


class DatasetProfile(BaseModel):
    """微观调查数据文件整体元数据画像契约。"""

    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(..., min_length=1, description="调查数据文件绝对路径")
    file_name: str = Field(..., min_length=1, description="文件名")
    file_format: str = Field(..., pattern=r"^(csv|dta)$", description="文件格式（csv 或 dta）")
    sha256: str = Field(..., pattern=r"^[a-fA-F0-9]{64}$", description="文件 SHA-256 校验指纹")
    row_count: int = Field(..., ge=0, description="观测样本总行数")
    column_count: int = Field(..., ge=0, description="变量列数")
    has_variable_labels: bool = Field(default=False, description="是否包含 Stata 变量标签")
    has_value_labels: bool = Field(default=False, description="是否包含 Stata 值标签")
    contaminated_variable_count: int = Field(
        default=0,
        ge=0,
        description="检出中等及以上特殊缺失污染风险的变量数",
    )
    variables: list[VariableProfile] = Field(
        default_factory=list,
        description="各变量详细元数据与缺失编码画像列表",
    )


def _normalize_label_key(key: Any) -> str:
    """将 Stata 值标签键（可能为 numpy 整数/浮点）稳定转换为规范字符串。"""
    if isinstance(key, (int, np.integer)):
        return str(int(key))
    if isinstance(key, (float, np.floating)) and float(key).is_integer():
        return str(int(key))
    return str(key)


def _label_indicates_missing(label_text: str | None) -> bool:
    """判断值标签文本是否明确指向缺失/拒答/不适用等含义。"""
    if not label_text:
        return False
    lowered = label_text.lower()
    return any(kw in lowered for kw in _MISSING_LABEL_KEYWORDS)


def read_survey_file(
    file_path: str | Path,
    file_format: str = "auto",
) -> tuple[pd.DataFrame, dict[str, str], dict[str, dict[str, str]], str]:
    """统一读取 ``.csv`` 或 Stata ``.dta`` 微观调查数据并提取元数据标签。

    Parameters
    ----------
    file_path:
        输入文件路径。
    file_format:
        格式标识（``"auto"`` / ``"csv"`` / ``"dta"``）。

    Returns
    -------
    tuple
        ``(dataframe, variable_labels, column_value_labels, detected_format)``。
        其中 ``column_value_labels`` 已按「列名 -> {编码字符串: 标签文本}」整理完成。
    """
    resolved = Path(file_path).expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"调查数据文件不存在: {resolved}")

    fmt = file_format.lower()
    if fmt == "auto":
        suffix = resolved.suffix.lower()
        if suffix == ".dta":
            fmt = "dta"
        elif suffix == ".csv":
            fmt = "csv"
        else:
            raise ValueError(f"不支持的调查数据文件格式: {suffix!r}（当前支持 .csv 与 .dta）")

    if fmt == "csv":
        df = pd.read_csv(resolved)
        return df, {}, {}, "csv"

    if fmt == "dta":
        variable_labels: dict[str, str] = {}
        column_value_labels: dict[str, dict[str, str]] = {}

        # 使用 iterator=True 上下文管理器一次读取，兼容 pandas 2.2+ 与 3.x，保留原始数值编码
        with pd.read_stata(resolved, iterator=True, convert_categoricals=False) as reader:
            raw_var_labels = reader.variable_labels() or {}
            variable_labels = {
                str(col): str(lbl)
                for col, lbl in raw_var_labels.items()
                if lbl is not None and str(lbl).strip() != ""
            }

            raw_val_labels = reader.value_labels() or {}
            normalized_label_sets: dict[str, dict[str, str]] = {
                str(lbl_name): {
                    _normalize_label_key(code): str(text)
                    for code, text in mapping.items()
                }
                for lbl_name, mapping in raw_val_labels.items()
            }

            varlist = getattr(reader, "_varlist", None)
            lbllist = getattr(reader, "_lbllist", None)
            if (
                isinstance(varlist, (list, tuple))
                and isinstance(lbllist, (list, tuple))
                and len(varlist) == len(lbllist)
            ):
                for col_name, lbl_name in zip(varlist, lbllist):
                    if lbl_name and str(lbl_name) in normalized_label_sets:
                        column_value_labels[str(col_name)] = normalized_label_sets[str(lbl_name)]

            df = reader.read()

            # 兜底：若某些 Stata 文件的值标签集名称与列名一致且 _lbllist 未命中
            for col in df.columns:
                col_str = str(col)
                if col_str not in column_value_labels and col_str in normalized_label_sets:
                    column_value_labels[col_str] = normalized_label_sets[col_str]

        return df, variable_labels, column_value_labels, "dta"

    raise ValueError(f"不支持的 file_format={file_format!r}，请使用 'auto'、'csv' 或 'dta'。")


def _assess_contamination(
    hits: list[SpecialMissingHit],
    numeric_series: pd.Series,
) -> tuple[ContaminationRisk, str]:
    """根据检出的特殊缺失编码类型、占比与值标签语义评估污染风险等级。"""
    if not hits:
        return ContaminationRisk.NONE, "未检出常见特殊缺失编码污染。"

    non_null = numeric_series.dropna()
    n_non_null = len(non_null)
    if n_non_null == 0:
        return ContaminationRisk.NONE, "无有效非空观测。"

    neg_hits = [h for h in hits if h.is_negative_sentinel]
    pos_hits = [h for h in hits if not h.is_negative_sentinel]
    label_confirmed = [h for h in hits if _label_indicates_missing(h.value_label)]

    # 判断主体分布是否为非负变量（经管调查中收入、消费、年龄、满意度绝大多数非负）
    non_negative_share = float((non_null >= 0).mean())
    positive_vals = non_null[non_null >= 0]
    p90 = float(positive_vals.quantile(0.90)) if len(positive_vals) > 0 else 0.0

    # 1. 值标签明确声明缺失/拒答/不适用 -> HIGH
    if label_confirmed:
        codes_str = ", ".join(str(h.code) for h in label_confirmed)
        return (
            ContaminationRisk.HIGH,
            f"Stata 值标签明确指向特殊缺失编码 ({codes_str})，若直接用于回归/求均值将严重扭曲估计。",
        )

    # 2. 检出负值哨兵编码（如 -8/-9/-1/-2/-7）
    if neg_hits:
        codes_str = ", ".join(f"{h.code}({h.count}条,{h.ratio:.1%})" for h in neg_hits)
        if non_negative_share >= 0.50:
            return (
                ContaminationRisk.HIGH,
                f"在非负主导变量中检出典型负值跳答/拒答编码 [{codes_str}]，高度疑似未置空的特殊缺失值。",
            )
        return (
            ContaminationRisk.MEDIUM,
            f"检出常见负值缺失编码 [{codes_str}]，请核实是否为真实负值或问卷缺失编码。",
        )

    # 3. 检出正值哨兵编码（如 77/88/98/99/999/9999）
    high_pos: list[SpecialMissingHit] = []
    med_pos: list[SpecialMissingHit] = []
    for h in pos_hits:
        # 离群突刺：例如 1-5 量表中出现 88/99，或 9999 集中出现
        if (p90 <= 20 and h.code >= 77) or (h.ratio >= 0.03 and h.code in (88, 98, 99, 999, 9999)):
            high_pos.append(h)
        elif h.count >= 2 and (h.code >= 999 or h.ratio >= 0.01):
            med_pos.append(h)

    if high_pos:
        codes_str = ", ".join(f"{h.code}({h.count}条,{h.ratio:.1%})" for h in high_pos)
        return (
            ContaminationRisk.HIGH,
            f"检出与主体量程明显偏离的正值特殊缺失编码 [{codes_str}]，建议核对问卷码表后置空。",
        )
    if med_pos:
        codes_str = ", ".join(f"{h.code}({h.count}条,{h.ratio:.1%})" for h in med_pos)
        return (
            ContaminationRisk.MEDIUM,
            f"检出疑似正值特殊缺失编码 [{codes_str}]，请结合问卷口径确认是否为真实观测值。",
        )

    codes_str = ", ".join(f"{h.code}({h.count}条)" for h in pos_hits)
    return (
        ContaminationRisk.LOW,
        f"少量命中常见正值编码 [{codes_str}]，可能为正常连续数值，建议抽查确认。",
    )


def profile_survey_file(
    file_path: str | Path,
    file_format: str = "auto",
    special_missing_codes: tuple[int, ...] = DEFAULT_SPECIAL_MISSING_CODES,
) -> DatasetProfile:
    """剖析单个 ``.csv`` 或 ``.dta`` 调查文件，返回完整元数据画像与特殊缺失编码预警。"""
    resolved = Path(file_path).expanduser().resolve()
    sha256 = compute_file_sha256(resolved)
    df, variable_labels, column_value_labels, detected_format = read_survey_file(
        resolved, file_format=file_format
    )

    total_rows = int(len(df))
    var_profiles: list[VariableProfile] = []
    contaminated_count = 0

    for col in df.columns:
        col_name = str(col)
        series = df[col]
        non_null_count = int(series.notna().sum())
        null_count = total_rows - non_null_count
        null_rate = (null_count / total_rows) if total_rows > 0 else 0.0
        unique_count = int(series.nunique(dropna=True))

        col_val_labels = column_value_labels.get(col_name, {})
        is_numeric = bool(pd.api.types.is_numeric_dtype(series)) and not bool(
            pd.api.types.is_bool_dtype(series)
        )

        min_val: float | None = None
        max_val: float | None = None
        mean_val: float | None = None
        median_val: float | None = None
        std_val: float | None = None
        hits: list[SpecialMissingHit] = []
        risk = ContaminationRisk.NONE
        note = "非数值变量，未执行数值哨兵编码扫描。"

        if is_numeric:
            numeric_series = pd.to_numeric(series, errors="coerce")
            valid = numeric_series.dropna()
            if len(valid) > 0:
                min_val = float(valid.min())
                max_val = float(valid.max())
                mean_val = float(valid.mean())
                median_val = float(valid.median())
                std_val = float(valid.std(ddof=1)) if len(valid) > 1 else 0.0

                # 扫描预设特殊缺失编码 + Stata 值标签中明确标记为缺失的编码
                candidate_codes: set[int] = set(special_missing_codes)
                for code_str, lbl_txt in col_val_labels.items():
                    if _label_indicates_missing(lbl_txt):
                        try:
                            candidate_codes.add(int(float(code_str)))
                        except ValueError:
                            pass

                for code in sorted(candidate_codes):
                    # 使用 isclose 兼容浮点列（例如 -8.0）
                    mask = np.isclose(valid.to_numpy(dtype=float), float(code), atol=1e-9, rtol=0.0)
                    cnt = int(mask.sum())
                    if cnt > 0:
                        code_lbl = col_val_labels.get(str(code))
                        hits.append(
                            SpecialMissingHit(
                                code=code,
                                count=cnt,
                                ratio=cnt / len(valid),
                                total_ratio=(cnt / total_rows) if total_rows > 0 else 0.0,
                                semantic_hint=SPECIAL_MISSING_SEMANTICS.get(
                                    code,
                                    f"值标签标识缺失编码 ({code})",
                                ),
                                value_label=code_lbl,
                                is_negative_sentinel=(code < 0),
                            )
                        )

            risk, note = _assess_contamination(hits, numeric_series)
            if risk in (ContaminationRisk.MEDIUM, ContaminationRisk.HIGH):
                contaminated_count += 1

        suspected_total = sum(h.count for h in hits)
        var_profiles.append(
            VariableProfile(
                name=col_name,
                dtype=str(series.dtype),
                is_numeric=is_numeric,
                variable_label=variable_labels.get(col_name),
                value_labels=col_val_labels,
                total_count=total_rows,
                non_null_count=non_null_count,
                null_count=null_count,
                null_rate=null_rate,
                unique_count=unique_count,
                min_val=min_val,
                max_val=max_val,
                mean_val=mean_val,
                median_val=median_val,
                std_val=std_val,
                suspected_missing_codes=hits,
                suspected_missing_total_count=suspected_total,
                suspected_missing_ratio=(suspected_total / total_rows) if total_rows > 0 else 0.0,
                contamination_risk=risk,
                contamination_note=note,
            )
        )

    return DatasetProfile(
        file_path=str(resolved),
        file_name=resolved.name,
        file_format=detected_format,
        sha256=sha256,
        row_count=total_rows,
        column_count=int(len(df.columns)),
        has_variable_labels=bool(variable_labels),
        has_value_labels=bool(column_value_labels),
        contaminated_variable_count=contaminated_count,
        variables=var_profiles,
    )
