# ChinaEconOS AI 协作开发日志（AI_INTERACTION_LOG）

本日志按时间倒序或顺序记录每个 Phase 的关键工程决策、文件改动、验证命令与截图产物，确保跨对话协作可追溯、可审计。

---

## 日志模板

```markdown
### [YYYY-MM-DD] Phase X — 阶段标题
- **目标**：本阶段核心任务与范围边界
- **关键变更**：新增/修改的核心文件与设计决策
- **验证命令与结果**：pytest / CLI / 截图验证记录
- **可视化产物**：docs/screenshots/ 下的截图或录屏路径
- **Git 状态**：commit hash / push 状态
```

---

### [2026-12-29] Phase 0 — 工程脚手架、反重力规则配置、上下文交接体系与自动截图工具初始化
- **目标**：在不提前编写核心业务算法的前提下，完成 ChinaEconOS Python 3.11+ 工程骨架、DuckDB/SHA-256/Pydantic 底座、反重力规则与 `/handoff` 交接流程、自动化截图录屏工具及冒烟自检。
- **关键变更**：
  - 工程与核心模块：`pyproject.toml`、`src/chinaecon_os/core/{config.py,db.py,models.py}`、`src/chinaecon_os/cli.py`、`src/chinaecon_os/mcp_server.py`，以及四大核心引擎占位包；
  - 反重力规范与工作流：`.agents/rules/project-protocol.md`、`.agents/workflows/handoff.md`；
  - 自动化可视化工具：`scripts/capture_artifact.py`（采用 Rich 捕获 ANSI 输出 + Playwright Chromium 2x 渲染方案，原生兼容中文字体，规避 Windows 本地 Cairo 依赖问题）；
  - 架构与交接文档：`README.md`、`docs/ARCHITECTURE.md`、`docs/STATE.md`、`docs/HANDOFF.md`、`.gitignore`。
- **关键排错与跨平台修复留痕（Windows Rich ANSI 色彩丢失与边框折行）**：
  1. **现象发现**：首次运行 `capture_artifact.py capture-cli "chinaecon --help"` 后，对产物 `docs/screenshots/01_phase0_cli_help.png` 进行视觉核验，发现两个隐蔽问题：(a) CLI 输出完全丢失 ANSI 色彩；(b) `Options` / `Commands` 方框边框发生折行错位。
  2. **根因定位**：通过检视 `typer.rich_utils._get_rich_console()` 与 `rich.console.Console._detect_color_system()` 源码确认：在 Windows 无 PTY 管道子进程（`subprocess.run(..., capture_output=True)`）中，Win32 `GetConsoleMode()` 调用失败，导致 Rich 判定 `legacy_windows=True` 并回退至 `ColorSystem.WINDOWS`（调用 Win32 API 而非输出 `\x1b[...]` ANSI 转义序列）；同时未传递 `TERMINAL_WIDTH` 且 `record_console.print` 未启用 `soft_wrap=True`，导致边框按默认宽度二次折行。
  3. **修复方案**：在 `scripts/capture_artifact.py` 中新增 `_build_chinaecon_subprocess_args()`，通过轻量 Python 子进程启动器显式声明 `WindowsConsoleFeatures(vt=True, truecolor=True)` 与 `detect_legacy_windows=lambda: False`，并补齐 `TERMINAL_WIDTH`、`COLORTERM=truecolor` 与 `soft_wrap=True`。
  4. **复验结果**：重新运行全量 `pytest` 后，视觉核验 `01_phase0_cli_help.png` 已完整保留 24-bit TrueColor 色彩、中文文本清晰且圆角面板无折行。
- **验证命令与结果**：
  - `.venv\Scripts\python.exe -m pytest` → **4 passed in 4.69s**（覆盖 CLI `--help`/`info`、DuckDB 内存与文件连接、SHA-256 哈希、严格审计不变量、自动化 CLI 截图）
  - `.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon --help" --output docs/screenshots/01_phase0_cli_help.png` → 生成 2x 真彩色高清 PNG（271,846 bytes）并经视觉核验无乱码与断行
