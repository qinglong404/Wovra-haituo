import assert from 'node:assert/strict';
import {test} from 'node:test';
import {handleApi} from '../src/gateway.mjs';
import {fields, nextCase, parseDemo, reviewCase, sampleMail, revisedMail} from '../src/workflow.mjs';

const cfg = {HIAGENT_API_BASE:'https://agent.invalid/api/v1', HIAGENT_APP_KEY:'app-local-test', HIAGENT_API_KEY:'key-fake-test', HAITOP_ACCESS_CODE:'access-fake-test'};
const request = (mail = sampleMail, code = cfg.HAITOP_ACCESS_CODE, origin = 'https://haitop.invalid') => new Request('https://haitop.invalid/api/meeting-brief', {
  method:'POST', headers:{origin,'Content-Type':'application/json','x-haitop-access-code':code}, body:JSON.stringify({mail})
});
test('reviewing a draft and receiving a revised email preserves history and calls out rescheduling', () => {
  const first = reviewCase(nextCase(null, parseDemo(sampleMail), 'offline'));
  assert.equal(first.phase,'已确认简报');
  const second = nextCase(first, parseDemo(revisedMail), 'offline');
  assert.deepEqual(second.changes,[{key:'time',from:'11月12日 14:00–16:00',to:'11月13日 10:00–11:00'}]);
  assert.deepEqual(second.history,['已整理邮件','人工确认简报','已整理邮件']);
  assert.equal(second.phase,'待人工复核');
});
test('HiAgent contract creates a conversation and parses grounded output', async () => {
  const actual = Object.fromEntries(fields.map(key => [key,{text:'',evidence:''}]));
  actual.time = {text:'11月12日 14:00–16:00',evidence:'候选时间：11月12日 14:00–16:00'};
  actual.location = {text:'未提及的地址',evidence:'邮件中没有这句'};
  const calls = [];
  const mock = async (url, opts) => {
    const body = JSON.parse(opts.body);
    calls.push([new URL(url).pathname, body]);
    assert.equal(opts.headers.Apikey,cfg.HIAGENT_API_KEY);
    return Response.json(calls.length === 1 ? {Conversation:{AppConversationID:'test-cid'}} : {Data:{Answer:'整理结果：\n```json\n'+JSON.stringify(actual)+'\n```'}});
  };
  const response = await handleApi(request(),cfg,mock);
  assert.equal(response.status,200);
  const data = await response.json();
  assert.equal(data.mode,'hiagent');
  assert.equal(data.brief.time.text,'11月12日 14:00–16:00');
  assert.equal(data.brief.location.text,'待确认');
  assert.deepEqual(calls.map(([path]) => path),['/api/v1/create_conversation','/api/v1/chat_query_v2']);
  assert.equal(calls[1][1].UserID,calls[0][1].UserID);
  assert.equal(calls[1][1].AppConversationID,'test-cid');
  assert.equal(calls[1][1].ResponseMode,'blocking');
  assert.deepEqual(calls[1][1].QueryExtends,{Files:[]});
});
test('a visitor cannot call the upstream without a valid code and matching origin', async () => {
  const denied = () => { throw new Error('unexpected network'); };
  assert.equal((await handleApi(request(sampleMail,'wrong'),cfg,denied)).status,401);
  assert.equal((await handleApi(request(sampleMail,cfg.HAITOP_ACCESS_CODE,'https://other.invalid'),cfg,denied)).status,403);
  assert.equal((await handleApi(request(),{},denied)).status,503);
  assert.equal((await handleApi(request('文'.repeat(30000)),cfg,denied)).status,413);
});
