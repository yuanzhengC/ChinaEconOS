---
description: ChinaEconOS 阶段收尾与上下文交接标准工作流（测试 → 截图 → 更新状态日志 → Git 提交推送）
---

# `/handoff` 标准阶段收尾工作流

在每个 Phase 结束或需要切换对话上下文时，严格按以下顺序执行：

## 步骤 1：运行全量自动化测试
1. 激活项目虚拟环境（`.venv`），运行全量测试：
   ```powershell
   .venv\Scripts\python.exe -m pytest
   ```
2. 若有任何测试失败或导入错误，必须先定位并修复，直到全量测试 100% 通过。

## 步骤 2：自动截取本阶段可视化成果
1. 使用 `scripts/capture_artifact.py` 为本阶段关键 CLI 输出生成高清 PNG 截图至 `docs/screenshots/`：
   ```powershell
   .venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon --help" --output docs/screenshots/<编号>_<阶段>_<名称>.png
   ```
2. 若本阶段产出 HTML 审计报告或血缘图页面，追加调用 `capture-html` 截取全页 PNG 截图及（可选）平滑滚动演示视频：
   ```powershell
   .venv\Scripts\python.exe scripts/capture_artifact.py capture-html <report.html> --output docs/screenshots/<编号>_<阶段>_report.png --video docs/screenshots/<编号>_<阶段>_demo.webm
   ```
3. 检查生成的文件是否存在、大小正常且渲染清晰（无中文乱码或截断）。

## 步骤 3：更新状态、交接与 AI 协作日志文档
按顺序同步更新以下三份文档：
1. `docs/STATE.md`：更新当前已完成 Phase、模块状态矩阵、测试通过数、最新截图列表与环境备注。
2. `docs/HANDOFF.md`：写入本阶段交付摘要、关键技术决策、未决问题以及下一阶段的精准启动指令。
3. `docs/dev_logs/AI_INTERACTION_LOG.md`：追加一条带日期、Phase 编号、改动摘要、验证命令与结果记录的日志条目。

## 步骤 4：Git 提交与推送（`origin main`）
1. 检查工作区变更，确认无临时缓存、`.duckdb` 数据文件或敏感信息混入：
   ```powershell
   git status
   ```
2. 执行暂存、语义化提交与推送：
   ```powershell
   git add -A
   git commit -m "<type>(<scope>): <本阶段简洁中文或英文摘要>"
   git push origin main
   ```
3. 若首次 `git push` 遇到 GitHub 鉴权/凭据弹窗或权限失败，保留本地 commit，向用户明确汇报报错并提示介入完成 GitHub 登录认证。
