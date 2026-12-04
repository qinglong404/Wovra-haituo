// 海拓伙伴的任务运行时：Wovra Task 模型的 JavaScript 移植。
//
// 对应 Wovra 仓库 src/wovra/task.py：
//   Task      —— 持久任务（目标、需求、状态、只追加的历史、任务状态账本、计划账本）
//   TaskState —— 当前状态账本（约束 / 决策 / 已完成 / 已知问题 / 待解决 / 决策升级 …）
//   record()  —— 追加一条历史事件
//   apply_state_patch() —— 列表字段追加去重、按片段唯一匹配结案
//   report.md —— 给人看的进度报告（人与 AI 的共享接口）
// 字段名与 Wovra 保持一致，导出的 task.json 可被 Wovra 的 Task.load 直接读取。

export const STATE_LIST_CAP = 200;
export const PATCH_LIST_FIELDS = ['constraints', 'decisions', 'completed', 'known_issues', 'open_questions', 'escalations', 'experiments'];
export const KIND_LABELS = {
  user_input: '用户输入', tool_call: '调用工具', tool_result: '工具结果', final_answer: '最终回答',
  task_context_loaded: '加载上下文', file_change: '文件变更', usage: '用量',
  // 海拓扩展的事件类型（Wovra 渲染时按原名显示，不影响加载）
  escalation: '待你拍板', human_decision: '人工拍板', agent_note: '伙伴研判'
};

const pad = n => String(n).padStart(2, '0');

/** Python isoformat(timespec="seconds") 的本地时间写法：2026-11-05T09:32:04 */
export function isoSeconds(date) {
  const d = date instanceof Date ? date : new Date(date);
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' +
    pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}

/** Wovra 的任务 id：YYYYMMDD-HHMMSS-6 位十六进制 */
export function taskId(date, suffix) {
  const d = date instanceof Date ? date : new Date(date);
  const hex = String(suffix || Math.floor(Math.random() * 0xffffff).toString(16)).toLowerCase().replace(/[^0-9a-f]/g, '').padStart(6, '0').slice(-6);
  return d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + '-' + pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds()) + '-' + hex;
}

export function emptyState(goal) {
  return {
    goal: goal || '', constraints: [], decisions: [], completed: [], known_issues: [],
    open_questions: [], escalations: [], experiments: [], current_status: '', is_done: false
  };
}

/** 新建任务。字段顺序与 Wovra Task dataclass 一致。 */
export function createTask(opts) {
  const now = isoSeconds(opts.now || new Date());
  return {
    id: opts.id || taskId(opts.now || new Date()),
    goal: opts.goal || '',
    requirements: (opts.requirements || []).slice(),
    status: 'in_progress',
    summary: '',
    history: [],
    rounds: [],
    task_state: Object.assign(emptyState(opts.goal), { constraints: (opts.constraints || []).slice() }),
    workspace: opts.workspace || '',
    safety_mode: 'approve',
    approved_tags: [],
    mode: '',
    provider: opts.provider || '',
    model: opts.model || '',
    reasoning: '',
    parent_id: '',
    org_context: '',
    pending_instruction: '',
    todo: {},
    todos: {},
    registry: [{
      id: 'Main', name: '主agent', description: '全局协调与未归属事务',
      file_domains: [], status: 'active', inbox: [], ctx_cur: 0, ctx_peak: 0, window: 0
    }],
    agent_id_scheme: 2,
    pending_view: '',
    chat: [],
    file_map_sig: '',
    public_files: [],
    notes_started: false,
    created_at: now,
    updated_at: now
  };
}

/** 向历史追加一条事件（只追加，不修改）。 */
export function record(task, kind, detail, at) {
  const time = isoSeconds(at || new Date());
  task.history.push({ time, kind, detail: String(detail) });
  task.updated_at = time;
  return task.history[task.history.length - 1];
}

/** TaskState.apply_patch + Task.apply_state_patch 的同义实现。返回结案报告。 */
export function applyStatePatch(task, patch) {
  const state = Object.assign(emptyState(), task.task_state || {});
  if (patch.goal) state.goal = String(patch.goal);
  if (typeof patch.is_done === 'boolean') state.is_done = patch.is_done;
  if (patch.current_status) state.current_status = String(patch.current_status);
  for (const name of PATCH_LIST_FIELDS) {
    const items = patch[name];
    if (!Array.isArray(items)) continue;
    const merged = state[name] = (state[name] || []).slice();
    for (const item of items) {
      const text = String(item).trim();
      if (text && !merged.includes(text)) merged.push(text);
    }
    merged.splice(0, Math.max(0, merged.length - STATE_LIST_CAP));
  }
  const report = { closed: [], unmatched: [] };
  for (const entry of patch.closed || []) {
    if (!entry || typeof entry !== 'object') continue;
    const field = String(entry.field || '').trim();
    const snippet = String(entry.match || '').trim();
    if (!PATCH_LIST_FIELDS.includes(field) || !snippet) continue;
    const items = state[field] || [];
    const hits = items.filter(x => x.includes(snippet));
    if (hits.length === 1) {
      state[field] = items.filter(x => x !== hits[0]);
      report.closed.push([field, hits[0]]);
    } else {
      report.unmatched.push([field, snippet]);
    }
  }
  task.task_state = state;
  if (state.goal) task.goal = state.goal;
  if (patch.is_done === true && task.status !== 'done') task.status = 'done';
  return report;
}

