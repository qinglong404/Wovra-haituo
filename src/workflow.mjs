// HaiTop's own case model. See README for the Wovra design reference.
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

export const fields = ['subject', 'counterparty', 'time', 'location', 'agenda', 'materials', 'pending'];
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
