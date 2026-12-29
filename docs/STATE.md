# ChinaEconOS 项目状态看板（STATE）

> **最后更新**：2026-12-29  
> **当前阶段**：Phase 2 — 内核二 `entity_resolver`（中文企业与机构多源实体消歧引擎）已完成开发与全量验证  
> **当前状态**：Phase 0（`699fff1`）、Phase 1（`3772986`）与 Phase 2（`entity_resolver`）均已验收完成并推送至 `origin main`，准备在新对话进入 Phase 3

---

## 1. 阶段里程碑进度

| Phase | 目标概述 | 状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **Phase 0** | 工程脚手架、反重力规则、交接工作流、截图工具与冒烟测试 | ✅ 已验收并推送 | commit `699fff1` 已推送至 `origin main` |
| **Phase 1** | 内核一 `geo_lineage`：种子库、血缘图、面板对齐、空间权重与 CLI | ✅ 已验收并推送 | commit `3772986` 已推送至 `origin main`（70 条真实变迁，生成 `02_geo_trace_demo.png`） |
| **Phase 2** | 内核二 `entity_resolver`：企业归一化、曾用名谱系、三阶仲裁与 CLI | ✅ 已验收并推送 | 15/15 测试通过，51 条真实企业别名种子，生成 `03_entity_match_demo.png` |
| **Phase 3** | 内核三 `survey_harmonizer` 微观追踪调查跨波次变量协调引擎 MVP | ⏳ 下一阶段（新对话启动） | 待 Phase 2 确认推送后在新对话切入 |
| **Phase 4** | 内核四 `lineage_compiler` 血缘报告与 `mcp_server` 集成 | ⏳ 规划中 | — |

---

## 2. 模块状态矩阵

| 模块 / 路径 | 当前状态 | 单元测试 | 备注 |
| :--- | :--- | :--- | :--- |
| `src/chinaecon_os/core/` | ✅ Ready | `tests/test_smoke.py` | 冻结核心契约、DuckDB 与 SHA-256 |
| `src/chinaecon_os/geo_lineage/` | ✅ Ready (MVP) | `tests/test_geo_lineage.py` | 109 目录 + 70 变迁、前后向追踪、面板对齐、空间权重 |
| `data/seeds/firm_aliases.csv` | ✅ Ready | `tests/test_entity_resolver.py` | 35 家代表性企业 51 条曾用名/简称/USCC 种子 |
| `src/chinaecon_os/entity_resolver/normalizer.py` | ✅ Ready | `tests/test_entity_resolver.py` | 全角/括号清洗、五段结构拆解与分支机构严格识别 |
| `src/chinaecon_os/entity_resolver/alias_graph.py` | ✅ Ready | `tests/test_entity_resolver.py` | `FirmAliasGraph` 谱系锚定与外部 CSV 一键扩展 |
| `src/chinaecon_os/entity_resolver/matcher.py` | ✅ Ready | `tests/test_entity_resolver.py` | `EntityMatcher` 三阶仲裁、硬隔离/惩罚与 `apply_review_decisions` 闭环 |
| `src/chinaecon_os/cli.py` | ✅ Ready | `tests/test_smoke.py`, `tests/test_geo_lineage.py`, `tests/test_entity_resolver.py` | 完整接入 `geo` 与 `entity` 子命令组 |
| `src/chinaecon_os/survey_harmonizer/` | 🟡 Placeholder | — | Phase 3 目标模块 |
| `src/chinaecon_os/lineage_compiler/` | 🟡 Placeholder | — | Phase 4 目标模块 |
| `src/chinaecon_os/mcp_server.py` | 🟡 Placeholder | `tests/test_smoke.py` | FastMCP 最小健康检查占位 |

---

## 3. 自动化测试与可视化产物

- **全量测试**：`.venv\Scripts\python.exe -m pytest` → **15 passed in 5.52s**
- **截图产物**：
  - `docs/screenshots/01_phase0_cli_help.png`（Phase 0 CLI 帮助页）
  - `docs/screenshots/02_geo_trace_demo.png`（Phase 1 安徽巢湖市拆分 Rich Tree 血缘追踪演示）
  - `docs/screenshots/03_entity_match_demo.png`（Phase 2 多源企业消歧、分支隔离与三级审计演示）

---

## 4. 关键约束提醒

- 新对话必须先读取 `docs/STATE.md` 和 `docs/HANDOFF.md`。
- 所有后续开发严禁破坏 `docs/ARCHITECTURE.md` 中冻结的核心接口签名。
- 严格审计不变量：`AuditReport.dropped_rows` 默认必须恒为 `0`。
