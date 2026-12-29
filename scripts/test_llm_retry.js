'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { request, serverDelay } = require('./llm-retry.js');
const reply = (status, body = '{}', headers = {}) => new Response(body, { status, headers });
for (const status of [400, 401, 402, 403, 404, 422]) {
  test(`no retry for HTTP ${status}`, async () => {
    let count = 0;
    const result = await request(async () => { count++; return reply(status); }, 'mock://provider', {});
    assert.equal(count, 1); assert.equal(result.response.status, status);
  });
}
for (const status of [429, 500, 502, 503, 504]) {
  test(`HTTP ${status} bounded to three attempts with backoff`, async () => {
    let count = 0; const pauses = [];
    const result = await request(async () => { count++; return reply(status); }, '', {}, { sleep: async ms => pauses.push(ms) });
    assert.equal(count, 3); assert.deepEqual(pauses, [1000, 2000]);
    assert.equal(result.response.status, status);
  });
}
test('transient recovery returns successful body', async () => {
  let count = 0;
  const result = await request(async () => reply(++count === 1 ? 503 : 200, '{"ok":true}'), '', {}, {sleep: async () => {}});
  assert.equal(count, 2); assert.equal(JSON.parse(result.text).ok, true);
});
test('Retry-After seconds and date; malformed hint ignored', () => {
  assert.equal(serverDelay(new Headers({'Retry-After':'4'}), '{}'), 4000);
  assert.equal(serverDelay(new Headers({'Retry-After':'Thu, 01 Jan 1970 00:00:05 GMT'}), '{}', 1000), 4000);
  assert.equal(serverDelay(new Headers({'Retry-After':'nonsense'}), '{}'), null);
});
test('RetryInfo respected; larger of body and header; long hint stops retry', async () => {
  const body = JSON.stringify({error:{details:[{'@type':'type.googleapis.com/google.rpc.RetryInfo',retryDelay:'12s'}]}});
  assert.equal(serverDelay(new Headers({'Retry-After':'3'}), body), 12000);
  let count = 0;
  await request(async () => { count++; return reply(429, body); }, '', {});
  assert.equal(count, 1);
});
test('header hint controls pause', async () => {
  let count = 0; const pauses = [];
  await request(async () => reply(++count === 1 ? 503 : 200, '{}', {'Retry-After':'5'}), '', {}, {sleep: async ms => pauses.push(ms)});
  assert.deepEqual(pauses, [5000]);
});
test('network rejection is terminal and does not expose details itself', async () => {
  let count = 0;
  await assert.rejects(request(async () => { count++; throw new TypeError('offline'); }, '', {}));
  assert.equal(count, 1);
});
test('timeout aborts and never starts overlapping retry', async () => {
  let signal; let count = 0;
  await assert.rejects(request(async (_, init) => { count++; signal = init.signal; return new Promise(() => {}); }, '', {}, {timeoutMs: 5}), /timed out/);
  assert.equal(count, 1); assert.equal(signal.aborted, true);
});
