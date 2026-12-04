/* ================================================================== *
 *  在线模式：经同源网关调用海尔 HiAgent（或兼容 OpenAI 的模型）。
 *  页面里不保存任何应用凭据；访问码只存在本次会话。
 * ================================================================== */
const Online = {
  checked: false,
  available: false,
  provider: null,

  label: function () { return this.provider === 'openai' ? '在线模型' : 'HiAgent 在线'; },

  check: async function () {
    if (!/^https?:$/.test(location.protocol)) { this.checked = true; return false; }
    try {
      const r = await fetch('/api/status', { cache: 'no-store', signal: AbortSignal.timeout(2500) });
      const d = await r.json();
      this.available = !!d.onlineAvailable;
      this.provider = d.provider || null;
    } catch (e) {
      this.available = false;
    }
    this.checked = true;
    if (!this.available && state.engine === 'online') { state.engine = 'offline'; save(); }
    Console.render();
    return this.available;
  },

  code: function () { try { return sessionStorage.getItem('haitop_access_code') || ''; } catch (e) { return ''; } },
  setCode: function (v) { try { sessionStorage.setItem('haitop_access_code', v); } catch (e) {} },

  post: async function (path, body) {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'x-haitop-access-code': this.code() },
      body: JSON.stringify(body), signal: AbortSignal.timeout(40000)
    });
    const d = await r.json().catch(function () { return {}; });
    if (r.status === 401) { this.setCode(''); }
    if (!r.ok) throw new Error(d.error || '在线请求失败');
    return d;
  },
  brief: function (mail) { return this.post('/api/meeting-brief', { mail: mail }); },
  agent: function (message, context) { return this.post('/api/agent', { message: message, context: context }); }
};

function useOnline() {
  return state.engine === 'online' && Online.available && !Autoplay.running;
}

function setEngine(mode) {
  if (mode === 'online') {
    if (!Online.available) {
      toast(location.protocol === 'file:' ? '离线文件连不上网关：用 node server.mjs 启动后访问' : '网关还没配置 HiAgent，继续使用离线规则');
      return;
    }
    if (!Online.code()) { openAccessCodeSheet(); return; }
  }
  state.engine = mode === 'online' ? 'online' : 'offline';
  if (state.task) state.task.provider = state.engine === 'online' ? (Online.provider || 'hiagent') : 'offline-rules';
  save();
  Console.render();
  renderApp({ keepScroll: true });
  toast(state.engine === 'online' ? '已切换到 ' + Online.label() : '已切换到离线规则');
}

function openAccessCodeSheet() {
  openSheet(sheetHead('连接 ' + Online.label(), '访问码由运行网关的人设置，只保存在本次会话') +
    '<div class="form-group"><label class="form-label" for="access-code">访问码</label><input class="form-input" id="access-code" type="password" autocomplete="off" maxlength="512"></div>' +
    '<div class="form-hint">凭据只在网关服务端，页面和浏览器里不保存 AppKey 或 Apikey。</div>' +
    '<div class="sheet-actions"><button class="btn btn-primary btn-block" data-action="save-access-code">' + icon('check') + '连接</button></div>', { focus: 'access-code' });
}
