#!/usr/bin/env python3
"""ChinaEconOS 自动化截图与演示录屏工具。

支持两大子命令：
1. ``capture-cli``：执行指定 ``chinaecon`` CLI 命令，使用 ``rich`` 捕获彩色终端输出，
   并通过 Playwright 无头 Chromium 渲染为高清 PNG 截图保存至 ``docs/screenshots/``。
2. ``capture-html``：使用 Playwright 打开本地 HTML 文件，支持截取全页高清 PNG 截图，
   以及录制平滑滚动演示视频（``.webm`` 或在安装 ``ffmpeg`` 时自动转码为 ``.mp4``）。
"""

from __future__ import annotations

import html
import io
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import typer
from playwright.sync_api import sync_playwright
from rich.console import Console
from rich.terminal_theme import MONOKAI
from rich.text import Text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCREENSHOTS_DIR = PROJECT_ROOT / "docs" / "screenshots"

app = typer.Typer(
    name="capture-artifact",
    help="ChinaEconOS 自动化 CLI 截图与 HTML 页面截图/录屏工具。",
    rich_markup_mode="rich",
    no_args_is_help=True,
    add_completion=False,
)
cli_console = Console()


def _build_chinaecon_subprocess_args(args: list[str]) -> list[str]:
    """为 ``chinaecon`` 命令构造支持 Windows 管道真彩色 ANSI 输出的子进程参数。

    在 Windows 无 PTY 管道中，Rich 默认回退到 ``legacy_windows`` 模式并丢失 ANSI 转义色。
    通过轻量 Python 启动器在子进程中启用虚拟终端真彩色特性后再调度 ``chinaecon_os.cli:app``，
    可在跨平台（Windows/Linux/macOS）环境下稳定捕获完整 24-bit Rich 彩色输出与圆角边框。
    """
    cli_args = args[1:]
    launcher = (
        "import sys; "
        "import rich._windows as _rw; "
        "import rich.console as _rc; "
        "_feat = _rw.WindowsConsoleFeatures(vt=True, truecolor=True); "
        "_rw.get_windows_console_features = lambda: _feat; "
        "_rc.detect_legacy_windows = lambda: False; "
        "from chinaecon_os.cli import app; "
        "sys.argv = ['chinaecon', *sys.argv[1:]]; "
        "app(prog_name='chinaecon')"
    )
    return [sys.executable, "-c", launcher, *cli_args]


def _resolve_cli_command(command: str) -> list[str]:
    """解析 CLI 命令字符串，并将 ``chinaecon`` 优先绑定到当前虚拟环境真彩色启动器。"""
    args = shlex.split(command, posix=(os.name != "nt"))
    if not args:
        raise typer.BadParameter("command 不能为空。")

    if args[0] == "chinaecon":
        return _build_chinaecon_subprocess_args(args)

    return args


