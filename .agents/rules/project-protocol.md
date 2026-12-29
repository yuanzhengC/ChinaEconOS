---
description: ChinaEconOS 强制开发规范、审计原则与上下文交接协议
---

# ChinaEconOS 工程开发与协作强制规范

所有参与 **ChinaEconOS**（中国实证研究“时空与实体数据操作系统”）开发、重构与文档维护的 Agent，必须严格遵守以下五项强制规范：

## 1. 新对话启动强制上下文恢复
- 每次开启新对话或跨 Phase 续作前，**必须首先阅读**以下两份文件，严禁在未读取状态与交接文档前直接修改代码：
  - `docs/STATE.md`（当前阶段进度、环境状态与已知约束）
  - `docs/HANDOFF.md`（上一阶段收尾记录、关键变更与下一阶段明确指令）
- 如有必要，补充查阅 `docs/ARCHITECTURE.md` 与 `docs/dev_logs/AI_INTERACTION_LOG.md`。

## 2. 确定性优先、可审计、禁止静默丢弃数据
- 所有数据清洗、行政区划跨年映射（`geo_lineage`）、微观实体匹配（`entity_resolver`）与跨波次调查变量协调（`survey_harmonizer`），必须遵循：
  1. **确定性优先**：优先采用标准码表（GB/T 2260、统一社会信用代码、组织机构代码、证券代码等）与显式可解释规则，再谨慎使用概率/模糊匹配。
  2. **全链路可审计**：输入与输出数据制品必须记录 SHA-256 指纹与行数，关键转换必须产出结构化 `AuditReport` 与 `AuditEvent`。
  3. **禁止静默丢弃数据**：任何无法匹配、存在歧义或编码异常的观测值，**严禁在内部静默过滤或 `dropna` 丢弃**；必须显式保留原记录、标记 `MatchStatus`（如 `UNMATCHED` / `AMBIGUOUS`）或导出至隔离审计表，`dropped_rows` 在严格审计模式下必须恒为 `0`。

## 3. 类型契约、中文注释与单元测试硬性门槛
- 每个业务模块与工具模块必须同时满足：
  1. 具备严格的 **Pydantic v2 数据契约**（模型定义清晰、字段含边界校验与中文描述）；
  2. 具备清晰、准确、面向实证研究者的 **中文文档字符串与关键逻辑注释**；
  3. 配备覆盖正常路径、边界情况与异常/审计不变量的 **`pytest` 单元测试**。

## 4. 冻结架构接口保护
- `docs/ARCHITECTURE.md` 中标注为**已冻结（Frozen）**的核心数据契约与公共接口签名严禁随意破坏或静默重命名。
- 如确因新阶段实证需求必须演进接口，必须先提出变更说明、获得用户明确确认，并同步更新 `docs/ARCHITECTURE.md`、`docs/STATE.md` 及全部受影响的单元测试。

## 5. Phase 结束标准化收尾与 Git 交付
- 每个 Phase 完成开发后，由 Agent 直接执行标准收尾流程（详见 `.agents/workflows/handoff.md`）：
  1. 运行全量 `pytest` 测试并确保全部通过；
  2. 调用 `scripts/capture_artifact.py` 自动生成本阶段 CLI 输出截图及（如有）HTML 报告截图/录屏至 `docs/screenshots/`；
  3. 更新 `docs/STATE.md`、`docs/HANDOFF.md` 与 `docs/dev_logs/AI_INTERACTION_LOG.md`；
  4. 执行 `git add`、`git commit` 与 `git push origin main`（若首次推送遇到 GitHub 鉴权问题，则停止并提示用户介入完成认证）。
- 若用户在当前指令中明确要求“等待确认后再提交推送”，则优先服从用户的当前显式指令。
