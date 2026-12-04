/* ================================================================== *
 *  海拓 AI 2.0 · 伙伴运行时
 *  每个商机是一个 Wovra 任务：目标、约束、阶段验收、只追加的事件账本、
 *  需要人拍板的「决策升级」。界面上的运行台、任务账本和导出的任务包都读这里。
 * ================================================================== */

// 账本里的「泳道」：你 + 伙伴 + 海拓的 9 个业务系统
const SYSTEMS = [
  { id: 'you', name: '你', icon: 'user' },
  { id: 'partner', name: '伙伴', icon: 'spark' },
  { id: 'opp', name: '商机', icon: 'compass' },
  { id: 'mail', name: '邮箱', icon: 'mail' },
  { id: 'cal', name: '日历', icon: 'calendar' },
  { id: 'travel', name: '商旅', icon: 'plane' },
  { id: 'car', name: '出行', icon: 'car' },
  { id: 'oa', name: 'OA', icon: 'clipboard' },
  { id: 'im', name: '通讯', icon: 'chat' },
  { id: 'meet', name: '会议', icon: 'video' },
  { id: 'fin', name: '财务', icon: 'wallet' }
];
const SYS = {};
SYSTEMS.forEach(function (s, i) { SYS[s.id] = Object.assign({ lane: i }, s); });

// Wovra 阶段（milestone）：每阶段一组验收标准，验收后进入计划历史
const STAGES = [
  { id: 'M1', goal: '研判王倩回复并锁定洽谈时间', acceptance: ['意向判断附邮件原文依据', '候选时间避开既有日程', '你同意约见'], items: ['读取回复', '研判意向', '查询 14 天日程', '给出建议时间'] },
  { id: 'M2', goal: '准备洽谈背景并发出邀约', acceptance: ['洽谈背景经你审阅', '邀约经你确认后发出', '对方确认时间'], items: ['调取企业档案', '生成洽谈背景与议程', '起草邀约', '发送邀约', '等待对方确认'] },
  { id: 'M3', goal: '预订差旅并完成跨系统协同', acceptance: ['机酒符合差旅标准并经你选择', 'OA 出差申请已提交', '上级与项目组已知会', '会议、日历、报销已同步'], items: ['检索协议价机酒', '出票与订房', '预约接送', '填报出差申请', '同步上级与项目组', '预约会议', '预填报销', '写入日历'] },
  { id: 'M4', goal: '对方改期后自动调整全部安排', acceptance: ['改期识别附原文依据', '调整方案经你确认', '七处安排全部更新'], items: ['识别改期', '评估影响', '执行调整'] }
];

// 人工基线（估算）：现行流程逐环节的人工耗时，单位分钟。伙伴每完成一个环节，就累计一次。
const BASELINE = {
  read_reply: { label: '读回复、判断意向', min: 10 },
  find_slot: { label: '查日程、找双方空档', min: 15 },
  dossier: { label: '整理供应商背景资料', min: 90 },
  invite: { label: '起草并发送邀约', min: 10 },
  book: { label: '比价预订机票酒店', min: 30 },
  car: { label: '预约两地接送', min: 10 },
  oa: { label: '填写出差申请', min: 15 },
  notify: { label: '同步上级与项目组', min: 10 },
  meeting: { label: '预约行前会与洽谈会', min: 10 },
  expense: { label: '预填报销', min: 15 },
  calendar: { label: '写入日程', min: 5 },
  rs_read: { label: '读改期邮件、核对影响', min: 10 },
  rs_travel: { label: '改签机票、退改酒店', min: 20 },
  rs_car: { label: '改约接送', min: 5 },
  rs_oa: { label: '变更出差申请', min: 15 },
  rs_meet: { label: '重新约会并通知各方', min: 15 },
  rs_misc: { label: '更新日程与报销预填', min: 10 }
};
const BASELINE_MAIN = ['read_reply', 'find_slot', 'dossier', 'invite', 'book', 'car', 'oa', 'notify', 'meeting', 'expense', 'calendar'];
const BASELINE_RESCHEDULE = ['rs_read', 'rs_travel', 'rs_car', 'rs_oa', 'rs_meet', 'rs_misc'];
function baselineTotal(keys) { return keys.reduce(function (s, k) { return s + BASELINE[k].min; }, 0); }

