// 海拓伙伴的邮件研判：把供应商邮件整理成带原文依据的洽谈简报，并识别改期。
// 在线模式由 HiAgent 抽取，离线模式用下方的预置结果或标签行规则；两者都经过 normalizeBrief：
// 依据（evidence）必须能在邮件原文中逐字找到，找不到就退回「待确认」，不让模型编造。

export const fields = ['subject', 'counterparty', 'time', 'location', 'agenda', 'materials', 'pending'];
export const captions = { subject: '主题', counterparty: '对接方', time: '时间', location: '地点', agenda: '议题', materials: '资料', pending: '待确认' };

export const MAILS = {
  reply: [
    '主题：回复：前海智慧园区项目投标邀请',
    '发件人：王倩 <wang.qian@yunshu-tech.cn>',
    '',
    '陈经理您好：',
    '感谢贵司发来的「前海智慧园区数字化升级项目」投标邀请函。我们内部评估后，认为这个项目与云枢今年的园区 OS 战略非常契合，王总也很重视。',
    '想和您约个时间当面沟通，重点想了解：平台与硬件集成的边界、联合体/分包的合作方式，以及项目交付节奏与预算口径。下周四（11/12）下午我们方便，地点在深圳南山。',
    '您看这个时间是否合适？如方便，我安排技术负责人一同参加。',
    '顺颂商祺',
    '王倩',
    '商务总监 · 云枢科技（深圳）有限公司'
  ].join('\n'),
  reschedule: [
    '主题：关于 11 月 12 日洽谈时间的调整',
    '发件人：王倩 <wang.qian@yunshu-tech.cn>',
    '',
    '陈经理您好：',
    '非常抱歉，我们技术负责人周衡 12 日下午临时要陪客户做项目验收。想把洽谈改到 11 月 13 日（周五）14:00–16:00，地点不变，仍在云枢科技深圳总部。',
    '议题照旧：平台与硬件集成的边界、合作方式、交付节奏与预算口径。',
    '给您添麻烦了，盼回复。',
    '王倩',
    '商务总监 · 云枢科技（深圳）有限公司'
  ].join('\n')
};

// 离线演示的预置抽取结果：与在线模式同一结构，依据全部取自原文。
export const OFFLINE_BRIEFS = {
  reply: {
    subject: { text: '前海智慧园区项目合作洽谈', evidence: '主题：回复：前海智慧园区项目投标邀请' },
    counterparty: { text: '王倩，云枢科技商务总监', evidence: '商务总监 · 云枢科技（深圳）有限公司' },
    time: { text: '11/12（周四）下午', evidence: '下周四（11/12）下午我们方便' },
    location: { text: '深圳南山', evidence: '地点在深圳南山' },
    agenda: { text: '集成边界、合作方式、交付节奏、预算口径', evidence: '平台与硬件集成的边界、联合体/分包的合作方式，以及项目交付节奏与预算口径' },
    materials: { text: '', evidence: '' },
    pending: { text: '是否接受 11/12 下午；技术负责人参会', evidence: '您看这个时间是否合适？如方便，我安排技术负责人一同参加。' }
  },
  reschedule: {
    subject: { text: '洽谈时间调整', evidence: '主题：关于 11 月 12 日洽谈时间的调整' },
    counterparty: { text: '王倩，云枢科技商务总监', evidence: '商务总监 · 云枢科技（深圳）有限公司' },
    time: { text: '11/13（周五）14:00–16:00', evidence: '想把洽谈改到 11 月 13 日（周五）14:00–16:00' },
    location: { text: '云枢科技深圳总部（不变）', evidence: '地点不变，仍在云枢科技深圳总部' },
    agenda: { text: '议题不变', evidence: '议题照旧：平台与硬件集成的边界、合作方式、交付节奏与预算口径。' },
    materials: { text: '', evidence: '' },
    pending: { text: '是否接受新时间', evidence: '给您添麻烦了，盼回复。' }
  }
};

// 意向研判的依据（离线）。在线模式由模型给出，同样要求逐字可查。
export const INTENT_EVIDENCE = {
  reply: [
    { label: '意向强', text: '对方把项目和自身年度战略挂钩，高层也在关注。', evidence: '认为这个项目与云枢今年的园区 OS 战略非常契合，王总也很重视' },
    { label: '主动约见', text: '主动提出当面沟通，并愿意带技术负责人。', evidence: '想和您约个时间当面沟通' },
    { label: '已谈到钱', text: '主动问预算口径，说明已在做实质合作评估。', evidence: '项目交付节奏与预算口径' }
  ]
};