- **可视化产物**：
  - `docs/screenshots/01_phase0_cli_help.png`
- **Git 状态**：已提交（`699fff1`：`chore: bootstrap ChinaEconOS phase 0 scaffold and automation tooling`）并成功推送至 `origin main`。

---

### [2026-12-29] Phase 1 — 内核一 `geo_lineage`（中国历史行政区划时序血缘图谱引擎）
- **目标**：构建内置 40+ 条 1995–2025 真实历史行政区划变迁种子库、时序血缘有向图引擎（前后向追踪+脏地名消歧）、面板对齐与空间权重矩阵模块，接入 `chinaecon geo` CLI 并完成全覆盖单元测试与演示截图。
- **关键变更**：
  - 种子数据：`data/seeds/adcode_catalog.csv`（109 条目录）与 `data/seeds/adcode_transitions.csv`（70 条 1998–2021 真实变迁，完整覆盖 `RENAME`、`UPGRADE`、`MERGE`、`SPLIT`、`REASSIGN` 五类）；
  - 核心引擎：`src/chinaecon_os/geo_lineage/{models.py,graph.py,aligner.py,spatial.py,__init__.py}`，严格兼容冻结契约 `GeoMappingRecord` 与 `AuditReport`，通过时间单调推进避免同码更名/拆分环路，支持吸收式合并与新设式合并后向回溯，内置 Haversine 空间权重与 CSV/Stata（`.dta` & `spmat`）导出；
  - CLI 与架构文档：更新 `src/chinaecon_os/cli.py`（新增 `geo trace` Rich Tree 与 `geo align` 审计命令）与 `docs/ARCHITECTURE.md`；
  - 单元测试：新增 `tests/test_geo_lineage.py`（7 大测试套件覆盖全部核心场景）。
- **验证命令与结果**：
  - `.venv\Scripts\python.exe -m pytest` → **11 passed in 5.08s**
  - `.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon geo trace 巢湖市 --from-year 2005 --to-year 2020" --output docs/screenshots/02_geo_trace_demo.png --title "ChinaEconOS geo_lineage — 安徽巢湖市拆分时序血缘追踪" --width 112` → 生成 2x 真彩色高清 PNG（400,390 bytes）并经视觉核验
- **可视化产物**：
  - `docs/screenshots/02_geo_trace_demo.png`
- **Git 状态**：已提交（`3772986`：`feat(geo): implement temporal adcode lineage graph, panel aligner, and spatial weights`）并成功推送至 `origin main`。

---

### [2026-12-29] Phase 2 — 内核二 `entity_resolver`（中文企业与机构多源实体消歧引擎）
- **目标**：构建内置 35+ 家代表性中国企业曾用名/简称/USCC 种子库、中文企业名确定性归一化与结构拆解器、基于字符 N-gram TF-IDF + 字号编辑距离的三阶置信度仲裁引擎（含分支机构硬隔离、跨省同名惩罚与 `review_queue.csv` 人工/Agent 仲裁闭环），接入 `chinaecon entity` CLI 并产出全覆盖测试与演示截图。
- **关键变更**：
  - 种子库：`data/seeds/firm_aliases.csv`（51 条覆盖 35 家知名中国企业更名、简称与 18 位 USCC 记录）；
  - 核心引擎：`src/chinaecon_os/entity_resolver/{models.py,normalizer.py,alias_graph.py,matcher.py,__init__.py}`，使用 `scipy.sparse` 实现零新增依赖的字符 N-gram TF-IDF 余弦相似度，严格遵守 `AuditReport.dropped_rows == 0`；
  - CLI 与演示数据：更新 `src/chinaecon_os/cli.py`（新增 `entity status / normalize / match`）、新增 `examples/entity_demo/{left_firms.csv,right_firms.csv}` 与 `tests/test_entity_resolver.py`；
  - 文档同步：更新 `docs/ARCHITECTURE.md`、`docs/STATE.md` 与 `docs/HANDOFF.md`（含新对话启动 Phase 3 的完整接棒指南）。
