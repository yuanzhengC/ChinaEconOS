# ChinaEconOS 上下文交接文档（HANDOFF）

> **交接日期**：2026-12-29  
> **交接阶段**：Phase 1 完成（待确认提交推送）→ Phase 2 准备就绪  
> **规则提示**：下一次新对话启动时，请先通读本文件与 `docs/STATE.md`，再继续开展工作。

---

## 1. Phase 0 Git 推送记录

- Commit：`699fff1` (`chore: bootstrap ChinaEconOS phase 0 scaffold and automation tooling`)
- 推送目标：`https://github.com/yuanzhengC/ChinaEconOS.git` (`6d88267..699fff1 main -> main`)，推送成功。

---

## 2. 本阶段（Phase 1 · `geo_lineage`）已完成交付

1. **中国历史行政区划种子库（`data/seeds/`）**
   - `adcode_catalog.csv`：109 条含有效年份窗口与经纬度的省/市/县级标准区划目录（含同名对照样例，如陕西西安长安区 vs 河北石家庄长安区、原地级巢湖市 vs 县级巢湖市）。
   - `adcode_transitions.csv`：70 条 1998–2021 年真实中国行政区划变迁规则，完整覆盖 `RENAME`(7)、`UPGRADE`(28)、`MERGE`(17)、`SPLIT`(9，对应 4 次真实拆分且同组权重和严格为 1.0) 与 `REASSIGN`(9)，并支持通过 `load_catalog_csv` / `load_transitions_csv` 一键叠加外部民政部完整历年国标码 CSV。

2. **时序血缘有向图引擎（`src/chinaecon_os/geo_lineage/graph.py`）**
   - `AdcodeLineageGraph` 实现严格时间单调的前向对齐与后向回溯（彻底规避同码更名/拆分环路，并准确区分吸收式合并与新设式合并）。
   - 支持缺国标码脏地名解析、年份与省份上下文消歧；同名多义无法唯一确定时显式返回 `MatchStatus.AMBIGUOUS` 与候选列表，严禁静默猜测。

3. **面板对齐与空间权重模块（`aligner.py` & `spatial.py`）**
   - `align_panel` 支持 `split_policy="proportional" | "drop" | "flag"` 三种一拆多策略，生成逐行 Crosswalk 映射表与严格审计报告（`dropped_rows == 0`，所有未匹配记录与显式剔除的一拆多记录均入账）。
   - `build_spatial_weight_matrix` 基于 Haversine 球面大圆距离支持 `inverse_distance` / `knn` / `band` 及行标准化（非孤立行和严格等于 1.0），支持标准 CSV 与 Stata（`.dta` 及 `spmat` 空格文本）导出。

4. **CLI 接入、全量测试与演示截图**
   - 在 `src/chinaecon_os/cli.py` 接入 `chinaecon geo status`、`chinaecon geo trace`（Rich Tree 彩色可视化）与 `chinaecon geo align`（含 SHA-256 指纹审计表）。
   - `tests/test_geo_lineage.py` + `tests/test_smoke.py` 共 **11 项测试全部通过**（`11 passed in 5.08s`）。
   - 生成高清演示截图 `docs/screenshots/02_geo_trace_demo.png`（追踪安徽巢湖市 2005→2020 拆分血缘路径）。

---

## 3. 复现与验证命令

```powershell
# 1. 运行全量测试
.venv\Scripts\python.exe -m pytest

# 2. 终端演示巢湖市拆分时序血缘追踪
.venv\Scripts\chinaecon.exe geo trace 巢湖市 --from-year 2005 --to-year 2020

# 3. 复现 Phase 1 演示截图
.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon geo trace 巢湖市 --from-year 2005 --to-year 2020" --output docs/screenshots/02_geo_trace_demo.png --title "ChinaEconOS geo_lineage — 安徽巢湖市拆分时序血缘追踪" --width 112
```

---

## 4. 待确认事项与下阶段（Phase 2）建议

- **当前待办**：等待用户验收 Phase 1 后执行 `git add`、`git commit` 与 `git push origin main`。
- **Phase 2 推荐切入点**：启动内核二 `entity_resolver`（中国微观企业与经济实体跨库解析引擎：中文企业名清洗规范化、USCC/组织机构代码确定性优先匹配、可复核候选打分与歧义隔离表）。
