"""悬空引用扫描（常驻仪器，零 LLM、只读）。

为什么有它（2026-09-22）：删死代码时删掉一个方法，**调用点可能留在别处**，
而这类漏网 pyflakes 看不见（`self._foo()` 是属性访问，不是名字）、测试也不一定碰得到
（`self._foo(rounds)` 挂在 `x or self._foo(...)` 的短路右边，偏偏那条路测试没走）。
实测两次：`_assemble_view_messages`（`serve.py` 两处）、`_org_fallback_base`
（`maintenance.py` 一处，删了定义、调用点还在，靠别的会话发现）。

用法：

    uv run --no-sync python scripts/dangling_ref_scan.py            # 扫 src/
    uv run --no-sync python scripts/dangling_ref_scan.py src tests  # 指定根

判据：`self.NAME` / `cls.NAME` 用到的 NAME，全仓既没有 `def NAME`，
也没有任何 `self.NAME = …` / 类属性赋值——那就是悬空的（写错名字或删过头）。
排除 `__dunder__`；**带外部基类的类整个跳过**（stdlib 基类带来的属性本仓看不见，
如 `http.server.BaseHTTPRequestHandler` 的 `wfile`/`send_header`，判不了就别报）。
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


def _known_names(trees: list[ast.AST]) -> set[str]:
    """全仓"存在过"的属性名：方法定义 ＋ 类体上的注解字段 ＋ 类/实例属性赋值。"""
    known: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                known.add(node.name)
            elif isinstance(node, ast.AnnAssign):
                # 类体上的 `name: T`（dataclass 字段）也算存在过
                if isinstance(node.target, ast.Name):
                    known.add(node.target.id)
                elif (isinstance(node.target, ast.Attribute)
                        and isinstance(node.target.value, ast.Name)
                        and node.target.value.id in ("self", "cls")):
                    known.add(node.target.attr)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        known.add(tgt.id)          # 类属性（可经 self.NAME 读到）
                    elif (isinstance(tgt, ast.Attribute)
                            and isinstance(tgt.value, ast.Name)
                            and tgt.value.id in ("self", "cls")):
                        known.add(tgt.attr)
    return known


def _base_names(node: ast.ClassDef) -> set[str]:
    out: set[str] = set()
    for base in node.bases:
        target = base
        while isinstance(target, ast.Subscript):     # Generic[T] / X[Y]
            target = target.value
        if isinstance(target, ast.Name):
            out.add(target.id)
        elif isinstance(target, ast.Attribute):
            out.add(target.attr)
    return out


def _skipped_ranges(trees: list[ast.AST]) -> list[tuple[int, int]]:
    """带**外部基类**的类的行区间（那些类的属性面本仓看不见，一律不判）。"""
    repo_classes = {
        node.name
        for tree in trees for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
    }
    spans: list[tuple[int, int]] = []
    for tree in trees:
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if _base_names(node) - repo_classes - {"object"}:
                spans.append((node.lineno, node.end_lineno or node.lineno))
    return spans


def scan(paths: list[Path]) -> tuple[list[str], int]:
    files = [p for root in paths for p in sorted(root.rglob("*.py"))]
    trees = []
    for path in files:
        trees.append((path, ast.parse(path.read_text(encoding="utf-8"))))
    all_trees = [t for _, t in trees]
    known = _known_names(all_trees)
    skipped = _skipped_ranges(all_trees)

    def _in_skipped(line: int) -> bool:
        return any(a <= line <= b for a, b in skipped)

    findings: list[str] = []
    for path, tree in trees:
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name)
                    and node.value.id in ("self", "cls")):
                name = node.attr
                if name.startswith("__") or name in known:
                    continue
                if _in_skipped(node.lineno):
                    continue
                findings.append(f"{path}:{node.lineno} self.{name}")
    return findings, len(files)


def main() -> int:
    roots = [Path(a) for a in sys.argv[1:]] or [Path("src")]
    findings, scanned = scan(roots)
    for line in findings:
        print(f"悬空引用：{line}")
    print(f"扫描 {scanned} 个文件，悬空引用 {len(findings)} 处")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
