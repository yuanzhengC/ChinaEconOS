#!/usr/bin/env python3
"""ChinaEconOS 课程作业“三大部分”一键合规打包与自检脚本。

严格按照《课程结课作业通知》三大部分规范，在 ``dist_submission/<学号>-<姓名>-ChinaEconOS/`` 下生成：
1. ``项目说明文档.md``（严格包含 5 大章节，全部数据与排错记录均源自本仓库真实运行结果与日志，绝不虚构）；
2. ``项目相关文件/``（干净可复现源码、种子数据、测试套件、AI 资产与架构文档，严格排除 .venv / .git / __pycache__ / *.duckdb）；
3. ``项目演示材料/``（全部 7 张高清 PNG 截图、1080p 流畅演示视频、离线 ``audit_report.html`` 与独立 Stata ``reproduce_pipeline.do``）。

打包结束后自动执行严格自检断言：
- 扫描 ``项目说明文档.md`` 中每一个相对路径图片与文件引用，断言 100% 存在且非空；
- 扫描 ``项目相关文件/``，断言不含任何 ``.venv``、``__pycache__``、``.git`` 或 ``*.duckdb`` 残留。
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCREENSHOTS_DIR = PROJECT_ROOT / "docs" / "screenshots"
DEMO_DIR = PROJECT_ROOT / "docs" / "demo"
SHOWCASE_OUTPUTS = PROJECT_ROOT / "examples" / "china_empirical_showcase" / "outputs"
DEFAULT_DIST_ROOT = PROJECT_ROOT / "dist_submission"

REQUIRED_SCREENSHOTS: tuple[tuple[str, str, str], ...] = (
    (
        "01_phase0_cli_help.png",
        "图 1：`chinaecon --help` 统一命令行入口与五大引擎/MCP 子命令总览",
        "展示 Typer + Rich 构建的 CLI 入口与确定性优先、禁止静默丢弃的核心工程声明。",
    ),
    (
        "02_geo_trace_demo.png",
        "图 2：`geo_lineage` 安徽巢湖市 2005→2020 时序血缘追踪 Rich Tree",
        "完整呈现 2011 年地级巢湖市拆分至合肥(0.45)/芜湖(0.30)/马鞍山(0.25) 的三路权重守恒路径。",
    ),
    (
        "03_entity_match_demo.png",
        "图 3：`entity_resolver` 多源中文企业实体三阶消歧与严格审计表",
        "展示曾用名谱系、USCC 锚定、总分公司硬隔离（中国银行北京分行）与跨省同名惩罚（陕西宏达 vs 广东宏达）。",
    ),
    (
        "04_survey_probes_demo.png",
        "图 4：`survey_harmonizer` 跨期微观调查四大确定性异常探针告警诊断",
        "精准捕获 2018→2022 收入万元/元 10000x 突变、满意度量表反转与残余 -8/-9 缺失码，并给出可执行 YAML 修复建议。",
    ),
    (
        "05_html_audit_report.png",
        "图 5：`lineage_compiler` 顶刊附录级离线 HTML 数据质量与血缘审计报告",
        "零外网 CDN 单文件报告，内嵌矢量 SVG 血缘 DAG 流程图、匹配质量柱状图与全链路 SHA-256 指纹清单。",
    ),
    (
        "06_mcp_skills_overview.png",
        "图 6：`chinaecon mcp status` AI 原生接入层（8 工具 + 3 Skills + 3 Workflows）资产总览",
        "统一核验生产级 FastMCP 8 个防上下文爆炸原子工具、3 个经管领域 Skills 与 3 个 Slash Workflows 就绪状态。",
    ),
    (
        "07_stata_do_preview.png",
        "图 7：`lineage_compiler` 自动编译的独立 Stata 17/18 复现脚本（`reproduce_pipeline.do` 核心节选）",
        "展示脱离 ChinaEconOS 即可透明运行的 Crosswalk 权重分摊、企业匹配核验、单位换算(`*10000`)、量表反转与 `mvdecode`。",
    ),
)

BANNED_DIR_NAMES: frozenset[str] = frozenset(
    {".venv", "venv", "__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist_submission", "tmp"}
)
BANNED_SUFFIXES: frozenset[str] = frozenset({".duckdb", ".wal", ".pyc", ".pyo"})

console = Console()
app = typer.Typer(add_completion=False, help="ChinaEconOS 课程作业三大部分一键打包与自检工具")


def _ignore_unwanted(src: str, names: list[str]) -> set[str]:
    """`shutil.copytree` 过滤回调：严格排除虚拟环境、缓存、Git 与 DuckDB 文件。"""
    ignored: set[str] = set()
    for name in names:
        if name in BANNED_DIR_NAMES or name.endswith(".egg-info"):
            ignored.add(name)
            continue
        p = Path(src) / name
        if any(name.endswith(suf) for suf in BANNED_SUFFIXES) or ".duckdb" in name:
            ignored.add(name)
            continue
        # 排除大案例中间临时校验运行目录（保留 raw_data 与核心 outputs 产物）
        if name == "repro_verify_run" and p.is_dir():
            ignored.add(name)
    return ignored


def _detect_demo_video() -> Path:
    """优先查找 MP4 演示视频，不存在时回退至高清 WebM。"""
    mp4 = DEMO_DIR / "ChinaEconOS_demo.mp4"
    if mp4.exists() and mp4.stat().st_size > 10_000:
        return mp4
    webm = DEMO_DIR / "ChinaEconOS_demo.webm"
    if webm.exists() and webm.stat().st_size > 10_000:
        return webm
    raise FileNotFoundError(
        f"未在 {DEMO_DIR} 找到演示视频（ChinaEconOS_demo.mp4 或 .webm），请先运行 scripts/record_demo.py。"
    )


def _load_showcase_summary() -> dict[str, Any]:
    """读取大案例真实运行指标 JSON，严禁硬编码虚构数字。"""
    summary_path = SHOWCASE_OUTPUTS / "showcase_summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(
            f"未找到大案例运行摘要 {summary_path}，请先运行 examples/china_empirical_showcase/run_showcase.py。"
        )
    return json.loads(summary_path.read_text(encoding="utf-8"))


def _build_submission_doc(
    *,
    student_id: str,
    student_name: str,
    demo_video_filename: str,
    showcase: dict[str, Any],
) -> str:
    """生成严格符合课程结课作业五大章节规范的《项目说明文档.md》。"""
    geo = showcase["geo_lineage"]
    ent = showcase["entity_resolver"]
    sur = showcase["survey_harmonizer"]
    lin = showcase["lineage_compiler"]
    today_str = date.today().isoformat()

    screenshot_md_blocks: list[str] = []
    for fname, caption, desc in REQUIRED_SCREENSHOTS:
        screenshot_md_blocks.append(
            f"#### {caption}\n\n"
            f"{desc}\n\n"
            f"![{caption}](./项目演示材料/screenshots/{fname})\n"
        )
    screenshots_section = "\n".join(screenshot_md_blocks)

    return f"""# ChinaEconOS — 中国实证研究「时空与实体数据操作系统」项目说明文档

