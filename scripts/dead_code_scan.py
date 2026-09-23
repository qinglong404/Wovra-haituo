"""死代码扫描：定义后全仓无引用（或近零引用）的函数/方法候选。
用法：.venv/bin/python scripts/dead_code_scan.py
输出每行：文件 行号 名字 in-file=本文件出现次数 global=全仓出现次数（含自身）。
低 global 值是"疑似死代码"候选，需再 grep 排除惯例引用（__init__ 再导出、HTTP handler、CLI 入口）。
脚本输出只打结论，不 dump 原始记录。
"""
import sys
import ast, pathlib, re

ROOT = pathlib.Path("src/wovra")
ALL_SRC = list((ROOT).rglob("*.py"))

def scan(path):
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    defs = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs[node.name] = node.lineno
        elif isinstance(node, ast.ClassDef):
            for n in node.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    defs[f"{node.name}.{n.name}"] = n.lineno
    out = []
    for name, lineno in defs.items():
        if name.startswith("__") and name.endswith("__"):
            continue
        base = name.split(".")[-1]
        cnt = len(re.findall(r"\b" + re.escape(base) + r"\b", src))
        if cnt <= 1:   # 本文件内仅定义处一处出现
            out.append((name, lineno, cnt))
    return out

for p in sorted(ALL_SRC):
    try:
        found = scan(p)
    except SyntaxError:
        continue
    for name, lineno, cnt in found:
        # 全局（跨所有 py）出现次数
        g = 0
        for q in ALL_SRC:
            g += len(re.findall(r"\b" + re.escape(name.split(".")[-1]) + r"\b", q.read_text(encoding="utf-8")))
        print(f"{str(p.relative_to(ROOT)):42s} {str(lineno):5s} {name:44s} in-file={cnt} global={g}")