- **关键排错留痕（行业尾缀贪心切分导致字号边界偏移）**：
  1. **现象发现**：首次运行 `tests/test_entity_resolver.py` 时，`"苏州星河智能装备有限公司"` 与 `"苏州星河智能装备科技股份有限公司"` 未命中 Tier 2（意外落入 `tier3_review`）。
  2. **根因定位**：检查结构化拆解输出发现，`_INDUSTRY_TERMS` 中曾包含跨词边界的 4 字组合词 `"装备科技"`，导致右侧贪心最长匹配优先剥离 `"装备科技"` 而残留 `"星河智能"`，而对比侧剥离 `"智能装备"` 后得到 `"星河"`，使字号编辑距离相似度从 `1.0` 骤降至 `0.5`。
  3. **修复方案**：移除跨边界组合词 `"装备科技"` 并补充原子行业词 `"智能"`，使右侧迭代剥离按“科技 → 智能装备”自然收敛至同一字号 `"星河"`，综合得分恢复至 `0.95` 并稳定进入 Tier 2。
- **验证命令与结果**：
  - `.venv\Scripts\python.exe -m pytest` → **15 passed in 5.52s**
  - `.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon entity match examples/entity_demo/left_firms.csv examples/entity_demo/right_firms.csv --left-col firm_name --right-col target_name --left-uscc-col uscc --right-uscc-col uscc --output tmp/entity_demo_out" --output docs/screenshots/03_entity_match_demo.png --title "ChinaEconOS entity_resolver — 多源中文企业实体消歧与三级审计" --width 128` → 生成 2x 真彩色高清 PNG（562,413 bytes）并经视觉核验
- **可视化产物**：
  - `docs/screenshots/03_entity_match_demo.png`
- **Git 状态**：已提交（`feat(entity): implement Chinese firm normalizer, alias graph, tiered matcher, and review loop`）并成功推送至 `origin main`。

---

### [2026-12-29] Phase 3 — 内核三 `survey_harmonizer`（微观调查数据跨期语义对齐与确定性异常探针引擎）
- **目标**：补充 `pyyaml` 依赖，构建支持 `.csv`/`.dta`（原生提取 Stata 变量标签与值标签）的元数据与特殊缺失编码剖析器、基于 Pydantic v2 + YAML 的声明式跨期对齐引擎（严守 `dropped_rows == 0`），以及量级/单位突变、量表方向反转、KS 分布漂移、残余特殊缺失编码四大确定性跨期异常探针，接入 `chinaecon survey` CLI 并完成两期仿真 `.dta` 演示集、全量测试与高清彩色告警截图。
- **关键变更**：
  - 依赖同步：`pyproject.toml` 补充声明 `pyyaml>=6.0.1`（当前 `.venv` 已安装 `pyyaml 6.0.5`、`pandas 3.1.2`、`scipy 1.18.1`）；
  - 核心引擎：`src/chinaecon_os/survey_harmonizer/{profiler.py,spec.py,harmonizer.py,probes.py,__init__.py}`，严格向后兼容已冻结 `SurveyVariableSpec` 与 `AuditReport`（`dropped_rows == 0`），置空特殊缺失码时保留 `<var>__raw_missing` 审计列；
  - CLI 与演示集：更新 `src/chinaecon_os/cli.py`（新增 `survey status / profile / harmonize` 及 `--export-dta`），新增 `examples/survey_demo/{generate_demo_data.py,survey_2018.dta,survey_2022.dta,spec_raw_traps.yaml,spec_fixed.yaml}` 与 `tests/test_survey_harmonizer.py`；
  - 文档同步：更新 `docs/ARCHITECTURE.md`、`docs/STATE.md` 与 `docs/HANDOFF.md`（含 Phase 4 `lineage_compiler` & `mcp_server` 接棒指引）。
