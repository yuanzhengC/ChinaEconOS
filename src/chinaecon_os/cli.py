"""ChinaEconOS 统一命令行入口（``chinaecon``）。

基于 ``typer`` + ``rich`` 构建：
- Phase 0：系统诊断与各引擎命令框架；
- Phase 1：完整接入 ``chinaecon geo trace`` 与 ``chinaecon geo align`` 时序行政区划血缘引擎。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from chinaecon_os import __version__
from chinaecon_os.core.config import get_settings
from chinaecon_os.core.db import compute_file_sha256
from chinaecon_os.geo_lineage import (
    AdcodeLineageGraph,
    CardinalityType,
    ChangeType,
    SplitPolicy,
    align_panel,
)

console = Console()

_CHANGE_TYPE_STYLES: dict[ChangeType, str] = {
    ChangeType.RENAME: "bold blue",
    ChangeType.UPGRADE: "bold green",
    ChangeType.MERGE: "bold yellow",
    ChangeType.SPLIT: "bold magenta",
    ChangeType.REASSIGN: "bold cyan",
    ChangeType.UNCHANGED: "dim white",
}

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
    help="[bold]geo_lineage[/bold] — 中国历史行政区划时序血缘图谱与面板对齐引擎",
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
    """输出统一的模块预留占位提示。"""
    console.print(
        Panel.fit(
            f"[bold yellow]{engine_name}[/bold yellow] 当前处于脚手架预留状态。\n"
            f"规划职责：{summary}",
            title="ChinaEconOS · 模块占位",
            border_style="yellow",
        )
    )


def _load_geo_graph(
    catalog_csv: Path | None = None,
    transitions_csv: Path | None = None,
) -> AdcodeLineageGraph:
    """加载默认种子图谱，并可选叠加用户传入的外部民政部国标码 CSV。"""
    graph = AdcodeLineageGraph.from_seeds()
    if catalog_csv is not None:
        graph.load_catalog_csv(catalog_csv)
    if transitions_csv is not None:
        graph.load_transitions_csv(transitions_csv)
    return graph


@app.command("info")
def info() -> None:
    """查看 ChinaEconOS 版本、工作区配置与四大引擎就绪状态。"""
    settings = get_settings()
    geo_graph = AdcodeLineageGraph.from_seeds()

    table = Table(
        title=f"ChinaEconOS v{__version__} 系统状态总览",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("模块 / 组件", style="bold white", no_wrap=True)
    table.add_column("状态", style="green")
    table.add_column("说明", style="dim")

    table.add_row("core (config / db / models)", "Ready", "Pydantic v2 契约、DuckDB 与 SHA-256 工具就绪")
    table.add_row(
        "geo_lineage",
        "Ready (MVP)",
        f"内置 {geo_graph.catalog_count} 条目录与 {geo_graph.transition_count} 条历年变迁规则，支持追踪/对齐/空间权重",
    )
    table.add_row("entity_resolver", "Placeholder", "微观企业与经济实体跨库解析引擎（Phase 2 规划）")
    table.add_row("survey_harmonizer", "Placeholder", "微观追踪调查跨波次协调引擎（Phase 3 规划）")
    table.add_row("lineage_compiler", "Placeholder", "数据血缘图谱与审稿级复现包编译器（Phase 4 规划）")
    table.add_row("mcp_server", "Placeholder", "FastMCP 工具服务入口（最小健康检查占位）")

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
    """查看 geo_lineage 引擎与内置历史行政区划种子库统计信息。"""
    graph = AdcodeLineageGraph.from_seeds()
    counts_by_type: dict[str, int] = {}
    for rule in graph.transitions:
        counts_by_type[rule.change_type.value] = counts_by_type.get(rule.change_type.value, 0) + 1

    summary_lines = [
        f"已加载标准区划目录条目: [bold cyan]{graph.catalog_count}[/bold cyan]",
        f"已加载 1995–2025 历史变迁规则: [bold cyan]{graph.transition_count}[/bold cyan]",
        "变迁类型分布: "
        + " · ".join(f"[bold]{k}[/bold]={v}" for k, v in sorted(counts_by_type.items())),
    ]
    console.print(
        Panel.fit(
            "\n".join(summary_lines),
            title="geo_lineage · 引擎就绪",
            border_style="green",
        )
    )


@geo_app.command("trace")
def geo_trace(
    region: str = typer.Argument(..., help="6 位国标码或行政区划地名（支持脏地名，如“巢湖市”“宣武”“长安县”）。"),
    from_year: int = typer.Option(..., "--from-year", "-f", help="源口径年份（例如 2005）。"),
    to_year: int = typer.Option(..., "--to-year", "-t", help="目标口径年份（例如 2020）。"),
    province: str | None = typer.Option(None, "--province", "-p", help="可选省份上下文，用于同名县区消歧。"),
    extra_catalog: Path | None = typer.Option(None, "--extra-catalog", help="可选外部扩展区划目录 CSV。"),
    extra_transitions: Path | None = typer.Option(None, "--extra-transitions", help="可选外部扩展变迁规则 CSV。"),
) -> None:
    """使用 Rich Tree 在终端美观打印行政区划完整时空血缘演变路径与重分配权重。"""
    graph = _load_geo_graph(extra_catalog, extra_transitions)
    result = graph.trace(
        code_or_name=region,
        source_year=from_year,
        target_year=to_year,
        province=province,
    )

    direction_label = {
        "forward": "前向对齐 (Forward)",
        "backward": "后向回溯 (Backward)",
        "same_year": "同年直查 (Same Year)",
    }[result.direction]

    if result.cardinality == CardinalityType.UNMATCHED:
        console.print(
            Panel.fit(
                f"[bold red]解析状态: {result.status.value.upper()}[/bold red]\n"
                f"输入查询: [yellow]{result.query}[/yellow] ({from_year} → {to_year})\n"
                f"诊断说明: {result.disambiguation_note}",
                title="geo_lineage · 血缘追踪未命中",
                border_style="red",
            )
        )
        return

    header_text = (
        f"源区划解析: [bold cyan]{result.resolved_source_code}[/bold cyan] "
        f"[bold white]{result.resolved_source_name}[/bold white] "
        f"([dim]{result.resolved_province}[/dim])\n"
        f"追踪区间: [bold]{from_year}年 → {to_year}年[/bold] · {direction_label}\n"
        f"映射基数: [bold magenta]{result.cardinality.value}[/bold magenta]   "
        f"确定性状态: [bold green]{result.status.value}[/bold green]   "
        f"终端分支数: [bold]{len(result.branches)}[/bold]"
    )
    console.print(Panel.fit(header_text, title="ChinaEconOS · 行政区划时序血缘图谱", border_style="cyan"))

    root_label = (
        f"[bold cyan]{result.resolved_source_code}[/bold cyan] "
        f"[bold white]{result.resolved_source_name}[/bold white] "
        f"[dim]({from_year}年 · {result.resolved_province})[/dim]"
    )
    tree = Tree(root_label)

    for idx, branch in enumerate(result.branches, start=1):
        branch_parent = tree
        if not branch.steps:
            branch_parent.add(
                f"[dim]无行政区划变更（保持延续）[/dim] → "
                f"[bold green]{branch.target_code} {branch.target_name}[/bold green] "
                f"[dim]({to_year}年 · 权重={branch.cumulative_weight:.2f})[/dim]"
            )
            continue

        for step in branch.steps:
            badge_style = _CHANGE_TYPE_STYLES.get(step.change_type, "bold white")
            arrow = "→" if step.direction == "forward" else "←"
            doc_str = f" · [dim]{step.source_doc}[/dim]" if step.source_doc else ""
            weight_str = f" · [bold magenta]权重={step.weight:.2f}[/bold magenta]"
            step_label = (
                f"[{badge_style}][{step.change_type.value}][/{badge_style}] "
                f"[bold yellow]{step.effective_year}年[/bold yellow] "
                f"{step.from_code} {step.from_name} {arrow} "
                f"[bold white]{step.to_code} {step.to_name}[/bold white]"
                f"{weight_str}{doc_str}"
            )
            node = branch_parent.add(step_label)
            if step.notes:
                node.add(f"[dim]说明：{step.notes}[/dim]")
            branch_parent = node

        terminal_tag = (
            "[bold magenta]⚠ 一拆多终端[/bold magenta]"
            if branch.is_ambiguous_split
            else "[bold green]✓ 目标口径[/bold green]"
        )
        branch_parent.add(
            f"{terminal_tag} [bold green]{branch.target_code} {branch.target_name}[/bold green] "
            f"({to_year}年 · 累计权重=[bold cyan]{branch.cumulative_weight:.2f}[/bold cyan] · 分支#{idx})"
        )

    console.print(tree)

    if any(b.is_ambiguous_split for b in result.branches):
        total_w = sum(b.cumulative_weight for b in result.branches)
        console.print(
            Panel.fit(
                f"[bold magenta]一拆多审计提示（1-to-N）[/bold magenta]："
                f"累计分配权重之和 = [bold green]{total_w:.2f}[/bold green]。\n"
                "在面板对齐 `chinaecon geo align` 时可显式指定 "
                "`--split-policy proportional|flag|drop`，严禁静默丢弃。",
                border_style="magenta",
            )
        )


@geo_app.command("align")
def geo_align(
    input_csv: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="待对齐的原始面板 CSV 文件路径。",
    ),
    region_col: str = typer.Option(..., "--region-col", help="行政区划列名（国标码或地名）。"),
    year_col: str = typer.Option(..., "--year-col", help="年份列名。"),
    target_year: int = typer.Option(..., "--target-year", help="目标统一基准口径年份。"),
    output: Path = typer.Option(..., "--output", "-o", help="对齐后面板 CSV 输出路径。"),
    value_cols: str | None = typer.Option(
        None,
        "--value-cols",
        help="逗号分隔的数值列名（用于合并求和与一拆多按权分摊），如 'gdp,population'。",
    ),
    province_col: str | None = typer.Option(None, "--province-col", help="可选省份列名，用于同名消歧。"),
    split_policy: SplitPolicy = typer.Option(
        SplitPolicy.PROPORTIONAL,
        "--split-policy",
        help="一拆多（1-to-N）处理策略：proportional / drop / flag。",
    ),
    crosswalk_out: Path | None = typer.Option(None, "--crosswalk-out", help="可选 Crosswalk 映射表 CSV 导出路径。"),
    audit_json: Path | None = typer.Option(None, "--audit-json", help="可选严格审计报告 JSON 导出路径。"),
    extra_catalog: Path | None = typer.Option(None, "--extra-catalog", help="可选外部扩展区划目录 CSV。"),
    extra_transitions: Path | None = typer.Option(None, "--extra-transitions", help="可选外部扩展变迁规则 CSV。"),
) -> None:
    """将面板 CSV 按指定目标基准年份统一对齐，并输出可审计统计摘要。"""
    input_sha256 = compute_file_sha256(input_csv)
    df = pd.read_csv(input_csv, dtype={region_col: str})
    parsed_value_cols = (
        [c.strip() for c in value_cols.split(",") if c.strip()]
        if value_cols
        else []
    )

    graph = _load_geo_graph(extra_catalog, extra_transitions)
    result = align_panel(
        df=df,
        region_col=region_col,
        year_col=year_col,
        target_year=target_year,
        value_cols=parsed_value_cols,
        split_policy=split_policy,
        province_col=province_col,
        graph=graph,
    )

    output_path = output.expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.aligned_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    output_sha256 = compute_file_sha256(output_path)

    if crosswalk_out is not None:
        cw_path = crosswalk_out.expanduser().resolve()
        cw_path.parent.mkdir(parents=True, exist_ok=True)
        result.crosswalk_df.to_csv(cw_path, index=False, encoding="utf-8-sig")

    if audit_json is not None:
        aj_path = audit_json.expanduser().resolve()
        aj_path.parent.mkdir(parents=True, exist_ok=True)
        aj_path.write_text(result.audit.model_dump_json(indent=2), encoding="utf-8")

    audit = result.audit
    table = Table(
        title=f"geo_lineage 面板对齐审计报告（基准年={target_year}）",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("审计指标", style="bold white")
    table.add_column("数值 / 指纹", style="green")

    table.add_row("输入面板总行数", str(audit.total_input_rows))
    table.add_row("成功解析匹配行数", f"{audit.matched_rows} ({audit.match_rate:.1%})")
    table.add_row("涉及历史区划变迁记录数", str(audit.changed_region_rows))
    table.add_row("涉及一拆多（1-to-N）记录数", str(audit.split_event_rows))
    table.add_row("一拆多策略 / 显式隔离剔除数", f"{audit.split_policy.value} / {audit.excluded_split_rows}")
    table.add_row("未匹配或同名歧义记录数（已保留）", str(audit.unmatched_row_count))
    table.add_row("静默丢弃行数 (dropped_rows)", f"[bold green]{audit.audit_report.dropped_rows}[/bold green]")
    table.add_row("输入文件 SHA-256", input_sha256[:16] + "...")
    table.add_row("输出文件 SHA-256", output_sha256[:16] + "...")

    console.print(table)
    console.print(f"[bold green]对齐结果已保存至:[/bold green] {output_path}")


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