export const sampleMail = [
  '主题：前海智慧园区项目洽谈',
  '发件人：云枢科技 王倩',
  '候选时间：11月12日 14:00–16:00',
  '地点：深圳，云枢科技会议室',
  '议题：技术接口分工、交付范围、商务报价',
  '需准备：系统架构图、同类案例、初步报价表',
  '待确认：贵方参会名单'
].join('\n');
export const revisedMail = [
  '主题：前海智慧园区项目洽谈改期',
  '发件人：云枢科技 王倩',
  '候选时间：11月13日 10:00–11:00',
  '地点：深圳，云枢科技会议室',
  '议题：技术接口分工、交付范围、商务报价',
  '需准备：系统架构图、同类案例、初步报价表',
  '待确认：贵方参会名单、是否接受新时间'
].join('\n');

const labels = {
  subject: /^(?:主题|邮件主题|Subject)\s*[:：]\s*/i,
  counterparty: /^(?:发件人|联系人|对方|From)\s*[:：]\s*/i,
  time: /^(?:候选时间|时间|拟定时间)\s*[:：]\s*/,
  location: /^(?:地点|地址|会议地点)\s*[:：]\s*/,
  agenda: /^(?:议题|讨论事项|洽谈事项)\s*[:：]\s*/,
  materials: /^(?:需准备|资料|材料)\s*[:：]\s*/,
  pending: /^(?:待确认|请确认)\s*[:：]\s*/
};

export function parseDemo(mail) {
  const result = {};
  const lines = mail.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  for (const [key, re] of Object.entries(labels)) {
    const line = lines.find(x => re.test(x));
    if (line) result[key] = { text: line.replace(re, ''), evidence: line };
  }
  return normalizeBrief(result, mail);
}

/** 离线抽取：已知邮件用预置结果，其余按标签行规则。 */
export function briefFor(mail) {
  for (const [key, text] of Object.entries(MAILS)) {
    if (mail.trim() === text.trim()) return normalizeBrief(OFFLINE_BRIEFS[key], mail);
  }
  return parseDemo(mail);
}

export function normalizeBrief(data, mail) {
  const result = {};
  for (const key of fields) {
    const entry = data?.[key];
    const quote = typeof entry?.evidence === 'string' ? entry.evidence.trim() : '';
    const value = typeof entry?.text === 'string' ? entry.text.trim().slice(0, 300) : '';
    const known = value && quote && quote.length <= 500 && mail.includes(quote);
    result[key] = known ? { text: value, evidence: quote } : { text: '待确认', evidence: '' };
  }
  return result;
}

const DATE_RE = /(\d{1,2})\s*[\/月]\s*(\d{1,2})/;
function dateKey(text) {
  const m = String(text || '').match(DATE_RE);
  return m ? Number(m[1]) + '/' + Number(m[2]) : '';
}

/**
 * 改期识别：拿已确认的会面与新邮件的简报对比。
 * confirmed: { time: '11/12（周四）14:00–16:00', location: '云枢科技深圳总部' }
 * 返回 [{ key, from, to, evidence }]，只报真正变化的字段（「地点不变」不算变化）。
 */
export function compareMeeting(confirmed, brief) {
  const changes = [];
  const newTime = brief.time?.text;
  if (newTime && newTime !== '待确认' && dateKey(newTime) && dateKey(newTime) !== dateKey(confirmed.time)) {
    changes.push({ key: 'time', from: confirmed.time, to: newTime, evidence: brief.time.evidence });
  }
  const loc = brief.location || {};
  if (loc.text && loc.text !== '待确认' && !/不变|照旧|同上/.test(loc.text + loc.evidence) && loc.text !== confirmed.location) {
    changes.push({ key: 'location', from: confirmed.location, to: loc.text, evidence: loc.evidence });
  }
  return changes;
}

export function nextCase(previous, brief, mode) {
  const changes = [];
  if (previous) {
    for (const key of ['time', 'location']) {
      const from = previous.brief[key]?.text;
      const to = brief[key]?.text;
      if (from && from !== to) changes.push({ key, from, to });
    }
  }
  return {
    revision: (previous?.revision ?? 0) + 1,
    brief, mode, changes, phase: '待人工复核',
    history: [...(previous?.history ?? []), '已整理邮件'].slice(-12)
  };
}

export function reviewCase(current) {
  return current && current.phase !== '已确认简报'
    ? { ...current, phase: '已确认简报', history: [...current.history, '人工确认简报'].slice(-12) }
    : current;
}