/** 粗粒度状态（Wovra 约定：in_progress / blocked / done / merged）。 */
export function setStatus(task, status, at) {
  if (!['in_progress', 'blocked', 'done', 'merged'].includes(status)) return false;
  task.status = status;
  task.updated_at = isoSeconds(at || new Date());
  return true;
}

/** 计划账本（Wovra 的阶段 / 工作项）。只保留当前阶段，验收后进入 history。 */
export function startStage(task, owner, stage) {
  const plan = task.todos[owner] || (task.todos[owner] = {});
  plan.milestone = {
    id: stage.id, goal: stage.goal, acceptance: (stage.acceptance || []).slice(),
    planned: true, started_seq: stage.seq || null, deferred: []
  };
  plan.steps = (stage.items || []).map(text => ({ text, done: false }));
  plan.history = plan.history || [];
  return plan;
}

export function checkItem(task, owner, text) {
  const plan = task.todos[owner];
  if (!plan || !plan.steps) return false;
  const step = plan.steps.find(s => s.text === text) || plan.steps.find(s => s.text.includes(text));
  if (!step) return false;
  step.done = true;
  return true;
}

export function verifyStage(task, owner, at) {
  const plan = task.todos[owner];
  if (!plan || !plan.milestone) return null;
  const entry = {
    id: plan.milestone.id, goal: plan.milestone.goal,
    acceptance: plan.milestone.acceptance.slice(), verified_at: isoSeconds(at || new Date())
  };
  plan.history = (plan.history || []).concat([entry]);
  plan.milestone = null;
  plan.steps = [];
  return entry;
}

function oneLine(text, limit) {
  const collapsed = String(text == null ? '' : text).split(/\s+/).filter(Boolean).join(' ');
  limit = limit || 120;
  return collapsed.length <= limit ? collapsed : collapsed.slice(0, limit) + '…';
}

function planLines(todo) {
  todo = todo || {};
  const milestone = todo.milestone;
  const steps = todo.steps || [];
  const history = todo.history || [];
  if (!milestone) {
    const lines = ['-（无进行中的阶段）'];
    if (history.length) {
      const last = history[history.length - 1];
      lines.push('- 已验收 ' + history.length + ' 个阶段（最近：' + (last.id ? last.id + ' ' : '') + oneLine(last.goal, 50) + '）');
    }
    return lines;
  }
  const doneN = steps.filter(s => s.done).length;
  const detail = [];
  if (milestone.started_seq != null) detail.push('自 R' + milestone.started_seq);
  if (steps.length || milestone.planned) detail.push('工作项 ' + doneN + '/' + steps.length);
  const lines = ['- 阶段 ' + (milestone.id ? milestone.id + ' ' : '') + oneLine(milestone.goal, 80) + (detail.length ? '（' + detail.join('；') + '）' : '')];
  if ((milestone.acceptance || []).length) lines.push('- 验收标准：' + milestone.acceptance.map(a => oneLine(a, 60)).join('；'));
  for (const s of steps) lines.push('  - [' + (s.done ? 'x' : ' ') + '] ' + oneLine(s.text, 80));
  for (const d of milestone.deferred || []) lines.push('  - [待人工验收] ' + oneLine(d, 60));
  if (history.length) lines.push('- 已验收 ' + history.length + ' 个阶段');
  return lines;
}

/** 渲染 report.md（与 Wovra Task._render_report 的版式一致）。 */
export function renderReport(task) {
  const lines = [
    '# 任务报告：' + task.id, '',
    '- **目标**：' + task.goal,
    '- **状态**：' + task.status,
    '- **创建时间**：' + task.created_at,
    '- **更新时间**：' + task.updated_at
  ];
  if (task.requirements.length) {
    lines.push('\n## 需求\n');
    for (const r of task.requirements) lines.push('- ' + r);
  }
  lines.push('\n## 计划（阶段 / 工作项）\n');
  const plans = Object.entries(task.todos || {}).filter(([, v]) => v && typeof v === 'object');
  if (!plans.length) lines.push('-（无进行中的阶段）');
  else if (plans.length === 1) lines.push(...planLines(plans[0][1]));
  else for (const [owner, plan] of plans) {
    lines.push('- 「' + owner + '」的计划：');
    lines.push(...planLines(plan).map(l => '  ' + l));
  }
  lines.push('\n## 当前进展（AI 维护）\n');
  const st = task.task_state || {};
  const progress = [];
  if (st.current_status) progress.push('当前状态：' + st.current_status);
  const sections = [['已完成', 'completed'], ['已决策', 'decisions'], ['已知问题', 'known_issues'], ['待解决问题', 'open_questions'], ['决策升级', 'escalations'], ['约束', 'constraints']];
  for (const [label, key] of sections) {
    const items = st[key] || [];
    if (items.length) progress.push(label + '：\n' + items.map(i => '- ' + i).join('\n'));
  }
  lines.push(task.summary || progress.join('\n\n') || '_尚无进展摘要。_');
  if (task.history.length) {
    lines.push('\n## 时间线\n');
    for (const e of task.history) {
      lines.push('- `' + e.time + '` **' + (KIND_LABELS[e.kind] || e.kind) + '**：' + oneLine(e.detail));
    }
    lines.push('\n> 各事件为单行摘要；未截断的工具返回原文见同目录 task.json。');
  }
  return lines.join('\n') + '\n';
}

/** task.json：与 Wovra save() 相同的缩进与键。 */
export function toTaskJSON(task) {
  return JSON.stringify(task, null, 2);
}
