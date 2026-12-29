# ChinaEconOS MCP Server 接入指南（Antigravity & Claude Code）

`ChinaEconOS` 内置基于 `FastMCP`（stdio 协议）的生产级 MCP 服务器，将四大经管数据核心引擎封装为 **8 个原子化、防上下文爆炸的工具**，让 AI Agent 能够自主完成行政区划血缘对齐、空间权重构建、中文企业三阶消歧、微观问卷跨期诊断修复，以及 DuckDB 血缘追踪与顶刊复现包一键编译。

---

## 1. 环境准备与本地入口核验

在项目根目录执行可编辑安装（确保 `.venv\Scripts\chinaecon-mcp.exe` 就绪）：

```powershell
.venv\Scripts\pip.exe install -e . --no-deps --no-build-isolation
.venv\Scripts\chinaecon.exe mcp status
```

核验输出应显示：
- `chinaecon-mcp.exe` 已安装；
- 8 个 FastMCP 工具全部注册就绪；
- 3 个经管领域 Skills（`.agents/skills/`）与 Slash Workflows（`.agents/workflows/`）完整识别。

---

## 2. 已注册的 8 个核心 MCP 工具清单

> **防上下文爆炸原则**：所有工具绝不向 LLM 上下文直接倾倒整张大表或完整空间方阵；表格产物一律落盘至指定路径，工具仅返回紧凑结构化 JSON 摘要、审计计数（严格强制 `dropped_rows == 0`）、CRITICAL/WARN 告警、Top-K 样例与 SHA-256 指纹。

| # | 工具名称 | 所属引擎 | 核心职责 |
| :-: | :--- | :--- | :--- |
| 1 | `trace_adcode_lineage` | `geo_lineage` | 查询中国行政区划前后向演变路径与一拆多权重 |
| 2 | `align_regional_panel` | `geo_lineage` | 执行省市县跨期面板区划对齐、输出 Crosswalk 与审计摘要 |
| 3 | `build_spatial_weights` | `geo_lineage` | 基于 Haversine 球面距离构建行标准化空间权重并导出 CSV/Stata |
| 4 | `match_chinese_firms` | `entity_resolver` | 执行中文企业三阶实体消歧、总分公司硬隔离并导出灰区复核队列 |
| 5 | `profile_micro_survey` | `survey_harmonizer` | 剖析 `.dta`/`.csv` 微观问卷变量标签、值标签与特殊缺失码风险 |
| 6 | `harmonize_micro_survey` | `survey_harmonizer` | 按 YAML 规范执行跨期对齐与四大确定性异常探针诊断 |
| 7 | `inspect_lineage_runs` | `lineage_compiler` | 查询 DuckDB 不可变血缘账本历史运行记录与质量告警摘要 |
| 8 | `compile_reproducible_package` | `lineage_compiler` | 一键编译导出 Stata `.do`、纯 Pandas `.py` 脚本与离线 HTML 审计报告 |

---

## 3. 在 Antigravity 中一键接入

项目仓库已内置标准配置文件 [`.agents/mcp_config.json`](../.agents/mcp_config.json)：

```json
{
  "mcpServers": {
    "chinaecon-os": {
      "command": "${workspaceFolder}/.venv/Scripts/chinaecon-mcp.exe",
      "args": [],
      "env": {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "CHINAECON_STRICT_AUDIT_MODE": "true"
      }
    }
  }
}
```

### 接入步骤
1. 打开 **Antigravity**，点击右上角或设置中的 **MCP Servers → Manage MCP Servers → View raw config**（或直接打开 `%USERPROFILE%\.gemini\antigravity\mcp_config.json`）。
2. 将 `.agents/mcp_config.json` 中 `"chinaecon-os"` 条目合并粘贴至 `"mcpServers"` 节点中：
   - 若客户端不自动展开 `${workspaceFolder}`，请将其替换为你的本地仓库绝对路径（Windows 示例：`<REPO_ROOT>\\.venv\\Scripts\\chinaecon-mcp.exe`，macOS/Linux 示例：`<REPO_ROOT>/.venv/bin/chinaecon-mcp`）；
   - 若已将项目虚拟环境加入系统 `PATH`，也可直接将 `"command"` 简写为 `"chinaecon-mcp"`。
3. 保存后点击 **Refresh**，即可在工具列表中看到 `chinaecon-os` 下的全部 8 个工具。
4. 在聊天中直接尝试：
   - `"帮我用 chinaecon-os 追踪安徽巢湖市从 2005 年到 2020 年的行政区划演变路径"`
   - `"调用 profile_micro_survey 剖析 examples/survey_demo/survey_2022.dta 的缺失编码风险"`
   - 输入 `/audit-dataset` 或 `/generate-replication-pkg` 触发端到端经管数据清洗工作流。

---

## 4. 在 Claude Code 中一键接入

### 方式 A：使用 `claude mcp add` 命令行（推荐）

在项目根目录的 PowerShell / 终端中执行（将 `<REPO_ROOT>` 替换为本地仓库路径，或在已激活虚拟环境中直接传入 `chinaecon-mcp`）：

```powershell
# 方式 1：已激活 .venv 时直接使用可执行命令名
claude mcp add chinaecon-os -- chinaecon-mcp

# 方式 2：显式指定本地虚拟环境绝对路径（无需提前激活环境）
claude mcp add chinaecon-os -- <REPO_ROOT>\.venv\Scripts\chinaecon-mcp.exe
```

如需在团队项目中共享配置，可加上 `--scope project` 写入项目根目录 `.mcp.json`：

```powershell
claude mcp add --scope project chinaecon-os -- chinaecon-mcp
```

### 方式 B：手动编辑项目 `.mcp.json` 或 `~/.claude.json`

在 `mcpServers` 下添加与 `.agents/mcp_config.json` 完全一致的 `chinaecon-os` 配置块即可。

### 验证连接
在 Claude Code 对话中输入 `/mcp`，确认 `chinaecon-os` 状态为 `connected` 且显示 8 个可用工具。

---

## 5. 常见问题排查

1. **Windows 终端中文乱码或 JSON 解析失败**：确保 `env` 中设置了 `PYTHONIOENCODING=utf-8` 与 `PYTHONUTF8=1`，且不要向 `stdout` 打印非 JSON-RPC 日志。
2. **`chinaecon-mcp.exe` 找不到**：请重新运行 `.venv\Scripts\pip.exe install -e . --no-deps --no-build-isolation`，或临时将 `command` 改为 `.venv\Scripts\python.exe`，`args` 改为 `["-m", "chinaecon_os.mcp_server"]`。
3. **DuckDB 文件锁冲突**：`LineageLedger` 采用按次打开/关闭连接设计；请避免同时用外部 GUI 工具独占打开同一个 `.duckdb` 血缘账本文件。