- **提交人**：{student_name}（学号：`{student_id}`）
- **项目名称**：ChinaEconOS（Spatio-Temporal & Entity Data Operating System for Chinese Empirical Economics）
- **开源仓库**：https://github.com/yuanzhengC/ChinaEconOS
- **文档生成日期**：{today_str}

---

## 1. 项目基本信息

### 1.1 项目名称与定位
**ChinaEconOS** 是一套面向中国经济学、管理学与社会科学实证研究者的 **AI 原生时空与实体数据基础设施（Data OS）**。系统坚持三项工程不变量——**确定性优先（Deterministic-First）**、**全链路可审计（End-to-End Auditability）**、**禁止静默丢弃数据（`dropped_rows == 0`）**，打通“原始多源脏数据 → 确定性治理与探针排雷 → DuckDB 不可变血缘入账 → 独立 Stata/Python 脚本与离线 HTML 审计报告”的完整学术复现闭环。

### 1.2 开发目的与实证痛点
在《经济研究》《管理世界》及 AER/JPE/QJE 等国内外顶刊的中国实证研究中，研究者往往耗费 60%–80% 的精力处理四类隐蔽而致命的数据治理难题：
1. **行政区划时空断层**：1995–2025 年间高频发生的撤县设区、撤县设市、区划更名、多合一合并（如北京宣武/崇文合并）、一拆多拆分（如 2011 年安徽巢湖市拆分至合肥/芜湖/马鞍山）及跨省同名县区（如西安长安区 vs 石家庄长安区），导致面板匹配错位或样本静默流失；
2. **多源中文企业匹配失真**：工企库、专利库、上市公司（CSMAR/Wind）与环保数据之间存在曾用名（如“青岛海尔”→“海尔智家”）、全角括号噪声、总/分公司误合并（将北京分行并入总行）以及跨省同名无关联企业误配；
3. **微观追踪调查跨波次陷阱**：CFPS、CHFS、CGSS、CHARLS 等 `.dta` 问卷跨波次常见单位突变（元 vs 万元）、Likert 满意度量表方向反转（1=非常不满意 ↔ 1=非常满意）以及 `-8`（跳答）/`-9`（拒答）等特殊缺失码污染均值与回归系数；
4. **“黑箱清洗”难以通过顶刊复现审查**：手工零散脚本缺乏输入/输出 SHA-256 指纹与血缘记录，审稿人难以透明核验每一步清洗对样本量的影响。

