"""DuckDB 数据库连接封装与确定性 SHA-256 哈希工具。

所有面向实证研究的数据读写与制品追踪都应通过本模块获取连接和文件指纹，
以确保数据血缘可验证、可复现、可审计。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Sequence

import duckdb
import pandas as pd


def compute_bytes_sha256(data: bytes) -> str:
    """计算字节序列的十六进制 SHA-256 摘要。"""
    return hashlib.sha256(data).hexdigest()


def compute_text_sha256(text: str, encoding: str = "utf-8") -> str:
    """计算文本字符串的十六进制 SHA-256 摘要。"""
    return compute_bytes_sha256(text.encode(encoding))


def compute_file_sha256(file_path: str | Path, chunk_size: int = 65536) -> str:
    """流式计算本地文件的 SHA-256 哈希指纹。

    使用分块读取以兼容 GB 级原始面板与调查数据文件，避免一次性载入内存。

    Args:
        file_path: 待校验的本地文件路径。
        chunk_size: 分块读取字节数，默认 64 KiB。

    Returns:
        小写 64 位十六进制 SHA-256 哈希字符串。

    Raises:
        FileNotFoundError: 目标路径不存在。
        IsADirectoryError: 目标路径为目录而非文件。
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"无法计算 SHA-256，文件不存在: {path}")
    if not path.is_file():
        raise IsADirectoryError(f"无法计算 SHA-256，目标不是普通文件: {path}")

    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


class DuckDBManager:
    """轻量级 DuckDB 连接管理器，支持内存模式与持久化文件模式。

    推荐通过 ``with DuckDBManager(...) as db:`` 上下文管理器使用，
    以保证连接在异常或退出时安全关闭，避免 Windows 文件锁残留。
    """

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        read_only: bool = False,
    ) -> None:
        self._is_memory = str(db_path) == ":memory:"
        self.db_path: str | Path = ":memory:" if self._is_memory else Path(db_path)
        self.read_only = read_only
        self._conn: duckdb.DuckDBPyConnection | None = None

    @property
    def connection(self) -> duckdb.DuckDBPyConnection:
        """获取当前活跃的 DuckDB 连接，如未连接则惰性建立。"""
        if self._conn is None:
            self.connect()
        assert self._conn is not None
        return self._conn

    def connect(self) -> duckdb.DuckDBPyConnection:
        """建立 DuckDB 数据库连接。"""
        if self._conn is not None:
            return self._conn

        if not self._is_memory:
            path = Path(self.db_path)
            if not self.read_only:
                path.parent.mkdir(parents=True, exist_ok=True)
            database_target = str(path)
        else:
            database_target = ":memory:"

        self._conn = duckdb.connect(database=database_target, read_only=self.read_only)
        return self._conn

    def close(self) -> None:
        """安全关闭 DuckDB 连接。"""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def execute(
        self,
        query: str,
        parameters: Sequence[Any] | None = None,
    ) -> duckdb.DuckDBPyConnection:
        """执行 SQL 语句并返回结果游标。"""
        if parameters is None:
            return self.connection.execute(query)
        return self.connection.execute(query, list(parameters))

    def fetchall(
        self,
        query: str,
        parameters: Sequence[Any] | None = None,
    ) -> list[tuple[Any, ...]]:
        """执行查询并返回所有记录元组列表。"""
        return self.execute(query, parameters).fetchall()

    def fetch_df(
        self,
        query: str,
        parameters: Sequence[Any] | None = None,
    ) -> pd.DataFrame:
        """执行查询并直接返回 pandas DataFrame。"""
        return self.execute(query, parameters).df()

    def table_exists(self, table_name: str, schema: str = "main") -> bool:
        """检查指定 schema 中是否存在某张表。"""
        rows = self.fetchall(
            """
            SELECT COUNT(*)
            FROM information_schema.tables
            WHERE table_schema = ? AND table_name = ?
            """,
            [schema, table_name],
        )
        return bool(rows and rows[0][0] > 0)

    def __enter__(self) -> DuckDBManager:
        self.connect()
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()
