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

    subgraph L3["交互与集成层"]
        CLI["cli.py (chinaecon)"]
        MCP["mcp_server.py (FastMCP)"]
    end

    L1 --> L2
    G --> L
    E --> L
    S --> L
    L2 --> L3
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

### 3.3 `survey_harmonizer` — 微观家户与企业追踪调查跨波次变量协调引擎
- **职责**：
  - 以声明式规范（`SurveyVariableSpec`）管理 CFPS、CHFS、CHARLS、CGSS 等多波次问卷变量映射；
  - 统一计量单位、价格平减基准及特殊缺失编码（拒答、不适用、不知道等），保留原始缺失原因编码而非静默转为 `NaN`；
  - 生成跨波次样本流失与口径变动审计摘要。
- **核心输出契约（Frozen）**：`SurveyVariableSpec` + `AuditReport`。
- **CLI 命名空间**：`chinaecon survey ...`

### 3.4 `lineage_compiler` — 数据血缘编译与可复现复制包编译器
- **职责**：
  - 汇聚前述引擎产出的 `DataArtifactRef` 与 `AuditReport`，构建有向无环血缘图（`LineageNode` / `LineageEdge`）；
  - 渲染面向顶刊审稿与研究团队复核的交互式 HTML 审计报告（基于 Jinja2）；
  - 编译并导出结构化 `ReproducibilityManifest` 及可复现打包产物（Replication Package）。
- **核心输出契约（Frozen）**：`LineageNode`、`LineageEdge`、`ReproducibilityManifest`。
- **CLI 命名空间**：`chinaecon lineage ...`

### 3.5 `mcp_server` — AI Agent 标准工具服务层（FastMCP）
- **职责**：
  - 通过 `fastmcp` 将四大引擎的只读查询、诊断审计与标准化管线能力封装为 MCP Tools / Resources；
  - 所有 MCP 工具返回均应基于 Pydantic 数据契约序列化，保证 Agent 调用的可解释性与可验证性。
- **入口函数（Frozen）**：`chinaecon_os.mcp_server.create_mcp_server() -> FastMCP`。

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
