/* ================================================================== *
 *  v2 页面：带原文依据的回复研判、改期自愈、伙伴对话，以及随改期联动的行程页
 * ================================================================== */

function mailBody(key) {
  const text = Flow.MAILS[key] || '';
  const cut = text.indexOf('\n\n');
  return cut >= 0 ? text.slice(cut + 2) : text;
}

/** 把依据句标进原文：同一段文字可同时属于多条依据。 */
function markEvidence(text, evs) {
  const n = text.length;
  const cover = new Array(n);
  for (let i = 0; i < n; i++) cover[i] = [];
  evs.forEach(function (e) {
    if (!e.evidence) return;
    const at = text.indexOf(e.evidence);
    if (at < 0) return;
    for (let k = at; k < at + e.evidence.length; k++) cover[k].push(e.id);
  });
  let html = '', k = 0;
  while (k < n) {
    const ids = cover[k].join(' ');
    let j = k + 1;
    while (j < n && cover[j].join(' ') === ids) j++;
    const seg = esc(text.slice(k, j)).replace(/\n/g, '<br>');
    html += ids ? '<mark class="ev" data-ev="' + ids + '">' + seg + '</mark>' : seg;
    k = j;
  }
  return html;
}

function flashEvidence(id) {
  const marks = Array.from(document.querySelectorAll('mark.ev')).filter(function (m) { return (m.dataset.ev || '').split(' ').indexOf(id) >= 0; });
  if (!marks.length) return;
  marks.forEach(function (m) { m.classList.remove('flash'); void m.offsetWidth; m.classList.add('flash'); });
  Stage.reveal(marks[0]);
  setTimeout(function () { marks.forEach(function (m) { m.classList.remove('flash'); }); }, 2600);
}

function replyBrief() {
  if (state.replyBrief && state.replyBriefSource === 'online') return state.replyBrief;
  return Flow.briefFor(Flow.MAILS.reply);
}

function maybeFetchReplyBrief() {
  if (!useOnline() || state.replyBriefSource === 'online' || ui.replyFetching) return;
  ui.replyFetching = true;
  Online.brief(Flow.MAILS.reply).then(function (d) {
    state.replyBrief = Flow.normalizeBrief(d.brief, Flow.MAILS.reply);
    state.replyBriefSource = 'online';
    Agent.log('partner', 'agent_note', Online.label() + ' 抽取洽谈要点：时间「' + state.replyBrief.time.text + '」，地点「' + state.replyBrief.location.text + '」', { ev: state.replyBrief.time.evidence });
    if (routeInfo().page === 'reply') renderApp({ keepScroll: true });
  }).catch(function (e) {
    toast(e.message + '，已使用离线规则');
  }).finally(function () { ui.replyFetching = false; });
}

function extractRows(brief, keys, prefix) {
  return keys.map(function (key) {
    const f = brief[key];
    const unknown = !f.evidence;
    return '<div class="info-row x-row"><span class="label">' + Flow.captions[key] + '</span><span class="value">' +
      (unknown ? '<span class="unknown">邮件未提及，待确认</span>' : esc(f.text) +
        '<button class="ev-chip" data-action="ev" data-ev="' + prefix + key + '">' + icon('search', 'ic-sm') + '原文</button>') +
      '</span></div>';
  }).join('');
}

