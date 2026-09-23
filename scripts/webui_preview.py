"""生成前端"看真容"预览页（纯本地，零 LLM）：配置页与聊天页顶栏。

为什么需要（AGENTS.md 界面/视觉验收纪律）：观感是评分权重最高的项之一，而
`webui_render_check.py` 只回答"渲染函数有没有产出 undefined/NaN"——它**看不见**
配色、重叠、对齐。这台仪器把页面在真浏览器里跑起来、喂假数据，供人眼（或
`view_image`）核对。

用法：
    uv run --no-sync python scripts/webui_preview.py --view config
    uv run --no-sync python scripts/webui_preview.py --view chat
产出 `output/_preview_<view>.html`，再用 screenshot 截图。
"""
import argparse
import json
import pathlib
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


ROOT = pathlib.Path(__file__).resolve().parents[1]

# 假数据：两张视图各要什么就给什么（密钥一律掩码，与真后端一致）
PROVIDERS = {
    "current": "deepseek",
    "file": str(ROOT / "providers.json"),
    "from_env": False,
    "levels": ["off", "auto", "high"],
    "providers": [
        {"id": "deepseek", "name": "DeepSeek", "base_url": "https://api.deepseek.com",
         "api_key": "", "masked": "******c300", "set": True,
         "models": ["deepseek-chat", "deepseek-reasoner"], "reasoning_field": "auto",
         "missing": []},
        {"id": "ark", "name": "火山方舟", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
         "api_key": "", "masked": "******a1b2", "set": True,
         "models": ["doubao-seed-1-6", "deepseek-v3-1"], "reasoning_field": "thinking",
         "missing": []},
    ],
}

META = {
    "id": "20260918-104931-987e97", "goal": "给前端加一个配置页面", "status": "in_progress",
    "mode": "managed", "workspace": "/home/qinglong404/bc/python/Wovra",
    "updated_at": "2026-09-18T12:30:00", "rounds": 12, "tools": 84,
    "usage": {"calls": 40, "prompt": 1024000, "cached": 900000, "miss": 124000,
              "completion": 12000, "ttft_sum": 40.0, "ttft_work_sum": 30.0, "ttft_work_n": 10},
    "round_list": [], "registry": [{"id": "Main", "name": "主agent", "status": "active"}],
    "safety_mode": "approve", "approved_tags": [], "escalations": 0,
    "model": "deepseek-reasoner", "reasoning": "high", "provider": "",
}

STUB = """<script>
(function(){
  const DATA = %s;
  window.fetch = function(url, opts){
    const u = String(url);
    let body = {};
    if (u.indexOf('/api/settings') >= 0) body = DATA.settings;
    else if (u.indexOf('/api/providers') >= 0){
      // 与真后端同款：POST 改清单（切当前 / 改一条），GET 回当前清单
      if (opts && opts.method === 'POST' && opts.body){
        let act = {};
        try { act = JSON.parse(opts.body) || {}; } catch(e){ act = {}; }
        if (act.action === 'current') DATA.providers.current = act.id;
      }
      body = DATA.providers;
    }
    else if (/\\/api\\/sessions\\/[^/]+$/.test(u)) body = DATA.meta;
    else if (u.indexOf('/api/sessions') >= 0)
      body = {sessions: [], scanning: false, server_started: '2026-09-18 09:00'};
    return Promise.resolve({ok: true, json: function(){ return Promise.resolve(body) }});
  };
  %s
})();
</script>
"""

# 点「设为当前」（火山方舟）→ 面板徽章与聊天页顶栏模型清单应当场跟着换。
_CLICK_USE = ("function(){ openConfig(); var t=setInterval(function(){"
              " var el=document.querySelector('#cfg-prov .prov-card[data-prov=\"ark\"] [data-use]');"
              " if(!el)return; clearInterval(t); el.click();"
              " if(%(close)s) setTimeout(closeConfig, 120); }, 50); }")

# 一个长模型名（顶栏下拉量宽要真的看得见全名，见 render_check 场景 BE）
_LONG_MODEL = "deepseek-reasoner-2026-09-extended-preview-32k"

