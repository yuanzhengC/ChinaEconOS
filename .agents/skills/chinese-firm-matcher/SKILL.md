---
name: chinese-firm-matcher
description: 指导 AI Agent 使用 ChinaEconOS MCP 处理多源中文企业数据匹配（工企库、专利库、上市公司、工商与环保数据）：严守总/分公司硬隔离与跨省同名惩罚底线，先运行三阶实体消歧并导出 review_queue.csv，再利用企业命名与经管领域知识辅助人工复核灰区企业，最终通过 apply_review_decisions 实现确定性零丢弃闭环。
---

# Chinese Firm Matcher — 中文多源企业实体消歧与灰区仲裁专业技能

当用户需要跨库合并中文企业微观数据（如中国工业企业数据库 × 国家知识产权局专利库 × CSMAR/Wind 上市公司 × 税务/环保/海关/司法裁判数据）时，严格遵循本技能的三阶治理与人工复核闭环规范。

---

## 不可逾越的实证红线（Hard Guardrails）

1. **总公司 / 分公司绝对硬隔离**：分支机构（含“分公司”“分行”“支行”“营业部”“办事处”“分厂”“分院”等标识）具有独立经营主体特征但非独立法人，**严禁将其自动合并至母公司/总行**（例如 `中国银行股份有限公司北京分行` 绝不可合并为 `中国银行股份有限公司`），也严禁将同一集团下的北京分行与上海分行互配。
2. **警惕跨省同名无关联企业**：中国工商登记按省级行政区划查重，不同省份经常出现字号与行业完全一致但毫无股权关系的独立企业（如 `陕西宏达科技有限公司` vs `广东宏达科技有限公司`）。若无统一社会信用代码（USCC）或工商股权证据，**严禁仅凭字号相同强行匹配**。
3. **禁止静默丢弃未匹配样本**：所有未匹配记录（`unmatched`）、分支隔离记录（`branch_isolated`）与待复核灰区记录（`tier3_review`）必须完整留在 `matches.csv` 中，始终满足 `dropped_rows == 0`，以便研究者在回归前评估样本选择偏差（Selection Bias）。

---

## 三阶实体消歧与复核闭环流程

### 步骤 1：字段体检与 MCP 三阶消歧执行
1. 检查左表（待匹配样本）与右表（标准参考库）列名，重点确认：
   - 企业名称列（`left_col`、`right_col`）；
   - 是否存在 18 位统一社会信用代码（`left_uscc_col`、`right_uscc_col`）或组织机构代码/主键列（`left_id_col`、`right_id_col`）。
2. 调用 MCP 工具 `match_chinese_firms`（推荐传入 `ledger_db` 自动记录血缘）：
   - **Tier 1（确定性精确层）**：USCC 精确命中 → 全角/标点/括号清洗后归一化全称命中 → 内置企业曾用名与证券简称谱系命中（如 `青岛海尔股份有限公司` → `海尔智家股份有限公司`、`隆基股份` → `隆基绿能科技股份有限公司`）；
   - **Tier 2（高置信混合打分层）**：字符 N-gram TF-IDF 余弦相似度 + 核心字号编辑距离相似度 + 地域/行业冲突惩罚，得分 `>= high_threshold`（默认 `0.82`）自动放行；
   - **Tier 3（灰区待复核队列）**：得分落在 `[low_threshold, high_threshold)`（默认 `[0.58, 0.82)`）的疑似样本写入 `output_dir/review_queue.csv`。

### 步骤 2：审阅审计汇总并排查异常拦截
从 `match_chinese_firms` 返回的紧凑 JSON 摘要中，逐项向研究者汇报：
- `tier1_exact_count`、`tier2_high_conf_count`、`tier3_review_count`、`unmatched_count`；
- `branch_isolation_count` 与 `branch_isolation_samples`（确认哪些分行/分公司被安全拦截，提醒研究者决定是在研究设计中剔除分支样本还是单独归集至母公司层面）；
- `cross_province_penalty_count`（确认哪些跨省同名企业被降分防误配）；
- 核验 `dropped_rows == 0`。

### 步骤 3：利用领域知识辅助人工复核 `review_queue.csv`
当 `tier3_review_count > 0` 时，**按批次读取 `review_queue.csv`（严禁一次性倾倒数千行）**，逐条运用中文企业工商命名规则给出审慎的预审建议，供研究者最终拍板：

- **倾向 `approve`（确认同一实体）的典型信号**：
  - 行政区划前缀与核心字号完全一致，仅法定组织形式演进（如 `有限公司` ↔ `股份有限公司`、`厂` → `制造有限公司`）；
  - 同一地市、核心字号一致，行业描述属合理业务延伸或简称（如 `智能装备` ↔ `智能装备科技`、`数据科技` ↔ `信息服务` 需结合工商背景二次确认）；
  - 已知企业更名、借壳上市或集团简称（可补充入外部别名 CSV 供未来 Tier 1 直接确定性命中）。
- **倾向 `reject`（驳回候选）的典型信号**：
  - 虽同省但核心字号仅部分重叠（如 `华兴` vs `华盛`、`云帆` vs `云峰`）；
  - 明显属于不同行业且字号为高频通用词（如 `宏达`、`恒大`、`中科`、`华泰`）；
  - 涉及母子公司、控股集团与下属独立法人子公司混淆（如 `XX控股集团有限公司` vs `XX电子有限公司`）。

> **操作要求**：向用户呈现清晰的 Markdown 复核建议表（含 `review_id`、左右企业名、综合得分、推荐 `decision` 与 `reviewer_note` 理由），待用户确认或修订后再写入裁决表。

### 步骤 4：调用 `apply_review_decisions` 确定性闭环与稳健性汇报
1. 将确认后的 `decision`（`approve` / `reject`）与 `reviewer_note` 写回 `review_queue.csv`（或独立 `decisions.csv`）。
2. 通过 `chinaecon_os.entity_resolver.apply_review_decisions(result, decisions_path)` 将裁决确定性合入 `matches.csv`：
   - 获批记录晋升为 `match_tier="tier3_approved"`、`match_status="deterministic"`、`confidence=1.0`；
   - 驳回记录置为 `match_tier="tier3_rejected"`、`match_status="unmatched"` 并清空 `right_id`/`right_name`，原行完整保留（`dropped_rows == 0`）。
3. 在计量建模前向研究者提供**匹配质量敏感性建议**：
   - 主回归采用 `Tier 1 + Tier 2 + Tier 3 Approved` 样本；
   - 稳健性检验建议仅保留 `Tier 1` 确定性精确匹配子样本重跑，证明估计结果不依赖模糊匹配阈值设定。