function renderReply() {
  ensureReplyFlow();
  maybeFetchReplyBrief();
  const supplier = DATA.supplier;
  const flow = state.flow;
  let dock = '';
  if (flow === 'replied') {
    dock = '<div class="dock-inner"><button class="btn btn-outline" style="flex:0 0 105px" data-action="decline-invite">先不约</button>' +
      '<button class="btn btn-primary" style="flex:1" data-action="start-schedule">' + icon('calendar') + '是，帮我约</button></div>' +
      '<div class="dock-note">伙伴会先查日程，再整理洽谈背景给你审阅</div>';
  } else if (flow === 'briefReady') {
    dock = '<div class="dock-inner"><a class="btn btn-primary" href="#/brief">' + icon('file') + '审阅洽谈背景</a></div><div class="dock-note">资料已备好，发送前由你确认</div>';
  } else if (flow === 'invited') {
    dock = '<div class="dock-inner"><a class="btn btn-primary" href="#/brief">' + icon('clock') + '查看邀约状态</a></div>';
  } else if (flow === 'confirmed') {
    dock = '<div class="dock-inner"><a class="btn btn-primary" href="#/travel-plans">' + icon('plane') + '安排机酒与行程</a></div>';
  } else if (flow === 'done') {
    dock = '<div class="dock-inner"><a class="btn btn-primary" href="#/trip">' + icon('route') + '查看完整行程</a></div>';
  }
  const brief = replyBrief();
  const online = state.replyBriefSource === 'online';
  const intents = Flow.INTENT_EVIDENCE.reply;
  const evs = intents.map(function (x, i) { return { id: 'i' + i, evidence: x.evidence }; })
    .concat(['time', 'location', 'agenda', 'pending'].map(function (k) { return { id: 'f-' + k, evidence: brief[k].evidence }; }));
  const question = flow === 'done' ? '这一程，已经安排妥当。' : (flow === 'confirmed' ? '时间定了，接下来交给我。' : (flow === 'briefReady' ? '背景资料已经备好。' : (flow === 'invited' ? '邀约已发出，等一个确认。' : '云枢科技，愿意深入聊。')));

  return detailHead('商机回复', { sub: '来自云枢科技', right: '<button class="head-btn plain" data-action="reply-more" aria-label="更多">' + icon('more') + '</button>' }) +
    '<div class="page reply-page">' +
    '<div class="detail-hero">' +
    '<div class="sender-card"><div class="avatar coral">王</div>' +
    '<div class="grow"><div class="name">王倩 <span class="verified" title="企业实名">' + icon('shield') + '</span></div><div class="role">' + supplier.role + ' · ' + supplier.short + '</div></div>' +
    '<div class="actions"><button class="round-btn" data-action="toast" data-text="演示版：已准备好拨号" aria-label="电话">' + icon('phone') + '</button>' +
    '<button class="round-btn" data-action="toast" data-text="演示版：邮件入口已打开" aria-label="邮件">' + icon('mail') + '</button></div></div>' +
    '<div class="agent-question"><div class="q">' + question + '</div><div class="sub">' + (flow === 'done' ? '机票、酒店、OA 与日程均已同步。' : '王倩 · 商务总监 · 今天 09:32') + '</div></div>' +
    '</div>' +

    '<section class="detail-section"><div class="reply-summary"><div class="label">' + icon('spark') + '伙伴摘要</div>' +
    '<p>对方意向明确，主动提出线下会面，关注<b>集成边界、合作方式、交付节奏和预算口径</b>。11/12 下午你正好有空，建议直接约。</p></div></section>' +

    '<section class="detail-section"><div class="detail-section-head"><h3>伙伴研判</h3><span>每条都能在原文里找到</span></div>' +
    '<div class="ai-analysis"><div class="analysis-list">' + intents.map(function (x, i) {
      return '<div class="item"><span class="lead">' + x.label + '</span><div>' + x.text +
        '<button class="ev-chip dark" data-action="ev" data-ev="i' + i + '">' + icon('search', 'ic-sm') + '原文</button></div></div>';
    }).join('') +
    '<div class="item risk"><span class="lead">留意</span><div>天穹数科也在接触云枢，见面时把<b>排他期</b>谈清楚。<span class="src">来源：商机情报</span></div></div>' +
    '</div></div></section>' +

    '<section class="detail-section"><div class="detail-section-head"><h3>伙伴提取</h3><span class="src-tag ' + (online ? 'online' : '') + '">' + (online ? Online.label() : '离线规则') + '</span></div>' +
    '<div class="info-list extract">' + extractRows(brief, ['time', 'location', 'agenda', 'pending', 'materials'], 'f-') + '</div>' +
    '<p class="extract-note">' + icon('shield', 'ic-sm') + '依据必须能在邮件里逐字找到，找不到的一律标「待确认」。</p></section>' +

    '<section class="detail-section"><div class="reply-message">' +
    '<div class="quote-line">原文 · 回复：前海智慧园区项目投标邀请</div>' +
    '<div class="body">' + markEvidence(mailBody('reply'), evs) + '</div>' +
    '<div class="time">' + icon('clock') + '09:32 · 通过海拓邮箱收到</div>' +
    '</div></section>' +

    '<section class="detail-section"><div class="slot-card">' +
    '<div class="row between"><h3 style="font-size:13.5px;font-weight:650">伙伴建议的洽谈时间</h3><span class="status-pill green">日程空闲</span></div>' +
    '<div class="slot-time"><div class="date-block"><div class="month">11 月</div><div class="day">12</div></div>' +
    '<div class="slot-main"><div class="time">周四 14:00 – 16:00</div><div class="where">' + supplier.address + '</div>' +
    '<div class="free">' + icon('check') + '已避开 3 个冲突 · 预留 2 小时</div></div></div>' +
    '</div></section>' +

    (flow === 'briefReady' ? '<section class="detail-section"><div class="confirmed-card"><div class="confirm-check">' + icon('lock') + '</div><div><h4>已预留时间，尚未发送邀约</h4><p>审阅洽谈背景后，即可一键发给王倩。</p></div></div></section>' : '') +
    ((flow === 'confirmed' || flow === 'done') ? '<section class="detail-section"><div class="confirmed-card"><div class="confirm-check">' + icon('check') + '</div><div><h4>王倩已确认 11 月 12 日 14:00</h4><p>行程与协同已就绪，可以随时查看。</p></div></div></section>' : '') +
    '<div class="action-dock">' + dock + '</div>' +
    '</div>';
}

/* ---------- 改期 ---------- */
function maybeFetchRescheduleBrief() {
  const r = state.resched;
  if (!r || !useOnline() || r.source === 'online' || ui.reschedFetching) return;
  ui.reschedFetching = true;
  Online.brief(Flow.MAILS.reschedule).then(function (d) {
    r.brief = Flow.normalizeBrief(d.brief, Flow.MAILS.reschedule);
    r.source = 'online';
    save();
    if (routeInfo().page === 'reschedule') renderApp({ keepScroll: true });
  }).catch(function (e) { toast(e.message + '，已使用离线规则'); })
    .finally(function () { ui.reschedFetching = false; });
}

