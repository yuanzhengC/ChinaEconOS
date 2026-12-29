"""ChinaEconOS 全局配置管理模块。

使用 Pydantic v2 管理项目路径、DuckDB 存储位置以及审计策略开关，
支持通过 ``CHINAECON_*`` 环境变量覆盖默认配置。
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, field_validator


def _detect_project_root() -> Path:
    """推断项目根目录。

    优先读取环境变量 ``CHINAECON_PROJECT_ROOT``；
    否则从当前源码文件位置向上定位包含 ``pyproject.toml`` 的目录，
    最终回退至当前工作目录。
    """
    env_root = os.getenv("CHINAECON_PROJECT_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()

    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd().resolve()


class Settings(BaseModel):
    """ChinaEconOS 运行时配置契约。"""

    project_root: Path = Field(
        default_factory=_detect_project_root,
        description="项目根目录绝对路径",
    )
    data_dir: Path | None = Field(
        default=None,
        description="本地数据目录，默认为 <project_root>/data",
    )
    seeds_dir: Path | None = Field(
        default=None,
        description="种子字典与标准码表目录，默认为 <data_dir>/seeds",
    )
    db_path: Path | None = Field(
        default=None,
        description="默认 DuckDB 数据库文件路径；为 None 时可使用内存库",
    )
    screenshots_dir: Path | None = Field(
        default=None,
        description="自动化截图与演示视频输出目录，默认为 <project_root>/docs/screenshots",
    )
    log_level: str = Field(
        default="INFO",
        description="日志级别（DEBUG/INFO/WARNING/ERROR）",
    )
    strict_audit_mode: bool = Field(
        default=True,
        description="是否开启严格审计模式：禁止静默丢弃无法匹配的记录",
    )

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if normalized not in allowed:
            raise ValueError(f"不支持的日志级别: {value!r}，可选值: {sorted(allowed)}")
        return normalized

    def model_post_init(self, __context: object) -> None:
        """补全基于 project_root 派生的默认路径。"""
        self.project_root = self.project_root.expanduser().resolve()
        if self.data_dir is None:
            self.data_dir = self.project_root / "data"
        if self.seeds_dir is None:
            self.seeds_dir = self.data_dir / "seeds"
        if self.screenshots_dir is None:
            self.screenshots_dir = self.project_root / "docs" / "screenshots"

    @classmethod
    def from_env(cls) -> Settings:
        """从环境变量加载配置并执行 Pydantic 校验。"""
        kwargs: dict[str, object] = {}
        if env_root := os.getenv("CHINAECON_PROJECT_ROOT"):
            kwargs["project_root"] = Path(env_root)
        if env_data := os.getenv("CHINAECON_DATA_DIR"):
            kwargs["data_dir"] = Path(env_data)
        if env_seeds := os.getenv("CHINAECON_SEEDS_DIR"):
            kwargs["seeds_dir"] = Path(env_seeds)
        if env_db := os.getenv("CHINAECON_DB_PATH"):
            kwargs["db_path"] = Path(env_db)
        if env_screenshots := os.getenv("CHINAECON_SCREENSHOTS_DIR"):
            kwargs["screenshots_dir"] = Path(env_screenshots)
        if env_level := os.getenv("CHINAECON_LOG_LEVEL"):
            kwargs["log_level"] = env_level
        if env_strict := os.getenv("CHINAECON_STRICT_AUDIT_MODE"):
            kwargs["strict_audit_mode"] = env_strict.strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
        return cls(**kwargs)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取缓存的全局配置实例。"""
    return Settings.from_env()
