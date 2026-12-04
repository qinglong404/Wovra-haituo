/* ================================================================== *
 *  伙伴运行台：舞台模式右侧的「协同航迹 + 任务账本 + 价值计量」，
 *  手机上同样的内容在「任务账本」页。
 * ================================================================== */

const FLOW_STEPS = [
  { key: 'discover', label: '商机发现' },
  { key: 'reply', label: '回复研判' },
  { key: 'meet', label: '约见洽谈' },
  { key: 'trip', label: '差旅预订' },
  { key: 'sync', label: '跨系统协同' },
  { key: 'replan', label: '改期自愈' }
];

function flowStepState(key) {
  const lv = FLOW_LEVEL[state.flow];
  const r = state.resched || {};
  switch (key) {
    case 'discover': return 'done';
    case 'reply': return lv >= FLOW_LEVEL.briefReady ? 'done' : (lv === FLOW_LEVEL.replied ? 'current' : 'todo');
    case 'meet': return lv >= FLOW_LEVEL.confirmed ? 'done' : (lv >= FLOW_LEVEL.briefReady ? 'current' : 'todo');
    case 'trip': return lv >= FLOW_LEVEL.done ? 'done' : (lv === FLOW_LEVEL.confirmed ? 'current' : 'todo');
    case 'sync': return lv >= FLOW_LEVEL.done ? (state.orchestrationSeen ? 'done' : 'current') : 'todo';
    case 'replan': return r.applied ? 'done' : ((r.stage === 'received' || r.stage === 'replanning') ? 'current' : 'todo');
  }
  return 'todo';
}

