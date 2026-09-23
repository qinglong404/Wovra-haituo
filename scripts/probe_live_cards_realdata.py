"""把一个**真实轮**的全部事件按直播顺序喂进 webui 的渲染函数，数工具卡。

为什么需要：核对仪的场景用手造事件（3 个），而用户报的现象是"跑到一半、**跨了好几步**
之后工具块才不见"——只有把一整轮（几十步）逐事件喂进去，才能看到累积效应：
直播完成区每重建一次就把**自己刚画的卡**当"官方画过的"滤掉一批。

用法：
    uv run --no-sync python scripts/probe_live_cards_realdata.py [task_id] [轮号]

判据：逐事件数工具卡，**只增不减**；末尾应等于该轮 tool_call 事件里的调用总数。
顺带把同一个渲染结果落成 `output/_live_preview.html`（真样式 + 真直播 DOM），
供浏览器截图肉眼核对"思考/卡是否交替"。
输出只有结论行（不 dump 事件）。
"""
from __future__ import annotations

import json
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


REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))

import webui_render_check as W  # noqa: E402


def _pick_round(task_id: str | None, seq: int | None) -> tuple[str, dict, list[dict]]:
    tasks = REPO / "tasks"
    cands = sorted((p for p in tasks.glob("*/task.json")),
                   key=lambda p: p.stat().st_mtime)
    if not cands:
        raise SystemExit("tasks/ 下没有会话")
    path = (tasks / task_id / "task.json") if task_id else cands[-1]
    data = json.loads(path.read_text(encoding="utf-8"))
    rounds = data.get("rounds") or []
    if seq is not None:
        rounds = [r for r in rounds if int(r.get("seq") or 0) == seq]
    if not rounds:
        raise SystemExit("没有可用的轮")
    # 取工具调用最多的那一轮（直播里卡最多、最能暴露累积缺陷）
    best = max(rounds, key=lambda r: sum(
        1 for e in (r.get("events") or [])
        if (e.get("message") or {}).get("tool_calls")
    ))
    return path.parent.name, best, list(best.get("events") or [])


def _live_events(events: list[dict]) -> list[dict]:
    """落盘事件 → 直播副本（与 `Agent._live_event` 同形状）。"""
    out = []
    for e in events:
        m = e.get("message") or {}
        content = str(m.get("content") or "")
        if len(content) > 8000:                      # 同 `Agent._live_event` 的截断
            content = content[:8000] + "…（截断）"
        out.append({
            "id": e.get("id"), "type": e.get("type"), "agent": "Main",
            "time": e.get("timestamp", ""), "thinking": e.get("thinking", ""),
            "status": "", "role": m.get("role"), "content": content,
            "tool_calls": m.get("tool_calls"),
            "tool_call_id": m.get("tool_call_id"),
        })
    return out


def _helpers() -> str:
    """从核对仪里取直播场景的**夹具函数**（resetLive/mountRound/ev/…）。

    直接用同一份定义，不在本脚本里另抄一套——抄一份就会与仪器分叉（"同一个
    测量两处实现"正是这类缺陷的来源）。锚点两端都是 `webui_render_check.py`
    里的注释/字符串，改了那里这里会立刻报错，不会静默测空气。
    """
    src = W.SCENARIOS
    start = src.index("// 场景 F/G：直播区")
    end = src.index("console.log('场景 F")
    return src[start:end]


