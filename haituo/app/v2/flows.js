/* ================================================================== *
 *  自动流程：排期、跨系统协同、改期自愈。每一步都通过 Hooks 记账。
 * ================================================================== */

function once(key, fn) {
  state.once = state.once || {};
  if (state.once[key]) return false;
  state.once[key] = true;
  fn();
  return true;
}

// 幂等包装：快进、跳步、重复渲染都不会重复记账
['replyArrived', 'agreeMeeting', 'inviteSent', 'confirmed', 'bookingConfirmed', 'orchDone'].forEach(function (name) {
  const fn = Hooks[name];
  Hooks[name] = function () { return once(name, fn); };
});
['scheduleStep', 'orchStep'].forEach(function (name) {
  const fn = Hooks[name];
  Hooks[name] = function (i) { return once(name + i, function () { fn(i); }); };
});
// 演示中途跳到改期时，协同动画可能还没走完：先补记剩下的步骤，账本与人工基线和完整演示一致
(function () {
  const done = Hooks.orchDone;
  Hooks.orchDone = function () {
    for (let i = 0; i < 7; i++) Hooks.orchStep(i);
    return done();
  };
})();

/* ---------- 行程方案：原计划 / 改期方案 A（当天往返）/ 方案 B（提前一天到） ---------- */
function currentPlan() {
  return state.resched && state.resched.applied ? state.resched.choice : 'base';
}
function meetingDateLabel(plan) {
  plan = plan || currentPlan();
  return plan === 'base' ? '11/12' : '11/13';
}
function meetingSlotText(plan) {
  plan = plan || currentPlan();
  return plan === 'base' ? '11 月 12 日（周四）14:00–16:00' : '11 月 13 日（周五）14:00–16:00';
}

function bookingTotalsFor(plan) {
  const f = flightById(state.selectedFlight);
  const h = hotelById(state.selectedHotel);
  const nights = plan === 'a' ? 0 : 1;
  const days = plan === 'a' ? 1 : 2;
  const car = state.transfer ? DATA.transfer : 0;
  const hotel = h.price * nights;
  const subsidy = 150 * days;
  const total = f.price + hotel + car;
  return { flight: f.price, hotel: hotel, car: car, total: total, subsidy: subsidy, nights: nights, days: days, oa: total + subsidy };
}
function bookingTotals() { return bookingTotalsFor(currentPlan()); }

function tripDays() {
  const f = flightById(state.selectedFlight), h = hotelById(state.selectedHotel);
  const plan = currentPlan();
  const carOut = ['06:20', '周师傅 · 别克 GL8', '静安寺 → 虹桥机场 T2 · 沪A·8D2K5', '企业用车', 'car'];
  const flightOut = [f.out, f.airline + ' ' + f.outCode + ' · 经济舱', '上海虹桥 T2 → 深圳宝安 T3 · 已值机选座', '航班', 'plane'];
  const flightBack = [f.back, f.airline + ' ' + f.backCode + ' · 经济舱', '深圳宝安 T3 → 上海虹桥 T2', '返程', 'plane'];
  const carHome = ['21:00', '周师傅 · 别克 GL8', '虹桥 T2 → 静安寺', '接机', 'car'];
  const meeting = ['14:00', '云枢科技项目洽谈', '深圳南山 · 科苑路 8 号 T3 栋 12F · 王倩、周衡', '核心会议', 'users'];
  const carBack = ['16:30', '李师傅 · 比亚迪汉', '云枢总部 → 深圳宝安 T3', '送机', 'car'];
  if (plan === 'a') {
    return [{ date: '11 月 13 日', label: '周五 · 当天往返', events: [
      carOut, flightOut,
      ['10:55', '李师傅 · 比亚迪汉', '深圳宝安 T3 → 云枢科技深圳总部 · 粤B·F21Q8', '接机', 'car'],
      ['12:00', '与林小雨午餐碰头', '云枢总部附近 · 过一遍议程与报价边界', '内部', 'coffee'],
      meeting, carBack, flightBack, carHome
    ] }];
  }
  const day1 = [carOut, flightOut,
    ['10:55', '李师傅 · 比亚迪汉', '深圳宝安 T3 → ' + h.name + ' · 粤B·F21Q8', '接机', 'car'],
    ['11:30', h.name + ' · 高级大床房', h.distance + ' · 企业协议价 · 含双早', '入住', 'bed']];
  if (plan === 'b') {
    day1.push(['15:00', '技术交接会（提前）', '云枢总部 · 周衡 · 接口与数据边界确认', '会议', 'users']);
    day1.push(['18:00', '与林小雨复盘', '酒店行政酒廊 · 30 分钟', '内部', 'coffee']);
    return [
      { date: '11 月 12 日', label: '周四 · 深圳 23°C 多云', events: day1 },
      { date: '11 月 13 日', label: '周五 · 洽谈与返程', events: [['12:00', '酒店退房', '已预约延迟退房至 12:00 · 可寄存行李', '酒店', 'bed'], meeting, carBack, flightBack, carHome] }
    ];
  }
  day1.push(meeting);
  day1.push(['18:00', '与林小雨复盘', '酒店行政酒廊 · 30 分钟', '内部', 'coffee']);
  return [
    { date: '11 月 12 日', label: '周四 · 深圳 23°C 多云', events: day1 },
    { date: '11 月 13 日', label: '周五 · 返程', events: [
      ['09:30', '酒店退房', '可寄存行李 · 已预约延迟退房至 14:00', '酒店', 'bed'],
      ['15:30', '技术交接会', '云枢总部 · 周衡 · 接口与数据边界确认', '会议', 'users'],
      carBack, flightBack, carHome] }
  ];
}

