"""worklog 目录索引：把 docs/worklog-20260911.md 的「## §N 标题」列成带行号的目录。

用法：
    uv run --no-sync python scripts/worklog_index.py                # 全部
    uv run --no-sync python scripts/worklog_index.py --latest 20    # 最近 20 节
    uv run --no-sync python scripts/worklog_index.py --pattern 缓存  # 标题含"缓存"
输出 ≤20 行结论 + 每节一行（行号 | §N | 标题）。零 LLM、只读、常驻。
"""
import sys
import argparse
import pathlib
import re

WORKLOG = pathlib.Path("docs/worklog-20260911.md")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--latest", type=int, default=0, help="只看最近 N 节")
    ap.add_argument("--pattern", default="", help="标题含该子串才显示")
    args = ap.parse_args()

    if not WORKLOG.exists():
        print(f"找不到 {WORKLOG}（请在项目根运行）")
        return 1

    lines = WORKLOG.read_text(encoding="utf-8").splitlines()
    hits = []
    for i, line in enumerate(lines, 1):
        m = re.match(r"^## §(\d+)", line)
        if m:
            title = line.split(" ", 1)[1] if " " in line else ""
            hits.append((i, int(m.group(1)), title))

    if args.pattern:
        hits = [h for h in hits if args.pattern in h[2]]
    if args.latest:
        hits = hits[-args.latest:]

    for lineno, num, title in hits:
        print(f"{lineno:>6} | §{num} | {title}")
    print(f"—— 共 {len(hits)} 节（worklog 共 {len(lines)} 行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
