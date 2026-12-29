"""ChinaEconOS Phase 5 单元测试：FastMCP 服务器、8 个原子工具、Skills/Workflows 与 CLI。

验证覆盖：
1. ``create_mcp_server()`` 成功注册全部 8 个原子工具且 JSON Schema 完整；
2. 逐一实测全部 8 个 MCP 工具（串联真实演示数据与 DuckDB 血缘账本），核验防上下文爆炸
   （无整张大表泄漏）、JSON 可序列化、``dropped_rows == 0`` 与优雅错误处理；
3. 验证 ``.agents/skills/*/SKILL.md``、``.agents/workflows/*.md``、``.agents/mcp_config.json``
   及 ``chinaecon mcp status`` CLI 输出合法完整。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pandas as pd
import yaml
from typer.testing import CliRunner

from chinaecon_os.cli import app
from chinaecon_os.mcp_server import (
    MAX_PROFILE_VARIABLES,
    MAX_SAMPLE_ROWS,
    REGISTERED_TOOL_NAMES,
    align_regional_panel,
    build_spatial_weights,
    compile_reproducible_package,
    create_mcp_server,
    harmonize_micro_survey,
    inspect_lineage_runs,
    match_chinese_firms,
    profile_micro_survey,
    trace_adcode_lineage,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _parse_frontmatter(md_path: Path) -> tuple[dict, str]:
    """解析 Markdown 文件顶部 YAML Frontmatter 与正文。"""
    text = md_path.read_text(encoding="utf-8")
    assert text.startswith("---\n") or text.startswith("---\r\n"), f"{md_path} 缺少顶部 YAML Frontmatter"
    parts = text.split("---", 2)
    assert len(parts) == 3, f"{md_path} YAML Frontmatter 未正确闭合"
    fm = yaml.safe_load(parts[1])
    assert isinstance(fm, dict), f"{md_path} Frontmatter 必须是映射对象"
    return fm, parts[2].strip()


def test_fastmcp_server_registers_all_eight_tools_and_schemas() -> None:
    """验证 FastMCP 实例成功注册全部 8 个原子工具且参数 Schema 完整。"""
    server = create_mcp_server()
    assert server.name == "ChinaEconOS"

    tools = asyncio.run(server.list_tools())
    tool_map = {t.name: t for t in tools}

    assert set(tool_map.keys()) == set(REGISTERED_TOOL_NAMES)
    assert len(tool_map) == 8

    expected_required: dict[str, set[str]] = {
        "trace_adcode_lineage": {"region", "from_year", "to_year"},
        "align_regional_panel": {
            "input_csv",
            "region_col",
            "year_col",
            "target_year",
            "value_cols",
            "output_csv",
        },
        "build_spatial_weights": {"coords_csv", "output_csv"},
        "match_chinese_firms": {
            "left_csv",
            "right_csv",
            "left_col",
            "right_col",
            "output_dir",
        },
        "profile_micro_survey": {"file_path"},
        "harmonize_micro_survey": {"spec_yaml_path", "output_dir"},
        "inspect_lineage_runs": {"ledger_db"},
        "compile_reproducible_package": {"ledger_db", "run_id", "output_dir"},
    }

    for name, req_params in expected_required.items():
        tool = tool_map[name]
        assert tool.description and len(tool.description.strip()) > 10
        schema = tool.parameters
        assert schema.get("type") == "object"
        props = schema.get("properties", {})
        required = set(schema.get("required", []))
        assert req_params.issubset(required), f"{name} 缺少必填参数: {req_params - required}"
        assert req_params.issubset(set(props.keys()))

    # 通过 FastMCP call_tool 协议通道实测一次调用，确保 JSON-RPC 序列化无误
    call_res = asyncio.run(
        server.call_tool(
            "trace_adcode_lineage",
            {"region": "巢湖市", "from_year": 2005, "to_year": 2020},
        )
    )
    assert call_res.is_error is False
    payload = call_res.structured_content
    assert isinstance(payload, dict)
    assert payload["ok"] is True
    assert payload["has_ambiguous_split"] is True


def test_all_eight_mcp_tools_end_to_end_and_anti_context_explosion(tmp_path: Path) -> None:
    """端到端串联测试全部 8 个 MCP 工具、DuckDB 血缘联动、防上下文爆炸与优雅报错。"""
    ledger_db = tmp_path / "mcp_e2e_ledger.duckdb"

    # ------------------------------------------------------------------
    # 1. trace_adcode_lineage：一拆多 + 同名县区省份消歧
    # ------------------------------------------------------------------
    chaohu = trace_adcode_lineage("巢湖市", 2005, 2020)
    json.dumps(chaohu, ensure_ascii=False)
    assert chaohu["ok"] is True
    assert chaohu["cardinality"] == "1-to-N"
    assert chaohu["has_ambiguous_split"] is True
    assert abs(chaohu["total_weight"] - 1.0) < 1e-6
    assert chaohu["branch_count"] >= 3

    changan_ambig = trace_adcode_lineage("长安区", 2005, 2020)
    assert changan_ambig["ok"] is True
    assert changan_ambig["status"] == "ambiguous"

    changan_xian = trace_adcode_lineage("长安区", 2005, 2020, province="陕西省")
    assert changan_xian["ok"] is True
    assert changan_xian["resolved_source_code"] == "610116"
    assert changan_xian["branch_count"] == 1

    # ------------------------------------------------------------------
    # 2. align_regional_panel：构造 60 行面板，验证防上下文爆炸与入账
    # ------------------------------------------------------------------
    panel_rows = []
    base_regions = [
        ("巢湖市", "安徽省", 2005, 300.0),
        ("宣武区", "北京市", 2005, 200.0),
        ("西城区", "北京市", 2005, 450.0),
        ("长安区", "陕西省", 2005, 180.0),
        ("莱芜市", "山东省", 2015, 600.0),
        ("宿迁县", "江苏省", 1995, 120.0),
    ]
    for year_offset in range(10):
        for reg, prov, yr, gdp in base_regions:
            panel_rows.append(
                {
                    "region": reg,
                    "province": prov,
                    "year": yr + (year_offset % 3),
                    "gdp": gdp + year_offset * 10.0,
                }
            )
    panel_csv = tmp_path / "regional_panel_60.csv"
    pd.DataFrame(panel_rows).to_csv(panel_csv, index=False, encoding="utf-8-sig")

    aligned_out = tmp_path / "aligned_2020.csv"
    align_res = align_regional_panel(
        input_csv=str(panel_csv),
        region_col="region",
        year_col="year",
        target_year=2020,
        value_cols=["gdp"],
        output_csv=str(aligned_out),
        split_policy="proportional",
        ledger_db=str(ledger_db),
        province_col="province",
    )
    align_json_str = json.dumps(align_res, ensure_ascii=False)
    assert align_res["ok"] is True
    assert Path(align_res["output_csv"]).exists()
    assert Path(align_res["crosswalk_csv"]).exists()
    assert align_res["audit_summary"]["total_input_rows"] == 60
    assert align_res["audit_summary"]["dropped_rows"] == 0
    assert align_res["run_id"] is not None
    # 防上下文爆炸：仅返回 Top-K 预览行，绝不泄漏全表
    assert len(align_res["preview_rows_top_k"]) <= MAX_SAMPLE_ROWS
    assert align_res["preview_truncated"] is True
    assert len(align_json_str) < 12_000

    # ------------------------------------------------------------------
    # 3. build_spatial_weights：12 城市坐标矩阵，导出 CSV + Stata，验证无方阵泄漏
    # ------------------------------------------------------------------
    coords_df = pd.DataFrame(
        {
            "adcode": [f"1101{i:02d}" for i in range(1, 13)],
            "lat": [39.9 + i * 0.15 for i in range(12)],
            "lon": [116.3 + i * 0.12 for i in range(12)],
        }
    )
    coords_csv = tmp_path / "city_coords.csv"
    coords_df.to_csv(coords_csv, index=False, encoding="utf-8-sig")

    w_out_csv = tmp_path / "spatial_w.csv"
    w_res = build_spatial_weights(
        coords_csv=str(coords_csv),
        output_csv=str(w_out_csv),
        method="inverse_distance",
        row_standardize=True,
    )
    w_json_str = json.dumps(w_res, ensure_ascii=False)
    assert w_res["ok"] is True
    assert Path(w_res["output_csv"]).exists()
    assert Path(w_res["stata_dta_path"]).exists()
    assert Path(w_res["stata_spmat_path"]).exists()
    assert w_res["metadata"]["num_regions"] == 12
    assert w_res["metadata"]["row_standardized"] is True
    assert w_res["metadata"]["max_row_sum_error"] < 1e-12
    assert len(w_res["top_edges_sample"]) <= MAX_SAMPLE_ROWS
    assert w_res["edges_truncated"] is True
    assert len(w_json_str) < 6_000

    # ------------------------------------------------------------------
    # 4. match_chinese_firms：三阶消歧、分支硬隔离与入账
    # ------------------------------------------------------------------
    left_csv = PROJECT_ROOT / "examples" / "entity_demo" / "left_firms.csv"
    right_csv = PROJECT_ROOT / "examples" / "entity_demo" / "right_firms.csv"
    firm_out_dir = tmp_path / "firm_match_out"
    firm_res = match_chinese_firms(
        left_csv=str(left_csv),
        right_csv=str(right_csv),
        left_col="firm_name",
        right_col="target_name",
        output_dir=str(firm_out_dir),
        ledger_db=str(ledger_db),
        left_uscc_col="uscc",
        right_uscc_col="uscc",
    )
    json.dumps(firm_res, ensure_ascii=False)
    assert firm_res["ok"] is True
    assert Path(firm_res["matches_csv"]).exists()
    assert Path(firm_res["review_queue_csv"]).exists()
    assert Path(firm_res["audit_json"]).exists()
    assert firm_res["audit_summary"]["dropped_rows"] == 0
    assert firm_res["audit_summary"]["tier1_exact_count"] >= 3
    assert firm_res["audit_summary"]["branch_isolation_count"] >= 1
    assert len(firm_res["sample_matches_top_k"]) <= MAX_SAMPLE_ROWS
    assert firm_res["run_id"] is not None

    # ------------------------------------------------------------------
    # 5. profile_micro_survey：Stata .dta 标签与缺失码扫描 + 65 列防爆炸截断
    # ------------------------------------------------------------------
    survey_dta = PROJECT_ROOT / "examples" / "survey_demo" / "survey_2022.dta"
    prof_res = profile_micro_survey(str(survey_dta))
    json.dumps(prof_res, ensure_ascii=False)
    assert prof_res["ok"] is True
    assert prof_res["file_format"] == "dta"
    assert prof_res["has_variable_labels"] is True
    assert prof_res["contaminated_variable_count"] >= 1
    assert "fexp22" in prof_res["high_risk_variables"]

    # 65 列宽表应自动截断至 MAX_PROFILE_VARIABLES (50) 防止上下文爆炸
    wide_df = pd.DataFrame({f"v_{i:02d}": [1, 2, 3, -9 if i == 64 else 4] for i in range(65)})
    wide_csv = tmp_path / "wide_65_cols.csv"
    wide_df.to_csv(wide_csv, index=False)
    wide_prof = profile_micro_survey(str(wide_csv))
    assert wide_prof["ok"] is True
    assert wide_prof["column_count"] == 65
    assert len(wide_prof["variables"]) == MAX_PROFILE_VARIABLES
    assert wide_prof["variables_truncated"] is True
    # 高风险污染列 v_64 必须优先排在截断结果前部
    assert wide_prof["variables"][0]["name"] == "v_64"

    # ------------------------------------------------------------------
    # 6. harmonize_micro_survey：先抓 CRITICAL 陷阱，再跑修复版 0 告警并入账
    # ------------------------------------------------------------------
    raw_spec = PROJECT_ROOT / "examples" / "survey_demo" / "spec_raw_traps.yaml"
    fixed_spec = PROJECT_ROOT / "examples" / "survey_demo" / "spec_fixed.yaml"

    harm_raw = harmonize_micro_survey(str(raw_spec), str(tmp_path / "survey_raw_out"))
    json.dumps(harm_raw, ensure_ascii=False)
    assert harm_raw["ok"] is True
    assert harm_raw["audit_summary"]["dropped_rows"] == 0
    assert harm_raw["audit_summary"]["critical_alert_count"] >= 3
    assert harm_raw["audit_summary"]["ready_for_modeling"] is False

    harm_fixed = harmonize_micro_survey(
        str(fixed_spec),
        str(tmp_path / "survey_fixed_out"),
        ledger_db=str(ledger_db),
    )
    json.dumps(harm_fixed, ensure_ascii=False)
    assert harm_fixed["ok"] is True
    assert harm_fixed["audit_summary"]["dropped_rows"] == 0
    assert harm_fixed["audit_summary"]["critical_alert_count"] == 0
    assert harm_fixed["audit_summary"]["ready_for_modeling"] is True
    assert harm_fixed["run_id"] is not None

    # ------------------------------------------------------------------
    # 7. inspect_lineage_runs：查验前面 3 次入账记录
    # ------------------------------------------------------------------
    runs_res = inspect_lineage_runs(str(ledger_db), limit=10)
    json.dumps(runs_res, ensure_ascii=False)
    assert runs_res["ok"] is True
    assert runs_res["total_returned"] == 3
    returned_run_ids = {r["run_id"] for r in runs_res["runs"]}
    assert {align_res["run_id"], firm_res["run_id"], harm_fixed["run_id"]} == returned_run_ids
    assert all(r["total_dropped_rows"] == 0 for r in runs_res["runs"])

    # ------------------------------------------------------------------
    # 8. compile_reproducible_package：从账本一键编译 Stata .do / .py / HTML
    # ------------------------------------------------------------------
    pkg_dir = tmp_path / "compiled_pkg"
    pkg_res = compile_reproducible_package(
        ledger_db=str(ledger_db),
        run_id=harm_fixed["run_id"],
        output_dir=str(pkg_dir),
    )
    json.dumps(pkg_res, ensure_ascii=False)
    assert pkg_res["ok"] is True
    assert pkg_res["total_dropped_rows"] == 0
    arts = pkg_res["artifacts"]
    for key in ("stata_do_path", "python_py_path", "html_report_path", "manifest_json_path"):
        assert Path(arts[key]).exists(), f"复现产物缺失: {key}"
    for sha_key in ("stata_do_sha256", "python_py_sha256", "html_report_sha256", "manifest_json_sha256"):
        assert len(arts[sha_key]) == 64

    # ------------------------------------------------------------------
    # 9. 优雅错误处理验证（不抛出未捕获异常，返回紧凑 MCPErrorResponse）
    # ------------------------------------------------------------------
    err_cases = [
        trace_adcode_lineage("", 2005, 2020),
        align_regional_panel(
            str(tmp_path / "missing.csv"),
            "region",
            "year",
            2020,
            ["gdp"],
            str(tmp_path / "x.csv"),
        ),
        build_spatial_weights(str(tmp_path / "missing_coords.csv"), str(tmp_path / "w.csv")),
        match_chinese_firms(
            str(tmp_path / "no_left.csv"),
            str(right_csv),
            "firm_name",
            "target_name",
            str(tmp_path / "out"),
        ),
        profile_micro_survey(str(tmp_path / "missing.dta")),
        harmonize_micro_survey(str(tmp_path / "missing.yaml"), str(tmp_path / "out")),
        inspect_lineage_runs(str(tmp_path / "missing.duckdb")),
        compile_reproducible_package(str(ledger_db), "nonexistent_run_id", str(tmp_path / "pkg")),
    ]
    for err in err_cases:
        json.dumps(err, ensure_ascii=False)
        assert err["ok"] is False
        assert err["error_type"]
        assert err["message"]
        assert err["hint"]


def test_agent_skills_workflows_mcp_config_and_cli_status() -> None:
    """验证 3 个领域 Skills、Slash Workflows、mcp_config.json 与 chinaecon mcp status。"""
    # 1. 校验 3 个领域 Skills 的 YAML Frontmatter 与正文
    expected_skills = (
        "china-panel-aligner",
        "chinese-firm-matcher",
        "micro-survey-auditor",
    )
    for skill_slug in expected_skills:
        skill_md = PROJECT_ROOT / ".agents" / "skills" / skill_slug / "SKILL.md"
        assert skill_md.exists(), f"缺少 Skill 文件: {skill_md}"
        fm, body = _parse_frontmatter(skill_md)
        assert fm.get("name") == skill_slug
        assert isinstance(fm.get("description"), str) and len(fm["description"].strip()) >= 20
        assert len(body) >= 400

    # 2. 校验 Slash Workflows 的 YAML Frontmatter
    expected_workflows = (
        "audit-dataset.md",
        "generate-replication-pkg.md",
        "handoff.md",
    )
    for wf_name in expected_workflows:
        wf_md = PROJECT_ROOT / ".agents" / "workflows" / wf_name
        assert wf_md.exists(), f"缺少 Workflow 文件: {wf_md}"
        fm, body = _parse_frontmatter(wf_md)
        assert isinstance(fm.get("description"), str) and len(fm["description"].strip()) >= 15
        assert len(body) >= 200

    # 3. 校验 .agents/mcp_config.json 与 docs/MCP_SETUP.md
    mcp_cfg_path = PROJECT_ROOT / ".agents" / "mcp_config.json"
    assert mcp_cfg_path.exists()
    cfg = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
    assert "mcpServers" in cfg and "chinaecon-os" in cfg["mcpServers"]
    srv_cfg = cfg["mcpServers"]["chinaecon-os"]
    assert "chinaecon-mcp" in srv_cfg["command"]
    assert isinstance(srv_cfg.get("args"), list)
    assert srv_cfg.get("env", {}).get("PYTHONUTF8") == "1"

    setup_doc = PROJECT_ROOT / "docs" / "MCP_SETUP.md"
    assert setup_doc.exists()
    setup_text = setup_doc.read_text(encoding="utf-8")
    assert "Antigravity" in setup_text and "Claude Code" in setup_text

    # 4. 校验 chinaecon mcp status CLI 命令输出完整资产表
    runner = CliRunner(env={"COLUMNS": "140"})
    res = runner.invoke(app, ["mcp", "status"])
    assert res.exit_code == 0, res.stdout
    for tool_name in REGISTERED_TOOL_NAMES:
        assert tool_name in res.stdout, f"chinaecon mcp status 未展示工具: {tool_name}"
    for skill_slug in expected_skills:
        assert skill_slug in res.stdout, f"chinaecon mcp status 未展示 Skill: {skill_slug}"
    assert "/audit-dataset" in res.stdout
    assert "/generate-replication-pkg" in res.stdout