const KIND_UI = {
  tool_call: { label: '调用', cls: 'call' },
  tool_result: { label: '结果', cls: 'result' },
  agent_note: { label: '研判', cls: 'note' },
  escalation: { label: '待你拍板', cls: 'ask' },
  human_decision: { label: '你拍板', cls: 'decide' },
  final_answer: { label: '完成', cls: 'done' },
  user_input: { label: '你说', cls: 'say' }
};

const BASE_CLOCK = new Date('2026-11-05T09:32:00');

function fmtMinutes(min) {
  min = Math.round(min);
  const h = Math.floor(min / 60), m = min % 60;
  if (!h) return m + ' 分钟';
  return h + ' 小时' + (m ? ' ' + m + ' 分' : '');
}
function fmtSeconds(ms) {
  const s = ms / 1000;
  if (s < 60) return (s < 10 ? s.toFixed(1) : Math.round(s)) + ' 秒';
  return Math.floor(s / 60) + ' 分 ' + Math.round(s % 60) + ' 秒';
}
function fmtElapsed(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  return 'T+' + pad(Math.floor(s / 60)) + ':' + pad(s % 60);
}

const Agent = {
  listeners: [],

  /** 新建（或补齐）本商机的 Wovra 任务，并写入此前几天的历史。 */
  ensureTask: function () {
    if (state.task && state.task.id) return state.task;
    const created = new Date('2026-10-28T08:20:00');
    const task = Wovra.createTask({
      id: Wovra.taskId(created, 'a7c105'), now: created,
      goal: '约见云枢科技并完成前海项目深圳洽谈的全部准备',
      requirements: ['对外发送、出票、提交审批等敏感操作先经你确认', '邮件与企业档案仅用于本商机'],
      constraints: ['深圳住宿标准 ¥900/晚', '出差申请需提前 1 个工作日提交', '机酒走企业协议渠道，无需个人垫付'],
      provider: state.engine === 'online' ? (Online.provider || 'hiagent') : 'offline-rules'
    });
    state.task = task;
    state.ledger = [];
    const past = [
      ['2026-10-28T08:20:00', 'opp', 'tool_result', '商机雷达识别前海智慧园区项目，匹配度 92%'],
      ['2026-11-02T10:05:00', 'opp', 'agent_note', '供应商初筛：云枢科技等 3 家进入短名单'],
      ['2026-11-04T16:40:00', 'mail', 'tool_call', '向 3 家供应商发出投标邀请（邀请函模板已授权自动发送）']
    ];
    past.forEach(function (p) { Agent.log(p[1], p[2], p[3], { at: new Date(p[0]), past: true, silent: true }); });
    Wovra.applyStatePatch(task, { current_status: '等待供应商回复投标邀请', completed: ['已向 3 家供应商发出投标邀请'] });
    save();
    return task;
  },

  now: function () {
    const m = state.metrics;
    if (!m.runStart) m.runStart = Date.now();
    return Date.now() - m.runStart;
  },

  /** 记一笔账：进事件账本、进 Wovra 历史、刷新运行台。 */
  log: function (sys, kind, text, opts) {
    opts = opts || {};
    const task = state.task || Agent.ensureTask();
    const elapsed = opts.past ? null : Agent.now();
    const when = opts.at || new Date(BASE_CLOCK.getTime() + (elapsed || 0));
    const entry = {
      id: state.ledger.length + 1, sys: sys, kind: kind, text: text,
      elapsed: elapsed, date: opts.past ? Wovra.isoSeconds(when).slice(5, 10).replace('-', '/') : '',
      ev: opts.ev || '', base: opts.base || '', past: !!opts.past
    };
    state.ledger.push(entry);
    const detail = (SYS[sys] ? '[' + SYS[sys].name + '] ' : '') + text + (opts.ev ? '（依据：「' + opts.ev + '」）' : '');
    Wovra.record(task, kind, detail, when);
    if (opts.base && BASELINE[opts.base]) {
      state.metrics.manualMin += BASELINE[opts.base].min;
      state.metrics.steps.push(opts.base);
    }
    if (kind === 'human_decision') state.metrics.decisions += 1;
    if (!opts.silent) Agent.changed();
    return entry;
  },

  /** 伙伴把需要人拍板的事挂到「决策升级」，任务进入 blocked。 */
  ask: function (text) {
    const task = state.task || Agent.ensureTask();
    Wovra.applyStatePatch(task, { escalations: [text], current_status: '等待你拍板：' + text });
    Wovra.setStatus(task, 'blocked', Agent.clock());
    Agent.log('you', 'escalation', text);
  },

  /** 你拍板：结案对应的决策升级，任务恢复进行。humanMin 为这次审阅的估算用时。 */
  decide: function (text, match, decision, humanMin) {
    const task = state.task || Agent.ensureTask();
    const patch = { closed: match ? [{ field: 'escalations', match: match }] : [] };
    if (decision) patch.decisions = [decision];
    Wovra.applyStatePatch(task, patch);
    if (!(task.task_state.escalations || []).length) Wovra.setStatus(task, 'in_progress', Agent.clock());
    state.metrics.humanMin += humanMin || 0;
    Agent.log('you', 'human_decision', text);
  },

  patch: function (p) { Wovra.applyStatePatch(state.task || Agent.ensureTask(), p); },
  clock: function () { return new Date(BASE_CLOCK.getTime() + Agent.now()); },

  stage: function (id) {
    const task = state.task || Agent.ensureTask();
    const plan = task.todos.Main;
    if (plan && plan.milestone) {
      if (plan.milestone.id === id) return;
      (plan.steps || []).forEach(function (s) { s.done = true; });
      Wovra.verifyStage(task, 'Main', Agent.clock());
    }
    const def = STAGES.find(function (s) { return s.id === id; });
    if (def) Wovra.startStage(task, 'Main', Object.assign({ seq: STAGES.indexOf(def) + 1 }, def));
  },

  check: function (item) { if (state.task) Wovra.checkItem(state.task, 'Main', item); },

  finishStage: function () {
    const task = state.task;
    if (!task || !task.todos.Main || !task.todos.Main.milestone) return;
    (task.todos.Main.steps || []).forEach(function (s) { s.done = true; });
    Wovra.verifyStage(task, 'Main', Agent.clock());
  },

  /** 计一段伙伴自动处理的实测耗时。 */
  timed: function (ms) { state.metrics.agentMs += ms; },

  changed: function () {
    save();
    Agent.listeners.forEach(function (fn) { try { fn(); } catch (e) { console.error(e); } });
  },

  /** 当前阶段在界面上的状态：done / current / todo */
  stageState: function (id) {
    const task = state.task;
    if (!task || !task.todos.Main) return 'todo';
    const plan = task.todos.Main;
    if ((plan.history || []).some(function (h) { return h.id === id; })) return 'done';
    if (plan.milestone && plan.milestone.id === id) return 'current';
    return 'todo';
  },

  download: function (name, text, type) {
    // 嵌在别的页面里预览时（比如分享链接），浏览器会拦下载：改为弹出全文，可一键复制
    let framed = false;
    try { framed = window.self !== window.parent; } catch (e) { framed = true; }
    if (framed) { Agent.showExport(name, text); return; }
    try {
      const blob = new Blob([text], { type: type || 'text/plain;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 400);
      toast('已导出 ' + name);
    } catch (e) {
      toast('当前环境不支持下载，可在桌面浏览器中导出');
    }
  },

  showExport: function (name, text) {
    Agent.exportText = text;
    openSheet(sheetHead(esc(name), '预览窗口不能直接下载，可以复制全文后另存') +
      '<pre class="export-pre">' + esc(text) + '</pre>' +
      '<div class="sheet-actions"><button class="btn btn-primary btn-block" data-action="copy-export">复制全文</button></div>');
  },

  exportTask: function (what) {
    const task = state.task || Agent.ensureTask();
    if (what === 'report') Agent.download('report.md', Wovra.renderReport(task), 'text/markdown;charset=utf-8');
    else Agent.download('task.json', Wovra.toTaskJSON(task), 'application/json;charset=utf-8');
  }
};

/* ---------- 流程钩子：每一步都留痕 ---------- */
const Hooks = {
  replyArrived: function () {
    Agent.ensureTask();
    Agent.stage('M1');
    Agent.log('mail', 'tool_result', '收到王倩回复：「回复：前海智慧园区项目投标邀请」', { base: 'read_reply' });
    Agent.check('读取回复');
    const ev = Flow.INTENT_EVIDENCE.reply;
    Agent.log('partner', 'agent_note', '研判：意向强，主动约见，已谈到预算口径', { ev: ev[1].evidence });
    Agent.check('研判意向');
    Agent.patch({ completed: ['已研判王倩回复：意向强（3 处原文依据）'] });
    Agent.ask('是否约见王倩？建议 11/12（周四）14:00–16:00');
  },

  agreeMeeting: function () {
    Agent.decide('同意约见，让伙伴安排时间并准备资料', '是否约见王倩', '约见云枢科技王倩', 1);
  },

  scheduleStep: function (i) {
    if (i === 0) Agent.log('cal', 'tool_call', '读取未来 14 天日程，避开 3 个冲突与 2 个跨时区会议');
    if (i === 1) {
      Agent.log('cal', 'tool_result', '11/12（周四）14:00–16:00 双方空闲，已预留', { base: 'find_slot' });
      Agent.check('查询 14 天日程'); Agent.check('给出建议时间');
      Agent.patch({ decisions: ['洽谈时间定为 11/12 14:00–16:00（避开 3 个冲突）'] });
      Agent.stage('M2');
    }
    if (i === 2) {
      Agent.log('opp', 'tool_call', '调取云枢科技企业档案：工商、资质、交付案例、风险记录');
      Agent.check('调取企业档案');
    }
    if (i === 3) {
      Agent.log('partner', 'final_answer', '生成洽谈背景：5 个议题、2 条风险提示、1 份邀约草稿', { base: 'dossier' });
      Agent.check('生成洽谈背景与议程'); Agent.check('起草邀约');
      Agent.patch({ known_issues: ['云枢同时接触天穹数科，需在洽谈中确认排他期'], open_questions: ['联合体还是分包，由洽谈确定'] });
      Agent.ask('审阅洽谈背景，确认后发送邀约');
    }
  },

  inviteSent: function () {
    Agent.decide('审阅洽谈背景，同意发送邀约', '审阅洽谈背景', '邀约按 11/12 14:00 发出，林小雨同行', 5);
    Agent.log('mail', 'tool_call', '发送邀约给王倩（邮件 + 企业微信同步）', { base: 'invite' });
    Agent.check('发送邀约');
    Agent.patch({ current_status: '等待王倩确认时间' });
  },

  confirmed: function () {
    Agent.log('mail', 'tool_result', '王倩确认 11/12 14:00，并安排技术负责人周衡参加');
    Agent.check('等待对方确认');
    Agent.stage('M3');
    Agent.log('travel', 'tool_call', '按 11 月差旅标准检索协议价航班与酒店：3 个航班、3 家酒店');
    Agent.check('检索协议价机酒');
    Agent.ask('选择机票与酒店方案');
  },

  bookingConfirmed: function () {
    const f = flightById(state.selectedFlight), h = hotelById(state.selectedHotel);
    Agent.decide('选定 ' + f.airline + ' ' + f.outCode + ' 与' + h.name, '选择机票与酒店', '去程 ' + f.outCode + '，住' + h.name, 2);
  },

  orchStep: function (i) {
    const f = flightById(state.selectedFlight), h = hotelById(state.selectedHotel), t = bookingTotals();
    const steps = [
      ['travel', '出票 ' + f.outCode + ' / ' + f.backCode + '，预订' + h.name + ' 1 晚', 'book', '出票与订房'],
      ['car', '预约两地接送：11/12 06:20 静安 → 虹桥，10:55 宝安 → 酒店', 'car', '预约接送'],
      ['oa', '填报出差申请 BT-20261112-018，提交张明远审批', 'oa', '填报出差申请'],
      ['im', '向张明远、林小雨、周晨同步行程与洽谈要点', 'notify', '同步上级与项目组'],
      ['meet', '预约 11/10 行前对齐会、11/12 洽谈会', 'meeting', '预约会议'],
      ['fin', '预填报销单 ¥' + t.oa.toLocaleString('en-US') + '，发票待归集', 'expense', '预填报销'],
      ['cal', '写入 4 个日程：行前会、航班、洽谈、返程', 'calendar', '写入日历']
    ];
    const s = steps[i];
    if (!s) return;
    Agent.log(s[0], 'tool_call', s[1], { base: s[2] });
    Agent.check(s[3]);
  },

  orchDone: function () {
    Agent.patch({ completed: ['机酒、接送、OA、通讯、会议、报销、日历 7 项协同完成'], current_status: '深圳洽谈准备就绪，等待出行' });
    Agent.log('partner', 'final_answer', '7 项协同全部完成，OA 审批进度会自动同步到项目群');
    Agent.finishStage();
  }
};
