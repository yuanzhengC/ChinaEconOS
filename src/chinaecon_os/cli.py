"""ChinaEconOS 统一命令行入口（``chinaecon``）。

基于 ``typer`` + ``rich`` 构建，在 Phase 0 提供系统诊断与四大引擎子命令占位。
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from chinaecon_os import __version__
from chinaecon_os.core.config import get_settings

console = Console()

app = typer.Typer(
    name="chinaecon",
    help=(
        "[bold cyan]ChinaEconOS[/bold cyan] — 中国实证研究「时空与实体数据操作系统」统一 CLI。\n\n"
        "原则：确定性优先 · 全链路可审计 · 禁止静默丢弃数据。"
    ),
    rich_markup_mode="rich",
    no_args_is_help=True,
    add_completion=False,
)

geo_app = typer.Typer(
    help="[bold]geo_lineage[/bold] — 中国行政区划时空演化与跨年面板映射引擎（预留）",
    rich_markup_mode="rich",
    no_args_is_help=True,
)
entity_app = typer.Typer(
    help="[bold]entity_resolver[/bold] — 中国经济微观实体统一解析与跨库对齐引擎（预留）",
    rich_markup_mode="rich",
    no_args_is_help=True,
)
survey_app = typer.Typer(
    help="[bold]survey_harmonizer[/bold] — 微观家户与企业追踪调查跨波次变量协调引擎（预留）",
    rich_markup_mode="rich",
    no_args_is_help=True,
)
lineage_app = typer.Typer(
    help="[bold]lineage_compiler[/bold] — 数据血缘编译与可复现复制包编译器（预留）",
    rich_markup_mode="rich",
    no_args_is_help=True,
)

app.add_typer(geo_app, name="geo")
app.add_typer(entity_app, name="entity")
app.add_typer(survey_app, name="survey")
app.add_typer(lineage_app, name="lineage")


def _print_placeholder(engine_name: str, summary: str) -> None:
    """输出统一的 Phase 0 模块占位提示。"""
    console.print(
        Panel.fit(
            f"[bold yellow]{engine_name}[/bold yellow] 当前处于 Phase 0 脚手架预留状态。\n"
            f"规划职责：{summary}",
            title="ChinaEconOS · 模块占位",
            border_style="yellow",
        )
    )


@app.command("info")
def info() -> None:
    """查看 ChinaEconOS 版本、工作区配置与四大引擎就绪状态。"""
    settings = get_settings()

    table = Table(
        title=f"ChinaEconOS v{__version__} 系统状态总览",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("模块 / 组件", style="bold white", no_wrap=True)
    table.add_column("状态", style="green")
    table.add_column("说明", style="dim")

    table.add_row("core (config / db / models)", "Ready", "Pydantic v2 契约、DuckDB 与 SHA-256 工具就绪")
    table.add_row("geo_lineage", "Placeholder", "行政区划时空谱系映射引擎（Phase 1 起实现）")
    table.add_row("entity_resolver", "Placeholder", "微观企业与经济实体跨库解析引擎（预留）")
    table.add_row("survey_harmonizer", "Placeholder", "微观追踪调查跨波次协调引擎（预留）")
    table.add_row("lineage_compiler", "Placeholder", "数据血缘图谱与审稿级复现包编译器（预留）")
    table.add_row("mcp_server", "Placeholder", "FastMCP 工具服务入口（Phase 0 最小健康检查）")

    console.print(table)
    console.print(
        Panel.fit(
            f"项目根目录: [cyan]{settings.project_root}[/cyan]\n"
            f"种子码表目录: [cyan]{settings.seeds_dir}[/cyan]\n"
            f"严格审计模式: [bold green]{settings.strict_audit_mode}[/bold green]",
            title="运行环境配置",
            border_style="cyan",
        )
    )


@app.command("mcp")
def mcp_status() -> None:
    """查看 MCP Server 占位模块状态。"""
    _print_placeholder("mcp_server", "通过 FastMCP 暴露 ChinaEconOS 四大引擎能力给 AI Agent。")


@geo_app.command("status")
def geo_status() -> None:
    """查看 geo_lineage 引擎状态。"""
    _print_placeholder("geo_lineage", "中国行政区划 GB/T 2260 跨年代码谱系映射与口径统一。")


@entity_app.command("status")
def entity_status() -> None:
    """查看 entity_resolver 引擎状态。"""
    _print_placeholder("entity_resolver", "工商/上市/工企/海关/专利等微观主体确定性优先匹配。")


@survey_app.command("status")
def survey_status() -> None:
    """查看 survey_harmonizer 引擎状态。"""
    _print_placeholder("survey_harmonizer", "CFPS/CHFS/CHARLS 等跨波次变量协调与缺失编码审计。")


@lineage_app.command("status")
def lineage_status() -> None:
    """查看 lineage_compiler 引擎状态。"""
    _print_placeholder("lineage_compiler", "端到端 SHA-256 数据血缘图谱与学术复现包编译。")


if __name__ == "__main__":
    app()
