# ChinaEconOS 项目状态看板（STATE）

> **最后更新**：2026-12-29  
> **当前阶段**：Phase 3 — 内核三 `survey_harmonizer`（微观调查数据跨期语义对齐与确定性异常探针引擎）已完成开发与全量验证  
> **当前状态**：Phase 0（`699fff1`）、Phase 1（`3772986`）与 Phase 2（`entity_resolver`）已推送至 `origin main`；Phase 3（`survey_harmonizer`）已通过 20/20 单元测试与视觉核验，等待用户确认后执行 Git 提交与推送

---

## 1. 阶段里程碑进度

| Phase | 目标概述 | 状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **Phase 0** | 工程脚手架、反重力规则、交接工作流、截图工具与冒烟测试 | ✅ 已验收并推送 | commit `699fff1` 已推送至 `origin main` |
| **Phase 1** | 内核一 `geo_lineage`：种子库、血缘图、面板对齐、空间权重与 CLI | ✅ 已验收并推送 | commit `3772986` 已推送至 `origin main`（70 条真实变迁，生成 `02_geo_trace_demo.png`） |
| **Phase 2** | 内核二 `entity_resolver`：企业归一化、曾用名谱系、三阶仲裁与 CLI | ✅ 已验收并推送 | 15/15 测试通过，51 条真实企业别名种子，生成 `03_entity_match_demo.png` |
| **Phase 3** | 内核三 `survey_harmonizer`：多格式剖析、YAML 跨期对齐与四大确定性探针 | ✅ 已验收（待确认推送） | 20/20 测试通过，两期仿真 `.dta` + 双 YAML 对比，生成 `04_survey_probes_demo.png` |
| **Phase 4** | 内核四 `lineage_compiler` 血缘报告与 `mcp_server` 集成 | ⏳ 下一阶段（新对话启动） | 待 Phase 3 确认推送后在新对话切入 |

---

## 2. 模块状态矩阵

| 模块 / 路径 | 当前状态 | 单元测试 | 备注 |
| :--- | :--- | :--- | :--- |
| `src/chinaecon_os/core/` | ✅ Ready | `tests/test_smoke.py` | 冻结核心契约、DuckDB 与 SHA-256 |
| `src/chinaecon_os/geo_lineage/` | ✅ Ready (MVP) | `tests/test_geo_lineage.py` | 109 目录 + 70 变迁、前后向追踪、面板对齐、空间权重 |
| `src/chinaecon_os/entity_resolver/` | ✅ Ready (MVP) | `tests/test_entity_resolver.py` | 51 条别名种子、结构拆解、三阶仲裁、分支隔离与复核闭环 |
| `src/chinaecon_os/survey_harmonizer/profiler.py` | ✅ Ready | `tests/test_survey_harmonizer.py` | `.csv`/`.dta` 变量与值标签提取 + 特殊缺失编码污染扫描 |
| `src/chinaecon_os/survey_harmonizer/spec.py` | ✅ Ready | `tests/test_survey_harmonizer.py` | Pydantic v2 + YAML 声明式跨期规范与 `SurveyVariableSpec` 转换 |
| `src/chinaecon_os/survey_harmonizer/harmonizer.py` | ✅ Ready | `tests/test_survey_harmonizer.py` | 跨波次纵向拼接、`<var>__raw_missing` 留痕与 `dropped_rows == 0` 审计 |
| `src/chinaecon_os/survey_harmonizer/probes.py` | ✅ Ready | `tests/test_survey_harmonizer.py` | 量级突变、量表反转、KS 漂移、残余缺失码 4 项确定性探针 |
| `src/chinaecon_os/cli.py` | ✅ Ready | 全部测试套件 | 完整接入 `geo`、`entity` 与 `survey` 子命令组 |
| `src/chinaecon_os/lineage_compiler/` | 🟡 Placeholder | — | Phase 4 目标模块 |
| `src/chinaecon_os/mcp_server.py` | 🟡 Placeholder | `tests/test_smoke.py` | Phase 4 目标模块（FastMCP 最小健康检查占位） |

---

## 3. 自动化测试与可视化产物

- **全量测试**：`.venv\Scripts\python.exe -m pytest` → **20 passed in 7.30s**
- **新增依赖**：`pyproject.toml` 已补充声明 `pyyaml>=6.0.1`（当前 `.venv` 已安装 `pyyaml 6.0.5`，`pandas 3.1.2`，`scipy 1.18.1`）
- **截图产物**：
  - `docs/screenshots/01_phase0_cli_help.png`（Phase 0 CLI 帮助页）
  - `docs/screenshots/02_geo_trace_demo.png`（Phase 1 安徽巢湖市拆分 Rich Tree 血缘追踪演示）
  - `docs/screenshots/03_entity_match_demo.png`（Phase 2 多源企业消歧、分支隔离与三级审计演示）
  - `docs/screenshots/04_survey_probes_demo.png`（Phase 3 跨期调查语义对齐与四大确定性异常探针告警演示）

---

## 4. 关键约束提醒

- 新对话必须先读取 `docs/STATE.md` 和 `docs/HANDOFF.md`。
- 所有后续开发严禁破坏 `docs/ARCHITECTURE.md` 中冻结的核心接口签名。
- 严格审计不变量：`AuditReport.dropped_rows` 默认必须恒为 `0`。