/* ---------- 自动排期（替换初版，逐步记账） ---------- */
async function runSchedulingSequence() {
  const token = ++schedulingToken;
  const steps = Array.from(document.querySelectorAll('.process-step'));
  if (!steps.length) return;
  const durations = [850, 900, 1200, 1050];
  const started = performance.now();
  function setActive(i) {
    steps.forEach(function (el, idx) {
      el.classList.toggle('active', idx === i);
      el.classList.toggle('done', idx < i);
      const ico = el.querySelector('.step-ico');
      if (ico) ico.innerHTML = icon(idx < i ? 'check' : (idx === i ? 'refresh' : 'clock'), idx === i ? 'spin-slow' : 'ic-sm');
    });
  }
  for (let i = 0; i < steps.length; i++) {
    if (token !== schedulingToken || routeInfo().page !== 'scheduling') return;
    setActive(i);
    await sleep(durations[i]);
    if (token !== schedulingToken || routeInfo().page !== 'scheduling') return;
    steps[i].classList.add('done');
    steps[i].classList.remove('active');
    const ico = steps[i].querySelector('.step-ico');
    if (ico) ico.innerHTML = icon('check', 'ic-sm');
    Hooks.scheduleStep(i);
  }
  Agent.timed(performance.now() - started);
  const title = document.getElementById('schedule-title');
  const lede = document.getElementById('schedule-lede');
  if (title) title.textContent = '洽谈背景已准备好';
  if (lede) lede.textContent = '正在打开审阅页…';
  state.flow = 'briefReady';
  save();
  await sleep(620);
  if (token !== schedulingToken) return;
  nav('#/brief', { replace: true });
}

/* ---------- 跨系统协同（替换初版，逐步记账） ---------- */
async function runOrchestration() {
  const token = ++orchestrationToken;
  const steps = Array.from(document.querySelectorAll('.orch-step'));
  const bar = document.getElementById('orch-bar');
  const num = document.getElementById('orch-progress-num');
  if (!steps.length) return;
  const started = performance.now();
  for (let i = 0; i < steps.length; i++) {
    if (token !== orchestrationToken || routeInfo().page !== 'orchestrate') return;
    const el = steps[i];
    el.classList.remove('pending');
    el.classList.add('running');
    const stateEl = el.querySelector('.step-state');
    if (stateEl) stateEl.innerHTML = '<span class="mini-spin"></span>同步中';
    await sleep(i === 2 ? 700 : 540);
    if (token !== orchestrationToken || routeInfo().page !== 'orchestrate') return;
    el.classList.remove('running');
    el.classList.add('done');
    if (stateEl) stateEl.innerHTML = icon('check') + '完成';
    if (bar) bar.style.width = Math.round(((i + 1) / steps.length) * 100) + '%';
    if (num) num.textContent = (i + 1) + ' / ' + steps.length;
    Hooks.orchStep(i);
  }
  Agent.timed(performance.now() - started);
  await sleep(450);
  if (token !== orchestrationToken) return;
  state.orchestrationSeen = true;
  Hooks.orchDone();
  save();
  pushNotification({ key: 'trip-ready', icon: 'check', title: '差旅协同已全部完成', text: '机票、酒店、OA、会议与报销单已就位', route: '#/trip' });
  renderApp({ keepScroll: true });
  toast('7 项协同已完成');
}