- **关键排错留痕**：
  1. **pandas 3.1.2 `StataReader` 接口差异**：实测 `.venv` 中 `pandas 3.1.2` 的 `StataReader` 不再暴露直接 `.close()` 方法，且 `value_labels()` 的键为 `np.int32`。改用 `with pd.read_stata(path, iterator=True, convert_categoricals=False) as reader:` 上下文管理器一次读取，并通过 `_varlist` / `_lbllist` 精确绑定列级值标签并将键统一规范为字符串，彻底消除兼容风险。
  2. **Rich 探针诊断表长文本截断优化**：首次视觉核验 `04_survey_probes_demo.png` 时发现诊断列默认 `overflow="ellipsis"` 导致部分长中文建议末尾出现 `...` 省略号；在 `cli.py` 中为诊断列补充 `overflow="fold"` 与 `show_lines=True` 并将截图列宽微调至 `136`，复验后所有异常诊断与 YAML 修复建议均 100% 完整展示。
- **验证命令与结果**：
  - `.venv\Scripts\python.exe -m pytest` → **20 passed in 7.09s**（覆盖 `.dta`/`.csv` 标签剖析与缺失扫描、三大陷阱 5 条 CRITICAL 告警精准命中、修复 YAML 后 0 告警且跨期均值恢复一致、`recode_map` 与缺列容错、`dropped_rows == 0` 与 CLI 端到端）
  - `.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon survey harmonize --spec examples/survey_demo/spec_raw_traps.yaml --output tmp/survey_probes_demo_out" --output docs/screenshots/04_survey_probes_demo.png --title "ChinaEconOS survey_harmonizer — 跨期调查语义对齐与四大确定性异常探针" --width 136` → 生成 2x 真彩色高清 PNG（996,081 bytes）并经视觉核验
- **可视化产物**：
  - `docs/screenshots/04_survey_probes_demo.png`
- **Git 状态**：已完成全部开发与验证，按用户要求等待确认后执行 Phase 3 `git add / commit / push`。

---

### [2026-12-29] Phase 4 — 内核四 `lineage_compiler`（全链路不可变血缘账本 + 双语言透明代码编译器 + 离线 HTML 审计报告）
- **目标**：构建基于 DuckDB 的不可变血缘账本（支持三大上游引擎向后兼容自动入账）、基于 Jinja2 的双语言透明代码编译器（输出脱离 ChinaEconOS 可独立运行的 Stata `.do` 与纯 Pandas `.py` 脚本）及零外网 CDN 依赖的顶刊附录级离线 HTML 审计报告，接入 `chinaecon lineage` CLI 并完成独立脚本真实执行复现校验与全页 HTML 高清截图。
- **关键变更**：
  - 不可变血缘账本：`src/chinaecon_os/lineage_compiler/ledger.py`（`LineageLedger`、`RunRecord`、`StepRecord` 及冻结契约 `ReproducibilityManifest` 转换，文件库采用按次连接关闭机制规避 Windows 文件锁，严守追加不可覆写与 `dropped_rows == 0`）；
  - 上游引擎无侵入入账钩子：为 `geo_lineage/aligner.py`、`entity_resolver/matcher.py` 与 `survey_harmonizer/harmonizer.py` 增加可选 `ledger` / `run_id` 参数；
  - 双语言编译器与 HTML 报告：`src/chinaecon_os/lineage_compiler/{compiler.py,report_generator.py,__init__.py}`，实现 `compile_replication_scripts`、`generate_html_audit_report`（内联 SVG DAG + 柱状图 + 分引擎审计 + 全链路 SHA-256 清单）与一键 `export_replication_bundle`；
  - CLI、综合演示与测试：更新 `src/chinaecon_os/cli.py`（新增 `lineage status / history / export`），新增 `examples/lineage_demo/run_full_pipeline_demo.py` 与 `tests/test_lineage_compiler.py`；
  - 文档同步：更新 `docs/ARCHITECTURE.md`、`docs/STATE.md` 与 `docs/HANDOFF.md`（含 Phase 5 `mcp_server` + Agent Skills 接棒指南）。
