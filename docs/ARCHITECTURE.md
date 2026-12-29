# ChinaEconOS 系统架构与核心数据契约（ARCHITECTURE）

> **状态**：Phase 0 初始化冻结基线（v0.1.0）  
> **规则**：凡标记为 **Frozen（已冻结）** 的数据契约与接口签名，未经显式评审与用户确认严禁破坏性修改。

---

## 1. 核心工程原则（不变量）

1. **确定性优先（Deterministic-First）**：所有区划映射、实体对齐、变量协调均以显式标准码表和确定性规则作为第一优先级，概率/模糊策略仅作可配置补充且必须附带置信度与匹配证据。
2. **全链路可审计（End-to-End Auditability）**：输入与输出数据制品必须通过 `compute_file_sha256` 生成 64 位 SHA-256 指纹并写入 `DataArtifactRef`，每次处理均产出 `AuditReport` 与结构化 `AuditEvent`。
3. **禁止静默丢弃数据（No Silent Data Drops）**：在 `strict_audit_mode=True` 默认模式下，`AuditReport.dropped_rows` 必须恒等于 `0`。无法匹配或存在多义性的记录必须显式保留并标记 `MatchStatus.UNMATCHED` / `MatchStatus.AMBIGUOUS`。

---

## 2. 分层架构总览

```mermaid
flowchart LR
    subgraph L1["核心底座层 core"]
        CFG["config.py (Settings)"]
        DB["db.py (DuckDBManager · SHA-256)"]
        MOD["models.py (Frozen Pydantic Contracts)"]
    end

    subgraph L2["四大领域引擎"]
        G["geo_lineage"]
        E["entity_resolver"]
        S["survey_harmonizer"]
        L["lineage_compiler"]
    end

    subgraph L3["交互与 AI 原生集成层"]
        CLI["cli.py (chinaecon)"]
        MCP["mcp_server.py (FastMCP · 8 Tools)"]
        AG[".agents/ (3 Domain Skills · 3 Slash Workflows)"]
    end

    L1 --> L2
    G --> L
    E --> L
    S --> L
    L2 --> CLI
    L2 --> MCP
    MCP --> AG
```

---

## 3. 四大引擎与 MCP Server 职责边界

### 3.1 `geo_lineage` — 中国行政区划时空演化与面板映射引擎
- **职责**：
  - 维护基于民政部 GB/T 2260 历史年表的省/市/县/乡行政区划演化有向图（内置 `data/seeds/adcode_catalog.csv` 与 `adcode_transitions.csv` 70 条 1995–2025 真实变迁规则，并支持外部完整历年 CSV 一键叠加加载）；
  - 处理 `RENAME`（更名）、`UPGRADE`（撤县设区/设市/撤地设市）、`MERGE`（多合一）、`SPLIT`（一拆多，同组权重严格守恒为 1.0）与 `REASSIGN`（跨地级市划转）五类核心变迁，支持前向对齐与后向回溯及脏地名消歧；
  - 将任意年份面板观测值映射至用户指定的基准口径年份（支持 `split_policy="proportional" | "drop" | "flag"`），并基于 Haversine 球面大圆距离构建行标准化空间权重矩阵（支持 CSV 与 Stata `.dta` / `spmat` 导出）。
- **核心输出契约（Frozen）**：`GeoMappingRecord` + `AuditReport`。
- **Phase 1 向后兼容扩展契约（`chinaecon_os.geo_lineage.models` & `spatial`）**：
  - `ChangeType`、`SplitPolicy`、`CardinalityType`、`AdcodeCatalogEntry`、`AdcodeTransitionRule`、`TraceStep`、`TraceBranch`、`LineageTraceResult`、`SplitWarningRecord`、`PanelAlignmentAudit`、`SpatialWeightMethod`、`SpatialWeightMetadata`。
  - 公共入口：`AdcodeLineageGraph`、`align_panel(...)`、`build_spatial_weight_matrix(...)`。
- **CLI 命名空间**：`chinaecon geo status | trace | align`

### 3.2 `entity_resolver` — 中国经济微观实体统一解析与跨库对齐引擎
- **职责**：
  - 确定性清洗与结构化拆解中文企业名（全角转半角、异体括号统一、`province_city`、`brand_core`、`industry_desc`、`org_suffix`、`is_branch` + `branch_label`），并维护 `data/seeds/firm_aliases.csv`（51 条覆盖 35 家代表性中国企业曾用名/简称/USCC 种子记录，支持一键叠加外部大型别名 CSV）；
  - 实现“Tier 1（USCC/归一化全称/曾用名谱系）→ Tier 2（字符 N-gram TF-IDF + 核心字号编辑距离 + 冲突惩罚）→ Tier 3（`review_queue.csv` 灰区复核队列与 `apply_review_decisions` 仲裁闭环）”三阶匹配管线；
  - 硬隔离“总公司 vs 分公司”及跨分支机构，对“跨省同名无关联企业”施加显式惩罚，严禁静默丢弃（`dropped_rows == 0`）。
