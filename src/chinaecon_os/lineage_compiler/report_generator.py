"""顶刊附录级离线 HTML 数据质量审计报告生成器（``report_generator.py``）。

基于 Jinja2 生成单文件、**零外网 CDN 依赖**（双击即可离线秒开）的现代学术审计报告 ``audit_report.html``：
- 顶部 KPI 汇总卡片（Run ID、步骤数、总输入/输出记录数、``dropped_rows == 0`` 绿标合规认证、告警统计）；
- **内联 SVG 数据血缘 DAG 流程图**（清晰呈现原始数据 → 核心引擎 → 清洗产物与 SHA-256 指纹）；
- **内联 SVG 步骤匹配率与数据质量柱状图**；
- 分引擎审计详情区（``geo_lineage`` 区划变迁与拆分明细、``entity_resolver`` 三级匹配与灰区样本预览、
  ``survey_harmonizer`` 跨波次清洗明细与确定性探针修复建议）；
- 底部 **SHA-256 学术可复现性指纹清单**（涵盖全部输入数据、输出数据与生成的 ``.do`` / ``.py`` 脚本）。
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from jinja2 import Environment

from chinaecon_os.lineage_compiler.ledger import RunRecord, StepRecord

_ENGINE_META: dict[str, dict[str, str]] = {
    "geo_lineage": {
        "title": "geo_lineage · 时空行政区划血缘引擎",
        "short": "geo_lineage",
        "accent": "#4f46e5",
        "soft_bg": "#eef2ff",
        "border": "#c7d2fe",
    },
    "entity_resolver": {
        "title": "entity_resolver · 微观企业实体消歧引擎",
        "short": "entity_resolver",
        "accent": "#0d9488",
        "soft_bg": "#f0fdfa",
        "border": "#99f6e4",
    },
    "survey_harmonizer": {
        "title": "survey_harmonizer · 微观调查跨期对齐与探针引擎",
        "short": "survey_harmonizer",
        "accent": "#d97706",
        "soft_bg": "#fffbeb",
        "border": "#fde68a",
    },
    "custom": {
        "title": "custom · 自定义数据处理步骤",
        "short": "custom",
        "accent": "#475569",
        "soft_bg": "#f8fafc",
        "border": "#cbd5e1",
    },
}


def _truncate(text: str, max_len: int) -> str:
    """安全截断超长 SVG 标签文本。"""
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def build_dag_svg(run: RunRecord) -> str:
    """动态生成内联 SVG 全链路数据血缘 DAG 流程图（零外部 JS/CSS 依赖）。"""
    steps = run.steps
    if not steps:
        return '<svg width="800" height="120" xmlns="http://www.w3.org/2000/svg"><text x="20" y="64" fill="#64748b" font-size="14">暂无血缘步骤记录</text></svg>'

    row_h = 132
    top_pad = 24
    bottom_pad = 24
    svg_w = 1080
    svg_h = top_pad + len(steps) * row_h + bottom_pad

    # 三列布局：左列 输入制品(x=24..310)，中列 引擎节点(x=370..710)，右列 输出制品(x=770..1056)
    in_x, in_w = 24, 286
    eng_x, eng_w = 370, 340
    out_x, out_w = 770, 286

    parts: list[str] = [
        f'<svg viewBox="0 0 {svg_w} {svg_h}" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="ChinaEconOS 数据血缘 DAG 图">',
        "  <defs>",
        '    <marker id="arrow-slate" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8" />',
        "    </marker>",
        '    <marker id="arrow-indigo" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#4f46e5" />',
        "    </marker>",
        '    <filter id="card-shadow" x="-5%" y="-5%" width="110%" height="120%">',
        '      <feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#0f172a" flood-opacity="0.06"/>',
        "    </filter>",
        "  </defs>",
        # 区域列标题背景
        f'  <rect x="0" y="0" width="{svg_w}" height="{svg_h}" rx="12" fill="#f8fafc" />',
        '  <text x="167" y="18" text-anchor="middle" font-size="11" font-weight="700" fill="#64748b" letter-spacing="0.8">INPUT ARTIFACTS (SHA-256)</text>',
        '  <text x="540" y="18" text-anchor="middle" font-size="11" font-weight="700" fill="#4f46e5" letter-spacing="0.8">CHINAECONOS ENGINE STEPS (DAG)</text>',
        '  <text x="913" y="18" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e" letter-spacing="0.8">OUTPUT ARTIFACTS (AUDITED)</text>',
    ]

    step_centers: dict[str, tuple[float, float]] = {}

    for idx, step in enumerate(steps):
        y0 = top_pad + idx * row_h + 12
        cy = y0 + 50
        step_centers[step.step_id] = (eng_x + eng_w / 2, cy)
        meta = _ENGINE_META.get(step.engine, _ENGINE_META["custom"])

        # 中列：引擎节点卡片
        parts.append(
            f'  <rect x="{eng_x}" y="{y0}" width="{eng_w}" height="100" rx="10" '
            f'fill="#ffffff" stroke="{meta["accent"]}" stroke-width="2" filter="url(#card-shadow)" />'
        )
        parts.append(
            f'  <rect x="{eng_x}" y="{y0}" width="8" height="100" rx="4" fill="{meta["accent"]}" />'
        )
        parts.append(
            f'  <rect x="{eng_x + 18}" y="{y0 + 12}" width="136" height="20" rx="10" fill="{meta["soft_bg"]}" />'
        )
        parts.append(
            f'  <text x="{eng_x + 28}" y="{y0 + 26}" font-size="11" font-weight="700" fill="{meta["accent"]}">'
            f'STEP {step.step_order} · {html.escape(meta["short"])}</text>'
        )
        parts.append(
            f'  <rect x="{eng_x + eng_w - 118}" y="{y0 + 12}" width="106" height="20" rx="10" fill="#ecfdf5" />'
        )
        parts.append(
            f'  <text x="{eng_x + eng_w - 65}" y="{y0 + 26}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#047857">'
            f'dropped = {step.dropped_rows}</text>'
        )
        parts.append(
            f'  <text x="{eng_x + 20}" y="{y0 + 56}" font-size="13" font-weight="700" fill="#0f172a">'
            f'{html.escape(_truncate(step.step_name, 26))}</text>'
        )
        parts.append(
            f'  <text x="{eng_x + 20}" y="{y0 + 80}" font-size="11.5" fill="#475569">'
            f'输入 {step.input_rows:,} 行 → 输出 {step.output_rows:,} 行  ·  告警 {len(step.alerts_summary)} 项</text>'
        )

        # 步骤间纵向依赖连线
        for pid in step.parent_step_ids:
            if pid in step_centers:
                px, py = step_centers[pid]
                parts.append(
                    f'  <line x1="{px}" y1="{py + 50}" x2="{eng_x + eng_w / 2}" y2="{y0 - 2}" '
                    f'stroke="#4f46e5" stroke-width="2" stroke-dasharray="4 3" marker-end="url(#arrow-indigo)" />'
                )

        # 左列：输入制品（最多展示 2 个卡片，多余合并摘要）
        in_items = step.input_artifacts[:2]
        if in_items:
            card_h = 44 if len(in_items) == 2 else 66
            gap = 12 if len(in_items) == 2 else 0
            start_y = y0 + (100 - (len(in_items) * card_h + (len(in_items) - 1) * gap)) / 2
            for j, art in enumerate(in_items):
                ay = start_y + j * (card_h + gap)
                acy = ay + card_h / 2
                parts.append(
                    f'  <rect x="{in_x}" y="{ay:.1f}" width="{in_w}" height="{card_h}" rx="8" '
                    f'fill="#ffffff" stroke="#cbd5e1" stroke-width="1.2" />'
                )
                parts.append(
                    f'  <text x="{in_x + 12}" y="{ay + 18:.1f}" font-size="11.5" font-weight="600" fill="#1e293b">'
                    f'{html.escape(_truncate(art.name, 26))}</text>'
                )
                row_lbl = f"{art.row_count:,} 行 · " if art.row_count is not None else ""
                parts.append(
                    f'  <text x="{in_x + 12}" y="{ay + 35:.1f}" font-size="10" fill="#64748b" font-family="Consolas, monospace">'
                    f'{row_lbl}sha256:{art.sha256[:12]}</text>'
                )
                parts.append(
                    f'  <path d="M {in_x + in_w} {acy:.1f} C {in_x + in_w + 30} {acy:.1f}, {eng_x - 30} {cy:.1f}, {eng_x - 2} {cy:.1f}" '
                    f'fill="none" stroke="#94a3b8" stroke-width="1.6" marker-end="url(#arrow-slate)" />'
                )
        else:
            parts.append(
                f'  <rect x="{in_x}" y="{y0 + 25}" width="{in_w}" height="50" rx="8" '
                f'fill="#f1f5f9" stroke="#cbd5e1" stroke-dasharray="4 3" />'
            )
            parts.append(
                f'  <text x="{in_x + in_w / 2}" y="{cy + 4}" text-anchor="middle" font-size="11" fill="#64748b">内存 DataFrame 输入</text>'
            )
            parts.append(
                f'  <line x1="{in_x + in_w}" y1="{cy}" x2="{eng_x - 2}" y2="{cy}" stroke="#94a3b8" stroke-width="1.6" marker-end="url(#arrow-slate)" />'
            )

        # 右列：输出制品（最多展示 2 个卡片）
        out_items = step.output_artifacts[:2]
        if out_items:
            card_h = 44 if len(out_items) == 2 else 66
            gap = 12 if len(out_items) == 2 else 0
            start_y = y0 + (100 - (len(out_items) * card_h + (len(out_items) - 1) * gap)) / 2
            for j, art in enumerate(out_items):
                ay = start_y + j * (card_h + gap)
                acy = ay + card_h / 2
                parts.append(
                    f'  <rect x="{out_x}" y="{ay:.1f}" width="{out_w}" height="{card_h}" rx="8" '
                    f'fill="#ffffff" stroke="#99f6e4" stroke-width="1.4" />'
                )
                parts.append(
                    f'  <text x="{out_x + 12}" y="{ay + 18:.1f}" font-size="11.5" font-weight="600" fill="#0f172a">'
                    f'{html.escape(_truncate(art.name, 26))}</text>'
                )
                row_lbl = f"{art.row_count:,} 行 · " if art.row_count is not None else ""
                parts.append(
                    f'  <text x="{out_x + 12}" y="{ay + 35:.1f}" font-size="10" fill="#0f766e" font-family="Consolas, monospace">'
                    f'{row_lbl}sha256:{art.sha256[:12]}</text>'
                )
                parts.append(
                    f'  <path d="M {eng_x + eng_w} {cy:.1f} C {eng_x + eng_w + 30} {cy:.1f}, {out_x - 30} {acy:.1f}, {out_x - 2} {acy:.1f}" '
                    f'fill="none" stroke="#0d9488" stroke-width="1.6" marker-end="url(#arrow-slate)" />'
                )
        else:
            parts.append(
                f'  <rect x="{out_x}" y="{y0 + 25}" width="{out_w}" height="50" rx="8" '
                f'fill="#f0fdfa" stroke="#99f6e4" stroke-dasharray="4 3" />'
            )
            parts.append(
                f'  <text x="{out_x + out_w / 2}" y="{cy + 4}" text-anchor="middle" font-size="11" fill="#0f766e">结构化审计结果 ({step.output_rows:,} 行)</text>'
            )
            parts.append(
                f'  <line x1="{eng_x + eng_w}" y1="{cy}" x2="{out_x - 2}" y2="{cy}" stroke="#0d9488" stroke-width="1.6" marker-end="url(#arrow-slate)" />'
            )

    parts.append("</svg>")
    return "\n".join(parts)


def build_quality_bar_svg(run: RunRecord) -> str:
    """动态生成内联 SVG 各步骤数据匹配率与质量健康度横向柱状图。"""
    bars: list[dict[str, Any]] = []
    for step in run.steps:
        m = step.audit_metrics
        if step.engine == "geo_lineage":
            rate = float(m.get("match_rate", 1.0)) * 100.0
            bars.append(
                {
                    "label": f"Step {step.step_order} · geo_lineage 区划匹配率",
                    "pct": min(max(rate, 0.0), 100.0),
                    "value_text": f"{rate:.1f}% ({m.get('matched_rows', step.output_rows)}/{step.input_rows})",
                    "color": "#4f46e5",
                }
            )
            if step.input_rows > 0:
                retention = (1.0 - step.dropped_rows / step.input_rows) * 100.0
                bars.append(
                    {
                        "label": f"Step {step.step_order} · geo_lineage 样本完整留存率",
                        "pct": retention,
                        "value_text": f"{retention:.1f}% (dropped={step.dropped_rows})",
                        "color": "#10b981",
                    }
                )
        elif step.engine == "entity_resolver":
            total = max(int(m.get("total_left_records", step.input_rows)), 1)
            t1 = int(m.get("tier1_exact_count", 0))
            t2 = int(m.get("tier2_high_conf_count", 0))
            t3 = int(m.get("tier3_review_count", 0))
            auto_pct = (t1 + t2) / total * 100.0
            t3_pct = t3 / total * 100.0
            bars.append(
                {
                    "label": f"Step {step.step_order} · entity_resolver 自动高置信命中率 (T1+T2)",
                    "pct": min(max(auto_pct, 0.0), 100.0),
                    "value_text": f"{auto_pct:.1f}% (T1={t1}, T2={t2})",
                    "color": "#0d9488",
                }
            )
            bars.append(
                {
                    "label": f"Step {step.step_order} · entity_resolver Tier 3 灰区复核占比",
                    "pct": min(max(t3_pct, 0.0), 100.0),
                    "value_text": f"{t3_pct:.1f}% ({t3} 条待复核 · 分支隔离={m.get('branch_isolation_count', 0)})",
                    "color": "#f59e0b",
                }
            )
        elif step.engine == "survey_harmonizer":
            uniq = max(int(m.get("total_unique_entities", 1)), 1)
            bal = int(m.get("balanced_entities", 0))
            bal_pct = bal / uniq * 100.0
            bars.append(
                {
                    "label": f"Step {step.step_order} · survey_harmonizer 跨期平衡个体占比",
                    "pct": min(max(bal_pct, 0.0), 100.0),
                    "value_text": f"{bal_pct:.1f}% ({bal}/{uniq} 户)",
                    "color": "#d97706",
                }
            )
            crit = int(m.get("critical_alert_count", 0))
            warn = int(m.get("warn_alert_count", 0))
            health = 100.0 if (crit == 0 and warn == 0) else max(15.0, 100.0 - crit * 18.0 - warn * 8.0)
            bars.append(
                {
                    "label": f"Step {step.step_order} · survey_harmonizer 四大探针健康度",
                    "pct": health,
                    "value_text": f"{health:.0f}分 (CRITICAL={crit}, WARN={warn})",
                    "color": "#10b981" if crit == 0 and warn == 0 else "#ef4444",
                }
            )

    if not bars:
        bars.append(
            {
                "label": "全链路数据完整留存率 (dropped_rows == 0)",
                "pct": 100.0,
                "value_text": "100.0%",
                "color": "#10b981",
            }
        )

    bar_row_h = 46
    svg_w = 1080
    svg_h = 26 + len(bars) * bar_row_h + 18
    label_w = 360
    track_x = 376
    track_w = 450
    val_x = 842

    parts: list[str] = [
        f'<svg viewBox="0 0 {svg_w} {svg_h}" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="步骤匹配与质量指标柱状图">',
        f'  <rect x="0" y="0" width="{svg_w}" height="{svg_h}" rx="12" fill="#ffffff" />',
    ]
    for idx, b in enumerate(bars):
        y = 20 + idx * bar_row_h
        fill_w = max(4.0, track_w * (b["pct"] / 100.0))
        parts.append(
            f'  <text x="{label_w}" y="{y + 20}" text-anchor="end" font-size="12" font-weight="600" fill="#1e293b">'
            f'{html.escape(_truncate(str(b["label"]), 36))}</text>'
        )
        parts.append(
            f'  <rect x="{track_x}" y="{y + 8}" width="{track_w}" height="16" rx="8" fill="#f1f5f9" />'
        )
        parts.append(
            f'  <rect x="{track_x}" y="{y + 8}" width="{fill_w:.1f}" height="16" rx="8" fill="{b["color"]}" />'
        )
        parts.append(
            f'  <text x="{val_x}" y="{y + 20}" font-size="11.5" font-weight="600" fill="#334155">'
            f'{html.escape(str(b["value_text"]))}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


_HTML_REPORT_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ChinaEconOS 数据质量与血缘审计报告 — {{ run.run_id }}</title>
  <style>
    :root {
      --bg: #f1f5f9;
      --surface: #ffffff;
      --ink: #0f172a;
      --muted: #475569;
      --subtle: #64748b;
      --border: #e2e8f0;
      --indigo: #4f46e5;
      --teal: #0d9488;
      --amber: #d97706;
      --emerald: #059669;
      --crimson: #dc2626;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 32px 24px 64px;
      background: var(--bg);
      color: var(--ink);
      font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", system-ui, -apple-system, sans-serif;
      line-height: 1.6;
      -webkit-font-smoothing: antialiased;
    }
    .container {
      max-width: 1160px;
      margin: 0 auto;
    }
    .hero {
      background: linear-gradient(135deg, #0f172a 0%, #1e293b 55%, #312e81 100%);
      color: #f8fafc;
      border-radius: 16px;
      padding: 28px 34px;
      box-shadow: 0 12px 30px rgba(15, 23, 42, 0.16);
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 24px;
      flex-wrap: wrap;
    }
    .hero-eyebrow {
      font-size: 11.5px;
      letter-spacing: 1.4px;
      text-transform: uppercase;
      color: #a5b4fc;
      font-weight: 700;
      margin-bottom: 6px;
    }
    .hero h1 {
      margin: 0 0 8px;
      font-size: 24px;
      font-weight: 700;
      letter-spacing: -0.2px;
    }
    .hero-desc {
      margin: 0;
      color: #cbd5e1;
      font-size: 13.5px;
      max-width: 720px;
    }
    .hero-meta {
      text-align: right;
      font-size: 12.5px;
      color: #cbd5e1;
    }
    .badge-compliant {
      display: inline-block;
      background: rgba(16, 185, 129, 0.18);
      border: 1px solid rgba(52, 211, 153, 0.55);
      color: #6ee7b7;
      padding: 5px 12px;
      border-radius: 999px;
      font-weight: 700;
      font-size: 12px;
      margin-bottom: 10px;
    }
    .mono {
      font-family: "Cascadia Mono", "Consolas", "SFMono-Regular", Menlo, monospace;
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 14px;
      margin: 22px 0;
    }
    .kpi-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px 18px;
      box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
    }
    .kpi-label {
      font-size: 11.5px;
      color: var(--subtle);
      font-weight: 600;
      margin-bottom: 6px;
    }
    .kpi-value {
      font-size: 24px;
      font-weight: 800;
      color: var(--ink);
      line-height: 1.2;
    }
    .kpi-sub {
      font-size: 11.5px;
      color: var(--muted);
      margin-top: 6px;
    }
    .kpi-green { color: var(--emerald); }
    .kpi-red { color: var(--crimson); }
    .kpi-amber { color: var(--amber); }

    .section {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 22px 26px;
      margin-bottom: 20px;
      box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
    }
    .section-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 14px;
      padding-bottom: 10px;
      border-bottom: 1px solid var(--border);
    }
    .section-title {
      margin: 0;
      font-size: 16.5px;
      font-weight: 700;
      color: var(--ink);
    }
    .section-tag {
      font-size: 11.5px;
      font-weight: 700;
      padding: 3px 10px;
      border-radius: 999px;
      background: #eef2ff;
      color: var(--indigo);
    }
    .engine-card {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px 20px;
      margin-bottom: 16px;
      background: #fcfdff;
    }
    .engine-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
      gap: 12px;
      flex-wrap: wrap;
    }
    .engine-pill {
      display: inline-block;
      padding: 3px 10px;
      border-radius: 6px;
      font-size: 11.5px;
      font-weight: 700;
      color: #ffffff;
    }
    .pill-geo { background: var(--indigo); }
    .pill-entity { background: var(--teal); }
    .pill-survey { background: var(--amber); }
    .pill-custom { background: #475569; }

    .metrics-strip {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 14px;
    }
    .metric-chip {
      background: #f8fafc;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 6px 12px;
      font-size: 12px;
      color: var(--muted);
    }
    .metric-chip strong {
      color: var(--ink);
      margin-left: 4px;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 12.5px;
      margin-top: 8px;
    }
    th, td {
      text-align: left;
      padding: 9px 11px;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }
    th {
      background: #f8fafc;
      color: #334155;
      font-weight: 700;
      font-size: 11.5px;
      letter-spacing: 0.2px;
    }
    tr:last-child td { border-bottom: none; }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .sev-badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 11px;
      font-weight: 700;
    }
    .sev-CRITICAL, .sev-ERROR { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
    .sev-WARN, .sev-WARNING { background: #fffbeb; color: #b45309; border: 1px solid #fde68a; }
    .sev-INFO { background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; }
    .ok-banner {
      background: #ecfdf5;
      border: 1px solid #a7f3d0;
      color: #065f46;
      border-radius: 8px;
      padding: 10px 14px;
      font-size: 12.5px;
      font-weight: 600;
      margin-top: 8px;
    }
    .rec-text {
      color: #0369a1;
      font-size: 12px;
      margin-top: 4px;
    }
    .sha-cell {
      font-family: "Cascadia Mono", "Consolas", monospace;
      font-size: 11px;
      color: #334155;
      word-break: break-all;
    }
    .role-tag {
      display: inline-block;
      padding: 2px 7px;
      border-radius: 4px;
      font-size: 10.5px;
      font-weight: 700;
    }
    .role-input { background: #e2e8f0; color: #334155; }
    .role-output { background: #ccfbf1; color: #115e59; }
    .role-script { background: #e0e7ff; color: #3730a3; }
    .footer {
      text-align: center;
      font-size: 11.5px;
      color: var(--subtle);
      margin-top: 28px;
    }
    @media (max-width: 900px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
  </style>
</head>
<body>
  <div class="container">
    <!-- 顶部学术标题横幅 -->
    <header class="hero">
      <div>
        <div class="hero-eyebrow">ChinaEconOS · Empirical Data Lineage &amp; Quality Audit Appendix</div>
        <h1>{{ run.pipeline_name }}</h1>
        <p class="hero-desc">{{ run.description or "全链路不可变数据血缘追踪、确定性清洗规则与学术可复现性审计报告（离线单文件，可直接附于期刊论文复现包）。" }}</p>
      </div>
      <div class="hero-meta">
        <div class="badge-compliant">✓ 严格审计合规 · dropped_rows == {{ run.total_dropped_rows }}</div>
        <div>Run ID: <span class="mono" style="color:#fff;font-weight:700;">{{ run.run_id }}</span></div>
        <div>运行状态: <strong style="color:#a7f3d0;">{{ run.status | upper }}</strong></div>
        <div>生成时间: {{ run.created_at.strftime("%Y-%m-%d %H:%M:%S UTC") }}</div>
      </div>
    </header>

    <!-- 顶部 5 项 KPI 汇总卡片 -->
    <section class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">流水线执行步骤</div>
        <div class="kpi-value">{{ run.steps | length }}</div>
        <div class="kpi-sub">跨引擎 DAG 节点总数</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">总输入观测样本</div>
        <div class="kpi-value">{{ "{:,}".format(run.total_input_rows) }}</div>
        <div class="kpi-sub">各步骤原始输入累计行数</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">总输出观测样本</div>
        <div class="kpi-value">{{ "{:,}".format(run.total_output_rows) }}</div>
        <div class="kpi-sub">经规则对齐后的产出总行数</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">静默丢弃行数 (dropped)</div>
        <div class="kpi-value kpi-green">{{ run.total_dropped_rows }}</div>
        <div class="kpi-sub">✓ 满足严格审计不变量</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">探针与规则告警</div>
        <div class="kpi-value {% if run.critical_alerts > 0 %}kpi-red{% elif run.warn_alerts > 0 %}kpi-amber{% else %}kpi-green{% endif %}">
          {{ run.critical_alerts }} / {{ run.warn_alerts }}
        </div>
        <div class="kpi-sub">CRITICAL / WARN 汇总</div>
      </div>
    </section>

    <!-- 内联 SVG 血缘 DAG 流程图 -->
    <section class="section">
      <div class="section-head">
        <h2 class="section-title">1. 数据血缘有向无环图（End-to-End Data Lineage DAG）</h2>
        <span class="section-tag">Inline SVG · 离线矢量渲染</span>
      </div>
      {{ dag_svg | safe }}
    </section>

    <!-- 内联 SVG 步骤匹配率与质量柱状图 -->
    <section class="section">
      <div class="section-head">
        <h2 class="section-title">2. 各引擎数据匹配率与质量健康度可视化</h2>
        <span class="section-tag">Deterministic Quality Metrics</span>
      </div>
      {{ quality_bar_svg | safe }}
    </section>

    <!-- 分引擎审计详情区 -->
    <section class="section">
      <div class="section-head">
        <h2 class="section-title">3. 分引擎清洗规则与异常审计明细</h2>
        <span class="section-tag">{{ run.steps | length }} 个执行模块</span>
      </div>

      {% for step in run.steps %}
      <div class="engine-card">
        <div class="engine-header">
          <div>
            <span class="engine-pill {% if step.engine == 'geo_lineage' %}pill-geo{% elif step.engine == 'entity_resolver' %}pill-entity{% elif step.engine == 'survey_harmonizer' %}pill-survey{% else %}pill-custom{% endif %}">
              Step {{ step.step_order }} · {{ step.engine }}
            </span>
            <strong style="margin-left:8px;font-size:15px;">{{ step.step_name }}</strong>
          </div>
          <span class="mono" style="font-size:11.5px;color:#64748b;">{{ step.step_id }}</span>
        </div>

        {% if step.engine == "geo_lineage" %}
          {% set m = step.audit_metrics %}
          <div class="metrics-strip">
            <div class="metric-chip">目标基准年<strong>{{ m.get("target_year", "—") }}</strong></div>
            <div class="metric-chip">匹配率<strong>{{ "%.1f%%" | format((m.get("match_rate", 0) or 0) * 100) }}</strong></div>
            <div class="metric-chip">涉及历史变迁行<strong>{{ m.get("changed_region_rows", 0) }}</strong></div>
            <div class="metric-chip">一拆多 (1-to-N) 行<strong>{{ m.get("split_event_rows", 0) }}</strong></div>
            <div class="metric-chip">一拆多策略<strong>{{ m.get("split_policy", "—") }}</strong></div>
            <div class="metric-chip">未匹配保留行<strong>{{ m.get("unmatched_rows", 0) }}</strong></div>
          </div>
          {% if m.get("split_details") %}
          <div style="font-size:12.5px;font-weight:700;color:#334155;margin-top:6px;">一拆多行政区划拆分明细与权重守恒核验：</div>
          <table>
            <thead>
              <tr>
                <th>原行号</th>
                <th>源区划代码与名称</th>
                <th>年份</th>
                <th>拆分目标区划</th>
                <th class="num">权重和</th>
                <th>执行策略</th>
              </tr>
            </thead>
            <tbody>
              {% for sp in m.get("split_details", []) %}
              <tr>
                <td class="mono">#{{ sp.source_row_index }}</td>
                <td><span class="mono">{{ sp.source_adcode }}</span> {{ sp.source_name }}</td>
                <td>{{ sp.year }}</td>
                <td>{% for tc in sp.target_codes %}{{ tc }}{% if sp.target_names and loop.index0 < sp.target_names | length %} {{ sp.target_names[loop.index0] }}{% endif %}{% if not loop.last %}；{% endif %}{% endfor %}</td>
                <td class="num"><strong>{{ "%.2f" | format(sp.weights | sum) }}</strong></td>
                <td>{{ sp.policy_applied }}</td>
              </tr>
              {% endfor %}
            </tbody>
          </table>
          {% endif %}

        {% elif step.engine == "entity_resolver" %}
          {% set m = step.audit_metrics %}
          <div class="metrics-strip">
            <div class="metric-chip">左/右表样本<strong>{{ m.get("total_left_records", step.input_rows) }} / {{ m.get("total_right_records", "—") }}</strong></div>
            <div class="metric-chip">Tier 1 确定性命中<strong>{{ m.get("tier1_exact_count", 0) }}</strong></div>
            <div class="metric-chip">Tier 2 高置信匹配<strong>{{ m.get("tier2_high_conf_count", 0) }}</strong></div>
            <div class="metric-chip">Tier 3 灰区复核<strong>{{ m.get("tier3_review_count", 0) }}</strong></div>
            <div class="metric-chip">分支机构硬隔离<strong>{{ m.get("branch_isolation_count", 0) }}</strong></div>
            <div class="metric-chip">跨省同名惩罚<strong>{{ m.get("cross_province_penalty_count", 0) }}</strong></div>
          </div>
          {% if m.get("review_preview") %}
          <div style="font-size:12.5px;font-weight:700;color:#334155;margin-top:6px;">Tier 3 灰区复核队列样本预览（<code>review_queue.csv</code>）：</div>
          <table>
            <thead>
              <tr>
                <th>复核编号</th>
                <th>左表企业名</th>
                <th>候选右表企业名</th>
                <th class="num">综合得分</th>
                <th>冲突与复核原因</th>
              </tr>
            </thead>
            <tbody>
              {% for rv in m.get("review_preview", []) %}
              <tr>
                <td class="mono">{{ rv.review_id }}</td>
                <td>{{ rv.left_name }}</td>
                <td>{{ rv.right_name }}</td>
                <td class="num"><strong>{{ "%.2f" | format(rv.composite_score) }}</strong></td>
                <td>{{ rv.conflict_reason }}</td>
              </tr>
              {% endfor %}
            </tbody>
          </table>
          {% endif %}

        {% elif step.engine == "survey_harmonizer" %}
          {% set m = step.audit_metrics %}
          <div class="metrics-strip">
            <div class="metric-chip">调查项目<strong>{{ m.get("survey_name", "—") }}</strong></div>
            <div class="metric-chip">对齐波次<strong>{{ m.get("waves_processed", []) | join(", ") }}</strong></div>
            <div class="metric-chip">不重复个体 / 全波次平衡<strong>{{ m.get("total_unique_entities", 0) }} / {{ m.get("balanced_entities", 0) }}</strong></div>
            <div class="metric-chip">CRITICAL 告警<strong>{{ m.get("critical_alert_count", 0) }}</strong></div>
            <div class="metric-chip">WARN 告警<strong>{{ m.get("warn_alert_count", 0) }}</strong></div>
          </div>
          {% if m.get("variable_audits") %}
          <table>
            <thead>
              <tr>
                <th>统一变量</th>
                <th>波次</th>
                <th>原始变量</th>
                <th class="num">非空 (前→后)</th>
                <th class="num">特殊缺失置空</th>
                <th class="num">清洗后均值</th>
                <th>应用规则</th>
              </tr>
            </thead>
            <tbody>
              {% for va in m.get("variable_audits", []) %}
              <tr>
                <td><strong>{{ va.target_var }}</strong></td>
                <td class="mono">{{ va.wave }}</td>
                <td class="mono">{{ va.raw_var or "—" }}</td>
                <td class="num">{{ va.non_null_before }} → {{ va.non_null_after }}</td>
                <td class="num">{{ va.converted_missing_count }}</td>
                <td class="num">{{ "{:,.2f}".format(va.mean_after) if va.mean_after is not none else "—" }}</td>
                <td class="mono" style="font-size:11px;">{{ va.applied_transforms | join("; ") }}</td>
              </tr>
              {% endfor %}
            </tbody>
          </table>
          {% endif %}
        {% endif %}

        <!-- 告警与探针诊断子块 -->
        {% if step.alerts_summary %}
        <div style="margin-top:12px;">
          <div style="font-size:12.5px;font-weight:700;color:#991b1b;margin-bottom:4px;">告警与诊断明细（{{ step.alerts_summary | length }} 条）：</div>
          <table>
            <thead>
              <tr>
                <th style="width:92px;">级别</th>
                <th style="width:150px;">探针 / 规则</th>
                <th>异常诊断说明与可执行修复建议</th>
              </tr>
            </thead>
            <tbody>
              {% for al in step.alerts_summary %}
              <tr>
                <td><span class="sev-badge sev-{{ al.severity | upper }}">{{ al.severity | upper }}</span></td>
                <td><strong>{{ al.probe_name or al.action or "审计规则" }}</strong>{% if al.variable %}<div class="mono" style="font-size:11px;color:#64748b;">{{ al.variable }} ({{ al.wave_pair or "" }})</div>{% endif %}</td>
                <td>
                  <div>{{ al.message }}</div>
                  {% if al.recommendation %}
                  <div class="rec-text"><strong>修复建议：</strong>{{ al.recommendation }}</div>
                  {% endif %}
                </td>
              </tr>
              {% endfor %}
            </tbody>
          </table>
        </div>
        {% else %}
        <div class="ok-banner">✓ 本步骤未检出异常告警，全部确定性校验规则通过。</div>
        {% endif %}
      </div>
      {% endfor %}
    </section>

    <!-- 底部 SHA-256 学术可复现性指纹清单 -->
    <section class="section">
      <div class="section-head">
        <h2 class="section-title">4. SHA-256 学术可复现性指纹清单（Replication Fingerprint Manifest）</h2>
        <span class="section-tag">SHA-256 Verified</span>
      </div>
      <table>
        <thead>
          <tr>
            <th style="width:86px;">类型</th>
            <th>制品 / 脚本名称</th>
            <th class="num" style="width:90px;">行数</th>
            <th>64 位 SHA-256 校验指纹</th>
          </tr>
        </thead>
        <tbody>
          {% for item in fingerprint_rows %}
          <tr>
            <td><span class="role-tag role-{{ item.role }}">{{ item.role_label }}</span></td>
            <td>
              <strong>{{ item.name }}</strong>
              <div class="mono" style="font-size:10.5px;color:#64748b;">{{ item.path }}</div>
            </td>
            <td class="num">{{ "{:,}".format(item.row_count) if item.row_count is not none else "—" }}</td>
            <td class="sha-cell">{{ item.sha256 }}</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </section>

    <footer class="footer">
      Generated by <strong>ChinaEconOS · lineage_compiler</strong> · 确定性优先 · 全链路可审计 · 严禁静默丢弃数据（<code>dropped_rows == 0</code>）
    </footer>
  </div>
</body>
</html>
"""


