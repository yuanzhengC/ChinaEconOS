"""声明式跨波次微观调查对齐规范（``spec.py`` · Pydantic v2 + YAML）。

用于定义多波次微观调查（CFPS / CHFS / CGSS / CHARLS / 农户调研）的跨期语义对齐配置，
支持：
- 多波次数据文件声明（``.csv`` / ``.dta``）与个体/家庭主键 ID 对齐；
- 逐波次原始变量名映射、特殊缺失编码置空列表（``missing_codes``）；
- 逐波次单位换算倍率（``scale_factor``，如万元→元乘 ``10000``）；
- 逐波次有序量表方向反转（``invert_scale: [min_val, max_val]``）；
- 可选离散值重编码映射字典（``recode_map``）；
- 一键导出为已冻结的核心契约 ``chinaecon_os.core.models.SurveyVariableSpec`` 列表。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from chinaecon_os.core.models import SurveyVariableSpec


class WaveFileConfig(BaseModel):
    """单个调查波次数据文件配置。"""

    model_config = ConfigDict(extra="forbid")

    wave: int = Field(..., ge=1949, le=2100, description="调查波次年份（例如 2018、2022）")
    path: str = Field(..., min_length=1, description="波次数据文件路径（支持相对 YAML 目录或项目根目录）")
    id_col: str | None = Field(
        default=None,
        min_length=1,
        description="可选：该波次单独使用的个体/家庭主键列名（默认继承顶层 id_col）",
    )
    format: Literal["auto", "csv", "dta"] = Field(
        default="auto",
        description="文件格式（auto 自动按扩展名识别 .csv / .dta）",
    )


class WaveVariableMapping(BaseModel):
    """单个目标变量在某一特定波次上的清洗与变换规则。"""

    model_config = ConfigDict(extra="forbid")

    raw_var: str = Field(..., min_length=1, description="该波次原始数据中的变量列名")
    missing_codes: list[int | float | str] = Field(
        default_factory=list,
        description="需置为空值 NaN 的特殊缺失编码列表（如 [-8, -9, -1]）；原编码保留于审计列",
    )
    scale_factor: float = Field(
        default=1.0,
        gt=0.0,
        description="单位换算倍率（例如将万元换算为元则配置 10000）",
    )
    invert_scale: tuple[float, float] | None = Field(
        default=None,
        description="有序量表方向反转区间 [min_val, max_val]，按 min_val + max_val - x 翻转",
    )
    recode_map: dict[int | float | str, int | float | str | None] = Field(
        default_factory=dict,
        description="可选离散值重编码字典（先于量表反转与倍率换算执行）",
    )
    transform_note: str = Field(
        default="",
        description="面向实证复核者的口径调整说明",
    )

    @field_validator("invert_scale")
    @classmethod
    def _validate_invert_scale(
        cls, value: tuple[float, float] | None
    ) -> tuple[float, float] | None:
        if value is not None:
            lo, hi = value
            if lo >= hi:
                raise ValueError(
                    f"invert_scale 必须满足 min_val < max_val，当前收到 [{lo}, {hi}]。"
                )
        return value


class VariableHarmonizationRule(BaseModel):
    """单个统一目标变量跨全部波次的声明式对齐规则。"""

    model_config = ConfigDict(extra="forbid")

    target_var: str = Field(..., min_length=1, description="对齐后的标准化统一变量名")
    label: str = Field(default="", description="变量中文语义说明")
    var_type: Literal["continuous", "ordinal", "categorical"] = Field(
        default="continuous",
        description="变量类型（continuous 连续数值 / ordinal 有序量表 / categorical 分类变量）",
    )
    unit: str | None = Field(default=None, description="标准化目标计量单位（如 '元'、'1-5分'）")
    waves: dict[int, WaveVariableMapping] = Field(
        ...,
        min_length=1,
        description="按波次年份索引的原始变量映射与转换规则字典",
    )

    @field_validator("waves", mode="before")
    @classmethod
    def _coerce_wave_keys(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {int(k): v for k, v in value.items()}
        return value


class HarmonizationSpec(BaseModel):
    """跨波次微观调查对齐顶层声明式规范（对应 YAML 文件）。"""

    model_config = ConfigDict(extra="forbid")

    survey_name: str = Field(..., min_length=1, description="调查项目名称（如 CFPS / CHFS / RuralPanel）")
    description: str = Field(default="", description="本次跨期协调任务说明")
    id_col: str = Field(..., min_length=1, description="默认个体或家庭主键 ID 列名")
    target_id_col: str | None = Field(
        default=None,
        min_length=1,
        description="可选：输出面板中的统一主键列名（默认与 id_col 同名）",
    )
    wave_col: str = Field(default="wave", min_length=1, description="输出长面板中的波次年份列名")
    preserve_missing_flags: bool = Field(
        default=True,
        description="是否保留 <target_var>__raw_missing 审计列以记录被置空的原始特殊缺失码",
    )
    waves: list[WaveFileConfig] = Field(
        ...,
        min_length=1,
        description="参与纵向拼接的多波次数据文件清单",
    )
    variables: list[VariableHarmonizationRule] = Field(
        ...,
        min_length=1,
        description="需跨期协调的目标变量规则清单",
    )

    @model_validator(mode="after")
    def _validate_consistency(self) -> HarmonizationSpec:
        wave_years = [w.wave for w in self.waves]
        if len(set(wave_years)) != len(wave_years):
            raise ValueError(f"waves 配置中存在重复波次年份: {wave_years}")

        target_vars = [v.target_var for v in self.variables]
        if len(set(target_vars)) != len(target_vars):
            raise ValueError(f"variables 配置中存在重复目标变量名: {target_vars}")

        reserved = {self.effective_id_col, self.wave_col, "_source_file"}
        conflict = reserved.intersection(target_vars)
        if conflict:
            raise ValueError(f"目标变量名与面板保留列冲突: {sorted(conflict)}")

        valid_waves = set(wave_years)
        for var_rule in self.variables:
            unknown_waves = set(var_rule.waves.keys()) - valid_waves
            if unknown_waves:
                raise ValueError(
                    f"变量 {var_rule.target_var!r} 引用了未在 waves 中声明的波次: {sorted(unknown_waves)}"
                )
        return self

    @property
    def effective_id_col(self) -> str:
        """返回输出长面板中实际使用的主键列名。"""
        return self.target_id_col or self.id_col

    def sorted_waves(self) -> list[WaveFileConfig]:
        """按波次年份升序返回波次配置清单。"""
        return sorted(self.waves, key=lambda w: w.wave)

    def resolve_wave_path(
        self,
        wave_cfg: WaveFileConfig,
        base_dir: Path | None = None,
    ) -> Path:
        """解析波次数据文件的绝对路径（优先相对 YAML 所在目录，其次相对当前工作目录）。"""
        raw_path = Path(wave_cfg.path)
        if raw_path.is_absolute():
            return raw_path
        if base_dir is not None:
            candidate = (base_dir / raw_path).resolve()
            if candidate.exists():
                return candidate
        return raw_path.resolve()

    def to_core_variable_specs(self) -> list[SurveyVariableSpec]:
        """转换为已冻结的核心契约 ``SurveyVariableSpec`` 列表（供血缘与审计系统复用）。"""
        core_specs: list[SurveyVariableSpec] = []
        for var_rule in self.variables:
            for wave_year in sorted(var_rule.waves.keys()):
                mapping = var_rule.waves[wave_year]
                notes: list[str] = []
                if mapping.missing_codes:
                    notes.append(f"缺失置空={mapping.missing_codes}")
                if mapping.recode_map:
                    notes.append(f"重编码={len(mapping.recode_map)}项")
                if mapping.invert_scale is not None:
                    notes.append(f"量表反转={list(mapping.invert_scale)}")
                if mapping.scale_factor != 1.0:
                    notes.append(f"单位倍率=x{mapping.scale_factor:g}")
                if mapping.transform_note:
                    notes.append(mapping.transform_note)

                core_specs.append(
                    SurveyVariableSpec(
                        survey_name=self.survey_name,
                        wave_year=wave_year,
                        raw_var=mapping.raw_var,
                        harmonized_var=var_rule.target_var,
                        unit=var_rule.unit,
                        transform_note="；".join(notes),
                    )
                )
        return core_specs

    @classmethod
    def from_yaml(cls, yaml_path: str | Path) -> HarmonizationSpec:
        """从 YAML 规范文件加载并校验 ``HarmonizationSpec``。"""
        resolved = Path(yaml_path).expanduser().resolve()
        if not resolved.exists():
            raise FileNotFoundError(f"跨期协调 YAML 规范文件不存在: {resolved}")
        raw_data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
        if not isinstance(raw_data, dict):
            raise ValueError(f"YAML 规范顶层必须为字典对象: {resolved}")
        return cls.model_validate(raw_data)


def load_harmonization_spec(yaml_path: str | Path) -> HarmonizationSpec:
    """加载并校验跨波次调查对齐 YAML 规范文件。"""
    return HarmonizationSpec.from_yaml(yaml_path)