- **核心输出契约（Frozen）**：`EntityMatchCandidate` + `AuditReport`。
- **Phase 2 向后兼容扩展契约（`chinaecon_os.entity_resolver.models`）**：
  - `MatchTier`、`NormalizedFirmName`、`FirmAliasRecord`、`ReviewQueueItem`、`EntityMatchAudit`。
  - 公共入口：`normalize_firm_name`、`FirmAliasGraph`、`EntityMatcher`、`apply_review_decisions`。
- **CLI 命名空间**：`chinaecon entity status | normalize | match`

### 3.3 `survey_harmonizer` — 微观调查数据跨期语义对齐与确定性异常探针引擎
- **职责**：
  - 多格式元数据剖析（`profiler.py`）：支持解析 `.csv` 与 Stata `.dta`（通过 `pd.read_stata(..., iterator=True, convert_categoricals=False)` 原生提取 `variable_labels` 与 `value_labels`），自动扫描中国微观调查（CFPS/CHFS/CGSS/CHARLS/农户调研）常见特殊缺失编码（`-9/-8/-7/-2/-1/77/88/98/99/999/9999`）并评估潜在污染风险；
  - 声明式跨期对齐引擎（`spec.py` & `harmonizer.py`）：基于 Pydantic v2 + YAML 定义 `HarmonizationSpec`，支持逐波次原始变量映射、特殊缺失编码置空并保留 `<var>__raw_missing` 审计列、单位换算倍率 `scale_factor`、有序量表方向反转 `invert_scale` 与离散值重编码 `recode_map`，纵向拼接长面板并严格强制 `dropped_rows == 0`；
  - 四大确定性跨期异常探针（`probes.py`）：在对齐后自动运行**量级/单位突变探针**（捕获 10x–10000x 口径突变）、**量表方向疑似反转探针**（偏度变号 + 高低端结构翻转 + 镜像 KS 收敛）、**跨期分布剧烈漂移探针**（`scipy.stats.ks_2samp`）与**残余特殊缺失编码探针**，输出 `INFO`/`WARN`/`CRITICAL` 分级告警与可执行 YAML 修复建议。
- **核心输出契约（Frozen）**：`SurveyVariableSpec` + `AuditReport`。
- **Phase 3 向后兼容扩展契约（`chinaecon_os.survey_harmonizer`）**：
  - `ContaminationRisk`、`SpecialMissingHit`、`VariableProfile`、`DatasetProfile`、`WaveFileConfig`、`WaveVariableMapping`、`VariableHarmonizationRule`、`HarmonizationSpec`、`ProbeSeverity`、`ProbeType`、`ProbeAlert`、`WaveSampleSummary`、`WaveVariableAudit`、`HarmonizationAudit`。
  - 公共入口：`profile_survey_file`、`load_harmonization_spec`、`harmonize_survey`、`harmonize_from_yaml`、`run_cross_wave_probes`。
- **CLI 命名空间**：`chinaecon survey status | profile | harmonize`

### 3.4 `lineage_compiler` — 全链路不可变血缘账本、双语言透明代码编译器与离线 HTML 审计报告引擎
- **职责**：
  - 不可变数据血缘账本（`ledger.py`）：基于 `DuckDBManager` 持久化记录每次运行（`RunRecord`）与步骤 DAG 拓扑（`StepRecord`），涵盖所属引擎（`geo_lineage` / `entity_resolver` / `survey_harmonizer`）、输入/输出 `DataArtifactRef` SHA-256 指纹、输入/输出行数、严格不变量 `dropped_rows == 0`、完整参数快照与告警摘要；前三大引擎均通过向后兼容的可选 `ledger` / `run_id` 参数支持自动入账，并可一键导出冻结的 `ReproducibilityManifest`；
  - 双语言透明代码编译器（`compiler.py`）：基于 Jinja2 将入账运行编译为完全独立、脱离 ChinaEconOS 也可直接运行的两套学术复现脚本——标准 Stata 17/18 `reproduce_pipeline.do` 与零框架依赖纯 Pandas `reproduce_pipeline.py`；
  - 顶刊附录级离线 HTML 审计报告（`report_generator.py`）：生成零外网 CDN 依赖的单文件 `audit_report.html`，内嵌矢量 SVG 数据血缘 DAG 流程图、步骤匹配与质量健康度柱状图、分引擎审计详情与全链路 SHA-256 学术指纹清单。
