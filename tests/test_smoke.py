"""ChinaEconOS Phase 0 冒烟单元测试。

验证：
1. ``chinaecon --help`` 与 ``chinaecon info`` CLI 正常运行；
2. ``DuckDBManager`` 内存/文件连接与 ``compute_file_sha256`` 哈希工具正常；
3. 核心 Pydantic 审计契约（含严格审计禁止静默丢弃不变量）校验正常；
4. ``scripts/capture_artifact.py`` 能够将 ``chinaecon --help`` 成功渲染为高清 PNG 截图。
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from chinaecon_os.cli import app
from chinaecon_os.core.config import Settings
from chinaecon_os.core.db import (
    DuckDBManager,
    compute_bytes_sha256,
    compute_file_sha256,
    compute_text_sha256,
)
from chinaecon_os.core.models import AuditReport, DataArtifactRef
from chinaecon_os.mcp_server import create_mcp_server

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CAPTURE_SCRIPT = PROJECT_ROOT / "scripts" / "capture_artifact.py"
PNG_MAGIC_BYTES = b"\x89PNG\r\n\x1a\n"


def test_cli_help_and_info() -> None:
    """验证 chinaecon --help 与 chinaecon info 可正常执行。"""
    runner = CliRunner()

    help_result = runner.invoke(app, ["--help"])
    assert help_result.exit_code == 0
    assert "ChinaEconOS" in help_result.stdout
    for subcommand in ("info", "geo", "entity", "survey", "lineage", "mcp"):
        assert subcommand in help_result.stdout

    info_result = runner.invoke(app, ["info"])
    assert info_result.exit_code == 0
    assert "ChinaEconOS" in info_result.stdout
    assert "geo_lineage" in info_result.stdout


def test_duckdb_manager_and_sha256_tools(tmp_path: Path) -> None:
    """验证 DuckDB 连接查询（内存与持久化文件）及 SHA-256 文件哈希一致性。"""
    # 1. 验证内存模式 DuckDB 查询与 DataFrame 返回
    with DuckDBManager(":memory:") as db:
        db.execute("CREATE TABLE panel_demo (region_code VARCHAR, year INTEGER, gdp DOUBLE)")
        db.execute(
            "INSERT INTO panel_demo VALUES (?, ?, ?), (?, ?, ?)",
            ["110101", 2020, 100.5, "310101", 2020, 200.25],
        )
        assert db.table_exists("panel_demo")
        rows = db.fetchall("SELECT region_code, gdp FROM panel_demo ORDER BY region_code")
        assert rows == [("110101", 100.5), ("310101", 200.25)]

        df = db.fetch_df("SELECT COUNT(*) AS cnt, SUM(gdp) AS total_gdp FROM panel_demo")
        assert int(df.loc[0, "cnt"]) == 2
        assert float(df.loc[0, "total_gdp"]) == pytest.approx(300.75)

    # 2. 验证持久化文件模式 DuckDB
    db_file = tmp_path / "nested" / "test_chinaecon.duckdb"
    with DuckDBManager(db_file) as persistent_db:
        persistent_db.execute("CREATE TABLE meta (k VARCHAR, v VARCHAR)")
        persistent_db.execute("INSERT INTO meta VALUES ('phase', '0')")
    assert db_file.exists()

    # 3. 验证 SHA-256 工具与标准库 hashlib 完全一致
    sample_file = tmp_path / "sample_panel.csv"
    payload = "region_code,year,value\n110101,2020,42.5\n".encode("utf-8")
    sample_file.write_bytes(payload)

    expected_hash = hashlib.sha256(payload).hexdigest()
    assert compute_bytes_sha256(payload) == expected_hash
    assert compute_text_sha256(payload.decode("utf-8")) == expected_hash
    assert compute_file_sha256(sample_file) == expected_hash

    with pytest.raises(FileNotFoundError):
        compute_file_sha256(tmp_path / "does_not_exist.csv")


def test_core_contracts_and_strict_audit_invariant(tmp_path: Path) -> None:
    """验证配置、制品引用、严格审计模式（禁止静默丢弃）与 MCP 占位实例。"""
    settings = Settings(project_root=tmp_path)
    assert settings.data_dir == tmp_path / "data"
    assert settings.seeds_dir == tmp_path / "data" / "seeds"
    assert settings.strict_audit_mode is True

    sample_file = tmp_path / "raw.csv"
    sample_file.write_text("id\n1\n", encoding="utf-8")
    artifact = DataArtifactRef.from_file(
        artifact_id="raw_001",
        file_path=sample_file,
        sha256=compute_file_sha256(sample_file),
        row_count=1,
    )
    assert len(artifact.sha256) == 64

    report = AuditReport(
        run_id="run_phase0_001",
        module="core",
        input_artifacts=[artifact],
        total_input_rows=1,
        total_output_rows=1,
        unmatched_rows=0,
        dropped_rows=0,
    )
    assert report.dropped_rows == 0

    # 严格审计模式下若出现 dropped_rows > 0 必须触发校验失败
    with pytest.raises(ValidationError):
        AuditReport(
            run_id="run_phase0_bad",
            module="core",
            total_input_rows=10,
            total_output_rows=9,
            dropped_rows=1,
            strict_audit_mode=True,
        )

    mcp = create_mcp_server()
    assert mcp.name == "ChinaEconOS"


def test_capture_cli_help_screenshot() -> None:
    """调用 scripts/capture_artifact.py 截取 chinaecon --help 并校验 PNG 产物。"""
    screenshot_path = PROJECT_ROOT / "docs" / "screenshots" / "01_phase0_cli_help.png"
    completed = subprocess.run(
        [
            sys.executable,
            str(CAPTURE_SCRIPT),
            "capture-cli",
            "chinaecon --help",
            "--output",
            str(screenshot_path),
            "--title",
            "ChinaEconOS CLI — chinaecon --help",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert completed.returncode == 0, (
        f"capture_artifact.py 执行失败:\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
    )
    assert screenshot_path.exists(), f"未找到预期截图文件: {screenshot_path}"
    data = screenshot_path.read_bytes()
    assert len(data) > 5_000, f"截图文件体积异常过小: {len(data)} bytes"
    assert data.startswith(PNG_MAGIC_BYTES), "输出文件不是有效的 PNG 格式"
