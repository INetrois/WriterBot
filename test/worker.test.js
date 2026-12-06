import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { render } from '../src/formatter.js';
import { createWorker, handleMessage, Telegram } from '../src/bot.js';
import { createUserBot } from '../src/session.js';

const fixtures = JSON.parse(readFileSync(new URL('./formatter-fixtures.json', import.meta.url)));
for (const fixture of fixtures) test(`Python parity: ${fixture.name}`, () => {
  assert.deepEqual(render(fixture.source, fixture.photos), fixture.expected);
});
test('invalid tables, missing photos, unsafe links and unclosed details fail', () => {
  for (const source of ['{table\nA | B\n1\n}', '{photo1}', '{button: Bad | javascript:alert(1)}', '{details: Open\ntext']) {
    assert.throws(() => render(source));
  }
});
test('all users get their own responses and photo maps', async () => {
  const calls = [], photosA = {}, photosB = {};
  const api = { call: async (method, payload) => { calls.push({ method, payload }); } };
  const message = { chat: { id: 12, type: 'private' }, from: { id: 12 } };
  await handleMessage({ ...message, photo: [{ file_id: 'small', width: 10, height: 10 }, { file_id: 'large', width: 100, height: 100 }] }, photosA, api, {});
  assert.deepEqual(photosA, { photo1: 'large' });
  assert.deepEqual(photosB, {});
  await handleMessage({ ...message, text: '{title: Hi}\n\n{photo1}\n\nAfter' }, photosA, api, {});
  assert.equal(calls.at(-1).method, 'sendRichMessage');
  assert.equal(calls.at(-1).payload.chat_id, 12);
  assert.equal(calls.at(-1).payload.rich_message.media[0].media.media, 'large');
  await assert.rejects(handleMessage({ ...message, text: '{photo1}' }, photosB, api, {}));
  await handleMessage({ ...message, text: '/clearphotos' }, photosA, api, {});
  assert.deepEqual(photosA, {});
});
test('start uses rich help and Markdown file supports photos', async () => {
  const help = readFileSync(new URL('../help.md', import.meta.url), 'utf8'), calls = [];
  const api = { call: async (method, payload) => calls.push({ method, payload }), download: async () => '{photo1}' };
  const message = { chat: { id: 3 }, from: { id: 3 }, text: '/start' };
  await handleMessage(message, {}, api, { help });
  assert.equal(calls.at(-1).payload.rich_message.markdown.match(/<details>/g).length, 7);
  await handleMessage({ ...message, text: '', document: { file_name: 'notice.md' } }, { photo1: 'abc' }, api, {});
  assert.equal(calls.at(-1).payload.rich_message.media[0].media.media, 'abc');
});
test('webhook authenticates, ignores groups, routes private updates by user', async () => {
  const worker = createWorker(), received = [];
  const env = { BOT_TOKEN: 'token', WEBHOOK_SECRET: 'secret', USERS: {
    idFromName: (id) => id,
    get: (id) => ({ fetch: async (request) => { received.push([id, await request.json()]); return new Response('OK'); } }),
  } };
  const update = { update_id: 8, message: { chat: { id: 7, type: 'private' }, from: { id: 7 }, text: '/start' } };
  const request = (body, secret = 'secret') => new Request('https://example.com/webhook', {
    method: 'POST', headers: { 'X-Telegram-Bot-Api-Secret-Token': secret }, body: JSON.stringify(body),
  });
  assert.equal((await worker.fetch(request(update, 'wrong'), env)).status, 401);
  assert.equal((await worker.fetch(request(update), env)).status, 200);
  assert.equal(received[0][0], '7');
  update.message.chat.type = 'group';
  await worker.fetch(request(update), env);
  assert.equal(received.length, 1);
  assert.equal((await worker.fetch(new Request('https://example.com/health'), env)).status, 200);
});
test('network errors do not expose token and oversized files are rejected', async () => {
  const token = 'secret-token';
  const api = new Telegram(token, async () => { throw new Error(`https://api.telegram.org/bot${token}`); });
  await assert.rejects(api.call('getMe'), (error) => !error.message.includes(token));
  await assert.rejects(api.download({ file_size: 128 * 1024 + 1 }));
});
test('native Worker fetch keeps the global receiver and clears its timeout', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async function () {
    assert.equal(this, globalThis);
    return Response.json({ ok: true, result: { id: 1 } });
  };
  try {
    assert.deepEqual(await new Telegram('test').call('getMe'), { id: 1 });
  } finally { globalThis.fetch = original; }
});
test('Durable Object persists photos across instances and ignores duplicate deliveries', async () => {
  const state = new Map(), calls = [];
  const ctx = {
    blockConcurrencyWhile: (fn) => fn(),
    storage: { get: async (key) => structuredClone(state.get(key)), put: async (key, value) => state.set(key, structuredClone(value)) },
  };
  const Session = createUserBot({}, () => ({ call: async (method, payload) => calls.push({ method, payload }) }));
  const photo = { update_id: 10, message: { chat: { id: 7 }, from: { id: 7 }, photo: [{ file_id: 'saved' }] } };
  const req = (update) => new Request('https://internal/update', { method: 'POST', body: JSON.stringify(update) });
  await new Session(ctx, {}).fetch(req(photo));
  await new Session(ctx, {}).fetch(req(photo));
  assert.equal(calls.length, 1);
  await new Session(ctx, {}).fetch(req({ update_id: 11, message: { chat: { id: 7 }, from: { id: 7 }, text: '{photo1}' } }));
  assert.equal(calls.at(-1).payload.rich_message.media[0].media.media, 'saved');
  assert.deepEqual(state.get('state').recent, [10, 11]);
});