const Console = {
  render: function () {
    if (!Stage.on) return;
    const top = document.getElementById('stage-steps');
    if (top) top.innerHTML = Console.stepper();
    const eng = document.getElementById('stage-engine');
    if (eng) eng.innerHTML = Console.engineSwitch();
    const el = document.getElementById('console');
    if (!el) return;
    const keepLedger = el.querySelector('.cs-ledger ol');
    const nearBottom = !keepLedger || (keepLedger.scrollHeight - keepLedger.scrollTop - keepLedger.clientHeight < 40);
    el.innerHTML =
      '<section class="cs-panel cs-track">' +
      '<header class="cs-head"><h2>协同航迹</h2><p>伙伴每触达一个系统，就在那条泳道上落一个点；<span class="sig">橙色</span>是需要你拍板的地方。</p></header>' +
      '<div class="cs-chart" id="cs-chart">' + Console.track(el.clientWidth - 40, el.clientHeight) + '</div>' +
      '</section>' +
      '<div class="cs-grid">' +
      '<section class="cs-panel cs-task">' + Console.taskCard() + '</section>' +
      '<section class="cs-panel cs-ledger"><header class="cs-head"><h2>事件账本</h2><p>只追加，不修改。导出后可在 Wovra 中继续运行。</p></header>' + Console.ledger() + '</section>' +
      '</div>' +
      '<section class="cs-panel cs-value">' + Console.value() + '</section>';
    const list = el.querySelector('.cs-ledger ol');
    if (list && nearBottom) list.scrollTop = list.scrollHeight;
  },

  stepper: function () {
    return '<ol class="steps">' + FLOW_STEPS.map(function (s, i) {
      const st = flowStepState(s.key);
      return '<li class="step ' + st + '"><button data-action="stage-jump" data-step="' + s.key + '" title="跳到这一步">' +
        '<span class="step-n">' + (st === 'done' ? icon('check') : (i + 1)) + '</span><span class="step-l">' + s.label + '</span></button></li>';
    }).join('') + '</ol>';
  },

  engineSwitch: function () {
    const online = state.engine === 'online';
    const avail = Online.available;
    return '<div class="seg-engine" role="group" aria-label="智能体引擎">' +
      '<button class="' + (online ? '' : 'on') + '" data-action="set-engine" data-mode="offline">离线规则</button>' +
      '<button class="' + (online ? 'on' : '') + (avail ? '' : ' unavailable') + '" data-action="set-engine" data-mode="online">' +
      '<i class="dot ' + (avail ? 'ok' : '') + '"></i>' + (Online.provider === 'openai' ? '在线模型' : 'HiAgent 在线') + '</button></div>';
  },

  /** 泳道图：x 为事件次序，y 为系统泳道 */
  track: function (width, consoleH) {
    width = Math.max(520, width || 900);
    const budget = consoleH ? Math.max(180, Math.min(300, consoleH * 0.36)) : 300;
    const laneH = Math.max(14, Math.min(23, Math.floor((budget - 40) / SYSTEMS.length))), top = 18, left = 74, right = 26;
    const lanes = SYSTEMS.length;
    const height = top + lanes * laneH + 22;
    const ledger = state.ledger || [];
    const past = ledger.filter(function (e) { return e.past; });
    const live = ledger.filter(function (e) { return !e.past; });
    const pastW = 64;
    const x0 = left + 16 + pastW;
    const avail = width - x0 - right;
    const step = live.length > 1 ? Math.max(8, Math.min(34, avail / (live.length - 1 + 1))) : 34;
    const yOf = function (sys) { return top + (SYS[sys] ? SYS[sys].lane : 1) * laneH + laneH / 2; };
    const pts = [];
    past.forEach(function (e, i) { pts.push({ x: left + 18 + i * 20, y: yOf(e.sys), e: e }); });
    live.forEach(function (e, i) { pts.push({ x: x0 + 12 + i * step, y: yOf(e.sys), e: e }); });
    const activeSys = live.length ? live[live.length - 1].sys : '';
    let svg = '<svg viewBox="0 0 ' + width + ' ' + height + '" width="' + width + '" height="' + height + '" role="img" aria-label="协同航迹：伙伴在各系统之间的执行顺序">';
    // 泳道
    SYSTEMS.forEach(function (s, i) {
      const y = top + i * laneH + laneH / 2;
      const isYou = s.id === 'you';
      svg += '<line class="lane' + (isYou ? ' you' : '') + '" x1="' + left + '" y1="' + y + '" x2="' + (width - right + 10) + '" y2="' + y + '"/>';
      svg += '<text class="lane-label' + (s.id === activeSys ? ' active' : '') + (isYou ? ' you' : '') + '" x="' + (left - 12) + '" y="' + (y + 4) + '" text-anchor="end">' + s.name + '</text>';
    });
    // 此前 / 今天 分隔
    const sepX = x0 - 2;
    svg += '<line class="sep" x1="' + sepX + '" y1="' + (top - 6) + '" x2="' + sepX + '" y2="' + (top + lanes * laneH) + '"/>';
    svg += '<text class="axis" x="' + (left + 18) + '" y="' + (height - 4) + '">此前 3 天</text>';
    svg += '<text class="axis" x="' + (sepX + 8) + '" y="' + (height - 4) + '">今天 · 王倩回复之后</text>';
    // 航迹
    const livePts = pts.filter(function (p) { return !p.e.past; });
    const pastPts = pts.filter(function (p) { return p.e.past; });
    const pathOf = function (arr) {
      if (!arr.length) return '';
      let d = 'M' + arr[0].x.toFixed(1) + ' ' + arr[0].y;
      for (let i = 1; i < arr.length; i++) {
        const a = arr[i - 1], b = arr[i], mx = (a.x + b.x) / 2;
        d += ' C' + mx.toFixed(1) + ' ' + a.y + ' ' + mx.toFixed(1) + ' ' + b.y + ' ' + b.x.toFixed(1) + ' ' + b.y;
      }
      return d;
    };
    if (pastPts.length > 1) svg += '<path class="route past" d="' + pathOf(pastPts) + '"/>';
    if (livePts.length > 1) svg += '<path class="route" d="' + pathOf(livePts) + '"/>';
    const pending = (state.task && state.task.task_state.escalations || []).length > 0;
    pts.forEach(function (p, idx) {
      const k = p.e.kind;
      const last = idx === pts.length - 1 && !p.e.past;
      if (k === 'human_decision') {
        svg += '<path class="mk decide" d="M' + p.x + ' ' + (p.y - 7) + ' L' + (p.x + 7) + ' ' + p.y + ' L' + p.x + ' ' + (p.y + 7) + ' L' + (p.x - 7) + ' ' + p.y + ' Z"/>';
      } else if (k === 'escalation') {
        svg += '<circle class="mk ask' + (last && pending ? ' pending' : '') + '" cx="' + p.x + '" cy="' + p.y + '" r="6"/>';
      } else {
        svg += '<circle class="mk ' + (KIND_UI[k] ? KIND_UI[k].cls : 'call') + (p.e.past ? ' past' : '') + '" cx="' + p.x + '" cy="' + p.y + '" r="' + (p.e.past ? 3.5 : 4.5) + '"/>';
      }
      if (last) svg += '<circle class="pulse" cx="' + p.x + '" cy="' + p.y + '" r="11"/>';
    });
    if (!live.length) {
      svg += '<text class="hint" x="' + (x0 + 18) + '" y="' + (top + laneH * 1.5 + 4) + '">等待供应商回复。点上方「回复研判」或「自动演示」开始。</text>';
    }
    svg += '</svg>';
    return svg;
  },

  taskCard: function (mobile) {
    const task = state.task || Agent.ensureTask();
    const st = task.task_state || {};
    const statusText = { in_progress: '进行中', blocked: '等你拍板', done: '已完成' }[task.status] || task.status;
    const statusCls = { in_progress: 'blue', blocked: 'coral', done: 'green' }[task.status] || 'stone';
    const plan = task.todos.Main || {};
    const visibleStages = STAGES.filter(function (s) { return s.id !== 'M4' || (state.resched && state.resched.stage !== 'none'); });
    let html = '<header class="cs-head row-head"><div><h2>Wovra 任务</h2><p class="mono-id">' + esc(task.id) + '</p></div>' +
      '<span class="status-pill ' + statusCls + '">' + statusText + '</span></header>' +
      '<p class="task-goal">' + esc(task.goal) + '</p>';
    if ((st.escalations || []).length) {
      html += '<div class="ask-box">' + icon('alert') + '<div><b>等你拍板</b>' + st.escalations.map(function (x) { return '<p>' + esc(x) + '</p>'; }).join('') + '</div></div>';
    } else if (st.current_status) {
      html += '<p class="task-now">' + icon('clock', 'ic-sm') + esc(st.current_status) + '</p>';
    }
    html += '<ol class="stage-list">' + visibleStages.map(function (s) {
      const ss = Agent.stageState(s.id);
      let inner = '<div class="sl-top"><span class="sl-id">' + s.id + '</span><span class="sl-goal">' + s.goal + '</span>' +
        (ss === 'done' ? '<span class="sl-mark">' + icon('check') + '已验收</span>' : (ss === 'current' ? '<span class="sl-mark now">进行中</span>' : '')) + '</div>';
      if (ss === 'current') {
        const steps = plan.steps || [];
        inner += '<ul class="sl-items">' + steps.map(function (it) {
          return '<li class="' + (it.done ? 'done' : '') + '">' + icon(it.done ? 'check' : 'clock', 'ic-sm') + esc(it.text) + '</li>';
        }).join('') + '</ul>';
        inner += '<p class="sl-acc">验收：' + s.acceptance.join('；') + '</p>';
      }
      return '<li class="sl ' + ss + '">' + inner + '</li>';
    }).join('') + '</ol>';
    html += '<div class="task-foot"><span>约束 ' + (st.constraints || []).length + ' 条 · 决策 ' + (st.decisions || []).length + ' 条 · 已知问题 ' + (st.known_issues || []).length + ' 条</span>' +
      '<span class="task-export"><button data-action="export-task">' + icon('download') + 'task.json</button><button data-action="export-report">' + icon('file') + 'report.md</button></span></div>';
    return html;
  },

  ledger: function (mobile) {
    const ledger = state.ledger || [];
    if (!ledger.length) return '<p class="cs-empty">还没有事件。</p>';
    return '<ol class="ledger">' + ledger.map(function (e) {
      const k = KIND_UI[e.kind] || { label: e.kind, cls: 'call' };
      const sys = SYS[e.sys] || SYS.partner;
      return '<li class="lg ' + k.cls + (e.past ? ' past' : '') + '">' +
        '<span class="lg-t">' + (e.past ? e.date : fmtElapsed(e.elapsed)) + '</span>' +
        '<span class="lg-sys">' + icon(sys.icon, 'ic-sm') + sys.name + '</span>' +
        '<span class="lg-k">' + k.label + '</span>' +
        '<span class="lg-x">' + esc(e.text) + (e.ev ? '<q>' + esc(e.ev) + '</q>' : '') + '</span>' +
        (e.base && BASELINE[e.base] ? '<span class="lg-b" title="' + esc(BASELINE[e.base].label) + '">人工≈' + BASELINE[e.base].min + '分</span>' : '<span class="lg-b"></span>') +
        '</li>';
    }).join('') + '</ol>';
  },

  value: function () {
    const m = state.metrics;
    const manual = m.manualMin, human = m.humanMin;
    const saved = manual > 0 ? Math.max(0, Math.round((1 - human / manual) * 100)) : 0;
    const w = manual > 0 ? Math.max(1.5, human / manual * 100) : 0;
    return '<div class="vm">' +
      '<div class="vm-cell"><span class="vm-l">人工基线（估算）</span><b class="vm-n">' + (manual ? fmtMinutes(manual) : '—') + '</b><span class="vm-s">已完成 ' + m.steps.length + ' 个环节</span></div>' +
      '<div class="vm-bars"><div class="vm-bar"><i style="width:' + (manual ? 100 : 0) + '%"></i></div><div class="vm-bar you"><i style="width:' + w.toFixed(1) + '%"></i></div></div>' +
      '<div class="vm-cell"><span class="vm-l">你的参与</span><b class="vm-n tide">' + (human ? '约 ' + fmtMinutes(human) : '—') + '</b><span class="vm-s">拍板 ' + m.decisions + ' 次</span></div>' +
      '<div class="vm-cell"><span class="vm-l">伙伴自动处理</span><b class="vm-n">' + (m.agentMs ? fmtSeconds(m.agentMs) : '—') + '</b><span class="vm-s">本次演示计时</span></div>' +
      '<div class="vm-cell big"><span class="vm-l">节省</span><b class="vm-n sig">' + (manual && m.decisions ? saved + '%' : '—') + '</b><span class="vm-s">' + (m.decisions ? '人工时间' : '你拍板后开始计算') + '</span></div>' +
      '</div>';
  }
};