function renderReschedule() {
  const r = state.resched;
  if (!r || r.stage === 'none') {
    return detailHead('对方改期') + '<div class="empty-state"><div class="empty-ico">' + icon('calendar') + '</div><h3>目前没有改期</h3>' +
      '<p>行程排好后，如果供应商来信改时间，伙伴会在这里给出调整方案。</p>' +
      (state.flow === 'done' ? '<button class="btn btn-primary mt-18" data-action="simulate-reschedule">' + icon('mail') + '演示：王倩来信改期</button>' : '<a class="btn btn-primary mt-18" href="#/home">回到伙伴首页</a>') + '</div>';
  }
  maybeFetchRescheduleBrief();
  const brief = rescheduleBrief();
  const changes = Flow.compareMeeting(RESCHED_CONFIRMED, brief);
  const opts = replanOptions();
  const choice = opts[r.choice] ? r.choice : 'a';
  const opt = opts[choice];
  const applied = r.applied;
  const evs = [{ id: 'r-time', evidence: brief.time.evidence }, { id: 'r-loc', evidence: brief.location.evidence }, { id: 'r-agenda', evidence: brief.agenda.evidence }];
  const timeChange = changes.find(function (c) { return c.key === 'time'; });
  let dock;
  if (r.stage === 'received') {
    dock = '<div class="dock-inner"><button class="btn btn-primary" style="flex:1" data-action="confirm-replan">' + icon('check') + '按' + opt.title.split(' · ')[0] + '调整</button></div>' +
      '<div class="dock-note">确认后伙伴会同步改 7 处安排，你不用逐个系统操作</div>';
  } else if (r.stage === 'replanning') {
    dock = '<div class="dock-inner"><a class="btn btn-primary" href="#/replan">' + icon('refresh') + '查看调整进度</a></div>';
  } else {
    dock = '<div class="dock-inner"><a class="btn btn-primary" href="#/trip">' + icon('route') + '查看新行程</a></div>';
  }
  return detailHead('对方改期', { sub: '来自云枢科技 王倩' }) +
    '<div class="page reply-page">' +
    '<div class="detail-hero"><div class="agent-question"><div class="q">' + (applied ? '改期已经处理好了。' : '王倩想换个时间，影响我已经算好了。') + '</div>' +
    '<div class="sub">' + (applied ? '新时间 11 月 13 日 14:00，7 处安排已同步' : '比对了新旧时间，地点和参会人都没变') + '</div></div></div>' +

    '<section class="detail-section"><div class="diff-card">' +
    '<div class="diff-row"><span class="label">洽谈时间</span><div class="diff-val"><s>' + RESCHED_CONFIRMED.time + '</s>' +
    '<b>' + esc(timeChange ? timeChange.to : brief.time.text) + '</b></div>' +
    '<button class="ev-chip" data-action="ev" data-ev="r-time">' + icon('search', 'ic-sm') + '原文</button></div>' +
    '<div class="diff-row same"><span class="label">地点</span><div class="diff-val"><span>不变 · 云枢科技深圳总部</span></div>' +
    '<button class="ev-chip" data-action="ev" data-ev="r-loc">' + icon('search', 'ic-sm') + '原文</button></div>' +
    '<div class="diff-row same"><span class="label">议题与参会</span><div class="diff-val"><span>不变 · 王倩、周衡参加</span></div>' +
    '<button class="ev-chip" data-action="ev" data-ev="r-agenda">' + icon('search', 'ic-sm') + '原文</button></div>' +
    '<p class="diff-src">识别来源：' + (r.source === 'online' ? Online.label() : '离线规则') + ' · 依据逐字取自来信</p>' +
    '</div></section>' +

    '<section class="detail-section"><div class="detail-section-head"><h3>' + (applied ? '已采用的方案' : '伙伴给的两个方案') + '</h3><span>' + (applied ? '已执行' : '选一个') + '</span></div>' +
    '<div class="option-list" style="padding:0">' + ['a', 'b'].filter(function (k) { return !applied || k === choice; }).map(function (k) {
      const o = opts[k];
      const sel = k === choice;
      return '<button class="option-card plan-opt ' + (sel ? 'selected' : '') + '" data-action="choose-replan" data-id="' + k + '"' + (applied ? ' disabled' : '') + '>' +
        '<div class="option-inner"><div class="option-main"><div class="opt-title">' + o.title + ' <span class="tag ' + (k === 'a' ? 'gold' : 'stone') + '">' + o.badge + '</span></div>' +
        '<div class="opt-sub" style="font-size:10.5px;margin-top:5px">' + o.sub + '</div></div>' +
        '<div class="option-price"><div class="price delta">' + o.deltaText + '</div></div>' +
        '<span class="select-dot">' + icon('check') + '</span></div></button>';
    }).join('') + '</div></section>' +

    '<section class="detail-section"><div class="detail-section-head"><h3>会改动的 7 处</h3><span>' + opt.title.split(' · ')[0] + '</span></div>' +
    '<div class="list-card impact">' + opt.items.map(function (it) {
      const sys = SYS[it[0]];
      return '<div class="list-row"><span class="imp-ico">' + icon(sys.icon, 'ic-sm') + '</span><div class="grow"><div class="row-title">' + it[1] + '</div><div class="row-sub">' + esc(it[2]) + '</div></div>' +
        (applied ? '<span class="status-pill green">已更新</span>' : '') + '</div>';
    }).join('') + '</div></section>' +

    '<section class="detail-section"><div class="reply-message"><div class="quote-line">原文 · 关于 11 月 12 日洽谈时间的调整</div>' +
    '<div class="body">' + markEvidence(mailBody('reschedule'), evs) + '</div>' +
    '<div class="time">' + icon('clock') + '11/09 18:20 · 通过海拓邮箱收到</div></div></section>' +
    '<div class="action-dock">' + dock + '</div>' +
    '</div>';
}

function renderReplan() {
  const r = state.resched;
  if (!r || (r.stage !== 'replanning' && r.stage !== 'done')) {
    return detailHead('改期调整') + '<div class="empty-state"><div class="empty-ico">' + icon('refresh') + '</div><h3>还没有要调整的安排</h3><p>先在改期页选一个方案。</p><a class="btn btn-primary mt-18" href="#/reschedule">查看改期</a></div>';
  }
  const opt = replanOptions()[r.choice];
  const done = r.stage === 'done';
  return detailHead('改期调整', { right: done ? '<a class="head-btn plain" href="#/home" aria-label="完成">' + icon('check') + '</a>' : '<span class="head-btn plain"></span>' }) +
    '<div class="page orch-page">' +
    '<section class="orch-hero"><div class="kicker">' + (done ? '改期已处理' : '改期调整中') + '</div>' +
    '<h1>' + (done ? '改期已经处理好。' : '正在按' + opt.title.split(' · ')[0] + '调整安排。') + '</h1>' +
    '<p>' + esc(opt.sub) + '</p>' +
    '<div class="orch-progress"><span class="num" id="orch-progress-num">' + (done ? '7 / 7' : '0 / 7') + '</span><div class="bar"><i id="orch-bar" style="width:' + (done ? '100%' : '0') + '"></i></div><span class="num">7 处</span></div>' +
    '</section>' +
    '<div class="orch-list">' + opt.items.map(function (it) {
      const sys = SYS[it[0]];
      return '<div class="orch-step ' + (done ? 'done' : 'pending') + '"><div class="step-module tint-' + ({ meet: 'indigo', travel: 'blue', car: 'sand', oa: 'violet', cal: 'green', im: 'teal', fin: 'gold' })[it[0]] + '">' + icon(sys.icon) + '</div>' +
        '<div class="step-body"><h4>海拓' + it[1] + '</h4><p>' + esc(it[2]) + '</p></div><div class="step-state">' + (done ? icon('check') + '完成' : '待处理') + '</div></div>';
    }).join('') + '</div>' +
    (done ? '<section class="detail-section">' + valueCard('resched') + '</section>' : '') +
    '<div class="orch-actions" style="display:' + (done ? 'flex' : 'none') + '">' +
    '<a class="btn btn-primary" href="#/trip">' + icon('route') + '查看新行程</a><a class="btn btn-soft" href="#/home">回到伙伴首页</a></div>' +
    '<div class="about-foot">以上操作均在演示环境中模拟完成 · 无真实改签</div>' +
    '</div>';
}