def _build_terminal_html(
    rich_html_fragment: str,
    title: str,
    width_ch: int,
) -> str:
    """将 Rich 导出的彩色 HTML 片段包装为带终端边框且兼容中文字体的高清页面。"""
    escaped_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>{escaped_title}</title>
  <style>
    * {{
      box-sizing: border-box;
    }}
    html, body {{
      margin: 0;
      padding: 0;
      background: #0f172a;
      display: inline-block;
    }}
    .canvas {{
      padding: 24px;
      background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
      display: inline-block;
    }}
    .terminal-window {{
      background: #1e1f29;
      border: 1px solid #334155;
      border-radius: 12px;
      box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
      overflow: hidden;
      min-width: {max(width_ch, 72)}ch;
    }}
    .titlebar {{
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 10px 16px;
      background: #282a36;
      border-bottom: 1px solid #383a59;
      font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", sans-serif;
      font-size: 13px;
      color: #cbd5e1;
    }}
    .dot {{
      width: 12px;
      height: 12px;
      border-radius: 50%;
      display: inline-block;
    }}
    .dot-red {{ background: #ff5f56; }}
    .dot-yellow {{ background: #ffbd2e; }}
    .dot-green {{ background: #27c93f; }}
    .title-text {{
      margin-left: 8px;
      font-weight: 600;
      letter-spacing: 0.2px;
    }}
    .terminal-body {{
      padding: 18px 22px;
      background: #1e1f29;
      color: #f8f8f2;
    }}
    .terminal-body pre {{
      margin: 0;
      font-family: "Cascadia Mono", "Consolas", "SimSun", "NSimSun", "PingFang SC",
                   "Noto Sans Mono CJK SC", "Microsoft YaHei UI", monospace;
      font-size: 14px;
      line-height: 1.5;
      white-space: pre;
      font-variant-ligatures: none;
    }}
  </style>
</head>
<body>
  <div class="canvas" id="capture-root">
    <div class="terminal-window">
      <div class="titlebar">
        <span class="dot dot-red"></span>
        <span class="dot dot-yellow"></span>
        <span class="dot dot-green"></span>
        <span class="title-text">{escaped_title}</span>
      </div>
      <div class="terminal-body">
        {rich_html_fragment}
      </div>
    </div>
  </div>
</body>
</html>
"""


def _ensure_parent_dir(path: Path) -> Path:
    """确保输出路径的父目录已创建。"""
    resolved = path.expanduser().resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


@app.command("capture-cli")
def capture_cli(
    command: str = typer.Argument(
        ...,
        help="要执行的 CLI 命令字符串，例如 'chinaecon --help' 或 'chinaecon info'。",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="输出 PNG 文件路径，默认保存至 docs/screenshots/ 下。",
    ),
    title: str | None = typer.Option(
        None,
        "--title",
        "-t",
        help="终端窗口标题，默认显示所执行命令。",
    ),
    width: int = typer.Option(
        104,
        "--width",
        "-w",
        min=60,
        max=200,
        help="虚拟终端列宽（字符数）。",
    ),
    scale: float = typer.Option(
        2.0,
        "--scale",
        min=1.0,
        max=4.0,
        help="渲染缩放倍率（2.0 为 Retina 高清输出）。",
    ),
    show_prompt: bool = typer.Option(
        True,
        "--show-prompt/--no-prompt",
        help="是否在截图顶部显示执行的命令行提示符。",
    ),
    save_svg: bool = typer.Option(
        False,
        "--save-svg",
        help="是否同时额外导出同名 Rich SVG 矢量文件。",
    ),
) -> None:
    """运行指定的 CLI 命令，利用 Rich 捕获彩色终端输出并渲染保存为高清 PNG 截图。"""
    if output is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output = DEFAULT_SCREENSHOTS_DIR / f"cli_{timestamp}.png"
    output_path = _ensure_parent_dir(output)

    resolved_args = _resolve_cli_command(command)
    env = os.environ.copy()
    env.update(
        {
            "FORCE_COLOR": "1",
            "PY_COLORS": "1",
            "CLICOLOR_FORCE": "1",
            "RICH_FORCE_TERMINAL": "1",
            "COLORTERM": "truecolor",
            "TERM": "xterm-256color",
            "COLUMNS": str(width),
            "TERMINAL_WIDTH": str(width),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )

    completed = subprocess.run(
        resolved_args,
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    combined_output = completed.stdout or ""
    if completed.stderr:
        if combined_output and not combined_output.endswith("\n"):
            combined_output += "\n"
        combined_output += completed.stderr

    # 使用 Rich Console(record=True) 捕获并保留全部 ANSI 彩色样式与表格排版
    record_console = Console(
        record=True,
        width=width,
        force_terminal=True,
        legacy_windows=False,
        color_system="truecolor",
        file=io.StringIO(),
    )
    if show_prompt:
        record_console.print(
            f"[bold green]$[/bold green] [bold white]{command}[/bold white]\n",
            soft_wrap=True,
        )

    if combined_output.strip():
        record_console.print(
            Text.from_ansi(combined_output.rstrip("\n")),
            soft_wrap=True,
        )
    else:
        record_console.print("[dim](命令执行完成，无标准输出)[/dim]")

    window_title = title or f"ChinaEconOS Terminal — {command}"
    rich_html_fragment = record_console.export_html(
        theme=MONOKAI,
        inline_styles=True,
        code_format="<pre>{code}</pre>",
    )

    if save_svg:
        svg_path = output_path.with_suffix(".svg")
        svg_content = record_console.export_svg(title=window_title, theme=MONOKAI)
        svg_path.write_text(svg_content, encoding="utf-8")

    full_html = _build_terminal_html(
        rich_html_fragment=rich_html_fragment,
        title=window_title,
        width_ch=width,
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                viewport={"width": max(1280, width * 12), "height": 900},
                device_scale_factor=scale,
            )
            page = context.new_page()
            page.set_content(full_html, wait_until="load")
            page.locator("#capture-root").screenshot(path=str(output_path), type="png")
            context.close()
        finally:
            browser.close()

    if completed.returncode != 0:
        cli_console.print(
            f"[yellow]警告：命令退出码为 {completed.returncode}，仍已保存截图至 {output_path}[/yellow]"
        )
    else:
        cli_console.print(f"[bold green]已生成 CLI 高清截图:[/bold green] {output_path}")


@app.command("capture-html")
def capture_html(
    html_file: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="待打开的本地 HTML 文件路径。",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="输出 PNG 截图路径，默认保存至 docs/screenshots/<html名>.png。",
    ),
    video: Path | None = typer.Option(
        None,
        "--video",
        "--record-video",
        help="可选：录制平滑滚动演示视频路径（支持 .webm；若安装 ffmpeg 亦支持自动转码 .mp4）。",
    ),
    viewport_width: int = typer.Option(1440, "--viewport-width", min=640, max=3840, help="视口宽度（像素）。"),
    viewport_height: int = typer.Option(900, "--viewport-height", min=480, max=2160, help="视口高度（像素）。"),
    scale: float = typer.Option(2.0, "--scale", min=1.0, max=4.0, help="截图缩放倍率。"),
    full_page: bool = typer.Option(True, "--full-page/--viewport-only", help="是否截取完整长页 PNG。"),
    wait_ms: int = typer.Option(800, "--wait-ms", min=0, max=30000, help="页面加载后额外等待毫秒数。"),
    scroll_step: int = typer.Option(260, "--scroll-step", min=40, max=1200, help="录屏每次平滑滚动步长（像素）。"),
    scroll_delay_ms: int = typer.Option(280, "--scroll-delay-ms", min=50, max=3000, help="录屏滚动步间停顿（毫秒）。"),
) -> None:
    """使用 Playwright 打开本地 HTML 文件，截取高清全页 PNG 并可选录制平滑滚动演示视频。"""
    resolved_html = html_file.expanduser().resolve()
    file_uri = resolved_html.as_uri()

    if output is None:
        output = DEFAULT_SCREENSHOTS_DIR / f"{resolved_html.stem}.png"
    output_path = _ensure_parent_dir(output)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            # 1. 截取高清静态 PNG 截图
            shot_context = browser.new_context(
                viewport={"width": viewport_width, "height": viewport_height},
                device_scale_factor=scale,
            )
            shot_page = shot_context.new_page()
            shot_page.goto(file_uri, wait_until="networkidle")
            if wait_ms > 0:
                shot_page.wait_for_timeout(wait_ms)
            shot_page.screenshot(path=str(output_path), full_page=full_page, type="png")
            shot_context.close()
            cli_console.print(f"[bold green]已生成 HTML 高清截图:[/bold green] {output_path}")

            # 2. 若指定了视频路径，执行平滑滚动录屏
            if video is not None:
                video_target = _ensure_parent_dir(video)
                with tempfile.TemporaryDirectory(prefix="chinaecon_video_") as tmp_dir:
                    vid_context = browser.new_context(
                        viewport={"width": viewport_width, "height": viewport_height},
                        record_video_dir=tmp_dir,
                        record_video_size={"width": viewport_width, "height": viewport_height},
                    )
                    vid_page = vid_context.new_page()
                    vid_page.goto(file_uri, wait_until="networkidle")
                    vid_page.wait_for_timeout(max(wait_ms, 500))

                    total_height: int = int(
                        vid_page.evaluate(
                            "() => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)"
                        )
                    )
                    current_y = 0
                    while current_y + viewport_height < total_height:
                        current_y = min(current_y + scroll_step, max(total_height - viewport_height, 0))
                        vid_page.evaluate(
                            "(y) => window.scrollTo({ top: y, behavior: 'smooth' })",
                            current_y,
                        )
                        vid_page.wait_for_timeout(scroll_delay_ms)

                    vid_page.wait_for_timeout(600)
                    recorded_video = vid_page.video
                    vid_context.close()

                    if recorded_video is None:
                        raise RuntimeError("Playwright 未能生成录制视频句柄。")
                    raw_webm_path = Path(recorded_video.path())

                    if video_target.suffix.lower() == ".mp4":
                        ffmpeg_bin = shutil.which("ffmpeg")
                        if ffmpeg_bin:
                            subprocess.run(
                                [
                                    ffmpeg_bin,
                                    "-y",
                                    "-i",
                                    str(raw_webm_path),
                                    "-c:v",
                                    "libx264",
                                    "-pix_fmt",
                                    "yuv420p",
                                    "-movflags",
                                    "+faststart",
                                    str(video_target),
                                ],
                                check=True,
                                capture_output=True,
                            )
                            cli_console.print(
                                f"[bold green]已生成 HTML 平滑滚动 MP4 视频:[/bold green] {video_target}"
                            )
                        else:
                            fallback_webm = video_target.with_suffix(".webm")
                            shutil.copy2(raw_webm_path, fallback_webm)
                            cli_console.print(
                                f"[yellow]未检测到 ffmpeg，已将录制视频保存为 WebM 格式: {fallback_webm}[/yellow]"
                            )
                    else:
                        shutil.copy2(raw_webm_path, video_target)
                        cli_console.print(
                            f"[bold green]已生成 HTML 平滑滚动 WebM 视频:[/bold green] {video_target}"
                        )
        finally:
            browser.close()


if __name__ == "__main__":
    app()
