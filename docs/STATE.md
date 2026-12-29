# ChinaEconOS 项目状态看板（STATE）

> **最后更新**：2026-12-29  
> **当前阶段**：Phase 1 — 内核一 `geo_lineage`（中国历史行政区划时序血缘图谱引擎）已完成开发与全量验证  
> **当前状态**：Phase 0（`699fff1`）与 Phase 1（`geo_lineage`）均已验收完成并推送至 `origin main`

---

## 1. 阶段里程碑进度

| Phase | 目标概述 | 状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **Phase 0** | 工程脚手架、反重力规则、交接工作流、截图工具与冒烟测试 | ✅ 已验收并推送 | commit `699fff1` 已推送至 `origin main` |
| **Phase 1** | 内核一 `geo_lineage`：种子库、血缘图、面板对齐、空间权重与 CLI | ✅ 已验收并推送 | 11/11 测试通过，70 条真实历史变迁规则，生成 `02_geo_trace_demo.png` |
| **Phase 2** | 内核二 `entity_resolver` 微观实体跨库解析引擎 MVP | ⏳ 待启动 | 待 Phase 1 确认推送后进入设计 |
| **Phase 3** | 内核三 `survey_harmonizer` 微观调查跨波次协调引擎 MVP | ⏳ 规划中 | — |
| **Phase 4** | 内核四 `lineage_compiler` 血缘编译与 `mcp_server` 集成 | ⏳ 规划中 | — |

---

## 2. 模块状态矩阵

| 模块 / 路径 | 当前状态 | 单元测试 | 备注 |
| :--- | :--- | :--- | :--- |
| `src/chinaecon_os/core/` | ✅ Ready | `tests/test_smoke.py` | 冻结核心契约、DuckDB 与 SHA-256 |
| `data/seeds/adcode_*.csv` | ✅ Ready | `tests/test_geo_lineage.py` | 109 条标准目录 + 70 条 1998–2021 真实变迁（覆盖 5 类核心变迁） |
| `src/chinaecon_os/geo_lineage/models.py` | ✅ Ready | `tests/test_geo_lineage.py` | 向后兼容的 Pydantic v2 领域契约 |
| `src/chinaecon_os/geo_lineage/graph.py` | ✅ Ready | `tests/test_geo_lineage.py` | `AdcodeLineageGraph` 前后向追踪、脏地名消歧与外部 CSV 扩展 |
| `src/chinaecon_os/geo_lineage/aligner.py` | ✅ Ready | `tests/test_geo_lineage.py` | `align_panel` 三种一拆多策略与严格审计 |
| `src/chinaecon_os/geo_lineage/spatial.py` | ✅ Ready | `tests/test_geo_lineage.py` | Haversine 球面距离空间权重与 CSV/Stata 导出 |
| `src/chinaecon_os/cli.py` | ✅ Ready | `tests/test_smoke.py`, `tests/test_geo_lineage.py` | 接入 `chinaecon geo status/trace/align` |
| `src/chinaecon_os/entity_resolver/` | 🟡 Placeholder | — | Phase 2 规划 |
| `src/chinaecon_os/survey_harmonizer/` | 🟡 Placeholder | — | Phase 3 规划 |
| `src/chinaecon_os/lineage_compiler/` | 🟡 Placeholder | — | Phase 4 规划 |
| `src/chinaecon_os/mcp_server.py` | 🟡 Placeholder | `tests/test_smoke.py` | FastMCP 最小健康检查占位 |

---

## 3. 自动化测试与可视化产物

- **全量测试**：`.venv\Scripts\python.exe -m pytest` → **11 passed in 5.08s**
- **截图产物**：
  - `docs/screenshots/01_phase0_cli_help.png`（Phase 0 CLI 帮助页）
  - `docs/screenshots/02_geo_trace_demo.png`（Phase 1 安徽巢湖市拆分 Rich Tree 血缘追踪演示）

---

## 4. 关键约束提醒

- 新对话必须先读取 `docs/STATE.md` 和 `docs/HANDOFF.md`。
- 所有后续开发严禁破坏 `docs/ARCHITECTURE.md` 中冻结的核心接口签名。
- 严格审计不变量：`AuditReport.dropped_rows` 默认必须恒为 `0`。