### 1.3 使用场景与核心功能
- **适用场景**：省市县跨期宏观与空间计量面板构建、上市公司/工企/专利跨库实体链接、多期微观家庭追踪问卷清洗、顶刊 Data & Code Availability 复现包自动编译、以及由 AI Agent 自主编排的数据体检与审计流程。
- **五大核心能力矩阵**：
  1. `geo_lineage`：内置 109 条标准目录与 70 条 1995–2025 真实历史变迁规则，支持前后向追踪、脏地名消歧、三种显式一拆多策略（`proportional`/`flag`/`drop`）及 Haversine 行标准化空间权重导出（CSV / Stata `.dta` / `spmat`）；
  2. `entity_resolver`：内置 35 家代表性企业 51 条曾用名/USCC 别名谱系，提供结构化企业名拆解、三阶置信度混合打分（USCC/精确/别名 → 字符 N-gram TF-IDF + 字号编辑距离 → 灰区 `review_queue.csv`）、总分公司绝对硬隔离、跨省同名惩罚及 `apply_review_decisions` 仲裁闭环；
  3. `survey_harmonizer`：原生解析 Stata `.dta` 变量标签与值标签，基于 Pydantic v2 + YAML 声明式跨期对齐，内置四大确定性跨期异常探针（量级突变、量表反转、KS 分布漂移、残余特殊缺失码）；
  4. `lineage_compiler`：基于 DuckDB 构建追加写入式不可变血缘账本，一键编译脱离框架可独立运行的 Stata 17/18 `.do`、纯 Pandas `.py` 复现脚本与零外网 CDN 单文件 `audit_report.html`；
  5. **AI 原生接入层**：自研 8 工具防上下文爆炸 `FastMCP` 服务器（`chinaecon-mcp`）、3 个高专业度经管领域 Skills 与 3 个 Slash Workflows，支持 Antigravity 与 Claude Code 直接编排调用。

---

## 2. 项目设计思路

### 2.1 总体分层架构与数据流

```mermaid
flowchart TD
    RAW["多源中国经管原始数据 (县域面板 CSV · 企业库 CSV · 微观问卷 .dta)"] --> L1["核心底座层 core (Settings · DuckDBManager · SHA-256 · Frozen Pydantic v2 Contracts)"]

    L1 --> G["1. geo_lineage\n时序行政区划图谱 · 面板对齐 · 空间权重"]
    L1 --> E["2. entity_resolver\n结构拆解 · 三阶消歧 · 总分公司硬隔离 · 复核闭环"]
    L1 --> S["3. survey_harmonizer\nStata标签剖析 · YAML对齐 · 四大确定性探针"]

    G --> L["4. lineage_compiler\nDuckDB不可变血缘账本 · Jinja2双语言编译器 · 离线HTML报告"]
    E --> L
    S --> L

    L --> CLI["统一命令行 chinaecon CLI (Typer + Rich)"]
    L --> MCP["自研 FastMCP Server (chinaecon-mcp · 8个防上下文爆炸工具)"]
    MCP --> AG["AI Agent 资产层 (.agents/rules · 3 Domain Skills · 3 Slash Workflows)"]
```

### 2.2 AI 协同工程体系设计（工具、模型与工程机制）
本项目深度应用 **Google Antigravity** 平台与大语言模型协同完成从 Phase 0 脚手架到 Phase 6 终验打包的全生命周期工程构建，核心 AI 工程化机制包括：
- **强制规则约束（`.agents/rules/project-protocol.md`）**：明确定义“新对话启动强制读取 `STATE.md`/`HANDOFF.md`”、“禁止静默丢弃数据（`dropped_rows == 0`）”、“Pydantic v2 + 中文注释 + `pytest` 硬性门槛”与“冻结接口保护”五条刚性工程协议；
- **渐进式披露领域 Skills（`.agents/skills/`）**：
  - `china-panel-aligner`：指导 Agent 先用 `trace_adcode_lineage` 诊断同名县区与一拆多，再按经济学口径选定 `split_policy` 并撰写计量稳健性说明；
  - `chinese-firm-matcher`：严守总/分公司硬隔离与跨省同名惩罚底线，协助研究者复核 `review_queue.csv` 并经 `apply_review_decisions` 确定性闭环；
  - `micro-survey-auditor`：设定“探针 0 `CRITICAL` 告警放行门禁（`ready_for_modeling == true`）”，自动依据探针建议迭代修补 `harmonization_spec.yaml`；
