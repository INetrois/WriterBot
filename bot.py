#!/usr/bin/env python3
"""Telegram Markdown notification bot. Python 3.11+, standard library only."""
import argparse
import json
import logging
import os
import re
from pathlib import Path
import sqlite3
import time
import urllib.error
import urllib.request

from formatter import MAX_BYTES, render

ROOT = Path(__file__).resolve().parent
HELP = (ROOT / 'help.md').read_text(encoding='utf-8')


class APIError(Exception):
    def __init__(self, data):
        self.code = data.get('error_code', 0)
        self.retry_after = data.get('parameters', {}).get('retry_after', 0)
        super().__init__(data.get('description', 'Помилка Telegram API'))


class Telegram:
    def __init__(self, token):
        self.base = f'https://api.telegram.org/bot{token}/'
        self.file_base = f'https://api.telegram.org/file/bot{token}/'

    def call(self, method, **payload):
        request = urllib.request.Request(self.base + method,
                    data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                data = json.load(response)
        except urllib.error.HTTPError as error:
            try:
                data = json.loads(error.read())
            except (ValueError, UnicodeError):
                raise APIError({'error_code': error.code, 'description': f'HTTP {error.code}'}) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            # Never expose request URLs: they contain the bot token.
            raise APIError({'description': 'Мережева помилка; результат надсилання може бути невідомий.'}) from None
        if not data.get('ok'):
            raise APIError(data)
        return data['result']

    def download(self, document):
        if document.get('file_size', 0) > MAX_BYTES:
            raise ValueError('Файл завеликий: максимум 128 КіБ.')
        info = self.call('getFile', file_id=document['file_id'])
        path = info.get('file_path', '')
        if not path or path.startswith('/') or '..' in path.split('/') or '://' in path:
            raise ValueError('Telegram повернув некоректний шлях файлу.')
        try:
            with urllib.request.urlopen(self.file_base + path, timeout=30) as response:
                content = response.read(MAX_BYTES + 1)
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ValueError('Не вдалося завантажити файл. Спробуйте знову.') from None
        if len(content) > MAX_BYTES:
            raise ValueError('Файл завеликий: максимум 128 КіБ.')
        try:
            return content.decode('utf-8-sig')
        except UnicodeError:
            raise ValueError('Збережіть .md у кодуванні UTF-8.') from None


class Bot:
    def __init__(self, api, db):
        self.api, self.db = api, db
        db.executescript('CREATE TABLE IF NOT EXISTS drafts (user_id INTEGER PRIMARY KEY, payload TEXT);'
                         'CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value INTEGER);'
                         'CREATE TABLE IF NOT EXISTS photos (user_id INTEGER, number INTEGER, file_id TEXT NOT NULL,'
                         ' PRIMARY KEY (user_id, number));')

    def photos(self, user):
        return {f'photo{number}': file_id for number, file_id in self.db.execute(
            'SELECT number, file_id FROM photos WHERE user_id=? ORDER BY number', (user,))}

    def save_photo(self, user, message):
        caption = message.get('caption', '').strip()
        if caption and not re.fullmatch(r'photo[1-9]\d*', caption):
            raise ValueError('Для назви фото вкажи лише photo1, photo2 тощо в підписі '
                             'або надішли без підпису для автоматичної нумерації.')
        with self.db:
            number = int(caption[5:]) if caption else self.db.execute(
                'SELECT COALESCE(MAX(number), 0) + 1 FROM photos WHERE user_id=?', (user,)).fetchone()[0]
            if not 1 <= number <= 50:
                raise ValueError('Доступні мітки photo1–photo50. Заміни фото підписом photo1 '
                                 'або очисть список командою /clearphotos.')
            largest = max(message['photo'], key=lambda item: (
                item.get('width', 0) * item.get('height', 0), item.get('file_size', 0)))
            self.db.execute('INSERT OR REPLACE INTO photos VALUES (?, ?, ?)', (user, number, largest['file_id']))
        self.text(message['chat']['id'], f'Фото збережено як photo{number} ✅\n'
                  f'Встав {{photo{number}}} окремим рядком між абзацами.\n'
                  f'Із підписом: {{photo{number}: Твій підпис}}\n'
                  'Тепер надішли Markdown для перегляду. /photos — усі мітки.')

    def text(self, chat, text):
        return self.api.call('sendMessage', chat_id=chat, text=text[:4000])

    def handle(self, update):
        message = update.get('message', {})
        if message.get('chat', {}).get('type') != 'private':
            return
        user = message.get('from', {}).get('id')
        chat = message['chat']['id']
        text = message.get('text', '')
        command = text.split(maxsplit=1)[0].split('@')[0] if text.startswith('/') else ''
        if command == '/id':
            self.text(chat, f'Твій Telegram ID: {user}')
            return
        try:
            if command in ('/start', '/help'):
                self.api.call('sendRichMessage', chat_id=chat, rich_message=render(HELP))
                return
            if command == '/photos':
                aliases = self.photos(user)
                self.text(chat, 'Завантажені фото: ' + ', '.join(aliases) + '\n'
                          'Вставляй мітки окремими рядками у Markdown. '
                          'Щоб замінити фото, надішли нове з підписом його мітки.' if aliases else
                          'Фото ще немає. Надішли фото як фото — я присвою мітку photo1.')
                return
            if command == '/clearphotos':
                with self.db:
                    self.db.execute('DELETE FROM photos WHERE user_id=?', (user,))
                self.text(chat, 'Список фото очищено. Наступне фото матиме мітку photo1. '
                          'Можеш надіслати нові фото та створити наступне повідомлення.')
                return
            if message.get('photo'):
                self.save_photo(user, message)
                return
            if command == '/demo':
                source = (ROOT / 'examples/notification.md').read_text(encoding='utf-8')
            elif command:
                raise ValueError('Невідома команда. /help — довідка.')
            elif 'document' in message:
                document = message['document']
                if not document.get('file_name', '').lower().endswith(('.md', '.markdown')):
                    raise ValueError('Надішли файл .md або .markdown.')
                source = self.api.download(document)
            elif text:
                source = text
            else:
                raise ValueError('Надішли Markdown текстом або файлом .md.')
            payload = render(source, self.photos(user))
            self.api.call('sendRichMessage', chat_id=chat, rich_message=payload)
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO drafts VALUES (?, ?)',
                                (user, json.dumps(payload, ensure_ascii=False)))
        except ValueError as error:
            self.text(chat, str(error))
        except APIError as error:
            self.text(chat, 'Telegram не прийняв повідомлення: ' + str(error)
                      + '\nПеревір розмітку й права бота. Останній успішний перегляд збережено.')

    def run(self):
        webhook = self.api.call('getWebhookInfo')
        if webhook.get('url'):
            raise ValueError('У бота активний webhook. Вимкніть його перед запуском polling.')
        self.api.call('getMe')
        self.api.call('setMyCommands', commands=[{'command': name, 'description': label} for name, label in
                      [('start', 'Як користуватися'), ('demo', 'Приклад повідомлення'),
                       ('photos', 'Список завантажених фото'), ('clearphotos', 'Очистити список фото'),
                       ('id', 'Мій Telegram ID'), ('help', 'Довідка')]])
        row = self.db.execute("SELECT value FROM state WHERE key='offset'").fetchone()
        offset = row[0] if row else 0
        logging.info('Бот запущено. Ctrl+C — зупинка.')
        while True:
            try:
                updates = self.api.call('getUpdates', offset=offset, timeout=30, allowed_updates=['message'])
            except APIError as error:
                if error.code in (401, 409):
                    raise
                logging.warning('Не вдалося отримати оновлення; повторюю.')
                time.sleep(min(max(error.retry_after, 3), 60))
                continue
            for update in updates:
                try:
                    self.handle(update)
                except APIError:
                    logging.warning('Не вдалося надіслати відповідь для update %s.', update['update_id'])
                offset = update['update_id'] + 1
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO state VALUES ('offset', ?)", (offset,))


def load_env():
    path = ROOT / '.env'
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                os.environ.setdefault(key.strip(), value.strip().strip('\"\''))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', type=Path, help='Показати JSON без підключення до Telegram')
    args = parser.parse_args()
    load_env()
    if args.render:
        print(json.dumps({'rich_message': render(args.render.read_text(encoding='utf-8-sig'))}, ensure_ascii=False, indent=2))
        return
    token = os.environ.get('BOT_TOKEN', '').strip()
    if not token or token == 'PASTE_TOKEN_HERE':
        parser.error('Додайте BOT_TOKEN у .env (токен від @BotFather).')
    api = Telegram(token)
    db_path = ROOT / 'data/state.sqlite3'
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as db:
        Bot(api, db).run()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, APIError, OSError) as error:
        logging.error('%s', error)
        raise SystemExit(1)
