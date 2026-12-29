# ChinaEconOS 上下文交接文档（HANDOFF）

> **交接日期**：2026-12-29  
> **交接阶段**：Phase 0 → Phase 1 准备就绪  
> **规则提示**：下一次新对话启动时，请先通读本文件与 `docs/STATE.md`，再继续开展工作。

---

## 1. 本阶段（Phase 0）已完成交付

1. **Python 工程骨架与核心底座**
   - 创建 `pyproject.toml`（`requires-python = ">=3.11"`，支持 `uv` 与 `pip install -e ".[dev]"`，注册 `chinaecon` 命令入口）。
   - 完成 `src/chinaecon_os/core/`（`config.py`、`db.py`、`models.py`），实现 DuckDB 连接封装、流式 SHA-256 指纹工具与通用 Pydantic v2 审计/领域契约。
   - 预留四大核心引擎目录（`geo_lineage`、`entity_resolver`、`survey_harmonizer`、`lineage_compiler`）与 `mcp_server.py` 占位，未提前引入业务算法。
   - 实现基于 `typer` + `rich` 的 `chinaecon` CLI（`--help`、`info` 及各引擎占位子命令）。

2. **反重力原生规则与交接体系**
   - 创建 `.agents/rules/project-protocol.md`，固化五项强制开发、审计与收尾规则。
   - 创建 `.agents/workflows/handoff.md`，固化 `/handoff`（测试 → 截图 → 更新状态日志 → Git 提交推送）标准流程。

3. **自动化截图与录屏工具**
   - 创建 `scripts/capture_artifact.py`：
     - `capture-cli`：运行 `chinaecon` 命令，使用 `rich` 捕获彩色 ANSI 输出并通过 Playwright Chromium 渲染为 2x 高清 PNG（原生兼容中文字体与终端边框）；
     - `capture-html`：打开本地 HTML 文件截取全页高清 PNG，并支持平滑滚动演示视频录制（`.webm` / 安装 `ffmpeg` 时自动转码 `.mp4`）。

4. **基础文档、`.gitignore` 与冒烟验证**
   - 编写 `README.md`、`docs/ARCHITECTURE.md`、`docs/STATE.md`、`docs/HANDOFF.md`、`docs/dev_logs/AI_INTERACTION_LOG.md` 及 `.gitignore`。
   - 建立 `.venv` 虚拟环境，安装核心及开发依赖（含 Playwright Chromium），运行 `tests/test_smoke.py` 全部通过并生成首张验证截图 `docs/screenshots/01_phase0_cli_help.png`。

---

## 2. 复现与验证命令

```powershell
# 1. 运行全量单元测试
.venv\Scripts\python.exe -m pytest

# 2. 查看 CLI 帮助与系统状态
.venv\Scripts\chinaecon.exe --help
.venv\Scripts\chinaecon.exe info

# 3. 复现 Phase 0 首张 CLI 高清截图
.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon --help" --output docs/screenshots/01_phase0_cli_help.png
```

---

## 3. 已完成确认与下阶段（Phase 1）启动指引

- **Phase 0 验收状态**：用户已验收通过，完成日志补充并执行首次 `git commit` 与 `git push origin main`。
- **Phase 1 推荐切入点**：
  1. 在 `data/seeds/` 准备最小可审计的 GB/T 2260 行政区划演化示例码表（覆盖无变化、更名、撤县设区、合并、拆分等典型场景）；
  2. 在 `src/chinaecon_os/geo_lineage/` 实现确定性优先的行政区划跨年映射核心与 DuckDB 查询层；
  3. 严格输出 `GeoMappingRecord` 与 `AuditReport`（禁止静默丢弃），补充全覆盖单元测试与 CLI 演示截图。