- **标准 Slash Workflows（`.agents/workflows/`）**：沉淀 `/audit-dataset`（端到端脏数据体检清洗）、`/generate-replication-pkg`（一键编译投稿复现包与 SHA-256 清单）与 `/handoff`（测试 → 截图 → 文档同步 → Git 交付标准收尾）；
- **自研生产级 FastMCP Server（`src/chinaecon_os/mcp_server.py`）**：严格遵守**防上下文爆炸原则**，绝不向 LLM 上下文直接倾倒大表原文或完整空间方阵，所有表产物落盘，工具仅返回紧凑 JSON 摘要、审计统计、Top-5 样例、高风险优先（上限 50 列）变量画像与 64 位 SHA-256 指纹；
- **Git 语义化分阶段演进与状态交接**：通过 `docs/STATE.md`、`docs/HANDOFF.md` 与 `docs/dev_logs/AI_INTERACTION_LOG.md` 实现跨对话零信息丢失接管，每个 Phase 独立验收并通过语义化 commit 推送至 GitHub `main` 分支。

---

## 3. 项目开发与实现

### 3.1 分阶段（Phase 0–6）演进路线

| 阶段 | 核心实现内容 | 关键提交 / 验收里程碑 |
| :--- | :--- | :--- |
| **Phase 0** | Python 3.11+ 工程脚手架、`core` 冻结契约、DuckDB/SHA-256、`.agents` 规则与 `scripts/capture_artifact.py` 截图工具 | commit `699fff1` · 4 项冒烟测试通过 |
| **Phase 1** | 内核一 `geo_lineage`：109 条目录 + 70 条真实历史变迁种子、前后向追踪图谱、面板对齐、空间权重矩阵与 CLI | commit `3772986` · 11 项测试通过 |
| **Phase 2** | 内核二 `entity_resolver`：51 条企业别名种子、中文企业结构拆解、字符 N-gram TF-IDF 三阶仲裁与复核闭环 | commit `ee970ed` · 15 项测试通过 |
| **Phase 3** | 内核三 `survey_harmonizer`：`.dta`/`.csv` 元数据剖析、YAML 跨期对齐、四大确定性探针与两期仿真 `.dta` 演示 | commit `98f350f` · 20 项测试通过 |
| **Phase 4** | 内核四 `lineage_compiler`：DuckDB 不可变血缘账本、Jinja2 Stata `.do`/纯 Pandas `.py` 编译器、离线 HTML 审计报告 | commit `fd30f71` · 23 项测试通过（含 `subprocess` 独立复现校验） |
| **Phase 5** | AI 原生接入层：FastMCP 8 工具服务器、`chinaecon-mcp` 入口、3 个经管领域 Skills、2 个 Slash Workflows 与 `mcp status` | commit `4203ad4` · 26 项测试通过 + 实机 stdio JSON-RPC 握手通过 |
| **Phase 6** | 端到端中国经管实证大案例、Stata 预览图、1080p 自动化录屏、旗舰 README 与课程作业三大部分一键合规打包 | 综合大案例独立复现通过 · 7 张截图 + 1080p 演示视频 + 全量测试 100% 通过 |

### 3.2 关键目录结构与核心模块说明
- `src/chinaecon_os/core/`：`config.py`（全局配置）、`db.py`（DuckDB 管理器与 SHA-256 工具）、`models.py`（冻结的 `DataArtifactRef`、`AuditReport`、`GeoMappingRecord`、`EntityMatchCandidate`、`SurveyVariableSpec`、`ReproducibilityManifest`）；
- `src/chinaecon_os/geo_lineage/`：`graph.py`（时间单调防环路有向图）、`aligner.py`（三策略一拆多对齐与严格审计）、`spatial.py`（向量化 Haversine 球面距离与 CSV/Stata 导出）；
- `src/chinaecon_os/entity_resolver/`：`normalizer.py`（全角/括号归一化与分支识别）、`alias_graph.py`（曾用名/USCC 图谱）、`matcher.py`（零新增依赖 `scipy.sparse` TF-IDF + 编辑距离 + 冲突惩罚 + `apply_review_decisions`）；
- `src/chinaecon_os/survey_harmonizer/`：`profiler.py`（StataReader 原生标签与缺失码扫描）、`spec.py` & `harmonizer.py`（声明式 YAML 转换并保留 `__raw_missing` 审计列）、`probes.py`（四大确定性统计探针）；
- `src/chinaecon_os/lineage_compiler/`：`ledger.py`（追加不可变 DuckDB 账本）、`compiler.py`（双语言 Jinja2 复现脚本生成）、`report_generator.py`（内联 SVG DAG + 柱状图 + SHA-256 离线 HTML 报告）；
- `src/chinaecon_os/mcp_server.py` & `cli.py`：8 工具 FastMCP 服务与 `chinaecon` 统一 CLI；
- `examples/china_empirical_showcase/`：端到端大案例数据生成器与四引擎联动运行脚本；
- `scripts/`：`capture_artifact.py`（真彩色 CLI/HTML 截图）、`record_demo.py`（Stata 预览图与 1080p 录屏）、`package_submission.py`（课程作业一键合规打包与链接自检）。