/** 手机与舞台共用的价值卡（协同完成页、改期完成页、任务账本页） */
function valueCard(scope) {
  const m = state.metrics;
  const keys = scope === 'resched' ? BASELINE_RESCHEDULE : (scope === 'main' ? BASELINE_MAIN : null);
  const manual = keys ? m.steps.filter(function (k) { return keys.indexOf(k) >= 0; }).reduce(function (s, k) { return s + BASELINE[k].min; }, 0) : m.manualMin;
  const human = scope === 'resched' ? 1 : (scope === 'main' ? Math.max(0, m.humanMin - (state.resched && state.resched.applied ? 1 : 0)) : m.humanMin);
  const pct = manual ? Math.max(0, Math.round((1 - human / manual) * 100)) : 0;
  return '<div class="value-card">' +
    '<div class="vc-top"><span>' + (scope === 'resched' ? '这次改期' : '这次协同') + '</span><b>节省 ' + pct + '% 人工时间</b></div>' +
    '<div class="vc-row"><span>人工基线（估算）</span><b>' + fmtMinutes(manual) + '</b></div>' +
    '<div class="vc-track"><i style="width:100%"></i></div>' +
    '<div class="vc-row"><span>你的参与（估算）</span><b class="tide">约 ' + fmtMinutes(human) + '</b></div>' +
    '<div class="vc-track"><i class="tide" style="width:' + Math.max(1.5, manual ? human / manual * 100 : 0).toFixed(1) + '%"></i></div>' +
    '<p class="vc-note">人工基线按现行流程逐个环节估算；你的参与按审阅与拍板用时估算；伙伴自动处理 ' + fmtSeconds(m.agentMs) + '（本次演示计时）。</p>' +
    '<a class="vc-link" href="#/ledger">' + icon('file', 'ic-sm') + '查看任务账本与逐条依据</a>' +
    '</div>';
}

function renderLedger() {
  const task = state.task || Agent.ensureTask();
  return detailHead('任务账本', { sub: 'Wovra 任务 · ' + task.id.slice(-6) }) +
    '<div class="page detail-page">' +
    '<section class="detail-section" style="margin-top:6px"><div class="cs-panel cs-task mobile">' + Console.taskCard(true) + '</div></section>' +
    (state.metrics.decisions ? '<section class="detail-section">' + valueCard('all').replace('<a class="vc-link" href="#/ledger">' + icon('file', 'ic-sm') + '查看任务账本与逐条依据</a>', '') + '</section>' : '') +
    '<section class="detail-section"><div class="detail-section-head"><h3>事件账本</h3><span>' + state.ledger.length + ' 条 · 只追加</span></div>' +
    '<div class="cs-panel cs-ledger mobile">' + Console.ledger(true) + '</div></section>' +
    '<section class="detail-section"><div class="finance-note">' + icon('shield') + '<span>任务包与 Wovra 的 task.json / report.md 同构，导出后可以用 Wovra 继续运行或复盘。</span></div></section>' +
    '<div class="about-foot">海拓伙伴 · 任务运行时基于 Wovra</div>' +
    '</div>';
}
