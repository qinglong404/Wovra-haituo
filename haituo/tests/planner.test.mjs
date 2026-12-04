import assert from 'node:assert/strict';
import { test } from 'node:test';
import { detectIntent, respond, sanitizeIntent } from '../src/planner.mjs';
import { MAILS, briefFor, compareMeeting } from '../src/workflow.mjs';

test('everyday phrasing maps to the right intent', () => {
  assert.equal(detectIntent('王倩回复说了什么？'), 'summarize_reply');
  assert.equal(detectIntent('帮我约云枢下周见一面'), 'schedule_meeting');
  assert.equal(detectIntent('下周去深圳的机票酒店帮我订一下'), 'arrange_trip');
  assert.equal(detectIntent('对方说要改到13号'), 'reschedule');
  assert.equal(detectIntent('今天还有什么安排'), 'today');
  assert.equal(detectIntent('出差申请批了吗？'), 'approval');
  assert.equal(detectIntent('报销还差什么？'), 'expense');
  assert.equal(detectIntent('随便聊聊天气'), 'help');
  assert.equal(sanitizeIntent('delete_all_mail'), 'help');
});

test('the planner never offers a step the flow has not reached', () => {
  assert.equal(respond('arrange_trip', { flow: 'replied' }).actions.some(a => a.route === '#/travel-plans'), false);
  assert.equal(respond('arrange_trip', { flow: 'confirmed' }).actions[0].route, '#/travel-plans');
  assert.equal(respond('schedule_meeting', { flow: 'replied' }).actions[0].op, 'start-schedule');
  assert.equal(respond('reschedule', { flow: 'done' }).actions[0].op, 'simulate-reschedule');
});

test('offline briefs only keep evidence that appears verbatim, and the reschedule is detected', () => {
  const reply = briefFor(MAILS.reply);
  assert.equal(reply.time.text, '11/12（周四）下午');
  assert.equal(reply.materials.text, '待确认', 'nothing about materials in the mail, so it stays unconfirmed');
  for (const f of Object.values(reply)) if (f.evidence) assert.ok(MAILS.reply.includes(f.evidence));
  const changes = compareMeeting({ time: '11/12（周四）14:00–16:00', location: '云枢科技深圳总部' }, briefFor(MAILS.reschedule));
  assert.deepEqual(changes.map(c => c.key), ['time']);
  assert.equal(changes[0].to, '11/13（周五）14:00–16:00');
});
