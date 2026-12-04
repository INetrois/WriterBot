import { handleMessage, Telegram, TelegramError } from './bot.js';

export function createUserBot(content, apiFactory = (token) => new Telegram(token)) {
return class UserBot {
  constructor(ctx, env) { this.ctx = ctx; this.env = env; }
  async fetch(request) {
    const update = await request.json();
    return this.ctx.blockConcurrencyWhile(async () => {
      const state = await this.ctx.storage.get('state') || { photos: {}, recent: [] };
      if (state.recent.includes(update.update_id)) return new Response('OK');
      const api = apiFactory(this.env.BOT_TOKEN);
      try {
        await handleMessage(update.message, state.photos, api, content);
      } catch (error) {
        // API/network failures are not automatically resent: delivery may have succeeded.
        // Never log errors containing token-bearing request URLs.
        const text = error instanceof TelegramError ? `Telegram не прийняв повідомлення: ${error.message}` : error.message;
        try { await api.call('sendMessage', { chat_id: update.message.chat.id, text: String(text).slice(0, 4000) }); }
        catch { console.warn('Unable to send response for update', update.update_id); }
      }
      state.recent = [...state.recent, update.update_id].slice(-100);
      await this.ctx.storage.put('state', state);
      return new Response('OK');
    });
  }
}
;
}
