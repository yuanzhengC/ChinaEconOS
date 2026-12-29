"""``lineage_compiler``：全链路不可变数据血缘账本、双语言透明代码编译器与离线 HTML 审计报告引擎。

核心能力：
1. 不可变数据血缘账本（``ledger.py``）：基于 ``DuckDBManager`` 持久化记录每次运行与步骤 DAG、
   SHA-256 指纹、参数快照与严格不变量（``dropped_rows == 0``）；
2. 双语言透明代码编译器（``compiler.py``）：基于 Jinja2 一键编译脱离框架也可独立运行的
   Stata 17/18 脚本（``reproduce_pipeline.do``）与纯 Pandas 脚本（``reproduce_pipeline.py``）；
3. 顶刊附录级离线 HTML 审计报告（``report_generator.py``）：单文件零外网 CDN 依赖，
   含内联 SVG 血缘 DAG 流程图、匹配率柱状图、分引擎明细与 SHA-256 指纹清单。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from chinaecon_os.core.db import compute_file_sha256
from chinaecon_os.lineage_compiler.compiler import (
    CompiledScriptsResult,
    compile_replication_scripts,
    render_python_script,
    render_stata_do,
)
from chinaecon_os.lineage_compiler.ledger import (
    EngineType,
    LineageLedger,
    RunRecord,
    RunStatus,
    StepRecord,
    default_ledger_db_path,
)
from chinaecon_os.lineage_compiler.report_generator import (
    build_dag_svg,
    build_quality_bar_svg,
    generate_html_audit_report,
    render_html_audit_report,
)


@dataclass(slots=True)
class ReplicationBundleResult:
    """一键导出学术复现包完整产物集合。"""

    output_dir: Path
    stata_do_path: Path
    stata_do_sha256: str
    python_py_path: Path
    python_py_sha256: str
    html_report_path: Path
    html_report_sha256: str
    manifest_json_path: Path


def export_replication_bundle(
    run: RunRecord,
    output_dir: str | Path,
) -> ReplicationBundleResult:
    """为指定血缘运行记录一键编译导出完整学术复现包。

    输出文件：
    - ``reproduce_pipeline.do``（独立 Stata 17/18 复现脚本）
    - ``reproduce_pipeline.py``（独立纯 Pandas 复现脚本）
    - ``audit_report.html``（离线单文件顶刊附录级 HTML 审计报告，含脚本 SHA-256 指纹）
    - ``reproducibility_manifest.json``（符合冻结 ``ReproducibilityManifest`` 契约的 JSON 清单）
    """
    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    scripts = compile_replication_scripts(run=run, output_dir=out_dir)

    script_artifacts = [
        {
            "name": scripts.stata_do_path.name,
            "path": str(scripts.stata_do_path),
            "row_count": len(scripts.stata_do_path.read_text(encoding="utf-8").splitlines()),
            "sha256": scripts.stata_do_sha256,
        },
        {
            "name": scripts.python_py_path.name,
            "path": str(scripts.python_py_path),
            "row_count": len(scripts.python_py_path.read_text(encoding="utf-8").splitlines()),
            "sha256": scripts.python_py_sha256,
        },
    ]

    html_path = generate_html_audit_report(
        run=run,
        output_path=out_dir / "audit_report.html",
        extra_script_artifacts=script_artifacts,
    )
    html_sha = compute_file_sha256(html_path)

    manifest = run.to_manifest()
    manifest_path = out_dir / "reproducibility_manifest.json"
    manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    return ReplicationBundleResult(
        output_dir=out_dir,
        stata_do_path=scripts.stata_do_path,
        stata_do_sha256=scripts.stata_do_sha256,
        python_py_path=scripts.python_py_path,
        python_py_sha256=scripts.python_py_sha256,
        html_report_path=html_path,
        html_report_sha256=html_sha,
        manifest_json_path=manifest_path,
    )


__all__ = [
    "CompiledScriptsResult",
    "EngineType",
    "LineageLedger",
    "ReplicationBundleResult",
    "RunRecord",
    "RunStatus",
    "StepRecord",
    "build_dag_svg",
    "build_quality_bar_svg",
    "compile_replication_scripts",
    "default_ledger_db_path",
    "export_replication_bundle",
    "generate_html_audit_report",
    "render_html_audit_report",
    "render_python_script",
    "render_stata_do",
]
