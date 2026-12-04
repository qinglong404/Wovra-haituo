import assert from 'node:assert/strict';
import { test } from 'node:test';
import * as W from '../src/wovra-task.mjs';

const t0 = new Date('2026-11-05T09:32:00');
const later = s => new Date(t0.getTime() + s * 1000);

test('a new task carries the same keys Wovra writes to task.json', () => {
  const task = W.createTask({ goal: '约见云枢科技', now: t0, id: W.taskId(t0, 'abc123') });
  assert.equal(task.id, '20261105-093200-abc123');
  for (const key of ['id', 'goal', 'requirements', 'status', 'summary', 'history', 'rounds', 'task_state', 'workspace', 'safety_mode',
    'approved_tags', 'todos', 'registry', 'agent_id_scheme', 'chat', 'public_files', 'notes_started', 'created_at', 'updated_at']) {
    assert.ok(Object.hasOwn(task, key), key);
  }
  assert.equal(task.safety_mode, 'approve');
  assert.equal(task.registry[0].id, 'Main');
});

test('history only grows and state patches dedupe, then close escalations by unique match', () => {
  const task = W.createTask({ goal: 'g', now: t0 });
  W.record(task, 'tool_call', 'calendar.free_slots 14 天', later(1));
  W.applyStatePatch(task, { escalations: ['是否约见王倩（建议 11/12 14:00）', '是否发送邀约'], decisions: ['A', 'A'] });
  assert.deepEqual(task.task_state.decisions, ['A']);
  const ambiguous = W.applyStatePatch(task, { closed: [{ field: 'escalations', match: '是否' }] });
  assert.equal(ambiguous.unmatched.length, 1, 'two hits must not close anything');
  const report = W.applyStatePatch(task, { closed: [{ field: 'escalations', match: '约见王倩' }] });
  assert.deepEqual(task.task_state.escalations, ['是否发送邀约']);
  assert.equal(report.closed[0][0], 'escalations');
  assert.equal(task.history.length, 1);
  assert.equal(task.updated_at, '2026-11-05T09:32:01');
});

test('stages verify into plan history and render like Wovra report.md', () => {
  const task = W.createTask({ goal: '约见云枢科技', now: t0, requirements: ['敏感操作先问人'] });
  W.startStage(task, 'Main', { id: 'M1', seq: 1, goal: '研判回复', acceptance: ['附原文依据'], items: ['读取回复', '研判意向'] });
  W.checkItem(task, 'Main', '读取回复');
  let md = W.renderReport(task);
  assert.match(md, /- 阶段 M1 研判回复（自 R1；工作项 1\/2）/);
  assert.match(md, /  - \[x\] 读取回复/);
  W.checkItem(task, 'Main', '研判意向');
  W.verifyStage(task, 'Main', later(9));
  md = W.renderReport(task);
  assert.match(md, /已验收 1 个阶段/);
  assert.match(md, /## 需求\n\n- 敏感操作先问人/);
});
