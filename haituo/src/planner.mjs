// 伙伴对话的意图规划。在线模式由 HiAgent（或兼容 OpenAI 的模型）给出意图，
// 离线模式由本文件的规则给出；两边输出同一种结构，界面只认白名单内的意图。

export const INTENTS = {
  summarize_reply: '总结供应商回复（附原文依据）',
  schedule_meeting: '约见供应商、安排洽谈时间',
  prepare_brief: '准备洽谈背景资料',
  arrange_trip: '安排出差机票酒店与接送',
  reschedule: '处理对方改期',
  today: '查看今天的日程与待办',
  approval: '查询出差申请等审批进度',
  expense: '查询报销与发票',
  risk: '分析商机风险与竞争',
  help: '说明伙伴能做什么'
};

const RULES = [
  ['reschedule', /改期|改到|改成|推迟|延后|顺延|换个时间|时间变了|改时间/],
  ['summarize_reply', /(王倩|云枢|供应商).{0,8}(回复|邮件|说了|怎么说|意思)|回复.{0,4}(什么|啥|内容)|总结.{0,6}(邮件|回复)/],
  ['approval', /审批|OA|出差申请|批了|批没批|张总|张明远/i],
  ['expense', /报销|发票|费用|补贴/],
  ['arrange_trip', /出差|机票|酒店|航班|订票|行程|接送|差旅/],
  ['prepare_brief', /资料|背景|简报|准备.{0,4}(洽谈|会面)|议程/],
  ['schedule_meeting', /(约|安排).{0,6}(见|面|谈|会|时间)|见面|洽谈|拜访|会面|碰一下|见一面/],
  ['risk', /风险|竞争|对手|天穹|排他|胜率|赢单/],
  ['today', /今天|今日|日程|安排|待办|有什么事|忙不忙/]
];

/** 规则识别：返回意图名（白名单内）。 */
export function detectIntent(message) {
  const text = String(message || '').trim();
  if (!text) return 'help';
  for (const [intent, re] of RULES) if (re.test(text)) return intent;
  return 'help';
}

/** 校验模型返回的意图，不在白名单里的一律按 help 处理。 */
export function sanitizeIntent(value) {
  const name = String(value || '').trim();
  return Object.hasOwn(INTENTS, name) ? name : 'help';
}

const LEVEL = { idle: 0, replied: 1, briefReady: 2, invited: 3, confirmed: 4, done: 5 };

/**
 * 给定意图与业务上下文，生成回复与下一步动作。
 * ctx: { flow, rescheduled, oaApproved, expenseReviewed, travel: {flight, hotel, total} }
 * 返回 { intent, text, steps: [{sys, label}], actions: [{label, route|op, primary}] }
 */
