"""ChinaEconOS MCP Server 占位模块（Phase 0）。

基于 ``fastmcp`` 为 AI Agent 提供标准化工具接口。
Phase 0 仅保留最小健康检查与元数据声明，不实现核心业务算法。
"""

from __future__ import annotations

from fastmcp import FastMCP

from chinaecon_os import __version__


def create_mcp_server() -> FastMCP:
    """构建并返回 ChinaEconOS MCP 服务实例（Phase 0 占位）。"""
    mcp = FastMCP(
        name="ChinaEconOS",
        instructions=(
            "ChinaEconOS：中国实证研究时空与实体数据操作系统 MCP 服务。"
            "当前为 Phase 0 脚手架阶段，后续将暴露 geo_lineage、entity_resolver、"
            "survey_harmonizer 与 lineage_compiler 四大引擎工具。"
        ),
    )

    @mcp.tool()
    def health_check() -> dict[str, object]:
        """返回 ChinaEconOS MCP 服务健康状态与引擎就绪摘要。"""
        return {
            "status": "ok",
            "version": __version__,
            "phase": "Phase 0 (Scaffold)",
            "engines": {
                "geo_lineage": "placeholder",
                "entity_resolver": "placeholder",
                "survey_harmonizer": "placeholder",
                "lineage_compiler": "placeholder",
            },
        }

    return mcp


mcp = create_mcp_server()