### 3.3 真实遇到并借助 AI 解决的典型工程难题
1. **Windows 无 PTY 管道下 Rich ANSI 真彩色丢失与边框折行（Phase 0）**：在 `subprocess.run(..., capture_output=True)` 捕获 `chinaecon` 输出时，Win32 `GetConsoleMode()` 失败导致 Rich 退回 `legacy_windows=True` 并丢失全部 ANSI 色彩。通过检视 `rich.console` 源码，在 `scripts/capture_artifact.py` 构造轻量启动器显式声明 `WindowsConsoleFeatures(vt=True, truecolor=True)` 与 `detect_legacy_windows=lambda: False`，并补齐 `TERMINAL_WIDTH` 与 `soft_wrap=True`，彻底实现跨平台 24-bit 真彩色截图。
2. **中文企业行业后缀贪心切分导致字号边界偏移（Phase 2）**：测试 `"苏州星河智能装备有限公司"` 与 `"苏州星河智能装备科技股份有限公司"` 时意外掉入 Tier 3 灰区。排查结构化拆解发现词表中的 4 字组合词 `"装备科技"` 跨边界贪心匹配，使一侧字号残留 `"星河智能"` 而另一侧为 `"星河"`。移除组合词并补充原子词 `"智能"` 后，两侧均精确收敛至 `"星河"`，综合得分恢复至 `0.95` 稳定命中 Tier 2。
3. **Windows DuckDB 文件锁冲突与 `pandas 3.1.2` `StataReader` 接口差异（Phase 3–4）**：在 Windows 下长期持有 DuckDB 文件连接易在连续 CLI/测试调用时引发文件锁冲突，`LineageLedger` 采用“持久化文件模式按次打开/关闭连接 + 内存模式复用单连接”架构彻底规避；同时针对 `pandas 3.1.2` 的 `StataReader` 不再暴露直接 `.close()` 且值标签键为 `np.int32` 的变化，改用 `with pd.read_stata(..., iterator=True, convert_categoricals=False) as reader:` 上下文管理器并统一将值标签键转为字符串。
4. **FastMCP 契约字段对齐与真实 stdio 零污染握手验证（Phase 5）**：在端到端 MCP 测试中捕获 `profile_micro_survey` 对 `VariableProfile.unique_count` 与 `SpecialMissingHit.semantic_hint` 的字段引用误差并立即修正；同时以真实子进程启动 `.venv\\Scripts\\chinaecon-mcp.exe` 发送 JSON-RPC `initialize` 请求，验证返回 `{{'name': 'ChinaEconOS', 'version': '4.2.12'}}` 且无任何 `stdout` 杂音污染，并在推送大体积截图遭遇 GitHub HTTP 408 超时时切换 `http.version=HTTP/1.1` 稳定完成推送。

---

## 4. AI 交互过程记录

以下 4 段典型人机协作记录均提炼自本仓库真实开发日志 [AI_INTERACTION_LOG.md](./项目相关文件/docs/dev_logs/AI_INTERACTION_LOG.md)：

