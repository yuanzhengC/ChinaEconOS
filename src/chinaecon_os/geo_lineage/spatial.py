"""基于 Haversine 球面大圆距离的空间权重矩阵构建与导出模块。

支持空间计量经济学（SAR/SEM/SDM 等模型）最常用的三类权重定义：
1. ``inverse_distance``：反距离权重（可选设定截断带宽与衰减幂次 ``power``）；
2. ``knn``：K 最近邻权重；
3. ``band``：固定距离带宽（门槛距离）邻接权重。

默认支持行标准化（非孤立行之和严格等于 1.0），并提供标准 CSV 与 Stata（``.dta`` / ``spmat`` 文本）导出。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

EARTH_RADIUS_KM = 6371.0088


class SpatialWeightMethod(str, Enum):
    """空间权重矩阵构建方法枚举。"""

    INVERSE_DISTANCE = "inverse_distance"
    KNN = "knn"
    BAND = "band"


class SpatialWeightMetadata(BaseModel):
    """空间权重矩阵审计元数据（Pydantic v2）。"""

    model_config = ConfigDict(extra="forbid")

    method: SpatialWeightMethod = Field(..., description="空间权重构建方法")
    row_standardized: bool = Field(..., description="是否已执行行标准化")
    num_regions: int = Field(..., ge=1, description="区域节点数 N")
    nonzero_edges: int = Field(..., ge=0, description="非零空间邻接边数量")
    isolated_regions: list[str] = Field(
        default_factory=list,
        description="无邻居的孤立区域 ID 列表（行和为 0，显式报告而不产生 NaN）",
    )
    max_row_sum_error: float = Field(
        default=0.0,
        ge=0.0,
        description="行标准化后所有非孤立行和与 1.0 的最大绝对误差",
    )


@dataclass(slots=True)
class SpatialWeightResult:
    """空间权重矩阵计算结果容器，支持一键导出 CSV 与 Stata 兼容格式。"""

    weights_df: pd.DataFrame
    distance_km_df: pd.DataFrame
    edge_list_df: pd.DataFrame
    metadata: SpatialWeightMetadata

    def to_csv(self, output_path: str | Path) -> Path:
        """导出为标准方阵 CSV（行索引与列名为区域 ID）。"""
        return export_spatial_weights_csv(self, output_path)

    def to_stata(self, output_path: str | Path, format_type: str = "dta") -> Path:
        """导出为 Stata 兼容格式（支持 ``dta`` 数据表或 ``spmat`` 空格矩阵文本）。"""
        return export_spatial_weights_stata(self, output_path, format_type=format_type)


def haversine_distance_matrix(
    lats: np.ndarray,
    lons: np.ndarray,
) -> np.ndarray:
    """向量化计算全部点对之间的 Haversine 球面大圆距离矩阵（单位：公里）。"""
    lat_rad = np.radians(lats.astype(np.float64))
    lon_rad = np.radians(lons.astype(np.float64))

    dlat = lat_rad[:, None] - lat_rad[None, :]
    dlon = lon_rad[:, None] - lon_rad[None, :]

    sin_dlat = np.sin(dlat / 2.0)
    sin_dlon = np.sin(dlon / 2.0)
    a = sin_dlat**2 + np.cos(lat_rad)[:, None] * np.cos(lat_rad)[None, :] * (sin_dlon**2)
    a = np.clip(a, 0.0, 1.0)
    c = 2.0 * np.arcsin(np.sqrt(a))
    dist_km = EARTH_RADIUS_KM * c
    np.fill_diagonal(dist_km, 0.0)
    return dist_km


def build_spatial_weight_matrix(
    coords_df: pd.DataFrame,
    method: SpatialWeightMethod | str = SpatialWeightMethod.INVERSE_DISTANCE,
    row_standardize: bool = True,
    *,
    id_col: str = "adcode",
    lat_col: str = "lat",
    lon_col: str = "lon",
    k: int = 5,
    bandwidth_km: float | None = None,
    power: float = 1.0,
) -> SpatialWeightResult:
    """基于经纬度坐标表构建空间权重矩阵。

    Args:
        coords_df: 包含区域唯一标识与经纬度的 DataFrame。
        method: 权重方法，支持 ``"inverse_distance"``、``"knn"``、``"band"``。
        row_standardize: 是否进行行标准化（每个非孤立行元素之和为 1.0）。
        id_col: 区域 ID 列名，默认 ``"adcode"``。
        lat_col: 纬度列名，默认 ``"lat"``。
        lon_col: 经度列名，默认 ``"lon"``。
        k: ``method="knn"`` 时的近邻数（须满足 ``1 <= k < N``）。
        bandwidth_km: 距离阈值（公里）；``method="band"`` 默认 300.0 km，
            ``method="inverse_distance"`` 时可选作截断上限。
        power: 反距离权重衰减幂次（默认 1.0，平方反距离可设为 2.0）。

    Returns:
        ``SpatialWeightResult``，含方阵权重表、距离表、长表边清单与审计元数据。
    """
    weight_method = SpatialWeightMethod(method) if isinstance(method, str) else method

    missing_cols = [c for c in (id_col, lat_col, lon_col) if c not in coords_df.columns]
    if missing_cols:
        raise ValueError(f"坐标表缺少必要列: {missing_cols}")

    if len(coords_df) < 2:
        raise ValueError("构建空间权重矩阵至少需要 2 个区域观测值。")

    if coords_df[[id_col, lat_col, lon_col]].isna().any().any():
        raise ValueError("坐标表存在缺失值（NaN），请先显式清洗或补全经纬度，禁止静默丢弃。")

    region_ids = [str(x).strip() for x in coords_df[id_col].tolist()]
    if len(set(region_ids)) != len(region_ids):
        raise ValueError(f"坐标表存在重复区域 ID（列 {id_col!r}），请先去重。")

    lats = coords_df[lat_col].to_numpy(dtype=np.float64)
    lons = coords_df[lon_col].to_numpy(dtype=np.float64)
    if np.any((lats < -90.0) | (lats > 90.0)) or np.any((lons < -180.0) | (lons > 180.0)):
        raise ValueError("经纬度超出合法范围（纬度 [-90, 90]，经度 [-180, 180]）。")

    n = len(region_ids)
    dist_km = haversine_distance_matrix(lats, lons)
    weights = np.zeros((n, n), dtype=np.float64)

    if weight_method == SpatialWeightMethod.INVERSE_DISTANCE:
        if power <= 0:
            raise ValueError(f"反距离幂次 power 必须大于 0，当前为 {power}。")
        with np.errstate(divide="ignore", invalid="ignore"):
            mask = dist_km > 0.0
            if bandwidth_km is not None:
                if bandwidth_km <= 0:
                    raise ValueError("bandwidth_km 必须大于 0。")
                mask &= dist_km <= bandwidth_km
            weights[mask] = 1.0 / (dist_km[mask] ** power)

    elif weight_method == SpatialWeightMethod.KNN:
        if k < 1 or k >= n:
            raise ValueError(f"KNN 参数 k={k} 越界，必须满足 1 <= k < N (N={n})。")
        for i in range(n):
            row_dist = dist_km[i].copy()
            row_dist[i] = np.inf
            # kind="mergesort" 保证等距情形下的确定性排序
            nearest_idx = np.argsort(row_dist, kind="mergesort")[:k]
            weights[i, nearest_idx] = 1.0

    elif weight_method == SpatialWeightMethod.BAND:
        cutoff = 300.0 if bandwidth_km is None else bandwidth_km
        if cutoff <= 0:
            raise ValueError(f"带宽距离 bandwidth_km 必须大于 0，当前为 {cutoff}。")
        mask = (dist_km > 0.0) & (dist_km <= cutoff)
        weights[mask] = 1.0

    np.fill_diagonal(weights, 0.0)

    row_sums = weights.sum(axis=1)
    isolated_regions = [region_ids[i] for i in range(n) if row_sums[i] == 0.0]

    max_row_sum_error = 0.0
    if row_standardize:
        non_isolated = row_sums > 0.0
        weights[non_isolated] = weights[non_isolated] / row_sums[non_isolated, None]
        if np.any(non_isolated):
            post_sums = weights[non_isolated].sum(axis=1)
            max_row_sum_error = float(np.max(np.abs(post_sums - 1.0)))

    weights_df = pd.DataFrame(weights, index=region_ids, columns=region_ids)
    weights_df.index.name = id_col
    distance_km_df = pd.DataFrame(dist_km, index=region_ids, columns=region_ids)
    distance_km_df.index.name = id_col

    nz_rows, nz_cols = np.nonzero(weights)
    edge_list_df = pd.DataFrame(
        {
            "source_id": [region_ids[i] for i in nz_rows],
            "target_id": [region_ids[j] for j in nz_cols],
            "distance_km": [round(float(dist_km[i, j]), 4) for i, j in zip(nz_rows, nz_cols)],
            "weight": [float(weights[i, j]) for i, j in zip(nz_rows, nz_cols)],
        }
    )

    metadata = SpatialWeightMetadata(
        method=weight_method,
        row_standardized=row_standardize,
        num_regions=n,
        nonzero_edges=int(len(nz_rows)),
        isolated_regions=isolated_regions,
        max_row_sum_error=max_row_sum_error,
    )

    return SpatialWeightResult(
        weights_df=weights_df,
        distance_km_df=distance_km_df,
        edge_list_df=edge_list_df,
        metadata=metadata,
    )


def export_spatial_weights_csv(
    result: SpatialWeightResult,
    output_path: str | Path,
) -> Path:
    """将空间权重方阵导出为标准 UTF-8 CSV 文件。"""
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    result.weights_df.to_csv(path, encoding="utf-8-sig")
    return path


def export_spatial_weights_stata(
    result: SpatialWeightResult,
    output_path: str | Path,
    format_type: str = "dta",
) -> Path:
    """将空间权重矩阵导出为 Stata 兼容文件。

    Args:
        result: ``build_spatial_weight_matrix`` 返回结果。
        output_path: 目标导出路径（``.dta`` 或 ``.txt``）。
        format_type:
            - ``"dta"``：导出标准 Stata ``.dta`` 宽表（列名加 ``w_`` 前缀以满足 Stata 变量命名规范，
              首列保留 ``adcode`` 标识列，可直接配合 ``spmatrix fromdata`` 使用）；
            - ``"spmat"``：导出 Stata ``spmat import`` 空格分隔文本格式（首行为区域数 ``N``，
              其后每行为 ``<id> <w_1> ... <w_N>``）。
    """
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = format_type.strip().lower()

    if fmt == "dta":
        stata_df = result.weights_df.copy()
        stata_df.columns = [f"w_{col}" for col in stata_df.columns]
        stata_df.insert(0, "adcode", stata_df.index.astype(str))
        stata_df = stata_df.reset_index(drop=True)
        stata_df.to_stata(path, write_index=False, version=118)
        return path

    if fmt in {"spmat", "txt"}:
        lines: list[str] = [str(len(result.weights_df))]
        for region_id, row in result.weights_df.iterrows():
            values = " ".join(f"{float(v):.10g}" for v in row.to_numpy())
            lines.append(f"{region_id} {values}")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    raise ValueError(f"不支持的 Stata 导出格式: {format_type!r}，可选 'dta' 或 'spmat'。")
