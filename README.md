# ChinaEconOS

**中国实证研究“时空与实体数据操作系统”**  
*Spatio-Temporal & Entity Data Operating System for Chinese Empirical Economics*

ChinaEconOS 面向中国经济学、管理学与社会科学实证研究者，致力于以**确定性优先、全链路可审计、禁止静默丢弃数据**的工程准则，系统性解决中国实证数据清洗中最核心的四大基础设施痛点：

1. **行政区划时空演化**（`geo_lineage`）：撤县设区、撤县设市、区划合并拆分与代码重编导致的跨年面板断层；
2. **经济微观实体跨库对齐**（`entity_resolver`）：工商注册、上市公司、工业企业、海关与专利主体跨库匹配与歧义溯源；
3. **微观追踪调查跨波次协调**（`survey_harmonizer`）：CFPS、CHFS、CHARLS、CGSS 等问卷口径变动与特殊缺失值审计；
4. **数据血缘与审稿级可复现编译**（`lineage_compiler`）：基于 SHA-256 指纹与 DuckDB 的端到端血缘图谱与 Replication Package 导出。

---

## 系统架构（四大核心引擎 + MCP Server）

```mermaid
flowchart TD
    RAW["原始实证数据与标准码表 (CSV / Parquet / Stata / Seeds)"] --> CORE["核心底座 core (Config · DuckDB · SHA-256 · Pydantic v2 契约)"]

    CORE --> GEO["1. geo_lineage (行政区划时空演化与面板映射引擎)"]
    CORE --> ENT["2. entity_resolver (中国微观实体统一解析与跨库对齐引擎)"]
    CORE --> SUR["3. survey_harmonizer (微观追踪调查跨波次变量协调引擎)"]

    GEO --> LIN["4. lineage_compiler (数据血缘编译 · HTML 审计报告 · 复现包)"]
    ENT --> LIN
    SUR --> LIN

    LIN --> CLI["统一命令行入口 (chinaecon CLI · Typer + Rich)"]
    LIN --> MCP["AI Agent 工具层 (FastMCP Server)"]
```

---

## 项目目录结构

```text
ChinaEconOS/
├── .agents/
│   ├── rules/project-protocol.md     # 强制开发规范与审计协议
│   └── workflows/handoff.md          # /handoff 标准化收尾与交接工作流
├── data/
│   └── seeds/                        # 行政区划与实体标准种子码表
├── docs/
│   ├── ARCHITECTURE.md               # 系统架构与冻结数据契约说明
│   ├── STATE.md                      # 当前开发进度与环境状态
│   ├── HANDOFF.md                    # 跨对话上下文交接文档
│   ├── dev_logs/AI_INTERACTION_LOG.md# AI 协作开发日志
│   └── screenshots/                  # 自动化生成的 CLI 与报告可视化截图
├── examples/                         # 实证研究端到端示例（后续阶段补充）
├── scripts/
│   └── capture_artifact.py           # CLI 高清截图与 HTML 截图/录屏工具
├── src/
│   └── chinaecon_os/
│       ├── core/                     # config.py / db.py / models.py
│       ├── geo_lineage/              # 行政区划时空映射引擎（预留）
│       ├── entity_resolver/          # 微观实体对齐引擎（预留）
│       ├── survey_harmonizer/        # 追踪调查协调引擎（预留）
│       ├── lineage_compiler/         # 血缘与复现包编译器（预留）
│       ├── mcp_server.py             # FastMCP 服务入口（预留）
│       └── cli.py                    # chinaecon 统一 CLI 入口
├── tests/
│   └── test_smoke.py                 # Phase 0 冒烟测试
├── pyproject.toml                    # Python 3.11+ 工程配置（兼容 uv / pip）
└── README.md
```

---

## 快速开始

需要 Python 3.11+，支持 `uv` 或标准 `pip`：

```bash
# 创建并激活虚拟环境后安装开发依赖
pip install -e ".[dev]"
playwright install chromium

# 查看 CLI 帮助与系统状态
chinaecon --help
chinaecon info

# 运行测试套件
pytest
```

### 自动化成果截图

```bash
python scripts/capture_artifact.py capture-cli "chinaecon --help" --output docs/screenshots/01_phase0_cli_help.png
```
