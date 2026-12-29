# ChinaEconOS 上下文交接文档（HANDOFF）

> **交接日期**：2026-12-29  
> **交接阶段**：Phase 3（`survey_harmonizer`）已完成开发、测试与截图核验，等待用户确认后执行 Git 提交推送 → **下一阶段将在新对话中启动 Phase 4（`lineage_compiler` & `mcp_server`）**  
> **强制规范**：新对话启动时，请务必先完整阅读本文件、`docs/STATE.md` 与 `docs/ARCHITECTURE.md`，切勿改动已冻结的核心接口签名。

---

## 1. 历史阶段 Git 推送记录

- **Phase 0**：`699fff1` (`chore: bootstrap ChinaEconOS phase 0 scaffold and automation tooling`) — 已推送 `origin main`
- **Phase 1**：`3772986` (`feat(geo): implement temporal adcode lineage graph, panel aligner, and spatial weights`) — 已推送 `origin main`
- **Phase 2**：`feat(entity): implement Chinese firm normalizer, alias graph, tiered matcher, and review loop` — 已推送 `origin main`
- **Phase 3**：`feat(survey): implement multi-format profiler, declarative YAML harmonizer, and deterministic probes` — 待用户确认后提交推送

---

## 2. 本阶段（Phase 3 · `survey_harmonizer`）已完成交付

1. **环境依赖同步（`pyproject.toml`）**
   - 补充声明 `pyyaml>=6.0.1`（当前 `.venv` 已安装 `pyyaml 6.0.5`、`pandas 3.1.2`、`scipy 1.18.1`），`.dta` 读写全程采用 `pandas.read_stata(..., iterator=True, convert_categoricals=False)` 与 `DataFrame.to_stata(..., version=118)`，零兼容报错。

2. **多格式元数据剖析器（`src/chinaecon_os/survey_harmonizer/profiler.py`）**
   - 支持 `.csv` 与 Stata `.dta` 文件解析，原生提取 `variable_labels` 与按列绑定的 `value_labels`；
   - 自动扫描 CFPS/CHFS/CGSS/CHARLS/农户调研常见特殊缺失编码（`-9/-8/-7/-2/-1/77/88/98/99/999/9999`）并计算频次、占比、结合值标签语义评估 `NONE / LOW / MEDIUM / HIGH` 污染风险。

3. **声明式跨期对齐引擎（`spec.py` & `harmonizer.py`）**
   - 基于 Pydantic v2 定义 YAML 声明式跨期规范 `HarmonizationSpec`，支持多波次文件配置、主键 ID 对齐、逐波次 `missing_codes` 置空（自动留存 `<var>__raw_missing` 审计列）、`scale_factor` 单位换算、`invert_scale: [min_val, max_val]` 有序量表反转与 `recode_map` 离散重编码，并提供 `to_core_variable_specs()` 映射至已冻结 `SurveyVariableSpec`；
   - 纵向拼接为 Long Panel，显式入账每个变量清洗前后非空样本数、特殊缺失码转换分类明细、全波次平衡样本量，严格强制 `AuditReport.dropped_rows == 0`。

4. **四大确定性跨期异常探针（`src/chinaecon_os/survey_harmonizer/probes.py`）**
   - **量级/单位突变探针（`SCALE_JUMP`）**：捕获 10x / 100x / 1000x / 10000x 相邻波次量级突变（精准识别“元 vs 万元”）；
   - **量表方向疑似反转探针（`SCALE_INVERSION`）**：通过偏度变号 + 高低端占比结构翻转 + 镜像分布 KS 距离收敛精准识别有序量表方向反转；
   - **跨期分布剧烈漂移探针（`DISTRIBUTION_DRIFT`）**：基于 `scipy.stats.ks_2samp` 识别相邻波次分布异常偏移；
   - **残余特殊缺失编码探针（`RESIDUAL_MISSING_CODE`）**：检测清洗后数值变量中仍残留的 `-8/-9/-1` 或离群 `88/99/9999` 编码，并输出可直接复制到 YAML 的修复建议。

5. **CLI、仿真演示数据、单元测试与高清截图**
   - 新增 `chinaecon survey status`、`chinaecon survey profile <file>` 与 `chinaecon survey harmonize --spec <spec.yaml> --output <out_dir> [--export-dta]`；
   - 生成两期高仿真中国家庭/农户调研 `.dta` 数据（`examples/survey_demo/survey_2018.dta` & `survey_2022.dta`）及对比规范（`spec_raw_traps.yaml` 触发全部三大陷阱 5 条 CRITICAL 告警；`spec_fixed.yaml` 告警归零且均值恢复一致）；
   - 新增 `tests/test_survey_harmonizer.py`，全量 `pytest` **20 passed**，生成高清彩色告警截图 `docs/screenshots/04_survey_probes_demo.png`。

---

## 3. 复现与验证命令

```powershell
# 1. 运行全量测试
.venv\Scripts\python.exe -m pytest

# 2. 剖析 Stata .dta 元数据标签与特殊缺失编码风险
.venv\Scripts\chinaecon.exe survey profile examples/survey_demo/survey_2022.dta

# 3. 复现未修复三大陷阱的探针告警与高清截图
.venv\Scripts\python.exe scripts/capture_artifact.py capture-cli "chinaecon survey harmonize --spec examples/survey_demo/spec_raw_traps.yaml --output tmp/survey_probes_demo_out" --output docs/screenshots/04_survey_probes_demo.png --title "ChinaEconOS survey_harmonizer — 跨期调查语义对齐与四大确定性异常探针" --width 136

# 4. 复现应用修复 YAML 后告警归零与均数恢复一致
.venv\Scripts\chinaecon.exe survey harmonize --spec examples/survey_demo/spec_fixed.yaml --output tmp/survey_fixed_out
```

---

## 4. 新对话启动 Phase 4（`lineage_compiler` & `mcp_server`）精准接棒指引

开启新对话后，Agent 应按以下步骤无缝接棒 **Phase 4 — 内核四 `lineage_compiler`（血缘编译与可复现复制包编译器）与 `mcp_server`（FastMCP 工具服务层）**：

1. **先读上下文**：读取 `docs/STATE.md`、`docs/HANDOFF.md`、`docs/ARCHITECTURE.md` 以及 `src/chinaecon_os/core/models.py` 中已冻结的 `LineageNode`、`LineageEdge`、`ReproducibilityManifest` 和 `mcp_server.py` 入口签名 `create_mcp_server() -> FastMCP`。
2. **确认环境**：直接使用 `.venv\Scripts\python.exe`，先跑一次 `.venv\Scripts\python.exe -m pytest` 确认基线 20 项测试全绿。
3. **Phase 4 核心交付建议**：
   - 实现 `lineage_compiler`：汇聚 `geo_lineage`、`entity_resolver` 与 `survey_harmonizer` 产出的 `audit_report.json` / `DataArtifactRef`，构建有向无环血缘图（DAG），基于 Jinja2 渲染审稿级交互式 HTML 审计报告，并打包可复现复制包（`ReproducibilityManifest` + SHA-256 校验清单）；
   - 实现 `mcp_server`：基于 `fastmcp` 暴露四大核心引擎的标准 MCP Tools / Resources（全部通过 Pydantic 模型序列化返回）；
   - 接入 `chinaecon lineage` 与 `chinaecon mcp` CLI，编写端到端测试，并用 `scripts/capture_artifact.py capture-html` 截取交互式 HTML 血缘报告高清图（及可选演示录屏）保存至 `docs/screenshots/`。
