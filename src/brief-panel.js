(() => {
  const launcher = document.querySelector('#haitop-brief-launch');
  const dlg = document.querySelector('#haitop-brief-dialog');
  const input = dlg.querySelector('#hb-mail');
  const secret = dlg.querySelector('#hb-code');
  const result = dlg.querySelector('#hb-result');
  const status = dlg.querySelector('#hb-status');
  const generate = dlg.querySelector('#hb-generate');
  const online = dlg.querySelector('#hb-online');
  let current = null;
  let phase = 'offline';
  let ready = false;
  let requestVersion = 0;
  const captions = {subject:'主题', counterparty:'对接方', time:'候选时间', location:'地点', agenda:'建议议程', materials:'资料清单', pending:'待确认事项'};
  const showStatus = text => { status.textContent = text; };
  const el = (tag, text, className) => {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (className) item.className = className;
    return item;
  };
  function updateEntry() {
    const route = location.hash.split('?')[0];
    launcher.hidden = route && !['#/home', '#/reply', '#/scheduling', '#/brief'].includes(route);
  }
  function render() {
    result.replaceChildren();
    if (!current) return;
    const header = el('div', '', 'hb-result-head');
    const source = current.mode === 'hiagent' ? 'HiAgent' : '离线演示';
    header.append(el('h3', '洽谈简报'), el('span', source + ' / 第 ' + current.revision + ' 版 / ' + current.phase, 'hb-badge'));
    result.append(header);
    if (current.changes.length) {
      const diff = el('section', '', 'hb-diff');
      diff.append(el('b', '变更影响'));
      for (const change of current.changes) {
        diff.append(el('div', captions[change.key] + ' ' + change.from + ' → ' + change.to));
      }
      diff.append(el('p', '请核对会议日历、出差申请和机酒方案。'));
      result.append(diff);
    }
    const list = el('dl', '', 'hb-fields');
    for (const key of fields) {
      const data = current.brief[key];
      const value = el('dd', data.text);
      if (data.evidence) value.append(el('small', '原文  ' + data.evidence));
      list.append(el('dt', captions[key]), value);
    }
    const approve = el('button', current.phase === '已确认简报' ? '已确认简报' : '人工确认简报', 'hb-secondary');
    approve.type = 'button';
    approve.disabled = current.phase === '已确认简报';
    approve.addEventListener('click', () => { current = reviewCase(current); render(); });
    const history = el('details', '', 'hb-history');
    history.append(el('summary', '处理记录 (' + current.history.length + ')'));
    const items = el('ol');
    for (const line of current.history) items.append(el('li', line));
    history.append(items);
    result.append(list, approve, history);
  }
  function setMode(mode) {
    phase = mode;
    dlg.querySelector('#hb-code-wrap').hidden = mode === 'offline';
    showStatus(mode === 'offline' ? '离线模式使用规则整理带字段标签的示例邮件。' : '在线模式将你确认提交的邮件正文发给 HiAgent。');
  }
  async function check() {
    if (location.protocol === 'file:') return;
    try {
      const response = await fetch('/api/status', {cache:'no-store', signal:AbortSignal.timeout(2500)});
      ready = response.ok && (await response.json()).onlineAvailable === true;
    } catch { ready = false; }
    online.disabled = !ready;
    if (!ready && phase === 'hiagent') {
      dlg.querySelector('#hb-offline').checked = true;
      setMode('offline');
    }
    dlg.querySelector('#hb-online-label').title = ready ? '使用访问码调用已配置的 HiAgent' : '当前服务未配置在线 HiAgent';
  }
  dlg.querySelectorAll('input[name="hb-mode"]').forEach(r => r.addEventListener('change', () => setMode(r.value)));
  launcher.addEventListener('click', () => {
    if (!dlg.open) dlg.showModal();
    check();
  });
  dlg.querySelector('#hb-close').addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { requestVersion++; generate.disabled = false; secret.value = ''; });
  dlg.querySelector('#hb-sample').addEventListener('click', () => { input.value = sampleMail; });
  dlg.querySelector('#hb-revised').addEventListener('click', () => { input.value = revisedMail; });
  dlg.querySelector('#hb-form').addEventListener('submit', async event => {
    event.preventDefault();
    const mail = input.value.trim();
    if (mail.length < 12 || mail.length > 5000) return showStatus('请输入 12 到 5000 字的邮件正文。');
    const mode = phase;
    const version = ++requestVersion;
    generate.disabled = true;
    try {
      let brief;
      if (mode === 'hiagent') {
        if (!ready || !secret.value) return showStatus('请填写在线访问码。');
        showStatus('正在生成洽谈简报…');
        const r = await fetch('/api/meeting-brief', {
          method:'POST', headers:{'Content-Type':'application/json','x-haitop-access-code':secret.value},
          body:JSON.stringify({mail}), signal:AbortSignal.timeout(26000)
        });
        const data = await r.json();
        if (!r.ok) throw new Error(data.error ?? '在线生成失败。');
        if (data.mode !== 'hiagent' || !data.brief) throw new Error('在线结果格式无效。');
        brief = normalizeBrief(data.brief, mail);
      } else {
        brief = parseDemo(mail);
      }
      if (version !== requestVersion) return;
      current = nextCase(current, brief, mode);
      render();
      showStatus('已整理，请核对信息来源。');
    } catch (error) {
      if (version === requestVersion) showStatus(error.name === 'TimeoutError' ? '在线请求超时，请重试或使用离线演示。' : error.message);
    } finally {
      if (version === requestVersion) generate.disabled = false;
    }
  });
  addEventListener('hashchange', updateEntry);
  setMode('offline');
  updateEntry();
})();
