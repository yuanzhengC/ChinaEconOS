---
description: 对任意脏中国经管数据执行“摸底体检 → 清洗规划 → 调用 ChinaEconOS MCP 执行与排雷 → 编译导出 Stata .do 与离线 HTML 审计报告”的端到端工作流
---

# `/audit-dataset` — 中国经管脏数据端到端体检、清洗与审计工作流

当用户提供一个或多个未经清洗的中国实证经管数据文件（省市县面板 CSV、企业名单 CSV、或 CFPS/CHFS/农户微观调查 `.dta`/`.csv`）时，严格按以下四个阶段编排 ChinaEconOS MCP 工具完成全链路治理与复现包交付。

---

## 阶段 1：摸底体检（Discovery & Profiling）
1. **定位输入数据与任务类型**（严禁把大表原文读入上下文，只查看文件清单、表头列名与前 5 行）：
   - 若为**微观调查数据**（`.dta` / `.csv` 问卷）：立即对每个波次调用 MCP `profile_micro_survey(file_path)`，提取 Stata 变量标签、值标签与高危特殊缺失编码（`-9/-8/-7/-2/-1/999`）；
   - 若为**省市县区域面板**：确认 `region_col`、`year_col`、`province_col`（如有）与 `value_cols`，对代表性历史或同名区县调用 MCP `trace_adcode_lineage` 诊断是否存在同名多义（如长安区）或一拆多（如巢湖市）；
   - 若为**多源中文企业表**：确认左右表的名称列及可选 USCC/主键列，评估分支机构与跨省同名风险。
2. **输出体检诊断简报**：用简洁表格列出数据规模、发现的口径陷阱/脏数据风险与推荐的统一血缘账本路径（默认 `tmp/audit_runs/<任务名>/lineage_ledger.duckdb`）。

---

## 阶段 2：制定确定性清洗规划（Cleaning Plan）
根据数据类型加载对应领域 Skill（`.agents/skills/china-panel-aligner`、`chinese-firm-matcher` 或 `micro-survey-auditor`），制定显式可审计方案：
- **区域面板**：确定基准年份 `target_year`、一拆多处理策略 `split_policy`（`proportional` / `flag` / `drop`），以及是否同步构建空间权重矩阵；
- **企业匹配**：确定 Tier 2/Tier 3 阈值、USCC 优先策略与总/分公司硬隔离原则；
- **微观调查**：起草声明式 `harmonization_spec.yaml`（开启 `preserve_missing_flags: true`）。

> 若目标口径年份、`split_policy` 或疑似特殊缺失码含义存在实质性研究设计选择，先向研究者简要确认后再执行。

---

## 阶段 3：调用 MCP 执行、入账与迭代排雷（Execute & Remediate）
1. 携带统一的 `ledger_db` 参数调用对应 ChinaEconOS MCP 工具：
   - 区域面板：`align_regional_panel(...)`（及可选 `build_spatial_weights(...)`）
   - 企业消歧：`match_chinese_firms(...)`
   - 微观调查：`harmonize_micro_survey(spec_yaml_path, output_dir, ledger_db)`
2. **严格质量门禁检查**：
   - 确认所有步骤均满足 **`dropped_rows == 0`**；
   - 若为微观调查且存在 `CRITICAL` 探针告警（单位突变 / 量表反转 / 残余 `-8/-9`），必须按告警建议修补 `harmonization_spec.yaml` 并重新运行 `harmonize_micro_survey`，直到 **`critical_alert_count == 0`**；
   - 若为企业消歧且 `tier3_review_count > 0`，审阅 `review_queue.csv` Top-K 条目并协助用户给出 `approve` / `reject` 仲裁闭环。

---

## 阶段 4：导出 Stata `.do`、纯 Pandas `.py` 与离线 HTML 审计报告
1. 调用 MCP `inspect_lineage_runs(ledger_db, limit=10)` 核实最新入账的 `run_id`、步骤链与告警归零状态。
2. 调用 MCP `compile_reproducible_package(ledger_db, run_id, output_dir)` 一键编译学术复现包，产出：
   - `reproduce_pipeline.do`（独立 Stata 17/18 脚本）
   - `reproduce_pipeline.py`（零框架依赖纯 Pandas 脚本）
   - `audit_report.html`（离线零外网 CDN 顶刊附录级审计报告）
   - `reproducibility_manifest.json`（冻结契约血缘清单）
3. 向用户呈交最终汇总：输出文件可点击路径、关键 SHA-256 指纹、`dropped_rows == 0` 审计证明，以及可直接附于论文附录的清洗方法与稳健性说明。