export function respond(intent, ctx) {
  const flow = ctx.flow || 'idle';
  const lv = LEVEL[flow] ?? 0;
  const out = { intent, text: '', steps: [], actions: [] };
  switch (intent) {
    case 'summarize_reply':
      if (lv < 1) {
        out.text = '云枢科技还没有回复。投标邀请 11/04 已发出，王倩通常两个工作日内回复，有消息我第一时间提醒你。';
        out.steps = [{ sys: 'mail', label: '检查收件箱' }];
        break;
      }
      out.text = '王倩意向明确：主动提出线下面谈，并带技术负责人参加。她关心四件事：平台与硬件的集成边界、联合体还是分包、交付节奏、预算口径。她提议 11/12 下午在深圳南山见面。';
      out.steps = [{ sys: 'mail', label: '读取王倩回复' }, { sys: 'partner', label: '研判意向并标注原文依据' }];
      out.actions = [{ label: '查看原文与依据', route: '#/reply', primary: true }];
      break;
    case 'schedule_meeting':
      if (lv < 1) { out.text = '要先等云枢回复，我才能和对方约时间。现在可以先看看商机雷达里的其他线索。'; out.actions = [{ label: '打开商机雷达', route: '#/opps' }]; break; }
      if (lv === 1) {
        out.text = '我查了你未来 14 天的日程，11 月 12 日（周四）14:00–16:00 双方都空，也正好是王倩提议的时间。要我按这个时间约，并准备洽谈资料吗？';
        out.steps = [{ sys: 'cal', label: '查询 14 天日程，避开 3 个冲突' }];
        out.actions = [{ label: '是，帮我约', op: 'start-schedule', primary: true }, { label: '先看回复', route: '#/reply' }];
      } else if (lv < 4) {
        out.text = flow === 'invited' ? '邀约已经发给王倩，正在等她确认 11/12 14:00。' : '洽谈资料已经备好，审阅后就能把邀约发给王倩。';
        out.actions = [{ label: flow === 'invited' ? '查看邀约状态' : '审阅洽谈背景', route: '#/brief', primary: true }];
      } else {
        out.text = ctx.rescheduled ? '洽谈已改到 11 月 13 日 14:00，地点不变，各系统都已同步。' : '洽谈已经定在 11 月 12 日 14:00，云枢科技深圳总部。';
        out.actions = [{ label: '查看完整行程', route: '#/trip', primary: true }];
      }
      break;
    case 'prepare_brief':
      if (lv < 1) { out.text = '对方回复后，我会自动调取企业档案、整理议程和风险点，供你审阅。'; break; }
      out.text = lv < 2 ? '同意约见后，我会同时调取云枢的企业档案、交付案例和风险记录，生成洽谈背景。' : '洽谈背景已整理好：5 个议题、2 条风险提示，还有一份邀约草稿。';
      out.steps = [{ sys: 'opp', label: '调取企业档案与案例' }, { sys: 'partner', label: '生成议程与风险提示' }];
      out.actions = [{ label: lv < 2 ? '处理这条回复' : '审阅洽谈背景', route: lv < 2 ? '#/reply' : '#/brief', primary: true }];
      break;
    case 'arrange_trip':
      if (lv < 4) {
        out.text = '机票酒店要等王倩确认时间后再订，免得改签。确认后我会按 11 月差旅标准给你 3 个航班、3 家酒店备选。';
        out.actions = [{ label: lv < 2 ? '先约见王倩' : '查看洽谈进度', route: lv < 2 ? '#/reply' : '#/brief' }];
      } else if (lv === 4) {
        out.text = '时间已确认。我按住宿 ¥900/晚的标准挑好了 3 个航班和 3 家酒店，推荐东航 MU5331 加深圳湾万怡酒店，选定后其余的我来办。';
        out.steps = [{ sys: 'travel', label: '查询协议价航班与酒店' }];
        out.actions = [{ label: '选择机酒方案', route: '#/travel-plans', primary: true }];
      } else {
        const t = ctx.travel || {};
        out.text = '深圳行程已安排好：' + (t.flight || '去程航班') + '，' + (t.hotel || '酒店') + '，两地接送也约好了。' + (ctx.rescheduled ? '改期后的调整已同步。' : '');
        out.actions = [{ label: '查看完整行程', route: '#/trip', primary: true }];
      }
      break;
    case 'reschedule':
      if (lv < 5) { out.text = '目前还没有定下的洽谈需要改期。时间确定、行程排好之后，如果对方改期，我会自动评估影响并给你调整方案。'; break; }
      if (ctx.rescheduled) { out.text = '改期已处理：洽谈改到 11/13 14:00，机票、酒店、接送、OA、会议、日历和报销都已同步更新。'; out.actions = [{ label: '查看完整行程', route: '#/trip', primary: true }]; break; }
      out.text = '收到。我会对比新旧时间，评估机票、酒店、接送、OA、会议、日历和报销七处影响，再给你两个调整方案。';
      out.steps = [{ sys: 'mail', label: '读取改期邮件' }, { sys: 'partner', label: '对比新旧时间并评估影响' }];
      out.actions = [{ label: '模拟王倩发来改期邮件', op: 'simulate-reschedule', primary: true }];
      break;
    case 'today':
      out.text = '今天 3 场会：09:00 商机周例会（已结束），14:30 华南区投标策略会，16:30 供应商资质复盘。' + (lv === 1 ? '另有一条待处理：王倩回复了投标邀请。' : '');
      out.steps = [{ sys: 'cal', label: '读取今日日程' }];
      out.actions = [{ label: '打开日历', route: '#/calendar' }].concat(lv === 1 ? [{ label: '处理王倩的回复', route: '#/reply', primary: true }] : []);
      break;
    case 'approval':
      if (lv < 5) { out.text = '还没有进行中的出差申请。机酒选定后，我会自动填好 OA 出差申请并提交给张明远。'; break; }
      out.text = ctx.oaApproved ? '出差申请 BT-20261112-018 已经由张明远审批通过，财务和行政也已同步。' : '出差申请 BT-20261112-018 已提交，目前在张明远那里，审批结果会同步到项目群。';
      out.steps = [{ sys: 'oa', label: '查询审批进度' }];
      out.actions = [{ label: '查看出差申请', route: '#/oa/detail', primary: true }];
      break;
    case 'expense':
      if (lv < 5) { out.text = '差旅确认后，我会根据机酒和补贴标准自动预填报销单，发票回来再补。'; break; }
      out.text = ctx.expenseReviewed ? '报销单已经过预审，差旅结束后补齐发票即可提交终审。' : '报销单已预填 8 个字段，还差机票行程单和酒店发票，退房后我会提醒你归集。';
      out.steps = [{ sys: 'fin', label: '读取报销预填单' }];
      out.actions = [{ label: '查看报销单', route: '#/finance/detail', primary: true }];
      break;
    case 'risk':
      out.text = '最大的风险是天穹数科也在接触云枢。建议这次会面直接谈排他期，并把数据合规责任写进合作边界；另外云枢华南以外的交付团队偏薄，需要确认人员承诺。';
      out.steps = [{ sys: 'opp', label: '读取商机与竞争情报' }];
      out.actions = [{ label: '查看商机详情', route: '#/opp/yunshu', primary: true }];
      break;
    default:
      out.intent = 'help';
      out.text = '我可以帮你处理供应商回复、约洽谈时间、准备洽谈资料、订机酒、跟进审批和报销，对方改期也能自动调整。试试下面的说法。';
  }
  return out;
}

/** 给在线模型的上下文摘要（不含任何密钥或个人敏感信息）。 */
export function contextFor(ctx) {
  return {
    商机: '前海智慧园区数字化升级项目（¥2,800万，匹配度92%）',
    供应商: '云枢科技 王倩（商务总监）',
    阶段: ctx.flow,
    已改期: !!ctx.rescheduled,
    出差申请: ctx.oaApproved ? '已审批' : (ctx.flow === 'done' ? '审批中' : '未生成'),
    可选意图: INTENTS
  };
}
