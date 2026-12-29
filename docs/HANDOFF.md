# ChinaEconOS 上下文交接文档（HANDOFF）

> **交接日期**：2026-12-29  
> **交接阶段**：Phase 4（`lineage_compiler`）已完成开发、全量测试与 HTML 截图核验，等待用户确认后执行 Git 提交推送 → **下一阶段将在新对话中启动 Phase 5（`mcp_server` + Agent Skills 生态集成）**  
> **强制规范**：新对话启动时，请务必先完整阅读本文件、`docs/STATE.md` 与 `docs/ARCHITECTURE.md`，切勿改动已冻结的核心接口签名。

---

## 1. 历史阶段 Git 推送记录

- **Phase 0**：`699fff1` (`chore: bootstrap ChinaEconOS phase 0 scaffold and automation tooling`) — 已推送 `origin main`
- **Phase 1**：`3772986` (`feat(geo): implement temporal adcode lineage graph, panel aligner, and spatial weights`) — 已推送 `origin main`
- **Phase 2**：`ee970ed` (`feat(entity): implement Chinese firm normalizer, alias graph, tiered matcher, and review loop`) — 已推送 `origin main`
- **Phase 3**：`98f350f` (`feat(survey): implement micro-survey profiler, YAML harmonizer, and cross-wave anomaly probes`) — 已推送 `origin main`
- **Phase 4**：`feat(lineage): implement DuckDB lineage ledger, Stata/Python compilers, and offline HTML audit report` — 待用户确认后提交推送

---

## 2. 本阶段（Phase 4 · `lineage_compiler`）已完成交付

1. **不可变 DuckDB 数据血缘账本（`src/chinaecon_os/lineage_compiler/ledger.py`）**
   - 基于 `DuckDBManager` 实现追加写入式（Append-Only）账本 `LineageLedger`（`start_run` / `record_step` / `finish_run` / `list_runs` / `get_run`），按次打开/关闭文件连接规避 Windows 文件锁冲突；
   - 严守 `StepRecord.dropped_rows == 0` 与禁止覆写已有 `run_id` / `step_id` 的不可变约束，并提供 `RunRecord.to_manifest()` 无缝导出已冻结的 `ReproducibilityManifest`；
   - 在不破坏任何已有函数默认签名的前提下，为 `geo_lineage.align_panel`、`entity_resolver.EntityMatcher.match_dataframes` 与 `survey_harmonizer.harmonize_survey` / `harmonize_from_yaml` 补充可选 `ledger` / `run_id` 自动入账钩子。

2. **双语言透明代码编译器（`src/chinaecon_os/lineage_compiler/compiler.py`）**
   - 基于 Jinja2 一键编译导出两套完全脱离 ChinaEconOS、带详尽中文注释与 SHA-256 核验的独立复现脚本：
     - `reproduce_pipeline.do`（标准 Stata 17/18 脚本，含 `version 17`、`capture log close`、区划 Crosswalk `merge` 与按权重加权、企业复核合并、微观问卷 `mvdecode` + 量表反转 + 单位换算 + `summarize`）；
     - `reproduce_pipeline.py`（零 `chinaecon_os` 依赖的纯 Pandas/NumPy 复现脚本），经 `subprocess` 真实执行验证，三大引擎复现输出与原引擎直接产出 100% 一致。

3. **顶刊附录级离线 HTML 审计报告（`src/chinaecon_os/lineage_compiler/report_generator.py`）**
   - 生成单文件、零外网 CDN 依赖的 `audit_report.html`：含顶部 5 项 KPI 卡片（含 `dropped_rows == 0` 绿标认证）、内联 SVG 数据血缘 DAG 流程图、内联 SVG 步骤匹配与质量柱状图、三大引擎详细审计区（区划拆分与权重守恒、企业三阶分布与灰区预览、微观探针告警与修复建议）以及底部 SHA-256 全链路指纹清单（含数据与导出的 `.do`/`.py` 脚本）。