function afterReplan() {
  if (state.resched && state.resched.stage === 'replanning') runReplan();
}

/* ---------- 自动协同页（初版基础上加价值卡） ---------- */
function renderOrchestrate() {
  if (state.flow !== 'done') {
    return detailHead('自动协同') +
      '<div class="empty-state"><div class="empty-ico">' + icon('spark') + '</div><h3>还没有待协同的行程</h3><p>先确认机酒方案，伙伴才能开始安排。</p>' +
      (atLeast('confirmed') ? '<a class="btn btn-primary mt-18" href="#/travel-plans">去确认机酒</a>' : '<a class="btn btn-primary mt-18" href="#/brief">查看洽谈背景</a>') + '</div>';
  }
  const seen = state.orchestrationSeen;
  const steps = orchSteps();
  return detailHead('自动协同', { right: seen ? '<a class="head-btn plain" href="#/home" aria-label="完成">' + icon('check') + '</a>' : '<span class="head-btn plain"></span>' }) +
    '<div class="page orch-page">' +
    '<section class="orch-hero">' +
    '<div class="kicker">' + (seen ? '自动协同已完成' : '自动协同进行中') + '</div>' +
    '<h1>' + (seen ? '这一趟，已经安排好了。' : '正在把这一趟，安排妥当。') + '</h1>' +
    '<p>' + (seen ? '7 项协同全部完成，信息已同步到对应系统。' : '差旅、审批、沟通与日程，正在同步推进。') + '</p>' +
    '<div class="orch-progress"><span class="num" id="orch-progress-num">' + (seen ? '7 / 7' : '0 / 7') + '</span><div class="bar"><i id="orch-bar" style="width:' + (seen ? '100%' : '0') + '"></i></div><span class="num">7 项</span></div>' +
    '</section>' +
    '<div class="orch-list">' + steps.map(function (s, i) {
      return '<div class="orch-step ' + (seen ? 'done' : 'pending') + '" data-orch-index="' + i + '" data-action="orch-link" data-href="' + s.route + '">' +
        '<div class="step-module tint-' + s.tint + '">' + icon(s.icon) + '</div>' +
        '<div class="step-body"><h4>' + s.module + ' · ' + s.title + '</h4><p>' + s.detail + '</p></div>' +
        '<div class="step-state">' + (seen ? icon('check') + '完成' : '待处理') + '</div></div>';
    }).join('') + '</div>' +
    (seen ? '<section class="detail-section">' + valueCard('main') + '</section>' : '') +
    '<div class="orch-actions" style="display:' + (seen ? 'flex' : 'none') + '">' +
    '<a class="btn btn-primary" href="#/trip">' + icon('route') + '查看完整行程</a>' +
    '<a class="btn btn-soft" href="#/home">回到伙伴首页</a></div>' +
    '<div class="about-foot">以上操作均在演示环境中模拟完成 · 无真实预订</div>' +
    '</div>';
}

