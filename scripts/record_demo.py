#!/usr/bin/env python3
"""ChinaEconOS 自动化 Stata 脚本语法高亮截图与 1080p 流畅演示视频录制脚本。

核心功能：
1. ``render_stata_do_preview``：提取大案例生成的 ``reproduce_pipeline.do`` 核心片段
   （头部 SHA-256 指纹 + Step 1 区域面板合并与分摊 + Step 2 企业三阶匹配 + Step 4 微观单位/量表/mvdecode），
   使用 ``rich.syntax.Syntax`` 渲染真彩色语法高亮并通过 Playwright 截取 2x 高清 PNG
   至 ``docs/screenshots/07_stata_do_preview.png``；
2. ``record_demo_video``：通过 Playwright 无头 Chromium 录制 1920×1080、时长约 72–78 秒的端到端演示视频：
   封面卡 → 四大引擎与 MCP 高清实测成果展示 → 实时交互式 ``audit_report.html`` 平滑滚动展示
   （SVG 血缘 DAG / 柱状图 / SHA-256 清单）→ Stata ``.do`` 复现脚本展示 → 总结封底卡。
   若检测到系统或 Playwright 内置 ``ffmpeg``，自动转码导出 ``docs/demo/ChinaEconOS_demo.mp4``，
   否则保留高清 ``docs/demo/ChinaEconOS_demo.webm``。
"""

from __future__ import annotations

import base64
import html
import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import typer
from playwright.sync_api import sync_playwright
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.terminal_theme import MONOKAI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCREENSHOTS_DIR = PROJECT_ROOT / "docs" / "screenshots"
DEMO_DIR = PROJECT_ROOT / "docs" / "demo"
SHOWCASE_OUTPUTS = PROJECT_ROOT / "examples" / "china_empirical_showcase" / "outputs"

app = typer.Typer(add_completion=False, help="ChinaEconOS Stata 预览图生成与 1080p 演示视频录制工具")


def _sanitize_local_paths(text: str) -> str:
    """将演示预览中的本机绝对仓库路径规范为便携占位 <REPO_ROOT>，保护隐私且更清爽。"""
    root_posix = PROJECT_ROOT.resolve().as_posix()
    root_win = str(PROJECT_ROOT.resolve())
    text = text.replace(root_posix, "<REPO_ROOT>")
    text = text.replace(root_win, "<REPO_ROOT>")
    return text


def _extract_stata_core_snippet(do_path: Path) -> str:
    """从完整 reproduce_pipeline.do 中精选展示跨引擎核心逻辑的片段。"""
    raw_lines = _sanitize_local_paths(do_path.read_text(encoding="utf-8")).splitlines()

    def _find_line(prefix: str, start: int = 0) -> int:
        for i in range(start, len(raw_lines)):
            if prefix in raw_lines[i]:
                return i
        return -1

    idx_step1 = _find_line("* Step 1 [geo_lineage]")
    idx_step2 = _find_line("* Step 2 [entity_resolver]")
    idx_step3 = _find_line("* Step 3 [survey_harmonizer]")
    idx_step4_w22 = _find_line("* --- Wave 2022:", max(idx_step3, 0))
    idx_step4_w22_second = _find_line("* --- Wave 2022:", max(idx_step4_w22 + 1, 0))

    header_block = raw_lines[0:16]
    step1_block = raw_lines[max(idx_step1 - 1, 0) : max(idx_step1 + 19, 0)] if idx_step1 != -1 else []
    step2_block = raw_lines[max(idx_step2 - 1, 0) : max(idx_step2 + 12, 0)] if idx_step2 != -1 else []
    step4_block = (
        raw_lines[max(idx_step4_w22_second, 0) : min(len(raw_lines), idx_step4_w22_second + 35)]
        if idx_step4_w22_second != -1
        else []
    )
    tail_block = raw_lines[-6:]

    parts = [
        "\n".join(header_block),
        "\n".join(step1_block),
        "* ... (Step 1 按目标基准年汇总合并并保留未匹配样本，dropped_rows == 0) ...",
        "\n".join(step2_block),
        "* ... (Step 3 原始陷阱探针诊断入账；下为 Step 4 修复版 2022 波次核心清洗语句) ...",
        "\n".join(step4_block),
        "\n".join(tail_block),
    ]
    return "\n\n".join(p for p in parts if p.strip())


