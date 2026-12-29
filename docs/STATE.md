# ChinaEconOS 项目状态看板（STATE）

> **最后更新**：2026-12-29  
> **当前阶段**：Phase 0 已验收完成并推送，即将进入 Phase 1（`geo_lineage`）  
> **当前状态**：Phase 0 脚手架与自动化工具已交付并推送至 `origin main`

---

## 1. 阶段里程碑进度

| Phase | 目标概述 | 状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **Phase 0** | 工程脚手架、反重力规则、交接工作流、截图工具与冒烟测试 | ✅ 已验收并推送 | 4/4 冒烟测试通过，修复 Windows Rich ANSI 管道捕获问题 |
| **Phase 1** | `geo_lineage` 行政区划时空演化引擎 MVP | 🚀 即将启动 | 种子库、时序血缘图谱、面板对齐与空间权重矩阵 |
| **Phase 2** | `entity_resolver` 微观实体对齐引擎 MVP | ⏳ 规划中 | — |
| **Phase 3** | `survey_harmonizer` 微观调查协调引擎 MVP | ⏳ 规划中 | — |
| **Phase 4** | `lineage_compiler` 血缘报告与 `mcp_server` 集成 | ⏳ 规划中 | — |

---

## 2. 模块状态矩阵

| 模块 / 路径 | 当前状态 | 单元测试 | 备注 |
| :--- | :--- | :--- | :--- |
| `src/chinaecon_os/core/config.py` | ✅ Ready | `tests/test_smoke.py` | Pydantic v2 配置与环境变量加载 |
| `src/chinaecon_os/core/db.py` | ✅ Ready | `tests/test_smoke.py` | `DuckDBManager` 与流式 SHA-256 |
| `src/chinaecon_os/core/models.py` | ✅ Ready | `tests/test_smoke.py` | 已冻结核心审计与引擎数据契约 |
| `src/chinaecon_os/cli.py` | ✅ Ready | `tests/test_smoke.py` | `chinaecon` 统一入口与子命令占位 |
| `src/chinaecon_os/mcp_server.py` | 🟡 Placeholder | `tests/test_smoke.py` | 仅含 FastMCP 最小健康检查占位 |
| `src/chinaecon_os/geo_lineage/` | 🟡 Placeholder | — | 预留 `__init__.py` |
| `src/chinaecon_os/entity_resolver/` | 🟡 Placeholder | — | 预留 `__init__.py` |
| `src/chinaecon_os/survey_harmonizer/` | 🟡 Placeholder | — | 预留 `__init__.py` |
| `src/chinaecon_os/lineage_compiler/` | 🟡 Placeholder | — | 预留 `__init__.py` |
| `scripts/capture_artifact.py` | ✅ Ready | `tests/test_smoke.py` | 支持 `capture-cli` 与 `capture-html`（截图+录屏） |

---

## 3. 本地开发与验证环境

- **操作系统**：Windows（PowerShell 5.1）
- **Python 虚拟环境**：`.venv`（Python 3.11+ 兼容，本机为 Python 3.14.9）
- **核心依赖**：`duckdb`, `pandas`, `pydantic`, `typer`, `rich`, `scipy`, `jinja2`, `fastmcp`
- **开发与可视化依赖**：`pytest`, `playwright`（已安装 Chromium 无头浏览器）
- **自动化截图产出**：
  - `docs/screenshots/01_phase0_cli_help.png`

---

## 4. 关键约束提醒

- 新对话必须先读取 `docs/STATE.md` 和 `docs/HANDOFF.md`。
- 所有后续开发严禁破坏 `docs/ARCHITECTURE.md` 中冻结的核心接口签名。
- 严格审计不变量：`AuditReport.dropped_rows` 默认必须为 `0`。