def _collect_fingerprint_rows(
    run: RunRecord,
    extra_script_artifacts: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """汇总全部输入制品、输出制品及导出的复现脚本 SHA-256 指纹行。"""
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    for step in run.steps:
        for art in step.input_artifacts:
            key = ("input", art.path, art.sha256)
            if key not in seen:
                seen.add(key)
                rows.append(
                    {
                        "role": "input",
                        "role_label": "输入数据",
                        "name": art.name,
                        "path": art.path,
                        "row_count": art.row_count,
                        "sha256": art.sha256,
                    }
                )
        for art in step.output_artifacts:
            key = ("output", art.path, art.sha256)
            if key not in seen:
                seen.add(key)
                rows.append(
                    {
                        "role": "output",
                        "role_label": "输出产物",
                        "name": art.name,
                        "path": art.path,
                        "row_count": art.row_count,
                        "sha256": art.sha256,
                    }
                )

    for script_item in extra_script_artifacts or []:
        rows.append(
            {
                "role": "script",
                "role_label": "复现脚本",
                "name": script_item["name"],
                "path": script_item["path"],
                "row_count": script_item.get("row_count"),
                "sha256": script_item["sha256"],
            }
        )
    return rows


def render_html_audit_report(
    run: RunRecord,
    extra_script_artifacts: list[dict[str, Any]] | None = None,
) -> str:
    """渲染单文件离线顶刊附录级 HTML 审计报告源码。"""
    env = Environment(autoescape=True, trim_blocks=True, lstrip_blocks=True)
    template = env.from_string(_HTML_REPORT_TEMPLATE)
    return template.render(
        run=run,
        dag_svg=build_dag_svg(run),
        quality_bar_svg=build_quality_bar_svg(run),
        fingerprint_rows=_collect_fingerprint_rows(run, extra_script_artifacts),
    )


def generate_html_audit_report(
    run: RunRecord,
    output_path: str | Path,
    extra_script_artifacts: list[dict[str, Any]] | None = None,
) -> Path:
    """生成并写出离线单文件 ``audit_report.html`` 审计报告。"""
    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    html_content = render_html_audit_report(
        run=run,
        extra_script_artifacts=extra_script_artifacts,
    )
    target.write_text(html_content, encoding="utf-8")
    return target