- **关键排错留痕**：
  1. **Jinja2 HTML 模板引用 `SplitWarningRecord` 字段名对齐**：首次运行 `test_lineage_compiler.py` 时，HTML 模板中误写 `sp.total_weight` / `sp.source_code` / `sp.source_year`，核对 `geo_lineage/models.py` 冻结扩展模型后更正为 `sp.weights | sum`、`sp.source_adcode` 与 `sp.year`，同时补充拆分目标名称展示。
  2. **窄终端下 `lineage history` 列折叠适配**：`CliRunner()` 默认 80 列宽下 `no_wrap=True` 会截断 `Run ID`；优化 `cli.py` 中表格列采用 `overflow="fold"` 并在测试中显式设置 `COLUMNS=140`，保证任意终端宽度均可完整读取 `run_id`。
- **验证命令与结果**：
  - Phase 3 Git 推送：`98f350f` (`feat(survey): implement micro-survey profiler, YAML harmonizer, and cross-wave anomaly probes`) 已成功推送至 `origin main`；
  - `.venv\Scripts\python.exe -m pytest` → **23 passed in 9.88s**（其中 `test_three_engine_pipeline_reproduce_python_execution_and_html_report` 通过 `subprocess` 真实执行脱离 `chinaecon_os` 的 `reproduce_pipeline.py`，核验三大引擎复现输出与原引擎 100% 一致）；
  - `.venv\Scripts\python.exe scripts/capture_artifact.py capture-html tmp/lineage_demo_bundle/replication_package/audit_report.html --output docs/screenshots/05_html_audit_report.png --viewport-width 1320 --scale 2.0` → 生成 2x 全页高清 PNG（2,552,435 bytes）并经视觉核验无乱码与溢出。
- **可视化产物**：
  - `docs/screenshots/05_html_audit_report.png`
- **Git 状态**：已提交（`fd30f71`：`feat(lineage): implement immutable DuckDB ledger, Stata/Python compiler, and offline HTML audit report`）并成功推送至 `origin main`。

---

### [2026-12-29] Phase 5 — AI 原生接入层（自研 `FastMCP` 8 工具服务器 + 3 个经管领域 Skills + 2 个 Slash Workflows）
- **目标**：将占位 MCP 升级为生产级 `FastMCP`（stdio）工具服务器，封装 8 个原子化、防上下文爆炸的经管数据治理工具；注册 `chinaecon-mcp` 可执行入口与 `chinaecon mcp status` CLI；编写 3 个高专业度经管领域 Skills、2 个实用 Slash Workflows、`.agents/mcp_config.json` 与 `docs/MCP_SETUP.md`，完成全覆盖测试与资产总览截图核验。
- **关键变更**：
  - **FastMCP Server (`src/chinaecon_os/mcp_server.py`)**：保留冻结入口 `create_mcp_server() -> FastMCP`，新增 8 个生产工具（`trace_adcode_lineage`、`align_regional_panel`、`build_spatial_weights`、`match_chinese_firms`、`profile_micro_survey`、`harmonize_micro_survey`、`inspect_lineage_runs`、`compile_reproducible_package`），内置 `MCPErrorResponse` 优雅报错与防上下文爆炸上限（预览行 `<=5`、空间边 `<=5`、宽表变量画像 `<=50` 且高风险优先、告警 `<=20`）；
  - **入口注册与配置**：在 `pyproject.toml` 注册 `chinaecon-mcp = "chinaecon_os.mcp_server:main"` 并重新可编辑安装生成 `.venv\Scripts\chinaecon-mcp.exe`；新增 `.agents/mcp_config.json` 与 `docs/MCP_SETUP.md`（覆盖 Antigravity 与 Claude Code 一键接入）；
  - **CLI 升级 (`src/chinaecon_os/cli.py`)**：将 `mcp` 升级为子命令组，新增 `chinaecon mcp status`（Rich 三表美观展示 8 个 MCP 工具、本地 `.agents/skills/` 与 `.agents/workflows/` 资产总览）及 `chinaecon mcp serve`；
  - **领域 Skills 与 Slash Workflows**：新增 `.agents/skills/{china-panel-aligner,chinese-firm-matcher,micro-survey-auditor}/SKILL.md` 及 `.agents/workflows/{audit-dataset.md,generate-replication-pkg.md}`；
  - **测试与文档同步**：新增 `tests/test_mcp_server.py`，更新 `docs/ARCHITECTURE.md`、`docs/STATE.md` 与 `docs/HANDOFF.md`（含 Phase 6 大案例演示、录屏与作业三大部分打包指引）。