/* ---------- 改期自愈 ---------- */
const RESCHED_CONFIRMED = { time: '11/12（周四）14:00–16:00', location: '云枢科技深圳总部' };

function rescheduleBrief() {
  const r = state.resched || {};
  if (r.brief) return r.brief;
  return Flow.briefFor(Flow.MAILS.reschedule);
}

function simulateReschedule() {
  if (state.flow !== 'done') { toast('先完成机酒与协同，再演示对方改期'); return; }
  if (!state.orchestrationSeen) { state.orchestrationSeen = true; Hooks.orchDone(); }
  if (state.resched && state.resched.stage !== 'none') { nav('#/reschedule'); return; }
  state.resched = { stage: 'received', choice: 'a', applied: false, source: 'offline', brief: null };
  once('reschedReceived', function () {
    Agent.stage('M4');
    Wovra.applyStatePatch(state.task, { is_done: false });
    Wovra.setStatus(state.task, 'in_progress', Agent.clock());
    Agent.log('mail', 'tool_result', '收到王倩来信：「关于 11 月 12 日洽谈时间的调整」', { base: 'rs_read' });
    const changes = Flow.compareMeeting(RESCHED_CONFIRMED, rescheduleBrief());
    Agent.log('partner', 'agent_note', '比对：洽谈改到 11/13（周五）14:00–16:00，地点与参会人不变', { ev: changes[0] ? changes[0].evidence : '' });
    Agent.check('识别改期');
    Agent.log('partner', 'agent_note', '影响评估：机票、酒店、接送、OA、会议、日历、报销 7 处需要调整');
    Agent.check('评估影响');
    Agent.ask('选择改期方案（推荐 A：11/13 当天往返）');
  });
  pushNotification({ key: 'resched', icon: 'mail', title: '王倩：洽谈想改到 11/13', text: '周衡 12 日下午要陪客户验收，提议 11/13（周五）14:00–16:00', route: '#/reschedule' });
  save();
  if (['home', 'trip', 'work'].indexOf(routeInfo().page) >= 0) renderApp({ keepScroll: true });
  setTimeout(function () {
    showBanner({ route: '#/reschedule', label: '海拓伙伴 · 改期提醒', text: '<b>王倩</b>想把洽谈改到 11 月 13 日（周五）14:00，伙伴已评估影响并准备了两个方案。', cta: '查看调整方案' });
  }, 200);
}

function replanOptions() {
  const h = hotelById(state.selectedHotel);
  const before = bookingTotalsFor('base');
  const a = bookingTotalsFor('a');
  return {
    a: {
      key: 'a', title: '方案 A · 11/13 当天往返', badge: '推荐',
      sub: '去程改签到 11/13 同一航班，退订酒店，少出差一晚',
      delta: before.oa - a.oa,
      deltaText: '省 ¥' + (before.oa - a.oa).toLocaleString('en-US'),
      items: [
        ['meet', '会议', '洽谈改到 11/13 14:00，给王倩、周衡、林小雨更新邀请'],
        ['travel', '商旅', '去程改签至 11/13（协议价改签 ¥0），退订 ' + h.name + '（免费取消）'],
        ['car', '出行', '两段接送顺延到 11/13，10:55 直接送到云枢总部'],
        ['oa', 'OA', '出差申请改为当日往返，预算 ¥' + before.oa.toLocaleString('en-US') + ' → ¥' + a.oa.toLocaleString('en-US') + '，提交变更审批'],
        ['cal', '日历', '航班、洽谈移到 11/13，删除酒店入住'],
        ['im', '通讯', '通知项目群与张明远：洽谈改期，行程已调整'],
        ['fin', '财务', '报销预填更新：酒店移除，补贴 2 天 → 1 天']
      ]
    },
    b: {
      key: 'b', title: '方案 B · 保持行程，提前一天到', badge: '更从容',
      sub: '机票酒店不动，11/12 下午先开技术交接会',
      delta: 0, deltaText: '费用不变',
      items: [
        ['meet', '会议', '洽谈改到 11/13 14:00；技术交接会提前到 11/12 15:00'],
        ['travel', '商旅', '机票与酒店保持不变，无需改签'],
        ['car', '出行', '接送时间不变'],
        ['oa', 'OA', '出差事由备案更新，金额不变，无需重新审批'],
        ['cal', '日历', '洽谈移到 11/13，新增 11/12 15:00 技术交接会'],
        ['im', '通讯', '通知项目群与张明远：洽谈改期，行程不变'],
        ['fin', '财务', '报销预填不变']
      ]
    }
  };
}