def render_stata_do_preview(
    do_path: Path = SHOWCASE_OUTPUTS / "reproduce_pipeline.do",
    output_png: Path = SCREENSHOTS_DIR / "07_stata_do_preview.png",
) -> Path:
    """使用 Rich Syntax 语法高亮并通过 Playwright 渲染 2x 高清 Stata 脚本预览图。"""
    if not do_path.exists():
        raise FileNotFoundError(f"未找到 Stata 复现脚本: {do_path}，请先运行 examples/china_empirical_showcase/run_showcase.py")

    snippet = _extract_stata_core_snippet(do_path)
    console = Console(
        file=io.StringIO(),
        record=True,
        width=136,
        force_terminal=True,
        color_system="truecolor",
        legacy_windows=False,
        soft_wrap=True,
    )
    syntax = Syntax(
        snippet,
        lexer="bash",
        theme="monokai",
        line_numbers=True,
        word_wrap=True,
        code_width=124,
    )
    console.print(
        Panel(
            syntax,
            title="[bold cyan]ChinaEconOS lineage_compiler · 自动编译 Stata 17/18 复现脚本（reproduce_pipeline.do）[/bold cyan]",
            subtitle="[dim]零框架依赖直接运行 · Crosswalk 权重分摊 · 三阶企业合并 · 单位换算 · 量表反转 · mvdecode[/dim]",
            border_style="cyan",
            width=134,
        )
    )
    rich_html = console.export_html(inline_styles=True, theme=MONOKAI, code_format="<pre>{code}</pre>")
    match = re.search(r"<body[^>]*>(.*)</body>", rich_html, flags=re.DOTALL | re.IGNORECASE)
    fragment = match.group(1) if match else rich_html

    full_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; background: #0f172a; display: inline-block; }}
  .canvas {{
    padding: 24px;
    background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
    display: inline-block;
  }}
  .win {{
    background: #1e1f29;
    border: 1px solid #334155;
    border-radius: 12px;
    box-shadow: 0 22px 52px rgba(0,0,0,0.5);
    overflow: hidden;
  }}
  .bar {{
    display: flex; align-items: center; gap: 8px;
    padding: 10px 16px; background: #282a36; border-bottom: 1px solid #383a59;
    font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif; font-size: 13px; color: #e2e8f0;
  }}
  .dot {{ width: 11px; height: 11px; border-radius: 50%; display: inline-block; }}
  .r {{ background: #ff5f56; }} .y {{ background: #ffbd2e; }} .g {{ background: #27c93f; }}
  .title {{ margin-left: 8px; font-weight: 600; }}
  .body {{ padding: 14px 18px; }}
  .body pre {{
    margin: 0;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 13.5px; line-height: 1.46; white-space: pre;
  }}
</style>
</head>
<body>
  <div class="canvas" id="capture-root">
    <div class="win">
      <div class="bar">
        <span class="dot r"></span><span class="dot y"></span><span class="dot g"></span>
        <span class="title">ChinaEconOS — reproduce_pipeline.do (Stata 17/18 独立透明复现脚本)</span>
      </div>
      <div class="body">{fragment}</div>
    </div>
  </div>
</body>
</html>
"""
    output_png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_html = Path(tmp_dir) / "stata_preview.html"
        tmp_html.write_text(full_html, encoding="utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2.0)
            page.goto(tmp_html.as_uri(), wait_until="networkidle")
            page.locator("#capture-root").screenshot(path=str(output_png))
            browser.close()
    return output_png


def _img_to_data_uri(img_path: Path) -> str:
    """将本地 PNG 编码为 base64 Data URI 以便离线单页展示无跨域问题。"""
    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _build_slide_html(
    *,
    tag: str,
    title: str,
    subtitle: str,
    image_path: Path | None = None,
    bullets: list[tuple[str, str]] | None = None,
    footer_note: str = "ChinaEconOS v0.1.0 · 确定性优先 · 全链路可审计 · dropped_rows == 0",
    step_index: int = 0,
    total_steps: int = 7,
) -> str:
    """构建 1920×1080 统一电影感视觉风格的演示幻灯片 HTML。"""
    progress_pct = int(((step_index + 1) / total_steps) * 100)
    escaped_tag = html.escape(tag)
    escaped_title = html.escape(title)
    escaped_sub = html.escape(subtitle)
    escaped_footer = html.escape(footer_note)

    if image_path is not None:
        uri = _img_to_data_uri(image_path)
        main_content = f"""
        <div class="stage-img-wrap">
          <img class="stage-img" src="{uri}" alt="{escaped_title}" />
        </div>
        """
    else:
        cards_html = ""
        for head, desc in bullets or []:
            cards_html += f"""
            <div class="kpi-card">
              <div class="kpi-head">{html.escape(head)}</div>
              <div class="kpi-desc">{html.escape(desc)}</div>
            </div>
            """
        main_content = f'<div class="hero-grid">{cards_html}</div>'

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1920px; height: 1080px; overflow: hidden;
    background: radial-gradient(circle at 18% 15%, #162544 0%, #0b1120 55%, #070b14 100%);
    font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", sans-serif;
    color: #f8fafc;
  }}
  .frame {{
    width: 1920px; height: 1080px;
    display: flex; flex-direction: column; justify-content: space-between;
    padding: 44px 68px 34px 68px;
  }}
  .top-meta {{
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 14px;
  }}
  .badge {{
    display: inline-block; padding: 7px 18px; border-radius: 999px;
    background: rgba(56, 189, 248, 0.16); border: 1px solid rgba(56, 189, 248, 0.5);
    color: #38bdf8; font-size: 18px; font-weight: 700; letter-spacing: 0.6px;
  }}
  .progress-wrap {{ display: flex; align-items: center; gap: 14px; color: #94a3b8; font-size: 16px; }}
  .progress-bar {{ width: 220px; height: 8px; border-radius: 99px; background: rgba(148,163,184,0.2); overflow: hidden; }}
  .progress-fill {{ width: {progress_pct}%; height: 100%; background: linear-gradient(90deg, #38bdf8, #34d399); }}
  .header h1 {{
    font-size: 40px; font-weight: 800; letter-spacing: 0.4px;
    background: linear-gradient(90deg, #ffffff 0%, #bae6fd 100%);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    margin-bottom: 8px;
  }}
  .header p {{ font-size: 20px; color: #cbd5e1; line-height: 1.45; }}
  .stage-img-wrap {{
    flex: 1; display: flex; align-items: center; justify-content: center;
    margin: 22px 0; min-height: 0;
  }}
  .stage-img {{
    max-width: 100%; max-height: 780px; object-fit: contain;
    border-radius: 14px; border: 1px solid rgba(148, 163, 184, 0.25);
    box-shadow: 0 24px 64px rgba(0, 0, 0, 0.55);
    animation: fadeZoom 1.1s ease-out forwards;
  }}
  .hero-grid {{
    flex: 1; display: grid; grid-template-columns: repeat(2, 1fr); gap: 28px;
    align-content: center; margin: 28px 0;
  }}
  .kpi-card {{
    background: rgba(30, 41, 59, 0.72);
    border: 1px solid rgba(56, 189, 248, 0.30);
    border-radius: 18px; padding: 32px 36px;
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35);
    animation: fadeUp 0.9s ease-out forwards;
  }}
  .kpi-head {{ font-size: 26px; font-weight: 800; color: #38bdf8; margin-bottom: 12px; }}
  .kpi-desc {{ font-size: 19px; color: #e2e8f0; line-height: 1.6; }}
  .footer {{
    display: flex; justify-content: space-between; align-items: center;
    padding-top: 14px; border-top: 1px solid rgba(148,163,184,0.22);
    font-size: 16px; color: #94a3b8;
  }}
  .pill-ok {{
    color: #34d399; font-weight: 700;
    background: rgba(52, 211, 153, 0.12); border: 1px solid rgba(52, 211, 153, 0.35);
    padding: 4px 14px; border-radius: 999px;
  }}
  @keyframes fadeZoom {{
    from {{ opacity: 0.25; transform: scale(0.975); }}
    to {{ opacity: 1; transform: scale(1.0); }}
  }}
  @keyframes fadeUp {{
    from {{ opacity: 0.15; transform: translateY(18px); }}
    to {{ opacity: 1; transform: translateY(0); }}
  }}
</style>
</head>
<body>
  <div class="frame">
    <div>
      <div class="top-meta">
        <span class="badge">{escaped_tag}</span>
        <div class="progress-wrap">
          <span>Scene {step_index + 1} / {total_steps}</span>
          <div class="progress-bar"><div class="progress-fill"></div></div>
        </div>
      </div>
      <div class="header">
        <h1>{escaped_title}</h1>
        <p>{escaped_sub}</p>
      </div>
    </div>
    {main_content}
    <div class="footer">
      <span>{escaped_footer}</span>
      <span class="pill-ok">STRICT AUDIT · dropped_rows == 0</span>
    </div>
  </div>
</body>
</html>
"""


def _find_ffmpeg_binary() -> str | None:
    """优先查找系统 PATH 或 Playwright 缓存中的 ffmpeg 可执行文件。"""
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        pw_cache = Path(local_app) / "ms-playwright"
        if pw_cache.exists():
            candidates = sorted(pw_cache.rglob("ffmpeg*.exe"))
            if candidates:
                return str(candidates[0])
    return None


def record_demo_video(
    output_dir: Path = DEMO_DIR,
    audit_html: Path = SHOWCASE_OUTPUTS / "audit_report.html",
) -> Path:
    """录制 1920×1080、时长约 72–78 秒的端到端流畅演示视频。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    stata_png = SCREENSHOTS_DIR / "07_stata_do_preview.png"
    if not stata_png.exists():
        render_stata_do_preview()
    if not audit_html.exists():
        raise FileNotFoundError(f"未找到大案例 HTML 审计报告: {audit_html}")

    slides_spec: list[tuple[str, float]] = []
    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)

        # 0. 开场封面卡 (6.5s)
        cover_html = _build_slide_html(
            tag="ChinaEconOS v0.1.0 · End-to-End Empirical Data OS",
            title="中国实证研究「时空与实体数据操作系统」",
            subtitle="综合课题演示：《区域政策、企业绿色创新与家庭福利——多源脏数据全链路治理》",
            bullets=[
                ("内核一 · geo_lineage（时空血缘）", "70 条 1995–2025 真实区划变迁图谱 · 巢湖拆分权重守恒 · 同名县区消歧 · 行标准化空间权重"),
                ("内核二 · entity_resolver（企业消歧）", "USCC / 曾用名 / TF-IDF 三阶仲裁 · 总分公司绝对硬隔离 · 跨省同名惩罚 · 灰区人工复核闭环"),
                ("内核三 · survey_harmonizer（微观探针）", "原生解析 Stata .dta 变量/值标签 · 四大确定性异常探针精准捕获单位突变、量表反转与 -8/-9"),
                ("内核四 + AI 原生接入层（复现与 MCP）", "DuckDB 不可变血缘账本 · 编译独立 Stata .do / Python .py / 离线 HTML · FastMCP 8 工具 + Skills"),
            ],
            step_index=0,
            total_steps=7,
        )
        p0 = tmp_dir / "slide_00_cover.html"
        p0.write_text(cover_html, encoding="utf-8")
        slides_spec.append((p0.as_uri(), 6.5))

        # 1-4. 四张核心实测截图展播 (每张 8.5s)
        img_scenes = [
            (
                "Engine 1 · geo_lineage",
                "行政区划时序血缘图谱：安徽巢湖市一拆多权重守恒追踪",
                "支持撤县设区、更名、多合一合并、一拆多拆分与跨市划转，严守总权重 ∑w = 1.0 且不静默丢弃",
                SCREENSHOTS_DIR / "02_geo_trace_demo.png",
                8.5,
            ),
            (
                "Engine 2 · entity_resolver",
                "中文企业三阶实体消歧：总/分公司硬隔离与跨省同名惩罚",
                "自动命中曾用名（青岛海尔→海尔智家）与 USCC，安全拦截北京分行与跨省同名企业，灰区进入复核闭环",
                SCREENSHOTS_DIR / "03_entity_match_demo.png",
                8.5,
            ),
            (
                "Engine 3 · survey_harmonizer",
                "微观追踪调查跨期对齐与四大确定性异常探针告警",
                "自动识别 2018→2022 收入万元/元 10000x 突变、满意度量表反转与残余 -8/-9 缺失码，给出 YAML 修复建议",
                SCREENSHOTS_DIR / "04_survey_probes_demo.png",
                8.5,
            ),
            (
                "Phase 5 · AI-Native MCP + Skills + Workflows",
                "自研 FastMCP 8 工具服务器与经管领域 Agent Skills 生态",
                "严格防上下文爆炸（Top-K 摘要 + 磁盘落盘），支持 Antigravity 与 Claude Code 一键接入与 /audit-dataset 编排",
                SCREENSHOTS_DIR / "06_mcp_skills_overview.png",
                8.5,
            ),
        ]
        for idx, (tag, title, sub, img_p, dur) in enumerate(img_scenes, start=1):
            slide_p = tmp_dir / f"slide_0{idx}.html"
            slide_p.write_text(
                _build_slide_html(
                    tag=tag,
                    title=title,
                    subtitle=sub,
                    image_path=img_p,
                    step_index=idx,
                    total_steps=7,
                ),
                encoding="utf-8",
            )
            slides_spec.append((slide_p.as_uri(), dur))

        # 5. Stata .do 透明编译脚本预览页 (8.5s)
        p5 = tmp_dir / "slide_05_stata.html"
        p5.write_text(
            _build_slide_html(
                tag="Engine 4 · lineage_compiler (Stata 17/18)",
                title="一键编译脱离框架可独立运行的 Stata .do 透明复现脚本",
                subtitle="自动生成 Crosswalk merge 权重分摊、企业三阶核验、单位换算 (*10000)、量表反转与 mvdecode 清洗脚本",
                image_path=stata_png,
                step_index=5,
                total_steps=7,
            ),
            encoding="utf-8",
        )

        # 6. 总结封底卡 (7.0s)
        outro_html = _build_slide_html(
            tag="Verification & Open-Source Delivery",
            title="全链路可复现 · 零静默丢弃 · AI 原生经管数据基础设施",
            subtitle="独立 Python/Stata 复现脚本 100% 验证通过 · 顶刊投稿级离线 HTML 审计报告即开即审",
            bullets=[
                ("自动化测试 100% 全绿", "覆盖四大核心引擎、FastMCP 8 工具、Skills/Workflows 与 subprocess 脱离框架独立复现校验"),
                ("严格审计不变量", "全链路输入/输出与脚本均附 64 位 SHA-256 指纹，全流程 dropped_rows 恒等于 0"),
                ("双生态零门槛复用", "支持命令行 chinaecon CLI、FastMCP 本地 stdio 工具服务与 Antigravity / Claude Code 接入"),
                ("开源仓库与文档", "GitHub: github.com/yuanzhengC/ChinaEconOS · 含完整数据种子库、实证大案例与复现包"),
            ],
            step_index=6,
            total_steps=7,
        )
        p6 = tmp_dir / "slide_06_outro.html"
        p6.write_text(outro_html, encoding="utf-8")

        video_tmp_dir = tmp_dir / "pw_video"
        video_tmp_dir.mkdir(parents=True, exist_ok=True)

        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1920, "height": 1080},
                record_video_dir=str(video_tmp_dir),
                record_video_size={"width": 1920, "height": 1080},
            )
            page = context.new_page()

            # 1) 播放开场封面 + 4 张核心实测成果页 (6.5 + 8.5*4 = 40.5s)
            for uri, duration_s in slides_spec:
                page.goto(uri, wait_until="networkidle")
                page.wait_for_timeout(int(duration_s * 1000))

            # 2) 进入实时交互式 audit_report.html 并平滑滚动展示 SVG DAG、柱状图与 SHA-256 清单 (~19s)
            page.goto(audit_html.as_uri(), wait_until="networkidle")
            page.wait_for_timeout(2000)
            total_height = int(page.evaluate("document.documentElement.scrollHeight"))
            viewport_h = 1080
            max_scroll = max(total_height - viewport_h, 0)
            scroll_steps = 150
            step_delay_ms = 105  # 150 * 105ms ≈ 15.75s 平滑滚动
            for i in range(1, scroll_steps + 1):
                # 采用平滑缓动曲线（ease-in-out），在顶部 DAG 与底部 SHA-256 区域更舒缓
                t = i / scroll_steps
                eased = t * t * (3.0 - 2.0 * t)
                y = int(max_scroll * eased)
                page.evaluate(f"window.scrollTo(0, {y})")
                page.wait_for_timeout(step_delay_ms)
            page.wait_for_timeout(1800)

            # 3) 展示自动编译的 Stata .do 核心脚本 (8.5s)
            page.goto(p5.as_uri(), wait_until="networkidle")
            page.wait_for_timeout(8500)

            # 4) 展示总结封底卡 (7.0s)
            page.goto(p6.as_uri(), wait_until="networkidle")
            page.wait_for_timeout(7000)

            raw_video_path = Path(page.video.path()) if page.video is not None else None
            context.close()
            browser.close()

        if raw_video_path is None or not raw_video_path.exists():
            raise RuntimeError("Playwright 未生成录屏视频文件。")

        webm_out = output_dir / "ChinaEconOS_demo.webm"
        mp4_out = output_dir / "ChinaEconOS_demo.mp4"
        shutil.copy2(raw_video_path, webm_out)

    ffmpeg_bin = _find_ffmpeg_binary()
    if ffmpeg_bin:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(webm_out),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "20",
            "-preset",
            "medium",
            "-movflags",
            "+faststart",
            str(mp4_out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and mp4_out.exists() and mp4_out.stat().st_size > 50_000:
            webm_out.unlink(missing_ok=True)
            return mp4_out

    return webm_out


@app.command()
def main(
    only_stata_png: bool = typer.Option(False, "--only-stata-png", help="仅重新生成 07_stata_do_preview.png"),
) -> None:
    """生成 Stata 语法高亮截图并录制 1080p 流畅端到端演示视频。"""
    png_path = render_stata_do_preview()
    typer.echo(f"[OK] Stata 高清预览图已生成: {png_path} ({png_path.stat().st_size:,} bytes)")
    if only_stata_png:
        return

    video_path = record_demo_video()
    typer.echo(f"[OK] 1080p 端到端演示视频已生成: {video_path} ({video_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    app()
