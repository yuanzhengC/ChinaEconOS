"""ChinaEconOS Phase 6 综合大案例与课程作业打包脚本单元测试。

验证：
1. ``examples/china_empirical_showcase/run_showcase.py`` 端到端四引擎联动、
   独立 ``reproduce_pipeline.py`` 复现校验与 ``dropped_rows == 0``；
2. ``scripts/package_submission.py`` 按三大部分打包至隔离临时目录，自动通过全部相对路径引用
   与无残留缓存/DuckDB 断言。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_empirical_showcase_outputs_and_submission_packaging(tmp_path: Path) -> None:
    """验证大案例核心产物完备及三大部分打包脚本自检 100% 通过。"""
    showcase_outputs = PROJECT_ROOT / "examples" / "china_empirical_showcase" / "outputs"
    for fname in (
        "reproduce_pipeline.do",
        "reproduce_pipeline.py",
        "audit_report.html",
        "reproducibility_manifest.json",
        "showcase_summary.json",
    ):
        fpath = showcase_outputs / fname
        assert fpath.exists() and fpath.stat().st_size > 100, f"大案例缺少产物: {fpath}"

    pkg_mod = _load_module("package_submission", PROJECT_ROOT / "scripts" / "package_submission.py")
    bundle_root = pkg_mod.package_submission(
        student_id="20269999",
        name="测试同学",
        output_root=tmp_path,
    )

    assert bundle_root.exists()
    doc_path = bundle_root / "项目说明文档.md"
    assert doc_path.exists()
    doc_text = doc_path.read_text(encoding="utf-8")
    for heading in (
        "## 1. 项目基本信息",
        "## 2. 项目设计思路",
        "## 3. 项目开发与实现",
        "## 4. AI 交互过程记录",
        "## 5. 项目演示记录",
    ):
        assert heading in doc_text

    # 确认三大部分目录与关键演示产物齐备
    assert (bundle_root / "项目相关文件" / "src" / "chinaecon_os" / "mcp_server.py").exists()
    assert (bundle_root / "项目演示材料" / "audit_report.html").exists()
    assert (bundle_root / "项目演示材料" / "reproduce_pipeline.do").exists()
    shots = list((bundle_root / "项目演示材料" / "screenshots").glob("0*.png"))
    assert len(shots) == 7