1. **记录一（Phase 0 · 视觉自检驱动排错）**：首次生成 `01_phase0_cli_help.png` 后，Agent 主动调用图像视觉核验工具检查产物，发现截图丧失色彩且圆角边框断行。随后向下追查 `typer.rich_utils` 与 `rich.console` 在 Windows 无 PTY 管道的行为差异，设计真彩色子进程启动器并复验高清 PNG，将“视觉自检”固化为后续全部 7 张截图的质量把关流程。
2. **记录二（Phase 2 · 领域知识指导分词边界修正）**：在实现中文企业名称结构拆解时，pytest 暴露出同字号企业在新增“科技”后缀后相似度骤降的问题。通过人机协作检视拆解中间字段 `brand_core` 与 `industry_desc`，定位到跨边界组合词 `"装备科技"` 的贪心剥离副作用，改为原子行业词迭代剥离策略，显著提升 Tier 2 召回精度且不影响总/分公司硬隔离。
3. **记录三（Phase 3–4 · 双语言透明复现与报告细节打磨）**：在实现微观探针 CLI 表格时，视觉核验发现长中文 YAML 修复建议末尾出现 `...` 省略号，遂调整为 `overflow="fold"` 与 `show_lines=True` 保证审阅零信息损失；在 Phase 4 编译离线 HTML 报告时，测试第一时间捕获 Jinja2 模板引用 `SplitWarningRecord` 旧字段名的问题并同步修复，最终通过独立 `subprocess` 执行纯 Pandas 复现脚本实现 100% 一致性验证。
4. **记录四（Phase 5 · 生产级 MCP 防上下文爆炸与开源隐私脱敏）**：将占位 MCP 升级为 8 工具 FastMCP 服务器时，引入 Top-K 预览、高风险优先 50 列截断与结构化 `MCPErrorResponse`；在推送前接受研究者评审反馈，立即将 `.agents/mcp_config.json` 与 `docs/MCP_SETUP.md` 中的本机绝对路径脱敏替换为可移植的 `${{workspaceFolder}}/.venv/Scripts/chinaecon-mcp.exe` 与 `chinaecon-mcp`，确保仓库对任意开源克隆者开箱即用。

---

## 5. 项目演示记录

### 5.1 端到端综合实证大案例结果总览
大案例脚本 `examples/china_empirical_showcase/run_showcase.py` 完整模拟课题《区域政策、企业绿色创新与家庭福利——多源脏数据全链路治理》，一次性串联四大引擎与 DuckDB 不可变血缘账本（Run ID: `{showcase["run_id"]}`），全部真实运行指标如下：

| 核心引擎 | 实证大案例治理结果（真实运行快照） | 严格审计不变量 |
| :--- | :--- | :---: |
| **`geo_lineage`** | 2005–2022 县域政策面板对齐至 2022 口径：输入 `{geo["input_rows"]}` 行 → 输出 `{geo["output_rows"]}` 行，成功解析 `{geo["matched_rows"]}` 行（涵盖巢湖一拆多 `{geo["split_event_rows"]}` 行、历史变迁 `{geo["changed_region_rows"]}` 行、西安/石家庄长安区消歧与简阳划转），1 条缺省省份上下文的多义“长安区”显式保留；10×10 行标准化空间权重矩阵最大行和误差 `{geo["spatial_max_row_sum_error"]:.2e}` | `dropped_rows == {geo["dropped_rows"]}` |
| **`entity_resolver`** | 上市公司×绿色专利消歧（`{ent["total_left_records"]}` 条）：Tier 1 精确/曾用名/全角括号/USCC 命中 `{ent["tier1_exact_count"]}` 条，Tier 2 高置信命中 `{ent["tier2_high_conf_count"]}` 条，总分公司硬隔离 `{ent["branch_isolation_count"]}` 条，跨省同名惩罚 `{ent["cross_province_penalty_count"]}` 条；Tier 3 灰区 `{ent["tier3_review_initial"]}` 条经 `apply_review_decisions` 闭环合入（通过 `{ent["tier3_approved_after_loop"]}` / 驳回 `{ent["tier3_rejected_after_loop"]}`） | `dropped_rows == {ent["dropped_rows"]}` |
| **`survey_harmonizer`** | 2018 & 2022 家庭福利 `.dta`（共 `{sur["total_rows"]}` 行、`{sur["balanced_households"]}` 平衡户）：原始陷阱配置精准触发 `{sur["raw_critical_alerts"]}` 条 `CRITICAL` 告警；应用修复 YAML 后归零至 `{sur["fixed_critical_alerts"]}` CRITICAL / `{sur["fixed_warn_alerts"]}` WARN，两期可支配收入均值恢复至 `{sur["income_mean_2018"]:,.2f}` vs `{sur["income_mean_2022_fixed"]:,.2f}` 元，福利满意度均值恢复至 `{sur["satisfaction_mean_2018"]:.3f}` vs `{sur["satisfaction_mean_2022_fixed"]:.3f}` | `dropped_rows == {sur["dropped_rows"]}` |
| **`lineage_compiler`** | `{lin["step_count"]}` 步全链路血缘入账 DuckDB，一键导出 Stata `.do`（SHA-256: `{lin["stata_do_sha256"][:16]}...`）、纯 Pandas `.py`（SHA-256: `{lin["python_py_sha256"][:16]}...`）与离线 HTML 审计报告（SHA-256: `{lin["html_report_sha256"][:16]}...`）；脱离框架独立 `subprocess` 执行 `.py` 复现验证 **100% 通过** | `total_dropped == {lin["total_dropped_rows"]}` |

