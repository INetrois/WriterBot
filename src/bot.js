import { MAX_BYTES, render } from './formatter.js';

export class TelegramError extends Error {
  constructor(message, status = 0) { super(message); this.status = status; }
}

export class Telegram {
  constructor(token, fetcher = globalThis.fetch.bind(globalThis)) { this.token = token; this.fetcher = fetcher; }
  async call(method, payload = {}) {
    let data;
    const started = Date.now();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 7000);
    try {
      const response = await this.fetcher(`https://api.telegram.org/bot${this.token}/${method}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload), signal: controller.signal,
      });
      data = await response.json();
    } catch (error) {
      console.warn('Telegram transport error', method, String(error.message).replaceAll(this.token, '[hidden]'), Date.now() - started);
      throw new TelegramError('Не вдалося зв’язатися з Telegram. Перевір чат перед повтором.');
    } finally { clearTimeout(timer); }
    console.info('Telegram response', method, data.error_code || 200, Date.now() - started);
    if (!data.ok) throw new TelegramError(String(data.description || 'Помилка Telegram').replaceAll(this.token, '[hidden]'), data.error_code);
    return data.result;
  }
  async download(document) {
    if (document.file_size > MAX_BYTES) throw new Error('Файл завеликий: максимум 128 КіБ.');
    const info = await this.call('getFile', { file_id: document.file_id });
    const path = info.file_path;
    if (!path || path.startsWith('/') || path.split('/').includes('..') || path.includes('://')) throw new Error('Некоректний шлях файлу.');
    let response;
    try { response = await this.fetcher(`https://api.telegram.org/file/bot${this.token}/${path}`, { signal: AbortSignal.timeout(7000) }); }
    catch { throw new Error('Не вдалося завантажити файл.'); }
    if (!response.ok || !response.body) throw new Error('Не вдалося завантажити файл.');
    const reader = response.body.getReader(), chunks = [];
    let total = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.length;
      if (total > MAX_BYTES) { await reader.cancel(); throw new Error('Файл завеликий: максимум 128 КіБ.'); }
      chunks.push(value);
    }
    const bytes = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
    try { return new TextDecoder('utf-8', { fatal: true }).decode(bytes); }
    catch { throw new Error('Збережи файл у кодуванні UTF-8.'); }
  }
}

export async function handleMessage(message, photos, api, content) {
  const chat_id = message.chat.id;
  const text = message.text || '';
  const command = text.startsWith('/') ? text.split(/\s/, 1)[0].split('@')[0] : '';
  const reply = (text) => api.call('sendMessage', { chat_id, text: text.slice(0, 4000) });
  if (command === '/start' || command === '/help') {
    await api.call('sendRichMessage', { chat_id, rich_message: render(content.help) });
  } else if (command === '/id') await reply(`Твій Telegram ID: ${message.from.id}`);
  else if (command === '/photos') await reply(Object.keys(photos).length ? `Твої фото: ${Object.keys(photos).join(', ')}. Вставляй {photo1} окремим рядком.` : 'Фото ще немає. Надішли фото як фото — отримаєш мітку photo1.');
  else if (command === '/clearphotos') {
    for (const alias of Object.keys(photos)) delete photos[alias];
    await reply('Список фото очищено. Наступне фото матиме мітку photo1.');
  } else if (message.photo?.length) {
    const caption = (message.caption || '').trim();
    if (caption && !/^photo[1-9]\d*$/.test(caption)) throw new Error('Підпис фото має містити лише photo1, photo2 тощо; або надішли без підпису.');
    const number = caption ? Number(caption.slice(5)) : Math.max(0, ...Object.keys(photos).map((key) => Number(key.slice(5)))) + 1;
    if (!Number.isSafeInteger(number) || number < 1 || number > 50) throw new Error('Доступні photo1–photo50. Заміни фото або виконай /clearphotos.');
    const largest = [...message.photo].sort((a, b) => (b.width || 0) * (b.height || 0) - (a.width || 0) * (a.height || 0))[0];
    photos[`photo${number}`] = largest.file_id;
    await reply(`Фото збережено як photo${number} ✅\nВстав {photo${number}} окремим рядком між абзацами.\nЗ підписом: {photo${number}: Опис фото}`);
  } else {
    let source;
    if (command === '/demo') source = content.demo;
    else if (command) throw new Error('Невідома команда. /help — інструкція.');
    else if (message.document) {
      if (!/\.(md|markdown)$/i.test(message.document.file_name || '')) throw new Error('Надішли файл .md або .markdown.');
      source = await api.download(message.document);
    } else if (text) source = text;
    else throw new Error('Надішли текст, фото або файл .md. /help — інструкція.');
    await api.call('sendRichMessage', { chat_id, rich_message: render(source, photos) });
  }
}

export function createWorker() {
  return {
    async fetch(request, env) {
      const url = new URL(request.url);
      if (request.method === 'GET' && url.pathname === '/health') return Response.json({ ok: true, service: 'WriterBot' });
      if (url.pathname !== '/webhook') return new Response('Not found', { status: 404 });
      if (request.method !== 'POST') return new Response('Method not allowed', { status: 405 });
      if (!env.BOT_TOKEN || !env.WEBHOOK_SECRET) return new Response('Not configured', { status: 503 });
      if (request.headers.get('X-Telegram-Bot-Api-Secret-Token') !== env.WEBHOOK_SECRET) return new Response('Unauthorized', { status: 401 });
      if (Number(request.headers.get('content-length')) > 1024 * 1024) return new Response('Too large', { status: 413 });
      let update;
      try { update = await request.json(); } catch { return new Response('Invalid JSON', { status: 400 }); }
      const message = update.message;
      if (!message || message.chat?.type !== 'private' || !Number.isSafeInteger(message.from?.id) || !Number.isSafeInteger(update.update_id)) return new Response('OK');
      const stub = env.USERS.get(env.USERS.idFromName(String(message.from.id)));
      return stub.fetch(new Request('https://user.internal/update', { method: 'POST', body: JSON.stringify(update) }));
    },
  };
}