4. **CLI、端到端测试与 HTML 全页高清截图**
   - 新增 `chinaecon lineage status`、`chinaecon lineage history [--limit 10]` 与 `chinaecon lineage export <run_id> --output <out_dir>`；
   - 新增 [run_full_pipeline_demo.py](file:///c:/Users/86150/Desktop/ChinaEconOS/examples/lineage_demo/run_full_pipeline_demo.py) 与 [test_lineage_compiler.py](file:///c:/Users/86150/Desktop/ChinaEconOS/tests/test_lineage_compiler.py)，全量 `pytest` **23 passed**；
   - 使用 `scripts/capture_artifact.py capture-html` 自动生成并视觉核验高清全页截图 `docs/screenshots/05_html_audit_report.png`。

---

## 3. 复现与验证命令

```powershell
# 1. 运行全量测试（含 subprocess 真实执行独立复现脚本 100% 一致校验）
.venv\Scripts\python.exe -m pytest

# 2. 运行三大引擎综合血缘流水线演示并导出复现包
.venv\Scripts\python.exe examples/lineage_demo/run_full_pipeline_demo.py

# 3. 截取离线 HTML 审计报告全页高清 PNG
.venv\Scripts\python.exe scripts/capture_artifact.py capture-html tmp/lineage_demo_bundle/replication_package/audit_report.html --output docs/screenshots/05_html_audit_report.png --viewport-width 1320 --scale 2.0

# 4. 通过 CLI 查询血缘历史并一键导出复现包
.venv\Scripts\chinaecon.exe lineage history --db tmp/lineage_demo_bundle/lineage_ledger.duckdb
.venv\Scripts\chinaecon.exe lineage export run_chinaecon_e2e_demo --output tmp/cli_repro_pkg --db tmp/lineage_demo_bundle/lineage_ledger.duckdb
```

---

## 4. 新对话启动 Phase 5（`mcp_server` + Agent Skills 生态集成）精准接棒指引

开启新对话后，Agent 应按以下步骤无缝接棒 **Phase 5 — `mcp_server`（FastMCP 工具服务层）与面向经管实证研究者的 Agent Skills / 终验交付**：

1. **先读上下文**：读取 `docs/STATE.md`、`docs/HANDOFF.md`、`docs/ARCHITECTURE.md` 以及 `src/chinaecon_os/mcp_server.py` 冻结入口签名 `create_mcp_server() -> FastMCP`。
2. **确认环境**：直接使用 `.venv\Scripts\python.exe`，先跑一次 `.venv\Scripts\python.exe -m pytest` 确认基线 23 项测试全绿。
3. **Phase 5 核心开发要点**：
   - **FastMCP 工具服务（`src/chinaecon_os/mcp_server.py`）**：
     - 将四大核心引擎能力完整封装为可被 Claude Desktop / Cursor / Antigravity 直接调用的结构化 MCP Tools & Resources（所有返回基于 Pydantic 序列化、严守 `dropped_rows == 0`）：
       - `geo_trace_adcode` / `geo_align_panel`（行政区划跨年追踪与面板对齐）；
       - `entity_normalize_firm` / `entity_match_firms`（中文企业结构拆解、三阶消歧与分支隔离）；
       - `survey_profile_file` / `survey_harmonize_panel`（`.csv`/`.dta` 元数据剖析、跨期对齐与四大探针诊断）；
       - `lineage_list_runs` / `lineage_export_bundle`（查询血缘账本与一键编译 `.do`/`.py`/HTML 报告）；
     - 接入 `chinaecon mcp serve` / `chinaecon mcp inspect` CLI 子命令。
   - **中国经管实证 Agent Skills 与使用文档**：
     - 编写面向实证研究者的端到端 `SKILL.md` / 工作流模板（如 `.agents/skills/chinaecon-empirical-pipeline/SKILL.md`）与完善 `README.md`（嵌入全部 5+ 张高清截图与快速上手示例）；
   - **全量集成测试与演示产物**：
     - 编写 `tests/test_mcp_server.py` 验证全部 MCP Tools 端到端调用与契约返回，并用 `scripts/capture_artifact.py` 截取最终验收演示图/可选滚动录屏。
