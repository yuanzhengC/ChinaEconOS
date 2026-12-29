---
name: china-panel-aligner
description: 指导 AI Agent 使用 ChinaEconOS MCP 规范处理中国省/市/县跨期面板行政区划对齐与空间权重构建：先诊断年份跨度与同名县区多义风险（如西安长安区 vs 石家庄长安区），识别一拆多权重策略（如巢湖市拆分），调用 MCP 执行确定性对齐与空间权重导出，并撰写符合顶刊要求的计量稳健性说明。
---

# China Panel Aligner — 中国省市县面板区划跨期对齐专业技能

当用户需要清洗、拼接或跨期对齐中国省、地级市、县/区级面板数据（如《中国城市统计年鉴》《中国县域统计年鉴》、夜间灯光、工业排放、财政面板或空间计量面板）时，严格按本技能的四阶段协议操作。

---

## 核心工程红线（Hard Invariants）

1. **禁止静默丢弃观测值**：任何无法解析或存在同名多义的区县记录严禁 `dropna` 静默删除；必须验证 MCP 返回的 `audit_summary.dropped_rows == 0`。
2. **绝不盲猜同名县区**：全国存在大量跨省同名县区（如**陕西西安市长安区 `610116`** vs **河北石家庄市长安区 `130102`**，以及多省共有的“鼓楼区”“朝阳区”“郊区”“城区”等）。缺少省份上下文且图谱返回 `AMBIGUOUS` 时，必须主动核查源表省份列或向研究者确认，严禁私自臆断。
3. **防上下文爆炸**：严禁把原始大表 CSV 全文读入上下文；只 inspect 表头与前几行，其余全部交给 ChinaEconOS MCP 工具落盘计算并审阅紧凑审计摘要。

---

## 四阶段标准操作协议

### 阶段 1：数据摸底与同名多义 / 年份跨度诊断
1. 检查输入 CSV 的列名结构（区划列 `region_col`、年份列 `year_col`、省份列 `province_col`（如有）、需汇总/分摊的流量或存量数值列 `value_cols`）。
2. 明确数据覆盖的起止年份 `[min_year, max_year]` 与实证研究拟采用的**基准口径年份 `target_year`**（如 2020 年口径）。
3. 针对高危脏地名、历史撤销地名及同名区县，先调用 MCP 工具 `trace_adcode_lineage` 抽检血缘路径：
   - 无省份上下文试探：`trace_adcode_lineage(region="长安区", from_year=2005, to_year=2020)` → 观察是否触发 `AMBIGUOUS` 提示；
   - 补齐省份上下文消歧：`trace_adcode_lineage(region="长安区", from_year=2005, to_year=2020, province="陕西省")` → 核验唯一解析结果 `610116`；
   - 典型历史变迁抽检：如 `巢湖市`（2011 拆分）、`莱芜市`（2019 划归济南）、`宣武区/崇文区`（2010 合并至西城/东城）、`襄樊市`（2010 更名襄阳市）。

### 阶段 2：识别“一拆多（1-to-N）”并决策分摊策略
对 `trace_adcode_lineage` 返回 `has_ambiguous_split: true` 或 `cardinality: "1-to-N"` 的区划（例如 2011 年**安徽巢湖市 `341400`** 拆分为合肥市、芜湖市、马鞍山市三路，权重之和严格守恒为 `1.0`），结合被解释变量/解释变量的经济学属性选定 `split_policy`：

| `split_policy` | 适用变量与实证场景 | 审计语义 |
| :--- | :--- | :--- |
| `proportional`（默认） | **总量/流量型指标**（GDP、财政收入、碳排放、专利授权量、常住人口） | 按 `adcode_transitions.csv` 权重比例分摊并保持总量守恒（`∑w = 1.0`），同时标记 `ambiguous_split=True` |
| `flag` | **均量/比率型指标**（人均 GDP、增长率、房价、污染浓度）或需自定义土地/人口外生权重时 | 保留原观测与原始数值不做加权改写，显式标注 `ambiguous_split=True` 留待后续处理 |
| `drop` | **基准回归稳健性检验**（检验剔除行政区划拆分样本后核心系数是否稳健） | 显式隔离出对齐主表，但完整记录至 `excluded_split_df` 与审计报告（仍严格保持 `dropped_rows == 0`） |

> **关键提醒**：对人均指标或比率指标切勿直接套用 `proportional` 按权缩放！应先对分子、分母总量分别执行 `proportional` 对齐聚合，再重新计算比率。

### 阶段 3：调用 MCP 执行跨期对齐与空间权重构建
1. 调用 `align_regional_panel`（建议始终传入 `ledger_db` 将步骤入账至 DuckDB 不可变血缘账本）：
   - 传入 `input_csv`、`region_col`、`year_col`、`target_year`、`value_cols`、`output_csv`、`split_policy`、`ledger_db`（以及 `province_col` 如存在）。
2. 逐项核查返回 JSON 中的 `audit_summary`：
   - `dropped_rows` 必须等于 `0`；
   - 检查 `match_rate`、`changed_region_rows`、`split_event_rows` 与 `unmatched_samples_top_k`；
   - 若存在未匹配或同名多义记录，指导用户补充 `province_col` 或扩展外部民政部历年码表 CSV 后重新执行。
3. 若后续涉及空间计量模型（SAR / SEM / SDM / 空间 DID），进一步调用 `build_spatial_weights`：
   - 传入对齐后基准区划的经纬度坐标表 `coords_csv`，指定 `method`（`inverse_distance` / `knn` / `band`）与 `row_standardize=True`；
   - 核验 `metadata.isolated_regions` 为空且 `metadata.max_row_sum_error < 1e-12`，直接向用户交付生成的 CSV 与 Stata `.dta` / `_spmat.txt` 文件路径。

### 阶段 4：撰写顶刊级“区划对齐与计量稳健性说明”
每次对齐完成后，主动为研究者输出可直接粘贴至论文 **Data Section / Online Appendix** 的说明段落，必须包含：
1. **基准口径与覆盖范围**：原始面板时间跨度、统一基准年份（如 GB/T 2260 `2020` 年口径）、输入/输出总行数与匹配率；
2. **历史变迁处理明细**：涉及撤县设区（`UPGRADE`）、更名（`RENAME`）、多合一合并（`MERGE`）与一拆多（`SPLIT`）的观测条数，明确说明对合并区县采用总量求和、对拆分样本（如原巢湖市）采用的方法与权重守恒性质；
3. **稳健性检验建议**：建议在论文稳健性检验中额外使用 `split_policy="drop"` 重新导出子样本回归，验证核心处理效应（DID/TWFE 系数）不受一拆多权重分摊假设驱动；
4. **可复现指纹**：附上输出面板与 Crosswalk 映射表的 SHA-256 指纹及血缘账本 `run_id`。