- **核心输出契约（Frozen）**：`LineageNode`、`LineageEdge`、`ReproducibilityManifest`。
- **Phase 4 向后兼容扩展契约（`chinaecon_os.lineage_compiler`）**：
  - `StepRecord`、`RunRecord`、`LineageLedger`、`CompiledScriptsResult`、`ReplicationBundleResult`。
  - 公共入口：`LineageLedger`、`compile_replication_scripts`、`generate_html_audit_report`、`export_replication_bundle`。
- **CLI 命名空间**：`chinaecon lineage status | history | export`

### 3.5 `mcp_server` — AI 原生接入层（FastMCP Server + Domain Skills + Slash Workflows）
- **职责**：
  - 基于 `FastMCP`（stdio 协议）暴露 **8 个原子化、防上下文爆炸** 的生产级工具，覆盖全部四大引擎，控制台入口 `chinaecon-mcp = "chinaecon_os.mcp_server:main"`：
    1. `trace_adcode_lineage(region, from_year, to_year, province=None)` — 前后向行政区划血缘路径查询与同名消歧；
    2. `align_regional_panel(input_csv, region_col, year_col, target_year, value_cols, output_csv, split_policy="proportional", ledger_db=None, province_col=None)` — 跨期面板区划对齐、Crosswalk 导出与可选 DuckDB 血缘入账；
    3. `build_spatial_weights(coords_csv, output_csv, method="inverse_distance", row_standardize=True, ...)` — Haversine 行标准化空间权重矩阵构建与 CSV / Stata（`.dta` & `_spmat.txt`）导出；
    4. `match_chinese_firms(left_csv, right_csv, left_col, right_col, output_dir, ledger_db=None, ...)` — 中文企业三阶实体消歧、总分公司硬隔离与灰区 `review_queue.csv` 导出；
    5. `profile_micro_survey(file_path)` — `.dta` / `.csv` 微观问卷变量标签、值标签与特殊缺失编码污染扫描（高风险优先、单次上限 50 列防上下文爆炸）；
    6. `harmonize_micro_survey(spec_yaml_path, output_dir, ledger_db=None)` — YAML 声明式跨期对齐、四大确定性异常探针诊断与 `ready_for_modeling` 零严重告警门禁；
    7. `inspect_lineage_runs(ledger_db, limit=10)` — DuckDB 不可变血缘账本历史运行记录检索；
    8. `compile_reproducible_package(ledger_db, run_id, output_dir)` — 一键编译导出 Stata `.do`、纯 Pandas `.py`、离线 `audit_report.html` 与 `reproducibility_manifest.json`；
  - **防上下文爆炸与优雅报错契约**：所有大表/矩阵一律落盘，工具仅返回紧凑 JSON 摘要、审计统计（`dropped_rows == 0`）、Top-K 样例、SHA-256 指纹与结构化 `MCPErrorResponse`；
  - **AI 领域资产生态**：配套 `.agents/mcp_config.json`、`docs/MCP_SETUP.md`、3 个高专业度经管领域 Skills（`china-panel-aligner`、`chinese-firm-matcher`、`micro-survey-auditor`）及 Slash Workflows（`/audit-dataset`、`/generate-replication-pkg`、`/handoff`）。
- **入口函数（Frozen）**：`chinaecon_os.mcp_server.create_mcp_server() -> FastMCP`（并新增 `main()` 供 `chinaecon-mcp` 调用）。
- **CLI 命名空间**：`chinaecon mcp status | serve`

---

## 4. 已冻结的核心公共接口清单（Frozen Contracts v0.1.0）

位于 `src/chinaecon_os/core/`：

| 模块 | 冻结符号 | 职责说明 |
| :--- | :--- | :--- |
| `core.config` | `Settings`, `get_settings()` | Pydantic 全局配置与 `CHINAECON_*` 环境变量加载 |
| `core.db` | `DuckDBManager` | DuckDB 内存/文件连接上下文管理器及 `execute` / `fetchall` / `fetch_df` / `table_exists` |
| `core.db` | `compute_file_sha256`, `compute_bytes_sha256`, `compute_text_sha256` | 确定性 SHA-256 指纹计算工具 |
| `core.models` | `AuditSeverity`, `MatchStatus` | 全局审计级别与匹配状态枚举 |
| `core.models` | `DataArtifactRef`, `AuditEvent`, `AuditReport` | 数据制品指纹与模块审计报告契约（含 `dropped_rows == 0` 强制校验） |
| `core.models` | `GeoMappingRecord`, `EntityMatchCandidate`, `SurveyVariableSpec` | 前三大业务引擎标准化输出/配置契约 |
| `core.models` | `LineageNode`, `LineageEdge`, `ReproducibilityManifest` | 血缘图与复现清单契约 |
| `cli` | `app`（控制台命令 `chinaecon`） | 统一 Typer + Rich CLI 入口及 `info`/`geo`/`entity`/`survey`/`lineage`/`mcp` 子命令组 |
