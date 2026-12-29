# ChinaEconOS

**中国实证研究「时空与实体数据操作系统」**  
*Spatio-Temporal & Entity Data Operating System for Chinese Empirical Economics*

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastMCP](https://img.shields.io/badge/AI--Native-FastMCP%208%20Tools-0ea5e9)](docs/MCP_SETUP.md)
[![DuckDB](https://img.shields.io/badge/Lineage-DuckDB%20Immutable%20Ledger-eab308)](docs/ARCHITECTURE.md)
[![Strict Audit](https://img.shields.io/badge/Strict%20Audit-dropped__rows%20%3D%3D%200-10b981)](docs/ARCHITECTURE.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-64748b)](pyproject.toml)

---

## 为什么需要 ChinaEconOS？

中国经济学、管理学与社会科学实证研究长期受困于四类高发且隐蔽的数据治理陷阱：**跨年行政区划撤并拆分断层**、**多源中文企业名与总/分公司误匹配**、**微观追踪调查（CFPS/CHFS/CGSS/CHARLS）单位突变与量表反转**，以及**手工清洗脚本难以通过顶刊复现审查**。

**ChinaEconOS** 将这四大痛点抽象为一套可组合、可审计、AI 原生驱动的工程基础设施，并严格坚守三条硬性不变量：
1. **确定性优先（Deterministic-First）**：标准码表（GB/T 2260、18 位 USCC、Stata 原生标签）与显式可解释规则永远优于黑箱猜测；
2. **全链路可审计（End-to-End Auditability）**：输入、输出与编译脚本均计算 64 位 SHA-256 指纹并追加写入 DuckDB 不可变血缘账本；
3. **禁止静默丢弃数据（No Silent Data Drops）**：默认严格审计模式下 **`dropped_rows` 恒等于 `0`**，所有未匹配、同名多义、分支隔离与特殊缺失编码均显式留痕入账。

---

## 系统分层架构

```mermaid
flowchart TD
    RAW["多源原始实证数据\n(省市县面板 CSV · 企业库 CSV · 微观问卷 .dta/.csv)"] --> L1["核心底座层 core\n(Settings · DuckDBManager · SHA-256 · Frozen Pydantic v2 Contracts)"]

    L1 --> G["内核一 · geo_lineage\n1995–2025 行政区划血缘图谱 · 面板对齐 · 空间权重"]
    L1 --> E["内核二 · entity_resolver\n企业结构拆解 · 三阶消歧 · 总分公司硬隔离 · 灰区闭环"]
    L1 --> S["内核三 · survey_harmonizer\nStata 标签剖析 · YAML 跨期对齐 · 四大确定性探针"]

    G --> L["内核四 · lineage_compiler\nDuckDB 不可变血缘账本 · Stata/Python 双语言编译器 · 离线 HTML 审计报告"]
    E --> L
    S --> L

    L --> CLI["统一命令行 chinaecon CLI\n(Typer + Rich)"]
    L --> MCP["自研 FastMCP Server (chinaecon-mcp)\n8 个防上下文爆炸原子工具"]
    MCP --> AG["AI Agent 资产层 (.agents/)\n3 经管领域 Skills · 3 Slash Workflows · 强制审计规则"]
```

---

## 四大核心引擎 + AI 原生接入层亮点

| 模块 | 核心能力与内置资产 | 关键审计与实证护栏 |
| :--- | :--- | :--- |
| **`geo_lineage`** | 内置 109 条目录与 70 条 1995–2025 真实历史变迁（`RENAME` / `UPGRADE` / `MERGE` / `SPLIT` / `REASSIGN`），支持前后向追踪、脏地名消歧、面板对齐与 Haversine 行标准化空间权重（CSV / Stata `.dta` / `spmat`） | 同名县区（如西安长安区 vs 石家庄长安区）无省份上下文绝不盲猜；一拆多（如 2011 巢湖拆分）权重严格守恒 `∑w = 1.0` 且支持 `proportional` / `flag` / `drop` |
| **`entity_resolver`** | 内置 35 家代表性企业 51 条曾用名/USCC 别名谱系；字符 N-gram TF-IDF + 核心字号编辑距离三阶仲裁（Tier 1 精确/别名/USCC → Tier 2 高置信 → Tier 3 灰区 `review_queue.csv`） | **总/分公司绝对硬隔离**（如北京分行绝不并入总行）、**跨省同名无关联惩罚**、`apply_review_decisions` 确定性闭环 |
| **`survey_harmonizer`** | 原生解析 Stata `.dta` 变量标签与值标签，扫描 `-9/-8/-7/-2/-1/999` 特殊缺失码；Pydantic v2 + YAML 声明式跨期对齐并保留 `<var>__raw_missing` 审计列 | **四大确定性探针**：量级/单位突变（如万元↔元）、有序量表反转、KS 分布漂移、残余特殊缺失码，未清零 `CRITICAL` 告警禁止放行建模 |
| **`lineage_compiler`** | 基于 DuckDB 的不可变追加式血缘账本；Jinja2 一键编译脱离框架可独立运行的 Stata 17/18 `.do` 与纯 Pandas `.py` 复现脚本 + 零外网 CDN 单文件 `audit_report.html` | 内嵌矢量 SVG 血缘 DAG、匹配质量柱状图与 64 位 SHA-256 指纹清单；独立 `subprocess` 执行 `.py` 复现校验 100% 一致 |
| **AI 原生接入层** | 自研 **FastMCP 8 工具服务器**（`chinaecon-mcp`）、3 个经管领域 Skills（`china-panel-aligner` / `chinese-firm-matcher` / `micro-survey-auditor`）与 3 个 Slash Workflows（`/audit-dataset` / `/generate-replication-pkg` / `/handoff`） | 严格**防上下文爆炸**（表格一律落盘，仅返回紧凑 JSON 摘要、Top-K 样例、高风险优先变量画像与优雅结构化报错） |

---

## 快速安装与使用

### 1. 安装依赖（Python 3.11+）

```powershell
# 创建虚拟环境并可编辑安装（同步注册 chinaecon 与 chinaecon-mcp 命令）
python -m venv .venv
.venv\Scripts\pip.exe install -e ".[dev]"
.venv\Scripts\playwright.exe install chromium

# 运行全量自动化测试
.venv\Scripts\python.exe -m pytest
```

### 2. CLI 常用命令速览

```powershell
# 查看系统引擎状态与 AI 原生资产（8 MCP 工具 + 3 Skills + 3 Workflows）
chinaecon info
chinaecon mcp status

# 1) 追踪安徽巢湖市 2005 -> 2020 行政区划一拆多血缘树
chinaecon geo trace 巢湖市 --from-year 2005 --to-year 2020

# 2) 执行多源中文企业实体消歧与总分公司硬隔离
chinaecon entity match examples/entity_demo/left_firms.csv examples/entity_demo/right_firms.csv `
  --left-col firm_name --right-col target_name --left-uscc-col uscc --right-uscc-col uscc --output tmp/entity_out

# 3) 剖析 Stata .dta 微观问卷并运行跨期四大确定性异常探针
chinaecon survey profile examples/survey_demo/survey_2022.dta
chinaecon survey harmonize --spec examples/survey_demo/spec_raw_traps.yaml --output tmp/survey_out

# 4) 运行端到端中国经管实证大案例（一键串联四大引擎 + 独立复现校验）
.venv\Scripts\python.exe examples/china_empirical_showcase/run_showcase.py
```

### 3. 在 Antigravity / Claude Code 中接入 FastMCP

仓库已提供开源可移植配置 [`.agents/mcp_config.json`](.agents/mcp_config.json) 与详细接入文档 [`docs/MCP_SETUP.md`](docs/MCP_SETUP.md)：

```powershell
# Claude Code 一键接入（已激活虚拟环境）
claude mcp add chinaecon-os -- chinaecon-mcp
```

暴露的 **8 个原子化 MCP 工具**：`trace_adcode_lineage` · `align_regional_panel` · `build_spatial_weights` · `match_chinese_firms` · `profile_micro_survey` · `harmonize_micro_survey` · `inspect_lineage_runs` · `compile_reproducible_package`。

---

## 核心功能实测截图预览

### 1. 行政区划时空血缘追踪（`geo_lineage` · 巢湖拆分权重守恒）
![geo_lineage 安徽巢湖市拆分血缘树](docs/screenshots/02_geo_trace_demo.png)

### 2. 中文企业三阶实体消歧与总/分公司硬隔离（`entity_resolver`）
![entity_resolver 多源中文企业消歧](docs/screenshots/03_entity_match_demo.png)

### 3. 微观调查跨期对齐与四大确定性异常探针（`survey_harmonizer`）
![survey_harmonizer 跨期异常探针告警](docs/screenshots/04_survey_probes_demo.png)

### 4. AI 原生接入层资产总览（FastMCP 8 Tools · Skills · Workflows）
![chinaecon mcp status 资产总览](docs/screenshots/06_mcp_skills_overview.png)

### 5. 顶刊附录级离线 HTML 审计报告 & 自动编译独立 Stata `.do` 脚本
| 离线 HTML 审计报告（内联 SVG DAG + 柱状图 + SHA-256） | 自动编译的独立 Stata 17/18 复现脚本（`reproduce_pipeline.do`） |
| :---: | :---: |
| ![HTML 审计报告](docs/screenshots/05_html_audit_report.png) | ![Stata .do 预览](docs/screenshots/07_stata_do_preview.png) |

---

## 自动化录屏与作业三大部分一键打包

```powershell
# 自动生成 Stata 语法高亮预览图并录制 1080p 流畅演示视频
.venv\Scripts\python.exe scripts/record_demo.py

# 按“项目说明文档 + 项目相关文件 + 项目演示材料”三大部分一键打包并校验全部相对路径引用
.venv\Scripts\python.exe scripts/package_submission.py --student-id 20260000 --name 你的姓名
```

---

## 架构与协作文档导航

- [系统架构与核心冻结数据契约 (`docs/ARCHITECTURE.md`)](docs/ARCHITECTURE.md)
- [MCP Server 接入指南 (`docs/MCP_SETUP.md`)](docs/MCP_SETUP.md)
- [项目状态看板 (`docs/STATE.md`)](docs/STATE.md) · [上下文交接文档 (`docs/HANDOFF.md`)](docs/HANDOFF.md)
- [AI 协作开发日志 (`docs/dev_logs/AI_INTERACTION_LOG.md`)](docs/dev_logs/AI_INTERACTION_LOG.md)
