"""ChinaEconOS 统一命令行入口（``chinaecon``）。

基于 ``typer`` + ``rich`` 构建：
- Phase 0：系统诊断与各引擎命令框架；
- Phase 1：完整接入 ``chinaecon geo trace`` 与 ``chinaecon geo align`` 时序行政区划血缘引擎；
- Phase 2：完整接入 ``chinaecon entity status / normalize / match`` 企业实体消歧引擎；
- Phase 3：完整接入 ``chinaecon survey status / profile / harmonize`` 微观调查跨期对齐与异常探针引擎；
- Phase 4：完整接入 ``chinaecon lineage status / history / export`` 不可变血缘账本与双语言复现包编译器。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import typer
import yaml
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from chinaecon_os import __version__
from chinaecon_os.core.config import get_settings
from chinaecon_os.core.db import compute_file_sha256
from chinaecon_os.core.models import DataArtifactRef
from chinaecon_os.entity_resolver import (
    EntityMatcher,
    FirmAliasGraph,
    normalize_firm_name,
)
from chinaecon_os.geo_lineage import (
    AdcodeLineageGraph,
    CardinalityType,
    ChangeType,
    SplitPolicy,
    align_panel,
)
from chinaecon_os.lineage_compiler import (
    LineageLedger,
    default_ledger_db_path,
    export_replication_bundle,
)
from chinaecon_os.mcp_server import (
    MCP_TOOL_CATALOG,
    create_mcp_server,
    main as run_mcp_server_main,
)
from chinaecon_os.survey_harmonizer import (
    ContaminationRisk,
    ProbeSeverity,
    harmonize_from_yaml,
    profile_survey_file,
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
    help="[bold]entity_resolver[/bold] — 中文企业与机构多源实体消歧与三级置信度仲裁引擎",
    rich_markup_mode="rich",
    no_args_is_help=True,
)
survey_app = typer.Typer(
    help="[bold]survey_harmonizer[/bold] — 微观调查数据跨期语义对齐与确定性异常探针引擎",
    rich_markup_mode="rich",
    no_args_is_help=True,
)
lineage_app = typer.Typer(
    help="[bold]lineage_compiler[/bold] — 不可变数据血缘账本、双语言透明复现脚本与离线 HTML 审计报告引擎",
    rich_markup_mode="rich",
    no_args_is_help=True,
)
mcp_app = typer.Typer(
    help="[bold]mcp_server[/bold] — AI Agent 原生接入层（FastMCP 8 工具 · Domain Skills · Slash Workflows）",
    rich_markup_mode="rich",
    no_args_is_help=True,
)

app.add_typer(geo_app, name="geo")
app.add_typer(entity_app, name="entity")
app.add_typer(survey_app, name="survey")
app.add_typer(lineage_app, name="lineage")
app.add_typer(mcp_app, name="mcp")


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
    alias_graph = FirmAliasGraph.from_seeds()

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
    table.add_row(
        "entity_resolver",
        "Ready (MVP)",
        f"内置 {alias_graph.canonical_entity_count} 家企业 {alias_graph.record_count} 条曾用名/USCC 别名，支持三级仲裁与分支隔离",
    )
    table.add_row(
        "survey_harmonizer",
        "Ready (MVP)",
        "支持 .csv/.dta 标签剖析、YAML 跨期对齐与 4 项确定性跨期异常探针（单位/量表/漂移/缺失码）",
    )
    table.add_row(
        "lineage_compiler",
        "Ready (MVP)",
        "DuckDB 不可变血缘账本、Stata(.do)/Python(.py) 透明代码编译与离线 HTML 审计报告",
    )
    table.add_row(
        "mcp_server",
        "Ready (FastMCP)",
        f"已注册 {len(MCP_TOOL_CATALOG)} 个防上下文爆炸原子工具，支持 Antigravity / Claude Code stdio 接入",
    )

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


def _parse_markdown_frontmatter(md_path: Path) -> dict[str, str]:
    """解析 Markdown 文件顶部的 YAML Frontmatter（提取 name / description）。"""
    text = md_path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    try:
        parsed = yaml.safe_load(parts[1]) or {}
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items() if v is not None}
    except Exception:
        return {}
    return {}


@mcp_app.command("status")
def mcp_status() -> None:
    """用 Rich 表格展示已注册的 8 个 FastMCP 工具清单及本地 Skills / Workflows 资产总览。"""
    settings = get_settings()
    project_root = settings.project_root
    assert project_root is not None

    # 动态实例化 FastMCP 并核验工具注册状态
    server = create_mcp_server()
    mcp_config_path = project_root / ".agents" / "mcp_config.json"
    mcp_exe_path = project_root / ".venv" / "Scripts" / "chinaecon-mcp.exe"
    skills_root = project_root / ".agents" / "skills"
    workflows_root = project_root / ".agents" / "workflows"

    skill_files = sorted(skills_root.glob("*/SKILL.md")) if skills_root.exists() else []
    workflow_files = sorted(workflows_root.glob("*.md")) if workflows_root.exists() else []

    header_lines = [
        f"服务名称: [bold cyan]{server.name}[/bold cyan] v{__version__}   "
        f"传输协议: [bold green]stdio (FastMCP)[/bold green]   "
        f"防上下文爆炸策略: [bold green]Top-K 摘要 + 磁盘落盘[/bold green]",
        f"可执行入口: [cyan]{mcp_exe_path.name}[/cyan] "
        f"({'[bold green]已安装[/bold green]' if mcp_exe_path.exists() else '[bold yellow]未生成[/bold yellow]'})   "
        f"MCP 配置: [cyan].agents/mcp_config.json[/cyan] "
        f"({'[bold green]已就绪[/bold green]' if mcp_config_path.exists() else '[bold yellow]缺失[/bold yellow]'})",
        f"AI 原生资产汇总: [bold cyan]{len(MCP_TOOL_CATALOG)}[/bold cyan] 个 MCP 工具 · "
        f"[bold magenta]{len(skill_files)}[/bold magenta] 个经管领域 Skills · "
        f"[bold yellow]{len(workflow_files)}[/bold yellow] 个 Slash Workflows",
    ]
    console.print(
        Panel.fit(
            "\n".join(header_lines),
            title="ChinaEconOS · AI 原生接入层（FastMCP + Skills + Workflows）",
            border_style="cyan",
        )
    )

    # 1. 已注册的 8 个 MCP 工具总览表
    tools_table = Table(
        title=f"已注册 FastMCP 原子工具清单（共 {len(MCP_TOOL_CATALOG)} 个）",
        show_header=True,
        show_lines=True,
        header_style="bold cyan",
    )
    tools_table.add_column("#", justify="right", style="dim", no_wrap=True)
    tools_table.add_column("MCP 工具名称", style="bold green", no_wrap=True)
    tools_table.add_column("所属引擎", style="bold magenta", no_wrap=True)
    tools_table.add_column("关键参数与核心能力", style="white", overflow="fold")

    for idx, desc in enumerate(MCP_TOOL_CATALOG, start=1):
        tools_table.add_row(
            str(idx),
            desc.name,
            desc.engine,
            f"{desc.summary}\n[dim]签名: {desc.name}{desc.signature}[/dim]",
        )
    console.print(tools_table)

    # 2. 本地 .agents/skills/ 经管领域 Skills 资产表
    skills_table = Table(
        title=f"本地经管领域 Skills 资产（.agents/skills/ · 共 {len(skill_files)} 个）",
        show_header=True,
        show_lines=True,
        header_style="bold magenta",
    )
    skills_table.add_column("Skill 名称", style="bold cyan", no_wrap=True)
    skills_table.add_column("文件路径", style="dim", no_wrap=True)
    skills_table.add_column("适用场景与领域职责", style="white", overflow="fold")

    if skill_files:
        for sf in skill_files:
            fm = _parse_markdown_frontmatter(sf)
            skill_name = fm.get("name") or sf.parent.name
            skill_desc = fm.get("description") or "（未声明 description）"
            rel_path = sf.relative_to(project_root).as_posix()
            skills_table.add_row(skill_name, rel_path, skill_desc)
    else:
        skills_table.add_row("[dim]暂无[/dim]", ".agents/skills/", "[dim]尚未创建领域 Skill[/dim]")
    console.print(skills_table)

    # 3. 本地 .agents/workflows/ Slash Workflows 资产表
    wf_table = Table(
        title=f"本地 Slash Workflows 资产（.agents/workflows/ · 共 {len(workflow_files)} 个）",
        show_header=True,
        show_lines=True,
        header_style="bold yellow",
    )
    wf_table.add_column("Slash 命令", style="bold yellow", no_wrap=True)
    wf_table.add_column("文件路径", style="dim", no_wrap=True)
    wf_table.add_column("工作流说明", style="white", overflow="fold")

    if workflow_files:
        for wf in workflow_files:
            fm = _parse_markdown_frontmatter(wf)
            wf_desc = fm.get("description") or "（未声明 description）"
            rel_path = wf.relative_to(project_root).as_posix()
            wf_table.add_row(f"/{wf.stem}", rel_path, wf_desc)
    else:
        wf_table.add_row("[dim]暂无[/dim]", ".agents/workflows/", "[dim]尚未创建工作流[/dim]")
    console.print(wf_table)


@mcp_app.command("serve")
def mcp_serve() -> None:
    """启动 ChinaEconOS 本地 stdio FastMCP 服务器（等价于 chinaecon-mcp）。"""
    run_mcp_server_main()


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
    """查看 entity_resolver 引擎与内置企业别名种子库统计信息。"""
    alias_graph = FirmAliasGraph.from_seeds()
    console.print(
        Panel.fit(
            f"已加载标准企业实体数: [bold cyan]{alias_graph.canonical_entity_count}[/bold cyan]\n"
            f"已加载曾用名/简称/USCC 别名记录: [bold cyan]{alias_graph.record_count}[/bold cyan]\n"
            "核心特性: 确定性结构拆解 · 总分公司硬隔离 · 跨省同名惩罚 · Tier 3 灰区复核闭环",
            title="entity_resolver · 引擎就绪",
            border_style="green",
        )
    )


@entity_app.command("normalize")
def entity_normalize(
    name: str = typer.Argument(..., help="待归一化与结构化拆解的中文企业/机构名称。"),
    extra_aliases: Path | None = typer.Option(None, "--extra-aliases", help="可选外部扩展企业别名 CSV。"),
) -> None:
    """使用 Rich 表格展示中文企业名称确定性归一化与结构化拆解结果。"""
    parsed = normalize_firm_name(name)
    alias_graph = FirmAliasGraph.from_seeds()
    if extra_aliases is not None:
        alias_graph.load_aliases_csv(extra_aliases)
    alias_hit = alias_graph.resolve_canonical(parsed)

    table = Table(
        title="ChinaEconOS · 中文企业名称结构化拆解",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("解析字段", style="bold white", no_wrap=True)
    table.add_column("解析结果", style="green")

    table.add_row("原始名称 (raw_name)", parsed.raw_name)
    table.add_row("标准归一化名 (normalized_name)", f"[bold cyan]{parsed.normalized_name}[/bold cyan]")
    table.add_row(
        "行政区划前缀 (province_city / code)",
        f"{parsed.province_city or '—'} ({parsed.province_code or '—'})",
    )
    table.add_row("核心字号 (brand_core)", f"[bold yellow]{parsed.brand_core or '—'}[/bold yellow]")
    table.add_row("行业描述 (industry_desc)", parsed.industry_desc or "—")
    table.add_row("法定组织形式 (org_suffix)", parsed.org_suffix or "—")
    branch_str = (
        f"[bold magenta]True ({parsed.branch_label})[/bold magenta]"
        if parsed.is_branch
        else "[dim]False[/dim]"
    )
    table.add_row("是否分支机构 (is_branch)", branch_str)
    if parsed.parent_normalized_name:
        table.add_row("母公司诊断名 (严禁自动合并)", f"[yellow]{parsed.parent_normalized_name}[/yellow]")
    if alias_hit is not None:
        table.add_row(
            "谱系图锚定 (canonical_name / USCC)",
            f"[bold green]{alias_hit.canonical_name}[/bold green] ({alias_hit.uscc or '—'})",
        )
    else:
        table.add_row("谱系图锚定", "[dim]未在内置曾用名谱系中命中[/dim]")

    console.print(table)


@entity_app.command("match")
def entity_match(
    left_csv: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="左表（待匹配来源数据）CSV 路径。",
    ),
    right_csv: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="右表（标准参考企业库）CSV 路径。",
    ),
    left_col: str = typer.Option(..., "--left-col", help="左表企业名称列名。"),
    right_col: str = typer.Option(..., "--right-col", help="右表企业名称列名。"),
    output: Path = typer.Option(..., "--output", "-o", help="输出目录路径（写入 matches.csv / review_queue.csv / audit_report.json）。"),
    left_id_col: str | None = typer.Option(None, "--left-id-col", help="可选左表主键列名。"),
    right_id_col: str | None = typer.Option(None, "--right-id-col", help="可选右表主键列名。"),
    left_uscc_col: str | None = typer.Option(None, "--left-uscc-col", help="可选左表 USCC 列名。"),
    right_uscc_col: str | None = typer.Option(None, "--right-uscc-col", help="可选右表 USCC 列名。"),
    high_threshold: float = typer.Option(0.82, "--high-threshold", min=0.5, max=1.0, help="Tier 2 高置信自动匹配阈值。"),
    low_threshold: float = typer.Option(0.58, "--low-threshold", min=0.1, max=0.95, help="Tier 3 灰区复核下限阈值。"),
    extra_aliases: Path | None = typer.Option(None, "--extra-aliases", help="可选外部扩展企业别名 CSV。"),
) -> None:
    """执行多源企业实体消歧，输出匹配明细、灰区 review_queue.csv 与严格审计摘要。"""
    left_sha = compute_file_sha256(left_csv)
    right_sha = compute_file_sha256(right_csv)

    left_df = pd.read_csv(left_csv, dtype=str)
    right_df = pd.read_csv(right_csv, dtype=str)

    alias_graph = FirmAliasGraph.from_seeds()
    if extra_aliases is not None:
        alias_graph.load_aliases_csv(extra_aliases)

    matcher = EntityMatcher(
        alias_graph=alias_graph,
        high_threshold=high_threshold,
        low_threshold=low_threshold,
    )
    result = matcher.match_dataframes(
        left_df=left_df,
        right_df=right_df,
        left_col=left_col,
        right_col=right_col,
        left_id_col=left_id_col,
        right_id_col=right_id_col,
        left_uscc_col=left_uscc_col,
        right_uscc_col=right_uscc_col,
    )

    out_dir = output.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    matches_path = out_dir / "matches.csv"
    review_path = out_dir / "review_queue.csv"
    audit_path = out_dir / "audit_report.json"

    result.matches_df.to_csv(matches_path, index=False, encoding="utf-8-sig")
    result.review_queue_df.to_csv(review_path, index=False, encoding="utf-8-sig")
    audit_path.write_text(result.audit.model_dump_json(indent=2), encoding="utf-8")

    # 1. 逐条匹配明细预览表
    detail_table = Table(
        title="ChinaEconOS · 多源企业实体消歧结果明细",
        show_header=True,
        header_style="bold cyan",
    )
    detail_table.add_column("左表企业名", style="white")
    detail_table.add_column("命中右表企业名", style="bold white")
    detail_table.add_column("仲裁层级", no_wrap=True)
    detail_table.add_column("置信度", justify="right", no_wrap=True)
    detail_table.add_column("诊断 / 冲突说明", style="dim")

    tier_styles = {
        "tier1_uscc": "bold green",
        "tier1_exact": "bold green",
        "tier1_alias": "bold cyan",
        "tier2_probabilistic": "bold blue",
        "tier3_review": "bold yellow",
        "branch_isolated": "bold magenta",
        "unmatched": "bold red",
    }

    for _, row in result.matches_df.head(12).iterrows():
        tier_val = str(row["match_tier"])
        style = tier_styles.get(tier_val, "white")
        right_display = "—" if pd.isna(row["right_name"]) or not row["right_name"] else str(row["right_name"])
        reason_display = str(row["conflict_reason"]) if pd.notna(row["conflict_reason"]) else ""
        detail_table.add_row(
            str(row["left_name"]),
            right_display,
            f"[{style}]{tier_val}[/{style}]",
            f"{float(row['confidence']):.2f}",
            reason_display or "确定性命中",
        )
    console.print(detail_table)

    # 2. 严格审计汇总表
    audit = result.audit
    summary_table = Table(
        title="entity_resolver · 严格审计汇总（dropped_rows == 0）",
        show_header=True,
        header_style="bold green",
    )
    summary_table.add_column("审计指标", style="bold white")
    summary_table.add_column("统计值 / SHA-256", style="cyan")

    summary_table.add_row("左表待匹配总记录 / 右表参考库", f"{audit.total_left_records} / {audit.total_right_records}")
    summary_table.add_row("Tier 1 确定性精确匹配（USCC/全称/曾用名）", f"[bold green]{audit.tier1_exact_count}[/bold green]")
    summary_table.add_row("Tier 2 高置信混合打分自动匹配", f"[bold blue]{audit.tier2_high_conf_count}[/bold blue]")
    summary_table.add_row("Tier 3 灰区待复核（已写入 review_queue.csv）", f"[bold yellow]{audit.tier3_review_count}[/bold yellow]")
    summary_table.add_row("分支机构硬隔离预警 / 跨省同名惩罚", f"[bold magenta]{audit.branch_isolation_count}[/bold magenta] / [yellow]{audit.cross_province_penalty_count}[/yellow]")
    summary_table.add_row("未匹配记录数（完整保留）", str(audit.unmatched_count))
    summary_table.add_row("静默丢弃行数 (dropped_rows)", f"[bold green]{audit.audit_report.dropped_rows}[/bold green]")
    summary_table.add_row("左/右输入文件 SHA-256", f"{left_sha[:12]}... / {right_sha[:12]}...")

    console.print(summary_table)
    console.print(
        f"[bold green]已输出至目录:[/bold green] {out_dir} "
        f"([cyan]matches.csv[/cyan] · [yellow]review_queue.csv[/yellow] · [cyan]audit_report.json[/cyan])"
    )


@survey_app.command("status")
def survey_status() -> None:
    """查看 survey_harmonizer 引擎就绪状态与内置异常探针清单。"""
    console.print(
        Panel.fit(
            "支持格式: [bold cyan].csv / Stata .dta[/bold cyan]（自动提取 variable_labels 与 value_labels）\n"
            "对齐机制: [bold green]Pydantic v2 + YAML 声明式跨期规范[/bold green]（缺失码置空留痕 · 单位换算 · 量表反转 · 离散重编码）\n"
            "四大确定性探针: [bold magenta]量级/单位突变[/bold magenta] · [bold yellow]量表方向反转[/bold yellow] · "
            "[bold cyan]KS 分布漂移[/bold cyan] · [bold red]残余特殊缺失码[/bold red]\n"
            "审计不变量: [bold green]dropped_rows == 0[/bold green]（清洗前后非空样本变化全量入账）",
            title="survey_harmonizer · 引擎就绪",
            border_style="green",
        )
    )


@survey_app.command("profile")
def survey_profile(
    file_path: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="待剖析的微观调查数据文件路径（支持 .csv 与 Stata .dta）。",
    ),
    json_out: Path | None = typer.Option(
        None,
        "--json-out",
        help="可选：将完整元数据与特殊缺失编码画像导出为 JSON 文件。",
    ),
) -> None:
    """剖析 .csv / .dta 调查元数据，展示变量标签、值标签与疑似特殊缺失编码风险告警。"""
    profile = profile_survey_file(file_path)

    if json_out is not None:
        out_path = json_out.expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")

    header_lines = [
        f"文件名称: [bold cyan]{profile.file_name}[/bold cyan] ([bold]{profile.file_format.upper()}[/bold])   "
        f"样本量: [bold white]{profile.row_count}[/bold white] 行 × [bold white]{profile.column_count}[/bold white] 列",
        f"Stata 元数据: 变量标签={'[bold green]有[/bold green]' if profile.has_variable_labels else '[dim]无[/dim]'} · "
        f"值标签={'[bold green]有[/bold green]' if profile.has_value_labels else '[dim]无[/dim]'}   "
        f"SHA-256: [dim]{profile.sha256[:16]}...[/dim]",
        f"潜在缺失码污染变量数: "
        f"{'[bold red]' + str(profile.contaminated_variable_count) + '[/bold red]' if profile.contaminated_variable_count > 0 else '[bold green]0[/bold green]'}",
    ]
    console.print(
        Panel.fit(
            "\n".join(header_lines),
            title="ChinaEconOS · 微观调查元数据剖析概览",
            border_style="cyan",
        )
    )

    risk_styles: dict[ContaminationRisk, str] = {
        ContaminationRisk.HIGH: "bold red",
        ContaminationRisk.MEDIUM: "bold yellow",
        ContaminationRisk.LOW: "cyan",
        ContaminationRisk.NONE: "green",
    }

    var_table = Table(
        title="变量画像、Stata 标签与疑似特殊缺失编码扫描",
        show_header=True,
        header_style="bold cyan",
    )
    var_table.add_column("变量名", style="bold white", no_wrap=True)
    var_table.add_column("类型", style="dim", no_wrap=True)
    var_table.add_column("变量标签 / 值标签", style="white")
    var_table.add_column("非空 / 缺失率", justify="right", no_wrap=True)
    var_table.add_column("区间 [min, med, max]", justify="right", no_wrap=True)
    var_table.add_column("疑似特殊缺失编码", style="yellow")
    var_table.add_column("风险", no_wrap=True)

    for v in profile.variables:
        label_parts: list[str] = []
        if v.variable_label:
            label_parts.append(v.variable_label)
        if v.value_labels:
            preview_items = list(v.value_labels.items())[:3]
            preview_txt = ", ".join(f"{k}={val}" for k, val in preview_items)
            if len(v.value_labels) > 3:
                preview_txt += ", ..."
            label_parts.append(f"[dim]{{{preview_txt}}}[/dim]")
        label_display = "\n".join(label_parts) if label_parts else "[dim]—[/dim]"

        if v.is_numeric and v.min_val is not None and v.median_val is not None and v.max_val is not None:
            range_display = f"[{v.min_val:,.2g}, {v.median_val:,.2g}, {v.max_val:,.2g}]"
        else:
            range_display = "[dim]—[/dim]"

        if v.suspected_missing_codes:
            hits_txt = " · ".join(
                f"{h.code}({h.count}条,{h.ratio:.1%})"
                for h in v.suspected_missing_codes[:4]
            )
        else:
            hits_txt = "[dim]无[/dim]"

        r_style = risk_styles[v.contamination_risk]
        var_table.add_row(
            v.name,
            v.dtype,
            label_display,
            f"{v.non_null_count} ({v.null_rate:.1%})",
            range_display,
            hits_txt,
            f"[{r_style}]{v.contamination_risk.value.upper()}[/{r_style}]",
        )

    console.print(var_table)
    if json_out is not None:
        console.print(f"[bold green]画像 JSON 已保存至:[/bold green] {json_out.expanduser().resolve()}")


@survey_app.command("harmonize")
def survey_harmonize(
    spec: Path = typer.Option(
        ...,
        "--spec",
        "-s",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="声明式跨波次对齐 YAML 规范文件路径。",
    ),
    output: Path = typer.Option(
        ...,
        "--output",
        "-o",
        help="输出目录（写入 harmonized_panel.csv / probe_alerts.csv / variable_audit.csv / audit_report.json）。",
    ),
    export_dta: bool = typer.Option(
        False,
        "--export-dta",
        help="是否同时额外导出 Stata 118 格式的 harmonized_panel.dta。",
    ),
) -> None:
    """执行跨波次微观调查对齐，自动运行 4 项确定性异常探针并输出严格审计报告。"""
    result = harmonize_from_yaml(spec)

    out_dir = output.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    panel_csv = out_dir / "harmonized_panel.csv"
    alerts_csv = out_dir / "probe_alerts.csv"
    var_audit_csv = out_dir / "variable_audit.csv"
    audit_json = out_dir / "audit_report.json"

    result.panel_df.to_csv(panel_csv, index=False, encoding="utf-8-sig")
    result.probe_alerts_df.to_csv(alerts_csv, index=False, encoding="utf-8-sig")
    result.variable_audit_df.to_csv(var_audit_csv, index=False, encoding="utf-8-sig")

    output_artifacts = [
        DataArtifactRef.from_file(
            artifact_id="harmonized_panel_csv",
            file_path=panel_csv,
            sha256=compute_file_sha256(panel_csv),
            row_count=len(result.panel_df),
        ),
        DataArtifactRef.from_file(
            artifact_id="probe_alerts_csv",
            file_path=alerts_csv,
            sha256=compute_file_sha256(alerts_csv),
            row_count=len(result.probe_alerts_df),
        ),
    ]

    if export_dta:
        panel_dta = out_dir / "harmonized_panel.dta"
        dta_df = result.panel_df.copy()
        for col in dta_df.columns:
            if dta_df[col].dtype == "object" or str(dta_df[col].dtype) == "string":
                dta_df[col] = dta_df[col].fillna("").astype(str)
        dta_df.to_stata(panel_dta, write_index=False, version=118)
        output_artifacts.append(
            DataArtifactRef.from_file(
                artifact_id="harmonized_panel_dta",
                file_path=panel_dta,
                sha256=compute_file_sha256(panel_dta),
                row_count=len(dta_df),
            )
        )

    result.audit.audit_report.output_artifacts = output_artifacts
    audit_json.write_text(result.audit.model_dump_json(indent=2), encoding="utf-8")

    # 1. 跨期变量对齐与清洗前后统计对比表
    var_table = Table(
        title=f"ChinaEconOS · 跨波次变量对齐与样本清洗明细（{result.audit.survey_name}）",
        show_header=True,
        header_style="bold cyan",
    )
    var_table.add_column("统一变量", style="bold white", no_wrap=True)
    var_table.add_column("波次", justify="center", style="cyan", no_wrap=True)
    var_table.add_column("原始变量", style="dim", no_wrap=True)
    var_table.add_column("非空 (前→后)", justify="right", no_wrap=True)
    var_table.add_column("特殊缺失置空", justify="right", no_wrap=True)
    var_table.add_column("清洗后均值", justify="right", style="green", no_wrap=True)
    var_table.add_column("清洗后中位数", justify="right", style="green", no_wrap=True)
    var_table.add_column("已应用规则", style="dim")

    # 按统一变量分组、波次升序展示，便于直观对比相邻波次清洗前后均值与中位数
    var_order = {v.target_var: idx for idx, v in enumerate(result.audit.variable_audits)}
    sorted_var_audits = sorted(
        result.audit.variable_audits,
        key=lambda va: (var_order.get(va.target_var, 999), va.wave),
    )

    for va in sorted_var_audits:
        mean_str = f"{va.mean_after:,.2f}" if va.mean_after is not None else "—"
        med_str = f"{va.median_after:,.2f}" if va.median_after is not None else "—"
        cleaned_str = (
            f"[bold yellow]{va.converted_missing_count}[/bold yellow]"
            if va.converted_missing_count > 0
            else "[dim]0[/dim]"
        )
        var_table.add_row(
            va.target_var,
            str(va.wave),
            va.raw_var or "—",
            f"{va.non_null_before} → {va.non_null_after}",
            cleaned_str,
            mean_str,
            med_str,
            ", ".join(va.applied_transforms),
        )
    console.print(var_table)

    # 2. 确定性跨期异常探针告警诊断表
    severity_styles: dict[ProbeSeverity, str] = {
        ProbeSeverity.CRITICAL: "bold red",
        ProbeSeverity.WARN: "bold yellow",
        ProbeSeverity.INFO: "bold cyan",
    }

    if result.audit.probe_alerts:
        probe_table = Table(
            title="survey_harmonizer · 确定性跨期异常探针诊断告警（Probes）",
            show_header=True,
            show_lines=True,
            header_style="bold red",
        )
        probe_table.add_column("级别", no_wrap=True)
        probe_table.add_column("变量", style="bold white", no_wrap=True)
        probe_table.add_column("探针类型", style="bold magenta", no_wrap=True)
        probe_table.add_column("波次", style="cyan", no_wrap=True)
        probe_table.add_column("异常诊断与可执行修复建议", style="white", overflow="fold")

        for alert in result.audit.probe_alerts:
            s_style = severity_styles[alert.severity]
            body = (
                f"{alert.message}\n"
                f"[bold green]修复建议:[/bold green] [cyan]{alert.recommendation}[/cyan]"
            )
            probe_table.add_row(
                f"[{s_style}]{alert.severity.value}[/{s_style}]",
                alert.variable,
                alert.probe_name,
                alert.wave_pair,
                body,
            )
        console.print(probe_table)
    else:
        console.print(
            Panel.fit(
                "[bold green]✓ 全部 4 项确定性跨期异常探针检验通过（0 CRITICAL · 0 WARN · 0 INFO）[/bold green]\n"
                "未发现量级/单位突变、量表方向反转、跨期分布剧烈漂移或残余特殊缺失编码。",
                title="survey_harmonizer · 探针诊断通过",
                border_style="green",
            )
        )

    # 3. 严格样本审计汇总表
    audit = result.audit
    core_audit = audit.audit_report
    summary_table = Table(
        title="survey_harmonizer · 严格审计汇总（dropped_rows == 0）",
        show_header=True,
        header_style="bold green",
    )
    summary_table.add_column("审计指标", style="bold white")
    summary_table.add_column("统计值 / SHA-256", style="cyan")

    waves_str = ", ".join(str(w) for w in audit.waves_processed)
    summary_table.add_row("已对齐调查波次", waves_str)
    summary_table.add_row(
        "输入总行数 / 输出面板总行数",
        f"{core_audit.total_input_rows} / {core_audit.total_output_rows}",
    )
    summary_table.add_row(
        "不重复个体/家庭总数 / 全波次平衡样本数",
        f"{audit.total_unique_entities} / {audit.balanced_entities}",
    )
    summary_table.add_row(
        "探针告警汇总 (CRITICAL / WARN / INFO)",
        f"[bold red]{audit.critical_alert_count}[/bold red] / "
        f"[bold yellow]{audit.warn_alert_count}[/bold yellow] / "
        f"[bold cyan]{audit.info_alert_count}[/bold cyan]",
    )
    summary_table.add_row(
        "静默丢弃行数 (dropped_rows)",
        f"[bold green]{core_audit.dropped_rows}[/bold green]",
    )
    panel_sha = output_artifacts[0].sha256
    summary_table.add_row("输出面板 SHA-256", f"{panel_sha[:16]}...")

    console.print(summary_table)
    console.print(
        f"[bold green]已输出至目录:[/bold green] {out_dir} "
        f"([cyan]harmonized_panel.csv[/cyan] · [yellow]probe_alerts.csv[/yellow] · [cyan]audit_report.json[/cyan])"
    )


@lineage_app.command("status")
def lineage_status(
    db: Path | None = typer.Option(
        None,
        "--db",
        help="可选自定义 DuckDB 血缘账本文件路径（默认 data/lineage_ledger.duckdb）。",
    ),
) -> None:
    """查看 lineage_compiler 引擎与 DuckDB 不可变血缘账本状态。"""
    db_path = db.expanduser().resolve() if db is not None else default_ledger_db_path()
    ledger = LineageLedger(db_path)
    runs = ledger.list_runs(limit=1000)
    console.print(
        Panel.fit(
            f"血缘账本数据库: [bold cyan]{db_path}[/bold cyan]\n"
            f"已入账历史运行数: [bold green]{len(runs)}[/bold green]\n"
            "编译导出产物: [bold]reproduce_pipeline.do[/bold] (Stata 17/18) · "
            "[bold]reproduce_pipeline.py[/bold] (纯 Pandas) · "
            "[bold]audit_report.html[/bold] (离线零 CDN 审计报告)",
            title="lineage_compiler · 引擎就绪",
            border_style="green",
        )
    )


@lineage_app.command("history")
def lineage_history(
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=200, help="最多展示的历史运行条数。"),
    db: Path | None = typer.Option(
        None,
        "--db",
        help="可选自定义 DuckDB 血缘账本文件路径。",
    ),
) -> None:
    """使用 Rich 表格查看不可变血缘账本中的历史流水线运行记录。"""
    db_path = db.expanduser().resolve() if db is not None else default_ledger_db_path()
    ledger = LineageLedger(db_path)
    runs = ledger.list_runs(limit=limit)

    if not runs:
        console.print(
            Panel.fit(
                f"血缘账本 [cyan]{db_path}[/cyan] 中暂无入账运行记录。\n"
                "提示：在调用三大引擎时传入 `ledger` 与 `run_id` 即可自动入账。",
                title="lineage_compiler · 历史运行记录",
                border_style="yellow",
            )
        )
        return

    table = Table(
        title=f"ChinaEconOS · 不可变数据血缘历史账本（最近 {len(runs)} 条）",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Run ID", style="bold cyan", overflow="fold")
    table.add_column("流水线名称", style="bold white", overflow="fold")
    table.add_column("状态", overflow="fold")
    table.add_column("步骤 / 引擎", style="magenta", overflow="fold")
    table.add_column("输入→输出", justify="right")
    table.add_column("drop", justify="right")
    table.add_column("告警(C/W)", justify="center")
    table.add_column("创建时间 (UTC)", style="dim")

    status_styles = {
        "completed": "bold green",
        "running": "bold yellow",
        "failed": "bold red",
    }
    for run in runs:
        st_style = status_styles.get(run.status, "white")
        engines_seq = " → ".join(s.engine for s in run.steps) if run.steps else "—"
        alert_str = (
            f"[bold red]{run.critical_alerts}[/bold red]/[bold yellow]{run.warn_alerts}[/bold yellow]"
            if (run.critical_alerts or run.warn_alerts)
            else "[green]0/0[/green]"
        )
        table.add_row(
            run.run_id,
            run.pipeline_name,
            f"[{st_style}]{run.status.upper()}[/{st_style}]",
            f"{len(run.steps)}步 ({engines_seq})",
            f"{run.total_input_rows:,} → {run.total_output_rows:,}",
            f"[bold green]{run.total_dropped_rows}[/bold green]",
            alert_str,
            run.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        )
    console.print(table)


@lineage_app.command("export")
def lineage_export(
    run_id: str = typer.Argument(..., help="待编译导出的血缘运行 ID（可通过 chinaecon lineage history 查看）。"),
    output: Path = typer.Option(
        ...,
        "--output",
        "-o",
        help="学术复现包输出目录（写入 reproduce_pipeline.do / .py / audit_report.html / manifest.json）。",
    ),
    db: Path | None = typer.Option(
        None,
        "--db",
        help="可选自定义 DuckDB 血缘账本文件路径。",
    ),
) -> None:
    """将指定血缘运行编译导出为独立 Stata(.do)、纯 Pandas(.py) 脚本与离线 HTML 审计报告。"""
    db_path = db.expanduser().resolve() if db is not None else default_ledger_db_path()
    ledger = LineageLedger(db_path)
    try:
        run = ledger.get_run(run_id)
    except KeyError as exc:
        console.print(f"[bold red]错误：[/bold red]{exc}")
        raise typer.Exit(code=1)

    bundle = export_replication_bundle(run=run, output_dir=output)

    table = Table(
        title=f"ChinaEconOS · 学术复现包编译导出完成（Run ID: {run.run_id}）",
        show_header=True,
        header_style="bold green",
    )
    table.add_column("导出产物", style="bold white", no_wrap=True)
    table.add_column("说明", style="cyan")
    table.add_column("SHA-256 指纹", style="dim")

    table.add_row(
        bundle.stata_do_path.name,
        "独立 Stata 17/18 透明复现脚本（含 merge/mvdecode/summarize）",
        bundle.stata_do_sha256[:24] + "...",
    )
    table.add_row(
        bundle.python_py_path.name,
        "独立纯 Pandas 复现脚本（零 ChinaEconOS 框架依赖）",
        bundle.python_py_sha256[:24] + "...",
    )
    table.add_row(
        bundle.html_report_path.name,
        "顶刊附录级离线 HTML 审计报告（内联 SVG DAG + 柱状图 + SHA-256）",
        bundle.html_report_sha256[:24] + "...",
    )
    table.add_row(
        bundle.manifest_json_path.name,
        "冻结契约 ReproducibilityManifest 结构化血缘清单",
        compute_file_sha256(bundle.manifest_json_path)[:24] + "...",
    )
    console.print(table)
    console.print(f"[bold green]学术复现包已完整导出至:[/bold green] {bundle.output_dir}")


if __name__ == "__main__":
    app()