function confirmReplan() {
  const r = state.resched;
  if (!r || r.stage !== 'received') return;
  const opt = replanOptions()[r.choice];
  Agent.decide('选择' + opt.title, '选择改期方案', '改期采用' + opt.title, 1);
  r.stage = 'replanning';
  save();
  nav('#/replan');
}

async function runReplan() {
  const r = state.resched;
  if (!r || r.stage !== 'replanning') return;
  const token = ++orchestrationToken;
  const steps = Array.from(document.querySelectorAll('.orch-step'));
  const bar = document.getElementById('orch-bar');
  const num = document.getElementById('orch-progress-num');
  const opt = replanOptions()[r.choice];
  const credit = r.choice === 'a'
    ? { meet: 'rs_meet', travel: 'rs_travel', car: 'rs_car', oa: 'rs_oa', fin: 'rs_misc' }
    : { meet: 'rs_meet', oa: 'rs_oa', cal: 'rs_misc' };
  const started = performance.now();
  for (let i = 0; i < steps.length; i++) {
    if (token !== orchestrationToken || routeInfo().page !== 'replan') return;
    const el = steps[i];
    el.classList.remove('pending');
    el.classList.add('running');
    const stateEl = el.querySelector('.step-state');
    if (stateEl) stateEl.innerHTML = '<span class="mini-spin"></span>调整中';
    await sleep(520);
    if (token !== orchestrationToken || routeInfo().page !== 'replan') return;
    el.classList.remove('running');
    el.classList.add('done');
    if (stateEl) stateEl.innerHTML = icon('check') + '完成';
    if (bar) bar.style.width = Math.round(((i + 1) / steps.length) * 100) + '%';
    if (num) num.textContent = (i + 1) + ' / ' + steps.length;
    const item = opt.items[i];
    once('replan' + i, function () {
      Agent.log(item[0], 'tool_call', item[2], { base: credit[item[0]] || '' });
    });
  }
  Agent.timed(performance.now() - started);
  await sleep(380);
  if (token !== orchestrationToken) return;
  r.stage = 'done';
  r.applied = true;
  if (r.choice === 'a') { state.oaApproved = false; state.oaChange = true; }
  once('replanDone', function () {
    Agent.check('执行调整');
    Agent.patch({
      decisions: ['洽谈改至 11/13 14:00–16:00，采用' + opt.title],
      completed: ['改期后 7 处安排已同步更新'], is_done: true,
      current_status: '洽谈改至 11/13 14:00，行程已调整'
    });
    Agent.log('partner', 'final_answer', '改期处理完成：7 处安排已更新，' + opt.deltaText);
    Agent.finishStage();
  });
  save();
  pushNotification({ key: 'replan-done', icon: 'check', title: '改期已处理', text: '洽谈改到 11/13 14:00，' + opt.deltaText, route: '#/trip' });
  renderApp({ keepScroll: true });
  toast('改期已处理，' + opt.deltaText);
}

/* ---------- 快进：演示控制跳步时，按顺序补齐账本 ---------- */
function fastForward(target) {
  Agent.ensureTask();
  if (FLOW_LEVEL[target] >= FLOW_LEVEL.replied) Hooks.replyArrived();
  if (FLOW_LEVEL[target] >= FLOW_LEVEL.briefReady) { Hooks.agreeMeeting(); [0, 1, 2, 3].forEach(function (i) { Hooks.scheduleStep(i); }); }
  if (FLOW_LEVEL[target] >= FLOW_LEVEL.invited) Hooks.inviteSent();
  if (FLOW_LEVEL[target] >= FLOW_LEVEL.confirmed) Hooks.confirmed();
  if (FLOW_LEVEL[target] >= FLOW_LEVEL.done) Hooks.bookingConfirmed();
}