def build_js(task_id: str, seq: int, events: list[dict]) -> str:
    html = (REPO / "webui/index.html").read_text(encoding="utf-8")
    blocks = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
    prefix = W.PREFIX.replace("__STATIC_IDS__",
                             json.dumps(W._static_ids(html), ensure_ascii=False))
    probe = """
const EVENTS = __EVENTS__;
resetLive();
LIVE.seq = __SEQ__;
const ROW = mountRound(DOM.content, __SEQ__, false, 'Main');
META.round_list = [{seq:__SEQ__, active_view:'Main', events:0, steps_used:1}];
META.status = 'in_progress';
const boxOf = () => ROW.gbox.querySelector('.livebox');
const cardsOf = () => { const b = boxOf(); return b ? b.querySelectorAll('.tcard').length : 0 };
const thinksOf = () => { const b = boxOf(); return b ? b.querySelectorAll('.think-box').length : 0 };
const want = EVENTS.reduce((n, e) => n + ((e.tool_calls || []).length), 0);
const wantThink = EVENTS.filter(e => String(e.thinking || '').trim()).length;
const trace = [];
let dropped = 0, prev = 0, at = -1;
for (const e of EVENTS) {
  applyChunk({k:'event', e});
  renderLive();
  const now = cardsOf();
  if (now < prev) { dropped++; if (at < 0) at = EVENTS.indexOf(e); trace.push(prev + '→' + now) }
  prev = now;
}
console.log('轮 R' + __SEQ__ + '：' + EVENTS.length + ' 个事件，tool_call 里共 ' + want + ' 个调用');
console.log('逐事件工具卡：末值 ' + cardsOf() + ' / 应 ' + want
            + '；中途"变少" ' + dropped + ' 次'
            + (trace.length ? '（如 ' + trace.slice(0, 4).join(' ') + '）' : ''));
console.log('思考块 ' + thinksOf() + ' / 应 ' + wantThink);
// 触发点复现：**从别的页面切回来**（缓存补齐 → 覆盖集合变大 → 完成区重建）
CONV = {session:'s1', seqs:[__SEQ__], cache:{}};
CONV.cache[__SEQ__] = {events: EVENTS.map(e => ({id:'O-' + e.id}))};
_covArr = null; _covLen = -1; _covSet = null;
renderLive();
const afterSwitch = cardsOf();
console.log('切页回来（缓存补齐触发重建）后：工具卡 ' + afterSwitch + ' / 应 ' + want);
// 段落顺序（思考/卡/正文 各多少、怎么交替）——肉眼核对靠它
const b = boxOf();
const marks = [];
if (b) {
  for (const ch of b.querySelector('.live-done').children) {
    const cl = String(ch.className || '');
    if (cl.includes('think-box')) marks.push('think');
    else if (cl.includes('tcard')) marks.push('tool');
    else if (cl.includes('bub')) marks.push('text');
  }
}
console.log('段落顺序：' + marks.slice(0, 14).join('>') + (marks.length > 14 ? ' …' : ''));
console.log('__PREVIEW__' + JSON.stringify({
  done: b ? String((b.querySelector('.live-done') || {})._html || '') : '',
  tail: b ? String((b.querySelector('.live-tail') || {})._html || '') : '',
  cards: cardsOf(), think: thinksOf(), marks: marks.join('>'),
}));
const ok = cardsOf() === want && dropped === 0 && afterSwitch === want;
console.log('结论：' + (ok ? '工具卡全程在场' : '**工具卡被吞**'));
process.exitCode = ok ? 0 : 1;
"""
    probe = (probe.replace("__EVENTS__", json.dumps(events, ensure_ascii=False))
                  .replace("__SEQ__", str(seq)))
    return prefix + _helpers() + "\n;\n".join(blocks) + probe


def main() -> int:
    args = sys.argv[1:]
    task_id = args[0] if args else None
    seq = int(args[1]) if len(args) > 1 else None
    tid, round_, events = _pick_round(task_id, seq)
    live = _live_events(events)
    path = REPO / "output" / "_probe_live_cards.js"
    path.write_text(build_js(tid, int(round_.get("seq") or 0), live), encoding="utf-8")
    print(f"会话 {tid}")
    r = subprocess.run(["node", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = []
    for line in (r.stdout or "").splitlines():
        if line.startswith("__PREVIEW__"):
            _write_preview(json.loads(line[len("__PREVIEW__"):]))
            continue
        out.append(line)
    print("\n".join(out).rstrip())
    if r.returncode:
        print((r.stderr or "")[-800:])
    return r.returncode


def _write_preview(payload: dict) -> None:
    """把直播区渲染出的 HTML 套上页面真样式，落一张可截图的预览。

    只取**页面自己的 CSS**（不另写一套）——观感核对才有意义：换一套样式去比，
    比的是那张套壳页，不是产品。
    """
    html = (REPO / "webui/index.html").read_text(encoding="utf-8")
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.S))
    page = (
        "<!DOCTYPE html><meta charset='utf-8'>"
        f"<style>{css}</style>"
        "<style>body{margin:0;padding:14px;background:var(--bg,#0b0e14);}"
        "#content{height:auto;}</style>"
        "<div id='content'><div class='crow agent' data-seq='1'>"
        "<div class='avatar'>主</div><div class='ccol'>"
        "<div class='cname'>主agent <span style='color:var(--tx3);font-weight:400'>· Main</span></div>"
        f"<div class='gbox' style='border-color:#7aa2f755'>"
        f"<div class='live-done'>{payload.get('done','')}</div>"
        f"<div class='live-tail'>{payload.get('tail','')}</div>"
        "</div></div></div></div>"
        "<script src='https://cdn.jsdelivr.net/npm/marked/marked.min.js'></script>"
    )
    (REPO / "output" / "_live_preview.html").write_text(page, encoding="utf-8")
    print("预览：output/_live_preview.html（段落顺序 "
          + str(payload.get("marks", ""))[:120] + "）")


if __name__ == "__main__":
    raise SystemExit(main())
