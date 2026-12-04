import { Telegram } from '../src/bot.js';

export const commands = [
  ['start', 'Як користуватися'], ['help', 'Інструкція та приклади'],
  ['demo', 'Приклад повідомлення'], ['photos', 'Мої фото'],
  ['clearphotos', 'Очистити фото'], ['id', 'Мій Telegram ID'],
].map(([command, description]) => ({ command, description }));

const { BOT_TOKEN, WEBHOOK_SECRET, WORKER_URL } = process.env;
if (!BOT_TOKEN || !WEBHOOK_SECRET || !WORKER_URL) {
  console.error('Потрібні BOT_TOKEN, WEBHOOK_SECRET та WORKER_URL.'); process.exit(1);
}
const url = new URL(WORKER_URL);
if (url.protocol !== 'https:') throw new Error('WORKER_URL має використовувати HTTPS.');
const api = new Telegram(BOT_TOKEN);
try {
  await api.call('setMyCommands', { commands });
  await api.call('setWebhook', {
    url: new URL('/webhook', url).href, secret_token: WEBHOOK_SECRET,
    allowed_updates: ['message'], max_connections: 10, drop_pending_updates: false,
  });
  const info = await api.call('getWebhookInfo');
  if (info.url !== new URL('/webhook', url).href) throw new Error('Webhook URL не збігається.');
  console.log('Webhook підключено:', info.url);
} catch (error) {
  console.error(error.message.replaceAll(BOT_TOKEN, '[hidden]')); process.exit(1);
}