/* ---------- 行程（随改期联动） ---------- */
function renderTrip() {
  if (state.flow !== 'done') {
    return detailHead('行程单') +
      '<div class="empty-state"><div class="empty-ico">' + icon('route') + '</div><h3>行程还没有生成</h3><p>确认机酒方案后，这里会自动出现完整行程。</p>' +
      (atLeast('confirmed') ? '<a class="btn btn-primary mt-18" href="#/travel-plans">去确认机酒</a>' : '<a class="btn btn-primary mt-18" href="#/brief">查看洽谈背景</a>') + '</div>';
  }
  const f = flightById(state.selectedFlight);
  const h = hotelById(state.selectedHotel);
  const t = bookingTotals();
  const plan = currentPlan();
  const r = state.resched || {};
  const days = tripDays();
  const pending = r.stage === 'received' || r.stage === 'replanning';
  return detailHead('完整行程', { right: '<button class="head-btn plain" data-action="share-trip" aria-label="分享">' + icon('external') + '</button>' }) +
    '<div class="page trip-page">' +
    '<div class="trip-cover">' +
    '<div class="trip-type">商务出差' + (plan !== 'base' ? ' · 已按改期调整' : '') + '</div>' +
    '<h1>深圳 · 云枢科技洽谈</h1>' +
    '<div class="route">上海虹桥 ' + icon('arrow-right') + ' 深圳宝安<span class="dot-sep"></span>' + (plan === 'a' ? '当天往返' : '2 天 1 晚') + '</div>' +
    '<div class="meta-row"><span>' + icon('calendar') + (plan === 'a' ? '11月13日' : '11月12日–13日') + '</span><span>' + icon('users') + '与林小雨同行</span><span>' + icon('check') + (pending ? '改期待处理' : '已全部确认') + '</span></div>' +
    '</div>' +
    (pending ? '<section class="detail-section"><a class="resched-alert" href="#/reschedule">' + icon('alert') + '<div><b>王倩想把洽谈改到 11/13 14:00</b><p>伙伴已评估影响，点这里选调整方案。</p></div>' + icon('chevron-right') + '</a></section>' : '') +
    (plan !== 'base' ? '<section class="detail-section"><div class="confirmed-card"><div class="confirm-check">' + icon('check') + '</div><div><h4>洽谈已改到 11 月 13 日 14:00</h4><p>' + (plan === 'a' ? '去程改签、酒店已退订，当天往返。' : '机票酒店不变，技术交接会提前到 11/12 下午。') + '</p></div></div></section>' : '') +
    days.map(function (d) {
      return '<div class="trip-day"><div class="trip-day-head"><h3>' + d.date + '</h3><span>' + d.label + '</span></div><div class="trip-timeline">' +
        d.events.map(function (e) { return tripEvent(e[0], e[1], e[2], e[3], e[4]); }).join('') + '</div></div>';
    }).join('') +
    '<section class="detail-section"><div class="detail-section-head"><h3>预订信息</h3><span>已出票 / 已确认</span></div>' +
    '<div class="info-list">' + infoRow('机票', f.airline + ' ' + f.outCode + ' / ' + f.backCode + (plan === 'a' ? ' · 去程已改签 11/13' : '')) +
    infoRow('酒店', t.nights ? h.name + ' · 1 晚' : '已退订（免费取消）') + infoRow('企业用车', state.transfer ? '两地接送已安排' : '未预约') +
    infoRow('同行', '林小雨 · 售前方案总监') + infoRow('总费用', '¥' + t.total.toLocaleString('en-US') + ' · 企业账户') + '</div></section>' +
    '<section class="detail-section"><div class="detail-section-head"><h3>关联协同</h3><span>自动同步</span></div>' +
    '<div class="list-card">' +
    '<a class="list-row" href="#/oa/detail"><span class="s-ico" style="width:32px;height:32px;border-radius:9px;display:grid;place-items:center;background:var(--violet-soft);color:var(--violet)">' + icon('clipboard') + '</span><div class="grow"><div class="row-title">出差申请 · BT-20261112-018' + (state.oaChange ? '（变更）' : '') + '</div><div class="row-sub">' + oaStatusText() + '</div></div><span class="chev">' + icon('chevron-right') + '</span></a>' +
    '<a class="list-row" href="#/finance/detail"><span class="s-ico" style="width:32px;height:32px;border-radius:9px;display:grid;place-items:center;background:var(--gold-soft);color:var(--gold)">' + icon('wallet') + '</span><div class="grow"><div class="row-title">报销单 · 预填完成</div><div class="row-sub">¥' + t.oa.toLocaleString('en-US') + ' · 待发票归集</div></div><span class="chev">' + icon('chevron-right') + '</span></a>' +
    '<a class="list-row" href="#/messages/group"><span class="s-ico" style="width:32px;height:32px;border-radius:9px;display:grid;place-items:center;background:var(--mint-soft);color:var(--brand)">' + icon('chat') + '</span><div class="grow"><div class="row-title">云枢项目 · 协作群</div><div class="row-sub">3 位同事已收到行程</div></div><span class="chev">' + icon('chevron-right') + '</span></a>' +
    '</div></section>' +
    '<div class="detail-section"><div class="oa-actions" style="padding:0"><a class="btn btn-primary" href="#/messages/group">' + icon('chat') + '同步给项目组</a><a class="btn btn-outline" href="#/calendar">' + icon('calendar') + '查看日历</a></div></div>' +
    '<div class="about-foot">祝洽谈顺利 · 海拓伙伴会持续跟进</div>' +
    '</div>';
}

function carRides(done) {
  const plan = currentPlan();
  const d1 = plan === 'a' ? '11/13 ' : '11/12 ';
  const dest = plan === 'a' ? '云枢科技深圳总部' : hotelById(state.selectedHotel).name;
  return rideRow('06:20', d1 + '静安寺 → 上海虹桥 T2', '周师傅 · 别克 GL8 · 沪A·8D2K5', done ? '已预约' : '待预约', '#') +
    rideRow('10:55', d1 + '深圳宝安 T3 → ' + dest, '李师傅 · 比亚迪汉 · 粤B·F21Q8', done ? '已接单' : '待预约', '#') +
    rideRow('16:30', '11/13 云枢总部 → 深圳宝安 T3', '李师傅 · 比亚迪汉 · 粤B·F21Q8', done ? '已预约' : '待预约', '#') +
    rideRow('21:00', '11/13 上海虹桥 T2 → 静安寺', '周师傅 · 别克 GL8 · 沪A·8D2K5', done ? '已预约' : '待预约', '#');
}

function oaStatusText() {
  if (state.oaChange) return state.oaApproved ? '变更已由张明远审批通过' : '变更单待张明远审批';
  return state.oaApproved ? '张明远已审批通过' : '待张明远审批';
}

/* ---------- 日历与会议（随改期联动） ---------- */
function getAllEvents() {
  const events = DATA.baseEvents.map(function (e) { return Object.assign({}, e); });
  if (state.flow === 'done') {
    const plan = currentPlan();
    const f = flightById(state.selectedFlight);
    const outDate = plan === 'a' ? '2026-11-13' : '2026-11-12';
    const meetDate = plan === 'base' ? '2026-11-12' : '2026-11-13';
    events.push({ id: 't-prep', date: '2026-11-10', start: '16:30', end: '17:15', title: '云枢项目 · 行前对齐会', location: '线上 · 海拓会议', type: 'meeting', people: ['林小雨'], desc: '竞品对比、接口清单与谈判分工。' });
    events.push({ id: 't-flight', date: outDate, start: f.out, end: f.outArr, title: f.outCode + ' 上海 → 深圳', location: '虹桥 T2 → 宝安 T3', type: 'travel', people: ['林小雨'], desc: plan === 'a' ? '已改签至 11/13 · 协议价改签 ¥0。' : '企业协议机票 · 已值机选座。' });
    events.push({ id: 't-meeting', date: meetDate, start: '14:00', end: '16:00', title: '云枢科技项目洽谈', location: '深圳南山 · 云枢总部', type: 'meeting', people: ['林小雨', '王倩', '周衡'], desc: plan === 'base' ? '技术边界、合作模式与下一步计划。' : '应对方要求改期至 11/13，地点不变。' });
    if (plan === 'b') events.push({ id: 't-handover', date: '2026-11-12', start: '15:00', end: '16:30', title: '技术交接会（提前）', location: '云枢总部', type: 'meeting', people: ['周衡', '林小雨'], desc: '洽谈改期后，利用 11/12 下午先对齐接口与数据边界。' });
    events.push({ id: 't-return', date: '2026-11-13', start: f.back, end: f.backArr, title: f.backCode + ' 深圳 → 上海', location: '宝安 T3 → 虹桥 T2', type: 'travel', people: ['林小雨'], desc: '返程航班 · 已出票。' });
  }
  state.customEvents.forEach(function (e) {
    events.push(Object.assign({ type: 'personal', location: '个人日程', people: [] }, e));
  });
  return events;
}

