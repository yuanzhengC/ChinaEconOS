# ChinaEconOS 上下文交接文档（HANDOFF）

> **交接日期**：2026-12-29  
> **交接阶段**：Phase 2 已验收并推送 → **请在新对话中启动 Phase 3（`survey_harmonizer`）**  
> **强制规范**：新对话启动时，请务必先完整阅读本文件、`docs/STATE.md` 与 `docs/ARCHITECTURE.md`，切勿改动已冻结的核心接口签名。

---

## 1. 历史阶段 Git 推送记录

- **Phase 0**：`699fff1` (`chore: bootstrap ChinaEconOS phase 0 scaffold and automation tooling`) — 已推送 `origin main`
- **Phase 1**：`3772986` (`feat(geo): implement temporal adcode lineage graph, panel aligner, and spatial weights`) — 已推送 `origin main`
- **Phase 2**：`feat(entity): implement Chinese firm normalizer, alias graph, tiered matcher, and review loop` — 已验收并推送 `origin main`

---

## 2. 本阶段（Phase 2 · `entity_resolver`）已完成交付

1. **企业曾用名与简称种子库（`data/seeds/firm_aliases.csv`）**
   - 内置 **51 条覆盖 35 家中国知名上市公司与企业**的更名、证券简称、全称与 18 位 USCC 记录（含青岛海尔→海尔智家、万科、贵州茅台、比亚迪、宁德时代、隆基绿能/隆基股份、伊利股份、中国平安、格力电器、华为技术等），支持通过 `FirmAliasGraph.load_aliases_csv()` 一键叠加外部大型名录 CSV。

2. **中文企业名确定性归一化与结构解析（`src/chinaecon_os/entity_resolver/normalizer.py`）**
   - 实现全角转半角、异体括号统一、去噪与英文大写；
   - 结构化拆解 `province_city` / `province_code`、`brand_core`、`industry_desc`、`org_suffix`、`is_branch` + `branch_label`（严格识别 `分公司`/`分支机构`/`分行`/`支行`/`营业部`/`办事处`/`分厂`/`门店` 等）。

3. **三阶置信度混合匹配与仲裁闭环（`alias_graph.py` & `matcher.py`）**
   - **Tier 1**：USCC 精确命中 / 归一化全称精确命中 / 企业曾用名谱系图命中；
   - **Tier 2**：基于 `scipy.sparse` 的字符 N-gram TF-IDF 余弦相似度 + 核心字号编辑距离相似度 + 显式冲突惩罚；
   - **硬隔离与防误配**：总公司 vs 分公司/跨分支机构硬隔离（`branch_isolated`）；跨省同名无关联企业施加 `-0.45` 显式惩罚防止误配；
   - **Tier 3**：灰区样本（`[0.58, 0.82)`）输出至 `review_queue.csv`，并通过 `apply_review_decisions()` 支持人工或 AI Agent 裁决确定性回写主表，全链路 `dropped_rows == 0`。

4. **CLI、测试与演示截图**
   - 新增 `chinaecon entity status`、`chinaecon entity normalize <name>` 与 `chinaecon entity match <left_csv> <right_csv> --left-col ... --right-col ... --output <out_dir>`。
   - 新增演示集 `examples/entity_demo/{left_firms.csv,right_firms.csv}` 与测试 `tests/test_entity_resolver.py`；全量 `pytest` **15 passed in 5.52s**。
   - 生成高清审计截图 `docs/screenshots/03_entity_match_demo.png`。

---

## 3. 复现与验证命令

```powershell
# 1. 运行全量测试
.venv\Scripts\python.exe -m pytest

# 2. 终端测试企业名结构化拆解
.venv\Scripts\chinaecon.exe entity normalize "中国银行股份有限公司北京分行"

# 3. 复现 Phase 2 多源企业消歧演示与截图
.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon entity match examples/entity_demo/left_firms.csv examples/entity_demo/right_firms.csv --left-col firm_name --right-col target_name --left-uscc-col uscc --right-uscc-col uscc --output tmp/entity_demo_out" --output docs/screenshots/03_entity_match_demo.png --title "ChinaEconOS entity_resolver — 多源中文企业实体消歧与三级审计" --width 128
```

---

## 4. 新对话启动 Phase 3（`survey_harmonizer`）精准接棒指引

开启新对话后，Agent 应按以下步骤无缝接棒 **Phase 3 — 内核三 `survey_harmonizer`（微观追踪调查跨波次变量协调引擎）**：

1. **先读上下文**：读取 `docs/STATE.md`、`docs/HANDOFF.md`、`docs/ARCHITECTURE.md` 以及 `src/chinaecon_os/core/models.py` 中已冻结的 `SurveyVariableSpec` 与 `AuditReport`。
2. **确认环境**：直接使用已配置好的 `.venv\Scripts\python.exe`（切勿重建虚拟环境），先跑一次 `.venv\Scripts\python.exe -m pytest` 确认基线 15 项测试全绿。
3. **Phase 3 建议设计重点**：
   - 在 `data/seeds/` 构建面向 CFPS / CHFS / CHARLS / CGSS 等中国微观追踪调查的跨波次变量字典与特殊缺失编码规范（如 `-8` 不适用、`-1` 不知道、`-2` 拒答等显式分类保留，绝不静默转 `NaN` 丢弃）；
   - 实现变量口径协调、单位/平减指数（CPI）归一化、跨波次面板拼接与样本流失/平衡性诊断审计报告；
   - 接入 `chinaecon survey` CLI 子命令组，编写 `tests/test_survey_harmonizer.py`，并利用 `scripts/capture_artifact.py` 截取 `docs/screenshots/04_survey_harmonize_demo.png`。
