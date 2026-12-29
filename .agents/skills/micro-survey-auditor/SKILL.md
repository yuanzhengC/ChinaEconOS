---
name: micro-survey-auditor
description: 指导 AI Agent 使用 ChinaEconOS MCP 清洗与跨期对齐 CFPS、CHFS、CGSS、CHARLS 及农户调研等微观调查数据：严格执行先 profile_micro_survey 摸底标签与特殊缺失码、再声明式 YAML 跨期对齐，针对 CRITICAL 确定性探针告警（单位量级突变、量表方向反转、残余 -8/-9 缺失码）自动迭代修补 harmonization_spec.yaml，直到探针 0 严重告警（ready_for_modeling=true）才放行进入计量建模。
---

# Micro Survey Auditor — 中国微观追踪调查数据跨期审计与迭代修复技能

当用户处理 CFPS（中国家庭追踪调查）、CHFS（中国家庭金融调查）、CGSS、CHARLS、CLDS 或自采农户/企业多期追踪问卷（`.dta` / `.csv`）时，必须严格遵守本技能的“**先剖析 → 再对齐 → 零 CRITICAL 告警放行**”闭环协议。

---

## 核心审计门禁（Modeling Gate）

> **硬性放行标准**：只要 `harmonize_micro_survey` 返回 `audit_summary.critical_alert_count > 0`（即 `ready_for_modeling == false`），**严禁将数据交付用于描述性统计、均值比较或计量回归！** 必须先定位根因并迭代修补 `harmonization_spec.yaml`，直至所有 `CRITICAL` 探针告警清零。

---

## 四步闭环清洗与排雷协议

### 步骤 1：逐波次 `profile_micro_survey` 摸底（严禁跳过）
对每一期原始 `.dta` 或 `.csv` 数据文件调用 MCP 工具 `profile_micro_survey(file_path)`：
1. **提取原始 Stata 元数据**：核对每期同一概念变量的命名变化（如 `fincome18` vs `fincome22`）、`variable_label` 中的计量单位差异（“元” vs “万元”）、以及 `value_labels_preview` 中的选项顺序（如 `1=非常不满意..5=非常满意` vs `1=非常满意..5=非常不满意`）。
2. **识别特殊缺失编码污染**：重点检查 `high_risk_variables` 与 `suspected_missing_codes`——中国微观调查普遍用负值或极值编码跳答/拒答/不适用：
   - `-9`（系统缺失/拒答）、`-8`（不适用/跳答）、`-7`（无法判断）、`-2`（拒绝回答）、`-1`（不知道）；
   - `77 / 88 / 98 / 99 / 999 / 9999`（部分问卷中的缺失/不适用码，需结合变量合理值域确认，避免误伤真实值如 99 岁老人）。

### 步骤 2：编写声明式 `harmonization_spec.yaml`
基于步骤 1 的剖析结果，编写或更新符合 `HarmonizationSpec` 规范的 YAML 文件：
- 强制开启 `preserve_missing_flags: true`（在置空特殊缺失码的同时自动生成 `<var>__raw_missing` 审计标记列，严禁静默丢弃任何受访者观测行）；
- 为每个跨期统一变量声明 `var_type`（`continuous` / `ordinal` / `categorical`）、`unit` 与分波次 `raw_var`；
- 在初版规范中明确记录已发现的 `missing_codes`、`scale_factor`、`invert_scale`、`recode_map` 与 `transform_note`。

### 步骤 3：调用 `harmonize_micro_survey` 执行对齐与四大探针诊断
调用 MCP 工具 `harmonize_micro_survey(spec_yaml_path, output_dir, ledger_db)`，引擎将自动在对齐后的长面板上运行**四大确定性跨期异常探针**：

| 探针类型 (`probe_type`) | 捕获的典型实证致命陷阱 | 默认修复动作（修补 `harmonization_spec.yaml`） |
| :--- | :--- | :--- |
| `scale_jump`（量级/单位突变） | 相邻波次中位数/均值相差 ≥ 8 倍（如 2018 用“元”、2022 改用“万元”导致 10000x 断崖） | 核对 `.dta` 变量标签后，在异常波次添加 `scale_factor: 10000`（或 `0.0001`）与 `transform_note` |
| `scale_inversion`（量表方向反转） | 有序 Likert 量表（如 1–5 满意度）相邻波次偏度变号且镜像翻转后分布收敛 | 核对 `value_labels` 后，在反向波次添加 `invert_scale: [1, 5]`（按 `min + max - x` 翻转） |
| `residual_missing_codes`（残余特殊缺失码） | 清洗后数值列仍残留 `-9 / -8 / -7 / -2 / -1` 等特殊缺失码，严重拉偏均值与回归系数 | 在对应波次添加 `missing_codes: [-8, -9]` 等，置为 `NaN` 并在 `<var>__raw_missing` 留痕 |
| `distribution_drift`（KS 分布漂移） | 两波次分布存在显著统计漂移（`scipy.stats.ks_2samp`） | 若由单位/量表/缺失码触发，修复前三项后会自动消除；若仍为 `WARN`，向研究者核实是否源于真实宏观冲击（如疫情、通胀、抽样框调整）并记录说明 |

### 步骤 4：自动迭代修补直到 0 CRITICAL 告警
1. 读取 `probe_alerts` 中的每一条 `CRITICAL` 告警及其 `recommendation` 字段。
2. 编辑 `harmonization_spec.yaml` 应用对应修复（仅对有元数据标签或统计证据支持的变量应用修复；若存在歧义先向研究者确认）。
3. 重新调用 `harmonize_micro_survey` 验证：
   - 确认 `audit_summary.critical_alert_count == 0` 且 `ready_for_modeling == true`；
   - 确认 `audit_summary.dropped_rows == 0`，且 `variable_audit_summary` 中清洗前后各波次均值/中位数恢复经济学合理可比区间；
   - 汇报最终面板路径、不重复个体数/全波次平衡面板数、各变量缺失码置空计数与血缘 `run_id`。
4. 全部通过后，方可将 `harmonized_panel.csv` 放行至下游描述性统计、双向固定效应（TWFE）或机制检验建模，并建议调用 `compile_reproducible_package` 导出透明 Stata `.do` 与离线 HTML 审计报告。