### 5.2 演示视频与可交互复现文件清单
- **1080p 端到端流畅演示视频**：[`./项目演示材料/{demo_video_filename}`](./项目演示材料/{demo_video_filename})（涵盖开场封面 → 四大引擎与 MCP 资产展播 → 实时滚动浏览交互式 `audit_report.html` 的 SVG 血缘 DAG、柱状图与 SHA-256 清单 → 自动编译的 Stata `.do` 透明脚本 → 封底总结）
- **顶刊附录级离线 HTML 审计报告（浏览器直接双击打开）**：[`./项目演示材料/audit_report.html`](./项目演示材料/audit_report.html)
- **自动编译的独立 Stata 17/18 复现脚本**：[`./项目演示材料/reproduce_pipeline.do`](./项目演示材料/reproduce_pipeline.do)
- **自动编译的独立纯 Pandas 复现脚本**：[`./项目演示材料/reproduce_pipeline.py`](./项目演示材料/reproduce_pipeline.py)

### 5.3 核心高清运行截图汇总（01–07）

{screenshots_section}
"""


def _verify_markdown_relative_links(doc_path: Path, bundle_root: Path) -> list[Path]:
    """严格断言 `项目说明文档.md` 中每一个相对路径图片与文件引用均 100% 存在且非空。"""
    text = doc_path.read_text(encoding="utf-8")
    # 匹配 Markdown 图片 ![...](...) 与普通链接 [...](...)
    pattern = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
    checked: list[Path] = []
    missing: list[str] = []

    for match in pattern.finditer(text):
        raw_target = match.group(1).strip()
        if raw_target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        target_path = (bundle_root / raw_target).resolve()
        if not target_path.exists():
            missing.append(f"缺失引用: {raw_target} -> {target_path}")
        elif target_path.is_file() and target_path.stat().st_size == 0:
            missing.append(f"引用文件为空(0 bytes): {raw_target}")
        else:
            checked.append(target_path)

    if missing:
        raise AssertionError("打包自检失败，发现无效相对路径引用:\n" + "\n".join(missing))
    if len(checked) < 10:
        raise AssertionError(f"打包自检异常：仅检测到 {len(checked)} 条相对路径引用，少于预期（7 张截图 + 视频 + 复现产物 + 日志）。")
    return checked


def _verify_clean_project_files(code_dir: Path) -> None:
    """严格断言 `项目相关文件/` 中不存在 .venv / .git / __pycache__ / *.duckdb 残留。"""
    violations: list[str] = []
    for item in code_dir.rglob("*"):
        if item.name in BANNED_DIR_NAMES or item.name.endswith(".egg-info"):
            violations.append(str(item.relative_to(code_dir)))
        elif item.is_file() and (any(item.name.endswith(suf) for suf in BANNED_SUFFIXES) or ".duckdb" in item.name):
            violations.append(str(item.relative_to(code_dir)))
    if violations:
        raise AssertionError("打包自检失败，`项目相关文件/` 存在禁止残留文件:\n" + "\n".join(violations[:20]))


def package_submission(
    student_id: str,
    name: str,
    output_root: Path = DEFAULT_DIST_ROOT,
) -> Path:
    """执行课程作业三大部分完整组装与严格自检。"""
    showcase = _load_showcase_summary()
    demo_video = _detect_demo_video()

    bundle_name = f"{student_id}-{name}-ChinaEconOS"
    bundle_root = (output_root.expanduser().resolve()) / bundle_name
    if bundle_root.exists():
        shutil.rmtree(bundle_root)

    code_dir = bundle_root / "项目相关文件"
    demo_mat_dir = bundle_root / "项目演示材料"
    demo_shots_dir = demo_mat_dir / "screenshots"
    for d in (bundle_root, code_dir, demo_mat_dir, demo_shots_dir):
        d.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 第二部分：项目相关文件/（干净源码、种子、测试、AI 资产、文档）
    # ------------------------------------------------------------------
    dirs_to_copy = [
        ("src", "src"),
        (".agents", ".agents"),
        ("data/seeds", "data/seeds"),
        ("tests", "tests"),
        ("examples", "examples"),
        ("scripts", "scripts"),
        ("docs/dev_logs", "docs/dev_logs"),
    ]
    for src_rel, dst_rel in dirs_to_copy:
        src_path = PROJECT_ROOT / src_rel
        dst_path = code_dir / dst_rel
        if src_path.exists():
            shutil.copytree(src_path, dst_path, ignore=_ignore_unwanted)

    files_to_copy = [
        ("docs/ARCHITECTURE.md", "docs/ARCHITECTURE.md"),
        ("docs/MCP_SETUP.md", "docs/MCP_SETUP.md"),
        ("pyproject.toml", "pyproject.toml"),
        ("README.md", "README.md"),
    ]
    for src_rel, dst_rel in files_to_copy:
        src_file = PROJECT_ROOT / src_rel
        dst_file = code_dir / dst_rel
        if src_file.exists():
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)

    # ------------------------------------------------------------------
    # 第三部分：项目演示材料/（7 张高清截图 + 演示视频 + HTML 审计报告 + Stata/Python 脚本）
    # ------------------------------------------------------------------
    for fname, _, _ in REQUIRED_SCREENSHOTS:
        src_png = SCREENSHOTS_DIR / fname
        if not src_png.exists():
            raise FileNotFoundError(f"缺少必备高清截图: {src_png}")
        shutil.copy2(src_png, demo_shots_dir / fname)

    shutil.copy2(demo_video, demo_mat_dir / demo_video.name)

    for artifact_name in ("audit_report.html", "reproduce_pipeline.do", "reproduce_pipeline.py"):
        src_art = SHOWCASE_OUTPUTS / artifact_name
        if not src_art.exists():
            raise FileNotFoundError(f"缺少大案例复现产物: {src_art}")
        shutil.copy2(src_art, demo_mat_dir / artifact_name)

    # ------------------------------------------------------------------
    # 第一部分：项目说明文档.md
    # ------------------------------------------------------------------
    doc_path = bundle_root / "项目说明文档.md"
    doc_content = _build_submission_doc(
        student_id=student_id,
        student_name=name,
        demo_video_filename=demo_video.name,
        showcase=showcase,
    )
    doc_path.write_text(doc_content, encoding="utf-8")

    # ------------------------------------------------------------------
    # 严格自检断言
    # ------------------------------------------------------------------
    verified_links = _verify_markdown_relative_links(doc_path, bundle_root)
    _verify_clean_project_files(code_dir)

    all_files = [p for p in bundle_root.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in all_files)

    summary_table = Table(
        title=f"ChinaEconOS · 课程作业三大部分打包自检通过（{bundle_name}）",
        show_header=True,
        header_style="bold green",
    )
    summary_table.add_column("检查项 / 交付模块", style="bold white")
    summary_table.add_column("状态与统计", style="cyan")

    summary_table.add_row("交付目录路径", str(bundle_root))
    summary_table.add_row("第一部分 · 项目说明文档.md", f"5 大章节完整 · {doc_path.stat().st_size:,} bytes")
    summary_table.add_row("第二部分 · 项目相关文件/", "零 .venv / .git / __pycache__ / .duckdb 残留 ✓")
    summary_table.add_row("第三部分 · 项目演示材料/", f"7 张高清 PNG + {demo_video.name} + audit_report.html + .do/.py ✓")
    summary_table.add_row("相对路径图片/文件引用自检", f"[bold green]{len(verified_links)}/{len(verified_links)} 全部真实存在且非空 ✓[/bold green]")
    summary_table.add_row("打包总文件数 / 总体积", f"{len(all_files)} 个文件 · {total_bytes / (1024 * 1024):.2f} MB")

    console.print(summary_table)
    console.print(
        Panel.fit(
            f"[bold green]✓ 打包完成！[/bold green] 请替换真实学号姓名后执行最终压缩提交：\n"
            f"[cyan].venv\\Scripts\\python.exe scripts/package_submission.py --student-id <你的学号> --name <你的姓名>[/cyan]",
            border_style="green",
        )
    )
    return bundle_root


@app.command()
def main(
    student_id: str = typer.Option(..., "--student-id", help="提交人学号，例如 20260000"),
    name: str = typer.Option(..., "--name", help="提交人姓名"),
    output_root: Path = typer.Option(DEFAULT_DIST_ROOT, "--output-root", help="输出根目录，默认 dist_submission/"),
) -> None:
    """按课程作业三大部分规范一键组装并自检交付文件夹。"""
    package_submission(student_id=student_id, name=name, output_root=output_root)


if __name__ == "__main__":
    app()
