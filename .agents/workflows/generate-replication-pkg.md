---
description: 从 DuckDB 不可变血缘账本一键编译顶刊投稿级数据清洗复现包（Stata .do + 纯 Pandas .py + 离线 HTML 审计报告 + SHA-256 校验清单）
---

# `/generate-replication-pkg` — 顶刊投稿级数据清洗复现包一键编译工作流

当实证研究的数据清洗流水线已入账至 ChinaEconOS DuckDB 不可变血缘账本，需要面向《经济研究》《管理世界》或 AER / JPE / QJE / Econometrica 等顶刊的数据可复现审查（Data & Code Availability Policy）打包提交材料时，按以下步骤执行。

---

## 步骤 1：检索血缘账本并核验入账健康度
1. 确定目标 DuckDB 账本路径 `ledger_db`（默认 `data/lineage_ledger.duckdb` 或项目指定路径）。
2. 调用 MCP 工具 `inspect_lineage_runs(ledger_db, limit=10)`，列出最近的历史运行记录。
3. 核验目标 `run_id` 满足以下投稿准入门槛：
   - `status == "completed"`；
   - `total_dropped_rows == 0`（零静默丢弃硬性不变量）；
   - `critical_alerts == 0`（若存在未解除的 `CRITICAL` 探针告警，必须提示研究者先回溯修复并在复现包中明确标注原因，严禁掩盖）。

---

## 步骤 2：编译导出全套学术复现产物
确定投稿复现包输出目录 `output_dir`（如 `replication_package_<run_id>/`），调用 MCP 工具：

```text
compile_reproducible_package(ledger_db=<ledger_db>, run_id=<run_id>, output_dir=<output_dir>)
```

核验工具返回 `ok == true` 且成功生成以下 4 项核心文件：
1. `reproduce_pipeline.do` — 脱离 ChinaEconOS 也可在 Stata 17/18 中直接运行的透明脚本；
2. `reproduce_pipeline.py` — 零 `chinaecon_os` 依赖的纯 Pandas/NumPy 复现脚本；
3. `audit_report.html` — 零外网 CDN 依赖的离线单文件审计报告（内嵌 SVG DAG 血缘图、质量柱状图与明细）；
4. `reproducibility_manifest.json` — 符合冻结 `ReproducibilityManifest` 契约的结构化血缘清单。

---

## 步骤 3：生成 SHA-256 校验清单与独立复现自检
1. 在 `output_dir` 中生成标准的 `SHA256SUMS.txt` 校验文件，汇总记录：
   - `reproduce_pipeline.do`、`reproduce_pipeline.py`、`audit_report.html`、`reproducibility_manifest.json` 的 64 位 SHA-256 指纹；
   - `reproducibility_manifest.json` 中记录的所有原始输入与清洗输出数据集的 SHA-256 指纹。
2. （推荐自检）在独立子进程中试跑 `reproduce_pipeline.py`（不导入 `chinaecon_os`），确认退出码为 `0` 且复现输出与原流水线一致；若本地装有 Stata，亦可选验证 `reproduce_pipeline.do` 语法。

---

## 步骤 4：输出顶刊 Data Appendix 交付清单
在 `output_dir` 中生成简洁明了的 `README_REPLICATION.md`（或直接向研究者呈现摘要），内容包含：
- 运行批次 `run_id`、执行时间（UTC）、涉及引擎顺序（如 `geo_lineage → entity_resolver → survey_harmonizer`）；
- 软件依赖与一键复现命令（Stata 17/18 与 Python 3.11+ 双路径）；
- 完整产物路径与 SHA-256 对照表；
- 审稿人核验指引（直接双击浏览器打开离线 `audit_report.html` 即可审查全链路血缘与零丢弃证据）。