BOOT = {
    "chat": ("setTimeout(function(){ META = DATA.meta; PROVS = DATA.providers;"
             " CUR = DATA.meta.id; renderHeader(); }, 80);"),
    "config": "setTimeout(function(){ openConfig(); }, 80);",
    # **模型页（2026-09-22）**：顶部「模型与密钥参数」区块（从设置页移来，真参数表）
    # + 下方渠道商卡片——肉眼核对两摊同页、密钥掩码、保存反馈位
    "models": ("setTimeout(function(){ META = DATA.meta; PROVS = DATA.providers;"
               " CUR = DATA.meta.id; renderHeader(); setTab('models'); }, 80);"),
    # 渠道商区块：**真点一下**「设为当前」——面板开着（看徽章挪没挪）／关掉（看顶栏清单）
    "prov-use": "setTimeout(" + (_CLICK_USE % {"close": "false"}) + ", 80);",
    "prov-use-chat": ("setTimeout(function(){ META = DATA.meta; PROVS = DATA.providers;"
                      " CUR = DATA.meta.id; renderHeader(); }, 60);"
                      "setTimeout(" + (_CLICK_USE % {"close": "true"}) + ", 140);"),
    # 长模型名：核对顶栏下拉量宽后是**完整**显示，且没把左邻右舍挤掉
    "model-long": ("setTimeout(function(){ META = DATA.meta; META.model = '%s';"
                   " PROVS = {current:'deepseek', providers:[{id:'deepseek', name:'DeepSeek',"
                   " models:['%s','deepseek-chat','deepseek-reasoner']}]};"
                   " CUR = DATA.meta.id; renderHeader(); }, 80);" % (_LONG_MODEL, _LONG_MODEL)),
    # **项目页（真会话数据，配合 --session）**：TAB 切到 project，喂真 registry/round_list
    # 与真文件树——"分域结构树的世代分块"这类改动光看渲染桩的字串判不出来，要真看。
    "project": ("setTimeout(function(){ META = DATA.meta; CUR = DATA.meta.id;"
                " TREE = DATA.tree; VIEWSIZES = DATA.views || null;"
                " buildReg(); renderHeader(); setTab('project'); }, 80);"),
    # **对话流（2026-09-22）**：轮头徽标区——ready/deferred 不再显示"分域待生效"，
    # 段落行 hover 显示每轮一段话的具体内容（肉眼核对徽标区清不清净）
    "conv-split": ("setTimeout(function(){ META = DATA.meta; CUR = DATA.meta.id;"
                   " CONV = {session:'s1', seqs:[7], cache:{7:{seq:7, blocks:[], events:["
                   "{id:'R7-E01',type:'user',role:'user',content:'干活',time:''},"
                   "{id:'R7-E02',type:'final_answer',role:'assistant',agent:'Main',content:'完成',time:''}]}}};"
                   " META.round_list = [{seq:7, active_view:'Main', events:2, steps_used:1,"
                   " org_state:'done', split_state:'deferred',"
                   " note:{seq:7, sentence:'把待生效徽标去掉、气泡显示每轮一段话的具体内容',"
                   " executor:'Main', failures:[]}, awaiting_user:'', note_state:'done'}];"
                   " renderConv($('#content')); }, 80);"),
    # **时间线（2026-09-22）**：同一轮在时间线卡片里，待生效徽标同样不显示
    "tl-split": ("setTimeout(function(){ META = DATA.meta; CUR = DATA.meta.id;"
                 " META.round_list = [{seq:7, active_view:'Main', aid:'Main', landing:'Main',"
                 " events:2, steps_used:1, org_state:'done', split_state:'ready', stage:0,"
                 " note:{seq:7, sentence:'时间线卡片：待生效徽标去掉、气泡显示具体内容',"
                 " executor:'Main', failures:[]}}];"
                 " renderTimeline($('#content')); }, 80);"),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--view", choices=sorted(BOOT), default="config")
    ap.add_argument("--session", default="", metavar="会话ID",
                    help="用**真会话数据**渲染（含真注册表/真文件树/真分域产物；"
                         "配 --view project 看分域结构树）")
    ap.add_argument("--theme", choices=["dark", "light"], default="dark",
                    help="生成的预览页用哪个主题（light 会在 <html> 上挂 data-theme）")
    args = ap.parse_args()

    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from wovra import settings as settings_module   # 真参数表，别造假

    data = {"settings": settings_module.describe(), "providers": PROVIDERS, "meta": META}
    if args.session:
        # **真会话数据**：口径与 `wovra serve` 同源（同一个 session_meta / project_tree），
        # 不另造一套——否则预览里看到的好看，线上不是那样。
        from wovra import serve as serve_module
        from wovra import task as task_module
        raw = serve_module._load_task(args.session) if hasattr(serve_module, "_load_task") else None
        if raw is None:
            import json as _json
            tf = task_module.TASKS_ROOT / args.session / "task.json"
            if not tf.is_file():
                print(f"会话不存在：{tf}", file=sys.stderr)
                return 1
            raw = _json.loads(tf.read_text(encoding="utf-8"))
        data["meta"] = serve_module.session_meta(args.session, raw)
        data["tree"] = serve_module.project_tree(
            str(raw.get("workspace") or str(ROOT)), raw)
        try:
            data["views"] = serve_module.view_sizes(args.session)
        except Exception:  # noqa: BLE001——投影算不出来不该挡住预览
            data["views"] = None
        if args.view == "config":
            args.view = "project"          # --session 默认就是来看项目页的
    html = (ROOT / "webui" / "index.html").read_text(encoding="utf-8")
    stub = STUB % (json.dumps(data, ensure_ascii=False), BOOT[args.view])
    marker = '<script>\n"use strict";'
    if marker not in html:
        print("找不到主脚本入口，预览未生成", file=sys.stderr)
        return 1
    tag = f"_{args.session}" if args.session else ""
    out = ROOT / "output" / f"_preview_{args.view}{tag}_{args.theme}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    html = html.replace(marker, stub + marker, 1)
    if args.theme == "light":
        html = html.replace('<html lang="zh-CN">', '<html lang="zh-CN" data-theme="light">', 1)
    out.write_text(html, encoding="utf-8")
    print(f"已生成 {out.relative_to(ROOT)}（view={args.view} theme={args.theme}，"
          f"{len(data['settings']['items'])} 项参数 / "
          f"{len(PROVIDERS['providers'])} 个渠道商）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