function getMeetings() {
  const list = DATA.baseMeetings.map(function (m) { return Object.assign({}, m); });
  if (state.flow === 'done') {
    const moved = currentPlan() !== 'base';
    list.unshift({ id: 'prep', month: '11 月', day: '10', date: '2026-11-10', time: '16:30 – 17:15', title: '云枢项目 · 行前对齐会', location: '线上 · 海拓会议', people: ['林小雨', '张明远', '周晨'], count: 4, status: '已预约', joinable: true, agenda: ['竞品对比与谈判分工', '接口与数据边界清单', '出差行程确认'] });
    list.splice(1, 0, { id: 'yunshu-meet', month: '11 月', day: moved ? '13' : '12', date: moved ? '2026-11-13' : '2026-11-12', time: '14:00 – 16:00', title: '云枢科技项目洽谈', location: '深圳南山 · 云枢总部', people: ['王倩', '周衡', '林小雨', '陈启明'], count: 6, status: moved ? '已改期' : '已确认', joinable: true, agenda: ['园区与展厅参观', '项目范围与技术边界', '合作模式与下一步'] });
  }
  state.customMeetings.forEach(function (m) { list.push(m); });
  return list;
}

/* ---------- 出差申请（随改期联动） ---------- */
function renderOADetail() {
  if (state.flow !== 'done') {
    return detailHead('出差申请') + '<div class="empty-state"><div class="empty-ico">' + icon('clipboard') + '</div><h3>申请还没有生成</h3><p>确认机酒方案后，出差申请会自动填好。</p>' +
      (atLeast('confirmed') ? '<a class="btn btn-primary mt-18" href="#/travel-plans">去确认机酒</a>' : '<a class="btn btn-primary mt-18" href="#/brief">查看洽谈背景</a>') + '</div>';
  }
  const t = bookingTotals();
  const f = flightById(state.selectedFlight);
  const h = hotelById(state.selectedHotel);
  const plan = currentPlan();
  const approved = state.oaApproved;
  const change = !!state.oaChange;
  const approvalSteps = [
    { name: '陈启明', role: '申请人 · 商机拓展部', initial: '陈', cls: 'green', state: 'done', note: change ? '变更已提交' : '10:12 提交' },
    { name: '张明远', role: '销售总监 · 直属上级', initial: '张', cls: 'blue', state: approved ? 'done' : 'current', note: approved ? '已通过' : '等待审批' },
    { name: '王莉', role: '事业部副总经理', initial: '王', cls: 'violet', state: approved ? 'done' : 'waiting', note: approved ? '已通过' : '等待前序' },
    { name: '周晨', role: '财务 BP', initial: '周', cls: 'gold', state: approved ? 'done' : 'waiting', note: approved ? '已备案' : '等待前序' }
  ];
  return detailHead('出差申请', { right: '<button class="head-btn plain" data-action="toast" data-text="申请单已生成 PDF" aria-label="下载">' + icon('download') + '</button>' }) +
    '<div class="page detail-page">' +
    '<div class="oa-detail-status"><div class="status-top"><div><h3>深圳出差 · 云枢科技项目洽谈' + (change ? '（变更）' : '') + '</h3><div class="number">BT-20261112-018' + (change ? '-C1' : '') + ' · 由海拓伙伴自动填报</div></div><span class="status-pill ' + (approved ? 'green' : 'gold') + '">' + (approved ? '审批通过' : '审批中') + '</span></div>' +
    '<p>' + (change ? (approved ? '变更已审批，预算按当日往返锁定。' : '对方改期，伙伴已把申请改为 11/13 当日往返并提交变更，审批结果会同步到项目群。') : (approved ? '张明远已审批通过，申请已同步至财务与行政，行程保持不变。' : '已提交张明远审批，审批结果会实时同步到项目群。')) + '</p></div>' +
    '<div class="approval-track">' + approvalSteps.map(function (s) {
      return '<div class="approval-step ' + s.state + '"><span class="avatar ' + s.cls + '">' + s.initial + '</span><div class="ap-body"><div class="ap-name">' + s.name + '</div><div class="ap-role">' + s.role + '</div></div><span class="status-pill ' + (s.state === 'done' ? 'green' : (s.state === 'current' ? 'gold' : 'stone')) + '">' + s.note + '</span></div>';
    }).join('') + '</div>' +
    '<section class="detail-section"><div class="detail-section-head"><h3>出差信息</h3><span>自动填充</span></div>' +
    '<div class="info-list">' +
    infoRow('出差人', '陈启明 · 商机拓展部') + infoRow('同行人', '林小雨 · 售前方案总监') +
    infoRow('出差事由', '云枢科技项目洽谈 · 前海智慧园区') + infoRow('目的地', '广东省深圳市南山区') +
    infoRow('出差时间', plan === 'a' ? '2026/11/13 当日往返' : '2026/11/12 – 2026/11/13') + infoRow('交通', f.airline + ' ' + f.outCode + ' / ' + f.backCode) +
    infoRow('住宿', t.nights ? h.name + ' · 1 晚' : '无（当日往返）') + infoRow('关联商机', '前海智慧园区数字化升级项目') +
    '</div></section>' +
    '<section class="detail-section"><div class="detail-section-head"><h3>费用预算</h3><span>企业账户</span></div>' +
    '<div class="card card-pad"><div class="cost-lines">' +
    '<div class="cost-line"><span>往返机票</span><b>¥' + t.flight.toLocaleString('en-US') + '</b></div>' +
    '<div class="cost-line"><span>酒店 ' + t.nights + ' 晚</span><b>' + (t.hotel ? '¥' + t.hotel : '—') + '</b></div>' +
    '<div class="cost-line"><span>接送机</span><b>' + (t.car ? '¥' + t.car : '—') + '</b></div>' +
    '<div class="cost-line"><span>出差补贴 · ' + t.days + ' 天</span><b>¥' + t.subsidy + '</b></div>' +
    '<div class="cost-line total"><span>合计</span><b>¥' + t.oa.toLocaleString('en-US') + '</b></div>' +
    '</div></div></section>' +
    '<section class="detail-section"><div class="finance-note">' + icon('shield') + '<span>本单由伙伴根据已确认的机酒方案自动生成。审批通过后，财务会按企业差旅政策锁定预算。</span></div></section>' +
    '<div class="oa-actions"><a class="btn btn-primary" href="#/trip">查看行程</a>' +
    (approved ? '<a class="btn btn-outline" href="#/finance/detail">查看报销单</a>' : '<button class="btn btn-outline" data-action="toast" data-text="已催办张明远">催办</button>') + '</div>' +
    (!approved ? '<div class="oa-demo-action"><button data-action="oa-approve-demo">演示：模拟张总审批通过</button></div>' : '') +
    '<div class="about-foot">海拓 OA · 审批流为演示模拟</div>' +
    '</div>';
}

