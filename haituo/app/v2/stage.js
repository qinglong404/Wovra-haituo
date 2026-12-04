/* ================================================================== *
 *  舞台模式：宽屏（投影 / 共享屏幕）时，左边是手机，右边是伙伴运行台。
 *  窄屏或安卓安装包里，仍是原来的全屏手机应用。
 *  ?view=stage 强制舞台模式，?view=phone 强制手机模式。
 * ================================================================== */
const Stage = {
  on: false,
  scroller: null,
  scale: 1,

  init: function () {
    let view = '', record = false;
    try {
      const q = new URLSearchParams(location.search);
      view = q.get('view') || '';
      record = q.get('record') === '1';
    } catch (e) {}
    document.documentElement.classList.toggle('recording', record);
    const wide = window.innerWidth >= 1100 && window.innerHeight >= 600;
    this.on = view === 'stage' || (view !== 'phone' && wide && !window.HaiTop);
    document.documentElement.classList.toggle('is-stage', this.on);
    this.scroller = document.getElementById('scroller');
    if (!this.on) return;
    this.fit();
    window.addEventListener('resize', function () { Stage.fit(); Console.render(); });
    Agent.listeners.push(function () { Console.render(); });
    Autoplay.renderButton();
  },

  fit: function () {
    if (!this.on) return;
    const top = 64;
    const caption = document.documentElement.classList.contains('autoplaying') ? 76 : 0;
    const avail = window.innerHeight - top - caption - 36;
    this.scale = Math.max(0.55, Math.min(1, avail / 868));
    document.documentElement.style.setProperty('--dev-scale', this.scale.toFixed(4));
  },

  getScroll: function () { return this.on && this.scroller ? this.scroller.scrollTop : window.scrollY; },
  setScroll: function (y) {
    if (this.on && this.scroller) this.scroller.scrollTop = y;
    else window.scrollTo(0, y);
  },

  /** 元素相对滚动容器内容顶部的距离（舞台）或相对页面顶部（手机） */
  offsetIn: function (el) {
    if (this.on && this.scroller) {
      const r = el.getBoundingClientRect(), s = this.scroller.getBoundingClientRect();
      return (r.top - s.top) / this.scale + this.scroller.scrollTop;
    }
    return el.getBoundingClientRect().top + window.scrollY;
  },

  reveal: function (el, where) {
    if (!el) return;
    if (el.closest('.sheet') || el.closest('.action-dock') || el.closest('.tabbar') || el.closest('.chat-body')) {
      if (el.closest('.chat-body')) el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      return;
    }
    const viewH = this.on && this.scroller ? this.scroller.clientHeight : window.innerHeight;
    const y = this.offsetIn(el) - (where === 'center' ? viewH * 0.42 : 90);
    if (this.on && this.scroller) this.scroller.scrollTo({ top: Math.max(0, y), behavior: 'smooth' });
    else window.scrollTo({ top: Math.max(0, y), behavior: 'smooth' });
  },

  /** 自动演示时在手机屏上显示点按位置 */
  ripple: function (el) {
    const screen = document.getElementById('screen');
    if (!screen || !el) return;
    const r = el.getBoundingClientRect(), s = screen.getBoundingClientRect();
    const x = (r.left + r.width / 2 - s.left) / this.scale;
    const y = (r.top + r.height / 2 - s.top) / this.scale;
    const dot = document.createElement('span');
    dot.className = 'tap-ripple';
    dot.style.left = x + 'px';
    dot.style.top = y + 'px';
    screen.appendChild(dot);
    setTimeout(function () { dot.remove(); }, 900);
  }
};