- **关键排错留痕**：
  1. **`pip install -e . --no-deps --no-build-isolation` 找不到 `hatchling`**：项目 `.venv` 未预装构建后端 `hatchling`，改为标准构建隔离安装 `.venv\Scripts\pip.exe install -e . --no-deps` 后成功生成 `.venv\Scripts\chinaecon-mcp.exe`，并经真实子进程 stdio JSON-RPC `initialize` 握手返回 `{'name': 'ChinaEconOS', 'version': '4.2.12'}`；
  2. **`profile_micro_survey` 契约字段名对齐**：首轮 `pytest` 中 `test_all_eight_mcp_tools_end_to_end_and_anti_context_explosion` 捕获到 `VariableProfile` 与 `SpecialMissingHit` 的属性名差异（实际字段为 `unique_count` 与 `semantic_hint`，而非 `n_unique` 与 `meaning`）；核对 `survey_harmonizer/profiler.py` 后立即修正并补充返回 `contamination_note` 与 `value_label`，复测 26/26 全绿。
- **验证命令与结果**：
  - `.venv\Scripts\python.exe -m pytest` → **26 passed in 12.39s**（验证 FastMCP 8 工具注册与 Schema 完整性、8 工具端到端串联真实数据与 DuckDB 账本、60 行面板/12×12 空间矩阵/65 列宽表防上下文爆炸截断、8 项异常优雅报错、Skills/Workflows/JSON 配置与 CLI 状态校验）
  - `.venv\Scripts\chinaecon-mcp.exe` stdio JSON-RPC `initialize` 握手 → `STDIO MCP HANDSHAKE OK: {'name': 'ChinaEconOS', 'version': '4.2.12'}`
  - `.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon mcp status" --output docs/screenshots/06_mcp_skills_overview.png --title "ChinaEconOS AI 原生接入层 — FastMCP (8 Tools) · Domain Skills · Slash Workflows" --width 138` → 生成 2x 真彩色高清 PNG（1,186,542 bytes）并经视觉核验无截断、无乱码
- **可视化产物**：
  - `docs/screenshots/06_mcp_skills_overview.png`
- **Git 状态**：已对 `.agents/mcp_config.json` 与 `docs/MCP_SETUP.md` 完成开源可移植路径脱敏，提交（`4203ad4`：`feat(ai): implement FastMCP 8-tool server, domain skills, and slash workflows`）并切换 `http.version=HTTP/1.1` 成功推送至 `origin main`。

---