/* ---------- 伙伴对话 ---------- */
function agentCtx() {
  const f = flightById(state.selectedFlight), h = hotelById(state.selectedHotel);
  return {
    flow: state.flow, rescheduled: !!(state.resched && state.resched.applied),
    oaApproved: state.oaApproved, expenseReviewed: state.expenseReviewed,
    travel: { flight: f.airline + ' ' + f.outCode, hotel: h.name }
  };
}

function agentSuggestions() {
  const flow = state.flow;
  if (flow === 'idle') return ['今天还有什么安排？', '云枢回复了吗？', '这个商机有什么风险？'];
  if (flow === 'replied') return ['王倩的回复说了什么？', '帮我约云枢下周见一面', '这个商机有什么风险？'];
  if (flow === 'briefReady' || flow === 'invited') return ['洽谈资料准备好了吗？', '王倩确认时间了吗？', '这个商机有什么风险？'];
  if (flow === 'confirmed') return ['下周深圳出差帮我安排', '出差标准是多少？', '今天还有什么安排？'];
  if (state.resched && state.resched.applied) return ['改期之后行程怎么样了？', '出差申请批了吗？', '报销还差什么？'];
  return ['王倩想改到 13 号怎么办？', '出差申请批了吗？', '报销还差什么？'];
}

function renderAgentMsg(m) {
  if (m.role === 'user') {
    return '<div class="msg-line me"><span class="avatar green">陈</span><div class="msg-content"><div class="bubble">' + esc(m.text) + '</div></div></div>';
  }
  if (m.pending) {
    return '<div class="agent-msg"><div class="am-head">' + icon('spark', 'ic-sm') + '海拓伙伴</div><div class="typing-dots"><i></i><i></i><i></i></div></div>';
  }
  return '<div class="agent-msg"><div class="am-head">' + icon('spark', 'ic-sm') + '海拓伙伴<span class="am-src">' + esc(m.src || '离线规则') + '</span></div>' +
    '<p>' + esc(m.text) + '</p>' +
    ((m.steps || []).length ? '<ul class="am-steps">' + m.steps.map(function (s) {
      const sys = SYS[s.sys] || SYS.partner;
      return '<li>' + icon(sys.icon, 'ic-sm') + '<span>' + sys.name + '</span>' + esc(s.label) + icon('check', 'ic-sm ok') + '</li>';
    }).join('') + '</ul>' : '') +
    ((m.actions || []).length ? '<div class="am-actions">' + m.actions.map(function (a, i) {
      return '<button class="btn btn-sm ' + (a.primary ? 'btn-primary' : 'btn-outline') + '" data-action="agent-action" data-msg="' + m.id + '" data-idx="' + i + '">' + esc(a.label) + '</button>';
    }).join('') + '</div>' : '') +
    '</div>';
}

function renderAgentChat() {
  const msgs = state.agentChat || [];
  const welcome = {
    id: 'welcome', role: 'agent', src: state.engine === 'online' && Online.available ? Online.label() : '离线规则',
    text: state.flow === 'replied'
      ? '我是海拓伙伴。今天有一件事需要你：云枢科技的王倩回复了投标邀请，想当面聊。要我帮你约吗？'
      : '我是海拓伙伴，替你在商机、邮箱、日历、商旅、OA 这些系统之间跑腿，关键决定留给你。想让我做什么？',
    actions: state.flow === 'replied' ? [{ label: '先看她说了什么', route: '#/reply', primary: true }] : []
  };
  const all = [welcome].concat(msgs);
  ui.agentMsgIndex = {};
  all.forEach(function (m) { ui.agentMsgIndex[m.id] = m; });
  return '<header class="chat-head"><button class="back" data-action="back" aria-label="返回">' + icon('chevron-left') + '</button>' +
    '<div class="chat-who"><span class="agent-avatar">' + logoMark() + '</span><div><div class="who-name">海拓伙伴</div><div class="who-sub">' + (state.engine === 'online' && Online.available ? Online.label() : '离线规则') + ' · 敏感操作先问你</div></div></div>' +
    '<div class="head-actions"><a class="head-btn" href="#/ledger" aria-label="任务账本">' + icon('file') + '</a></div></header>' +
    '<div class="chat-body" id="chat-body"><div class="chat-day">今天</div>' + all.map(renderAgentMsg).join('') + '<div style="height:8px"></div></div>' +
    '<div class="quick-chips">' + agentSuggestions().map(function (q) { return '<button class="quick-chip" data-action="agent-quick" data-text="' + esc(q) + '">' + esc(q) + '</button>'; }).join('') + '</div>' +
    '<div class="composer"><div class="input-wrap"><input id="agent-input" placeholder="让伙伴帮你做点什么…" autocomplete="off" aria-label="输入消息"></div>' +
    '<button class="send" data-action="agent-send" aria-label="发送">' + icon('send') + '</button></div>';
}

