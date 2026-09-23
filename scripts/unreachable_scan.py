"""不可达代码扫描（常驻仪器，零 LLM、只读）。

为什么有它（2026-09-22）：对照组分两批删除后，`_publish_product_early` 里留下
一段 `continue` 之后的旧两级替换路径——40 行永远不执行的代码，还带着 `split_state`
与"提前落实"留痕。这类"删了调用点、留下函数体/尾块"的残骸靠眼睛看总会漏，写一次
扫描就永远不漏。

用法：

    uv run --no-sync python scripts/unreachable_scan.py            # 扫 src/
    uv run --no-sync python scripts/unreachable_scan.py src tests  # 指定根

判据：同一语句块里，`continue` / `break` / `return` / `raise` 之后还有语句。
"""

from __future__ import annotations

import ast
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

from pathlib import Path

TERMINATORS = (ast.Continue, ast.Break, ast.Return, ast.Raise)
BLOCKS = ("body", "orelse", "finalbody")


def scan_file(path: Path) -> list[tuple[int, int, str]]:
    """[(不可达句行号, 终止句行号, 终止句类型)]。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        for field in BLOCKS:
            block = getattr(node, field, None)
            if not isinstance(block, list):
                continue
            for i, st in enumerate(block):
                if isinstance(st, TERMINATORS) and i < len(block) - 1:
                    out.append((block[i + 1].lineno, st.lineno, type(st).__name__))
    return out


def main() -> int:
    roots = [Path(a) for a in sys.argv[1:]] or [Path("src")]
    total = 0
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            for line, term_line, kind in scan_file(path):
                total += 1
                print(f"{path}:{line} 不可达（第 {term_line} 行 {kind} 之后还有语句）")
    print(f"不可达语句 {total} 处")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
