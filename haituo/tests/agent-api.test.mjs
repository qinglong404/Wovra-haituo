import assert from 'node:assert/strict';
import { test } from 'node:test';
import { handleApi } from '../src/gateway.mjs';

const code = 'access-fake-test';
const hiagent = { HIAGENT_API_BASE: 'https://agent.invalid/api/v1', HIAGENT_APP_KEY: 'app-local-test', HIAGENT_API_KEY: 'key-fake-test', HAITOP_ACCESS_CODE: code };
const openai = { LLM_API_BASE: 'https://llm.invalid/v1', LLM_API_KEY: 'sk-fake', LLM_MODEL: 'demo-model', HAITOP_ACCESS_CODE: code };
const ask = (message, path = '/api/agent') => new Request('https://haitop.invalid' + path, {
  method: 'POST', headers: { origin: 'https://haitop.invalid', 'Content-Type': 'application/json', 'x-haitop-access-code': code },
  body: JSON.stringify({ message, context: { 阶段: 'replied' } })
});

test('status reports which upstream is configured', async () => {
  const none = await (await handleApi(new Request('https://haitop.invalid/api/status'), {})).json();
  assert.deepEqual(none, { onlineAvailable: false, provider: null });
  const hi = await (await handleApi(new Request('https://haitop.invalid/api/status'), hiagent)).json();
  assert.equal(hi.provider, 'hiagent');
});

test('HiAgent chat: prose around the JSON is tolerated and unknown intents fall back to help', async () => {
  const calls = [];
  const mock = async (url, opts) => {
    calls.push(new URL(url).pathname);
    assert.equal(opts.headers.Apikey, hiagent.HIAGENT_API_KEY);
    if (calls.length === 1) return Response.json({ Conversation: { AppConversationID: 'cid-1' } });
    const body = JSON.parse(opts.body);
    assert.match(body.Query, /意图只能从这些键中选一个/);
    return Response.json({ Data: { Answer: '好的：\n{"intent":"schedule_meeting","reply":"11/12 14:00 双方都空，要约吗？"}' } });
  };
  const data = await (await handleApi(ask('帮我约王倩'), hiagent, mock)).json();
  assert.deepEqual(calls, ['/api/v1/create_conversation', '/api/v1/chat_query_v2']);
  assert.equal(data.intent, 'schedule_meeting');
  assert.equal(data.mode, 'hiagent');
  const rogue = async (url) => new URL(url).pathname.endsWith('create_conversation')
    ? Response.json({ Conversation: { AppConversationID: 'cid-2' } })
    : Response.json({ Data: { Answer: '{"intent":"wire_money","reply":"已转账"}' } });
  assert.equal((await (await handleApi(ask('转账'), hiagent, rogue)).json()).intent, 'help');
});

test('OpenAI-compatible upstream works through the same endpoint', async () => {
  const mock = async (url, opts) => {
    assert.equal(new URL(url).pathname, '/v1/chat/completions');
    assert.equal(opts.headers.Authorization, 'Bearer sk-fake');
    assert.equal(JSON.parse(opts.body).model, 'demo-model');
    return Response.json({ choices: [{ message: { content: '{"intent":"today","reply":"今天有 3 场会。"}' } }] });
  };
  const data = await (await handleApi(ask('今天有什么安排'), openai, mock)).json();
  assert.equal(data.intent, 'today');
  assert.equal(data.mode, 'openai');
});
