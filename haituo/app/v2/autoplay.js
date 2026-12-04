/* ================================================================== *
 *  自动演示：在舞台模式里按真实操作顺序点完整条流程，并配字幕。
 *  现场可当兜底，也用来录制演示视频。
 * ================================================================== */
const Autoplay = {
  running: false,
  paused: false,
  token: 0,

  toggle: function () {
    if (!this.running) { this.start(); return; }
    this.paused = !this.paused;
    this.renderButton();
    Autoplay.caption(this.paused ? '已暂停，再点一次继续' : null, true);
  },

  stop: function () {
    this.token++;
    this.running = false;
    this.paused = false;
    document.documentElement.classList.remove('autoplaying');
    const cap = document.getElementById('stage-caption');
    if (cap) cap.classList.remove('show');
    this.renderButton();
    Stage.fit();
  },

  renderButton: function () {
    const b = document.getElementById('stage-play');
    if (!b) return;
    b.classList.toggle('on', this.running);
    b.innerHTML = this.running
      ? (this.paused ? icon('play') + '继续' : '<span class="pause-ic"></span>暂停')
      : icon('play') + '自动演示';
    const s = document.getElementById('stage-stop');
    if (s) s.hidden = !this.running;
  },

  caption: function (text, keep) {
    const cap = document.getElementById('stage-caption');
    if (!cap) return;
    if (text) {
      cap.innerHTML = '<span>' + esc(text) + '</span>';
      cap.classList.add('show');
    } else if (!keep) {
      cap.classList.remove('show');
    }
  },

  start: async function () {
    if (!Stage.on) { toast('自动演示在宽屏舞台模式下运行'); return; }
    const token = ++this.token;
    this.running = true;
    this.paused = false;
    document.documentElement.classList.add('autoplaying');
    this.renderButton();
    Stage.fit();
    const alive = function () { return token === Autoplay.token; };
    try {
      await Autoplay.script(alive);
    } catch (e) {
      if (e && e.message !== 'stopped') console.error(e);
    }
    if (alive()) {
      this.running = false;
      this.renderButton();
      document.documentElement.classList.remove('autoplaying');
      setTimeout(function () { if (!Autoplay.running) Autoplay.caption(null); Stage.fit(); }, 6000);
    }
  },

  /* ---------- 动作原语 ---------- */
  wait: async function (alive, ms) {
    let left = ms;
    while (left > 0) {
      if (!alive()) throw new Error('stopped');
      await sleep(Math.min(100, left));
      if (!Autoplay.paused) left -= 100;
    }
    if (!alive()) throw new Error('stopped');
  },

  until: async function (alive, cond, timeout) {
    const end = Date.now() + (timeout || 8000);
    while (!cond()) {
      if (!alive()) throw new Error('stopped');
      if (Date.now() > end) return false;
      await sleep(120);
    }
    return true;
  },

  find: function (selector) {
    const roots = [document.getElementById('banner-root'), document.getElementById('overlay-root'), document.getElementById('app')];
    for (const root of roots) {
      if (!root) continue;
      const el = root.querySelector(selector);
      if (el) return el;
    }
    return null;
  },

  tap: async function (alive, selector) {
    const ok = await Autoplay.until(alive, function () { return !!Autoplay.find(selector); }, 6000);
    const el = Autoplay.find(selector);
    if (!ok || !el) { console.warn('autoplay: not found', selector); return false; }
    if (!el.closest('#banner-root')) { Stage.reveal(el, 'center'); await Autoplay.wait(alive, 520); }
    Stage.ripple(el);
    await Autoplay.wait(alive, 420);
    el.click();
    return true;
  },

  glide: async function (alive, to, duration) {
    const sc = Stage.scroller;
    if (!sc) return;
    const from = sc.scrollTop;
    const target = typeof to === 'string' ? (function () {
      const el = Autoplay.find(to);
      return el ? Stage.offsetIn(el) - 120 : from;
    })() : to;
    const max = sc.scrollHeight - sc.clientHeight;
    const dest = Math.max(0, Math.min(max, target));
    const steps = Math.max(1, Math.round((duration || 1200) / 16));
    for (let i = 1; i <= steps; i++) {
      if (!alive()) throw new Error('stopped');
      const p = i / steps;
      const e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
      sc.scrollTop = from + (dest - from) * e;
      await sleep(16);
      while (Autoplay.paused) { if (!alive()) throw new Error('stopped'); await sleep(100); }
    }
  },

  /* ---------- 演示脚本 ---------- */
  script: async function (alive) {
    const A = Autoplay;
    const say = function (t) { A.caption(t); };
    // 干净的起点：商机雷达已工作 3 天，投标邀请已发出
    clearAllFlowTimers();
    const keepEngine = state.engine;
    state = defaultState();
    state.engine = keepEngine;
    state.introTriggered = true;
    resetUi();
    closeSheet();
    closeMeetingRoom(false);
    dismissBanner(true);
    Agent.ensureTask();
    save();
    nav('#/home', { replace: true });
    Stage.scroller.scrollTop = 0;
    say('商机雷达 3 天前发现前海项目，伙伴已替你向 3 家供应商发出投标邀请。');
    await A.wait(alive, 4200);

    say('09:32，云枢科技回复了。伙伴先读邮件、判断意向，再提醒你。');
    triggerReply();
    await A.wait(alive, 3000);
    say('通知直接告诉你：谁回复了、要你做什么。点开它。');
    await A.wait(alive, 1200);
    await A.tap(alive, '.notif-banner');
    await A.until(alive, function () { return routeInfo().page === 'reply'; });
    await A.wait(alive, 1400);

    say('每条研判都附邮件原文依据。点「原文」，就定位到那句话。');
    await A.glide(alive, '.ai-analysis', 1100);
    await A.wait(alive, 900);
    await A.tap(alive, '[data-action="ev"][data-ev="i0"]');
    await A.wait(alive, 2800);

    say('时间、地点、议题都抽出来了；邮件没提到的资料，标成「待确认」，不编。');
    await A.glide(alive, '.extract', 1200);
    await A.wait(alive, 3200);

    say('第 1 次拍板：同意约见。');
    await A.glide(alive, '.slot-card', 900);
    await A.wait(alive, 900);
    await A.tap(alive, '[data-action="start-schedule"]');
    say('伙伴同时查 14 天日程、调企业档案、生成洽谈背景。');
    await A.until(alive, function () { return routeInfo().page === 'brief'; }, 9000);
    await A.wait(alive, 1500);

    say('洽谈背景：为什么选云枢、议程、风险提示和邀约草稿，发出去之前由你审。');
    await A.glide(alive, 640, 1800);
    await A.wait(alive, 1500);
    await A.glide(alive, '.risk-card', 1500);
    await A.wait(alive, 1600);
    say('第 2 次拍板：审阅后发送邀约。');
    await A.wait(alive, 900);
    await A.tap(alive, '[data-action="send-invite"]');
    await A.until(alive, function () { return state.flow === 'confirmed'; }, 7000);
    say('王倩确认了 11 月 12 日 14:00。接下来订差旅。');
    await A.wait(alive, 1800);
    await A.tap(alive, '.action-dock a[href="#/travel-plans"]');
    await A.until(alive, function () { return routeInfo().page === 'travel-plans'; });
    await A.wait(alive, 1200);

    say('伙伴按住宿 ¥900/晚的差旅标准，挑了 3 个航班、3 家酒店。');
    await A.glide(alive, 420, 1400);
    await A.wait(alive, 1600);
    await A.glide(alive, '.included-row', 1200);
    await A.wait(alive, 900);
    say('第 3 次拍板：确认机酒方案，剩下的交给伙伴。');
    await A.wait(alive, 900);
    await A.tap(alive, '[data-action="confirm-booking"]');
    await A.until(alive, function () { return routeInfo().page === 'orchestrate'; }, 6000);
    say('出票、接送、OA 出差申请、通知上级、约会议、预填报销、写日历，一次办完。');
    await A.until(alive, function () { return state.orchestrationSeen; }, 12000);
    await A.wait(alive, 1200);
    say('现行流程约 3 小时 40 分钟的协同，你只花大约 8 分钟审阅和拍板。');
    await A.glide(alive, '.value-card', 1300);
    await A.wait(alive, 4200);

    await A.tap(alive, '.orch-actions a[href="#/trip"]');
    await A.until(alive, function () { return routeInfo().page === 'trip'; });
    await A.wait(alive, 900);
    say('完整行程自动生成，每一段都和各系统同步。');
    await A.glide(alive, 560, 1800);
    await A.wait(alive, 1800);
    await A.glide(alive, 0, 900);

    say('两天后，王倩来信：洽谈想改到 13 号。');
    simulateReschedule();
    await A.wait(alive, 3000);
    await A.tap(alive, '.notif-banner');
    await A.until(alive, function () { return routeInfo().page === 'reschedule'; });
    await A.wait(alive, 1400);
    say('伙伴比对新旧时间，地点和参会人没变，只有时间变了，依据同样可查。');
    await A.wait(alive, 1600);
    await A.tap(alive, '[data-action="ev"][data-ev="r-time"]');
    await A.wait(alive, 2600);
    await A.glide(alive, '.plan-opt', 1200);
    say('它给了两个方案，并算好会改动的 7 处。推荐方案 A：当天往返，省一晚酒店。');
    await A.wait(alive, 2600);
    await A.glide(alive, '.impact', 1200);
    await A.wait(alive, 2200);
    say('第 4 次拍板：按方案 A 调整。');
    await A.wait(alive, 800);
    await A.tap(alive, '[data-action="confirm-replan"]');
    await A.until(alive, function () { return state.resched && state.resched.applied; }, 9000);
    await A.wait(alive, 1200);
    say('改签、退房、接送、OA 变更、会议、日历、报销，7 处同步更新。');
    await A.glide(alive, '.value-card', 1300);
    await A.wait(alive, 3800);
    say('每一步都记在 Wovra 任务账本里，可追溯、可导出、可接着跑。');
    await A.wait(alive, 3600);
    say('海拓伙伴：系统之间的活交给伙伴，关键决定留给你。');
    await A.wait(alive, 4200);
  }
};