function afterAgentChat() {
  const body = document.getElementById('chat-body');
  if (body) requestAnimationFrame(function () { body.scrollTop = body.scrollHeight; });
}

async function agentSend(text) {
  text = String(text || '').trim();
  if (!text) { toast('先写点什么'); return; }
  state.agentChat = state.agentChat || [];
  const id = 'm' + Date.now();
  state.agentChat.push({ id: id + 'u', role: 'user', text: text });
  const pending = { id: id + 'a', role: 'agent', pending: true };
  state.agentChat.push(pending);
  Agent.log('you', 'user_input', text);
  if (routeInfo().page === 'agent') { renderApp({ keepScroll: true }); afterAgentChat(); }
  let intent = '', reply = '', src = '离线规则';
  const started = performance.now();
  if (useOnline()) {
    try {
      const d = await Online.agent(text, Planner.contextFor(agentCtx()));
      intent = d.intent; reply = d.reply; src = Online.label();
    } catch (e) { toast(e.message + '，已改用离线规则'); }
  } else {
    await sleep(650);
  }
  if (!intent) intent = Planner.detectIntent(text);
  const plan = Planner.respond(Planner.sanitizeIntent(intent), agentCtx());
  if (reply) plan.text = reply;
  Object.assign(pending, { pending: false, text: plan.text, steps: plan.steps, actions: plan.actions, src: src });
  Agent.timed(performance.now() - started);
  Agent.log('partner', 'agent_note', '对话意图：' + Planner.INTENTS[plan.intent] + '（' + src + '）');
  save();
  if (routeInfo().page === 'agent') { renderApp({ keepScroll: true }); afterAgentChat(); }
}

function runAgentAction(msgId, idx) {
  const m = (ui.agentMsgIndex || {})[msgId];
  const a = m && m.actions && m.actions[idx];
  if (!a) return;
  if (a.route) { nav(a.route); return; }
  if (a.op === 'start-schedule') {
    if (state.flow !== 'replied') { toast('这一步已经处理过了'); return; }
    Hooks.agreeMeeting();
    nav('#/scheduling');
  } else if (a.op === 'simulate-reschedule') {
    simulateReschedule();
  }
}

/* ---------- v2 动作 ---------- */
const V2Actions = {
  'ev': function (el) { flashEvidence(el.dataset.ev); },
  'simulate-reschedule': function () { closeSheet(); simulateReschedule(); },
  'choose-replan': function (el) {
    if (!state.resched || state.resched.stage !== 'received') return;
    state.resched.choice = el.dataset.id === 'b' ? 'b' : 'a';
    save();
    renderApp({ keepScroll: true });
  },
  'confirm-replan': function () { confirmReplan(); },
  'agent-send': function () { const input = document.getElementById('agent-input'); if (input) { const v = input.value; input.value = ''; agentSend(v); } },
  'agent-quick': function (el) { agentSend(el.dataset.text || ''); },
  'agent-action': function (el) { runAgentAction(el.dataset.msg, Number(el.dataset.idx)); },
  'export-task': function () { Agent.exportTask('task'); },
  'export-report': function () { Agent.exportTask('report'); },
  'copy-export': function () {
    const done = function () { toast('已复制，可粘贴保存为文件'); };
    const fail = function () { toast('复制没有成功，请长按或拖选文本复制'); };
    try { navigator.clipboard.writeText(Agent.exportText || '').then(done, fail); } catch (e) { fail(); }
  },
  'set-engine': function (el) { setEngine(el.dataset.mode); },
  'save-access-code': function () {
    const input = document.getElementById('access-code');
    const v = input ? input.value.trim() : '';
    if (v.length < 4) { toast('请输入网关设置的访问码'); return; }
    Online.setCode(v);
    closeSheet();
    setEngine('online');
  },
  'autoplay': function () { Autoplay.toggle(); },
  'autoplay-stop': function () { Autoplay.stop(); },
  'stage-jump': function (el) { stageJump(el.dataset.step); },
  'open-ledger': function () { closeSheet(); nav('#/ledger'); }
};

function stageJump(step) {
  if (Autoplay.running) { toast('自动演示进行中，先停止再跳步'); return; }
  if (step === 'discover') { resetAllState(false); toast('已回到商机发现'); return; }
  if (step === 'reply') { simulateReply(); return; }
  if (step === 'meet') {
    if (FLOW_LEVEL[state.flow] < FLOW_LEVEL.replied) { simulateReply(); return; }
    nav(FLOW_LEVEL[state.flow] >= FLOW_LEVEL.briefReady ? '#/brief' : '#/reply');
    return;
  }
  if (step === 'trip') { jumpToTravel(); return; }
  if (step === 'sync') { if (state.flow === 'done') nav('#/orchestrate'); else jumpToDone(); return; }
  if (step === 'replan') {
    if (state.flow !== 'done') { toast('先完成差旅协同，再演示改期'); return; }
    if (!state.orchestrationSeen) { state.orchestrationSeen = true; Hooks.orchDone(); save(); }
    if (state.resched && state.resched.stage !== 'none') { nav(state.resched.stage === 'replanning' ? '#/replan' : '#/reschedule'); return; }
    simulateReschedule();
  }
}