### [2026-12-29] Phase 6 — 端到端中国经管实证大案例、1080p 自动录屏、旗舰 README 与课程作业三大部分打包
- **目标**：构建串联全部四大引擎的中国经管实证综合大案例并验证独立 Python 复现；生成 Stata `.do` 高清语法高亮预览图与 60–90 秒 1080p 流畅演示视频；编写严格符合课程作业“三大部分”规范的一键打包与相对路径自检脚本；升级旗舰级 `README.md` 并完成全量测试验收。
- **关键变更**：
  - **综合实证大案例 (`examples/china_empirical_showcase/`)**：新增 `generate_dirty_research_data.py` 与 `run_showcase.py`，模拟《区域政策、企业绿色创新与家庭福利——多源脏数据全链路治理》，一次性联动 `geo_lineage`（2005–2022 县域对齐 + 10×10 空间权重）、`entity_resolver`（三阶消歧 + 总分公司硬隔离 + 跨省同名惩罚 + `apply_review_decisions` 闭环）、`survey_harmonizer`（600 行 260 平衡户 `.dta` 陷阱诊断 5 CRITICAL → 修复后 0 告警）与 `lineage_compiler`（导出 `.do`/`.py`/HTML 报告且独立 `subprocess` 复现验证 100% 通过）；
  - **Stata 预览图与 1080p 自动录屏 (`scripts/record_demo.py`)**：生成 `docs/screenshots/07_stata_do_preview.png` 并用 Playwright 录制 1920×1080、25 fps、时长 **81.36 秒** 的流畅演示视频 `docs/demo/ChinaEconOS_demo.webm`（31.76 MB，涵盖封面卡 → 4 核心模块截图展播 → 实时滚动 `audit_report.html` → Stata `.do` 脚本 → 总结封底卡）；
  - **课程作业三大部分一键打包 (`scripts/package_submission.py`)**：支持 `--student-id` 与 `--name` 参数组装 `项目说明文档.md`（严格 5 大章节，全部指标源自真实运行快照与日志）、`项目相关文件/`（严格排除 `.venv`/`.git`/`__pycache__`/`*.duckdb`）与 `项目演示材料/`（7 张高清截图 + 演示视频 + HTML 审计报告 + `.do`/`.py`），内置全部相对路径链接非空自检断言；
  - **旗舰 README 与测试**：升级 `README.md` 并新增 `tests/test_showcase_and_packaging.py`。
- **关键排错留痕**：
  1. **GitHub 推送大截图遭遇 HTTP 408 超时**：Phase 5 推送 `4203ad4` 时默认 HTTP/2 上传侧带断连，使用 `git -c http.version=HTTP/1.1 -c http.postBuffer=524288000 push origin main` 后 2 秒内稳定推送成功；
  2. **本机 `ffmpeg` 编码器检测与 `.webm` 优雅降级**：检测到 Playwright 缓存的 `ffmpeg-win64.exe` 仅内置 `libvpx-vp9` 而无 H.264/MP4 编码器，`record_demo.py` 自动保留原生 1080p VP9 高清 `docs/demo/ChinaEconOS_demo.webm`，`package_submission.py` 自动适配视频扩展名并完成链接自检；
  3. **`package_submission.py` f-string 大括号转义修复**：在生成 `项目说明文档.md` 模板时及时捕获日志引文中 `{'name': ...}` 与 `${workspaceFolder}` 的单大括号格式冲突，双写转义并通过完整试跑与单元测试。
- **验证命令与结果**：
  - `.venv\Scripts\python.exe examples/china_empirical_showcase/run_showcase.py` → 4 大引擎全流程 `dropped_rows == 0`，独立 `reproduce_pipeline.py` 子进程复现 100% 通过
  - `.venv\Scripts\python.exe scripts/record_demo.py` → 生成 `07_stata_do_preview.png` 与 `docs/demo/ChinaEconOS_demo.webm`（1920×1080, 01:21.36, 31.76 MB）
  - `.venv\Scripts\python.exe scripts/package_submission.py --student-id 20260000 --name 你的姓名` → 104 文件 / 38.17 MB，**12/12 相对路径引用自检通过**，零 `.venv`/`.git`/`__pycache__`/`.duckdb` 残留
  - `.venv\Scripts\python.exe -m pytest` → **27 passed in 12.85s**
- **可视化产物**：
  - `docs/screenshots/07_stata_do_preview.png`
  - `docs/demo/ChinaEconOS_demo.webm`
- **Git 状态**：Phase 6 全部完成并验证通过，等待用户确认后执行最终 `git add / commit / push`。
