"""工具链自检（常驻仪器，零 LLM、只读，≤20 行结论）。

用户问"你的能力/工具能不能用"时一键跑它：环境侧自动读数（Python、wovra
import、git 状态、测试收集、worklog/脚本体量、检索与 web 通道），工具侧
（read_file/edit_file/screenshot/后台任务等需 agent 侧动作的）由 agent 对照
输出清单逐项实测后合并进汇报。

用法：
    uv run --no-sync python scripts/selfcheck.py
    uv run --no-sync python scripts/selfcheck.py --web   # 追加 web 通道探测

2026-09-21 立（P1a）：此前一次自检要手搓 20 步（写探针文件→改→移→删→恢复
→后台任务→截图→历史检索），固化成一条命令；探针文件 `selfcheck_probe.txt`
也不再需要。
"""
import argparse
import pathlib
import re
import subprocess
import sys

def _force_utf8_stdout() -> None:
    """把 stdout/stderr 钉成 UTF-8：Windows 默认控制台是 GBK，遇到非 GBK 字符会
    在**打印中途**抛 UnicodeEncodeError（前几行正常、后面整段丢失，实测仪器就是
    这么"崩在最后一行"的）。只影响本进程。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # 被重定向成非 TextIOWrapper 时跳过
            pass


_force_utf8_stdout()


ROOT = pathlib.Path(__file__).resolve().parent.parent


def sh(cmd: str, timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=ROOT, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, f"(超时 {timeout}s)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--web", action="store_true", help="追加 web 通道探测")
    args = ap.parse_args()

    print("== 环境侧自动读数 ==")
    rc, out = sh("uv run --no-sync python -c \"import sys; import wovra; "
                 "print(sys.version.split()[0])\"")
    print(f"[python/wovra] rc={rc} {out.strip().splitlines()[-1] if rc == 0 else out.strip()}")

    rc, out = sh("git status --short | wc -l")
    dirty = out.strip()
    print(f"[git] 未提交改动 {dirty} 个文件" + ("" if dirty == "0" else " ⚠️"))

    rc, out = sh("uv run --no-sync python -m pytest -q --collect-only 2>&1 | tail -1")
    print(f"[pytest] {out.strip()}")

    wl = ROOT / "docs/worklog-20260911.md"
    if wl.exists():
        text = wl.read_text(encoding="utf-8")
        secs = len(re.findall(r"^## §\d+", text, re.M))
        print(f"[worklog] {len(text.splitlines())} 行 / {secs} 节")

    scripts = sorted(ROOT.glob("scripts/*.py"))
    print(f"[scripts] {len(scripts)} 个仪器脚本")
    tools = sorted(p.name for p in (ROOT / "src" / "wovra" / "tools").glob("*.py")) if (ROOT / "src" / "wovra" / "tools").exists() else []
    if tools:
        print(f"[tools] {len(tools)} 个工具模块: {', '.join(tools)}")

    rc, out = sh("curl -s -m 3 -o /dev/null -w '%{http_code}' https://example.com 2>&1")
    print(f"[外网] example.com HTTP {out.strip()}" if rc == 0 else "[外网] 不通（离线环境正常）")

    if args.web:
        print("== web 通道探测 ==")
        rc, out = sh("uv run --no-sync python scripts/probe_search_backends.py 2>&1 | head -8")
        print(out.strip() or f"rc={rc}")

    print("== 工具侧清单（agent 实测后汇报） ==")
    for item in ["read_file/search_files/glob_files", "write/edit/replace/move/restore",
                 "run_command + 后台任务", "page_text/screenshot/view_image",
                 "web_search/web_fetch", "todo/expand_history/get_current_time"]:
        print(f"  - {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
