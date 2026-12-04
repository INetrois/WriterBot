# WriterBot · Cloudflare Worker

Telegram-бот для всіх: приймає текст або `.md`, повертає **Rich Message** з фото, таблицями, кнопками та розкривними розділами у приватний чат користувача.

## Архітектура

- `src/index.js` — Cloudflare Worker та експорт Durable Object.
- `src/bot.js` — Telegram API, webhook і команди.
- `src/session.js` — окремий Durable Object для кожного користувача; фото та останні 100 update ID зберігаються після перезапусків.
- `src/formatter.js` — кастомний формат `{...}` → Telegram Rich Markdown.
- `help.md` — оформлена довідка `/start` і `/help` із прикладами в коді для копіювання.
- `scripts/webhook.js` — реєстрація команд і підключення Telegram webhook.

Бот працює через webhook, без постійного процесу й polling. Durable Objects використовують SQLite backend. У канали бот автоматично нічого не публікує.

## GitHub Actions → Cloudflare

У Settings → Secrets and variables → Actions репозиторію:

| Тип | Назва | Значення |
|---|---|---|
| Secret | `BOT_TOKEN` | Токен від @BotFather, перенесений із локального `.env` |
| Secret | `WEBHOOK_SECRET` | Випадковий секрет перевірки запитів Telegram |
| Secret | `CLOUDFLARE_API_TOKEN` | Cloudflare API token із правами розгортання Worker та Durable Objects |
| Secret | `CLOUDFLARE_ACCOUNT_ID` | ID вашого Cloudflare account |
| Variable | `WORKER_URL` | Повна HTTPS адреса Worker, наприклад `https://writerbot.YOUR-SUBDOMAIN.workers.dev` |

`BOT_TOKEN` та `WEBHOOK_SECRET` уже налаштовані при створенні репозиторію. Секрети зберігаються як Actions secrets, а не як відкриті variables. `.env` не потрапляє в Git.

1. Додайте Cloudflare API token і account ID у secrets. Можна використати шаблон **Edit Cloudflare Workers**, обмежений потрібним account, із правами Durable Objects.
2. Задайте `WORKER_URL` у repository variables. Ім’я Worker у `wrangler.jsonc` — `writerbot`; субдомен workers.dev береться з вашого Cloudflare account. Якщо підключаєте власний домен, спочатку налаштуйте його в Cloudflare.
3. Зупиніть локальний Python polling-процес перед підключенням webhook.
4. Відкрийте Actions → **Deploy Cloudflare Worker** → **Run workflow**.
5. Workflow перевірить код, розгорне Worker разом із двома runtime secrets, оновить список команд і зареєструє `/webhook` у Telegram.
6. Перевірте `https://ваш-worker/health`, потім відкрийте бота й виконайте `/start`.

Деплой запускається вручну. Push і pull request запускають тести та перевірку збірки, не змінюючи поточного бота.

Webhook перевіряє заголовок `X-Telegram-Bot-Api-Secret-Token`. Групові оновлення ігноруються. Для клієнта доступний лише `/health`; зовнішнього доступу до даних Durable Objects немає.

## Локальна перевірка Worker

Node.js 24+ і pnpm 11.25.0:

```bash
pnpm install --frozen-lockfile
pnpm test
pnpm check
pnpm dev
```

Для тесту webhook створіть локальний `.dev.vars` (не комітиться):

```dotenv
BOT_TOKEN=your_bot_token
WEBHOOK_SECRET=your_random_secret
```

Для реальних Telegram webhook потрібна публічна HTTPS адреса. Локальний `wrangler dev` сам по собі її не надає.

Для ручного production-деплою після `pnpm exec wrangler login`:

```bash
pnpm exec wrangler secret put BOT_TOKEN
pnpm exec wrangler secret put WEBHOOK_SECRET
pnpm deploy
```

Підключення webhook окремо:

```bash
WORKER_URL=https://writerbot.YOUR-SUBDOMAIN.workers.dev WEBHOOK_SECRET=your_secret pnpm webhook
```

`pnpm webhook` бере `BOT_TOKEN` із локального `.env`; значення webhook secret має збігатися з налаштованим у Worker.

## Простий формат

Команди пишіть окремими рядками. Звичайний текст і Markdown теж працюють.

```text
{title: 🔔 Нове сповіщення}

**Важлива новина** та короткий опис.

{photo1}

{details: 📌 Подробиці
{subtitle: Підзаголовок усередині розділу}

- Перший пункт
- Другий пункт
}

{table: Тарифи
План | Ціна
Базовий | Безкоштовно
Профі | 200 грн
}

{button: Відкрити | https://telegram.org | success}
```

- `{title: Текст}` — великий заголовок; `{subtitle: Текст}` — менший. Працюють також у підпунктах.
- `{details: Назва` — згорнутий розділ; `}` окремим рядком закриває його. `{details+: Назва` — відкритий одразу. До 8 вкладених розділів.
- `{table: Назва` — таблиця; перший рядок задає заголовки, решта — дані. Колонки розділяються `|`, закривається через `}`. Назва необов’язкова: `{table`. До 20 колонок, однакова кількість у кожному рядку. Для символу в комірці використовуйте `\|`. Markdown у комірках зберігається; рядок вирівнювання необов’язковий.
- `{button: Текст | URL | стиль}` — URL-кнопка. Стилі: `primary`, `success`, `danger`, `default`; без третього значення використовується `primary`.
- `{photo1}` — фото на цьому місці повідомлення; `{photo1: Підпис}` — із підписом.

Приклади без фото працюють одразу. Для фото спочатку надішліть їх у приватний чат **як фото**, не файлом. Бот присвоїть мітки `photo1`, `photo2` тощо. Альбоми підтримуються; перевіряйте мітки у відповідях. Для заміни фото додайте підпис `photo1` до нового фото.

`/photos` — ваші фото; `/clearphotos` — очистити їх; `/demo` — приклад; `/help` — довідка з копіюванням коду. Фотографії інших користувачів ізольовані.

Старий синтаксис `:::details`, `:::button`, Markdown-таблиці, `photo1` і `![Підпис](photo1)` також підтримуються. Команди у fenced code blocks залишаються кодом. Довільний розмір шрифту абзацу не задається; чеклісти є форматуванням списків, їх стан бот не зберігає.

## Межі та перенесення даних

Файл до 128 КіБ, розмітка до 32768 символів, до 50 вставок фото. Структуру та остаточні обмеження Rich Messages перевіряє Telegram. Потрібен клієнт Telegram із підтримкою Rich Messages. Файл має бути UTF-8.

Успішно оброблені останні 100 update ID не виконуються повторно. Після аварії між відповіддю Telegram і збереженням state можливий повтор. Помилки надсилання не повторюються автоматично, бо Telegram міг уже прийняти повідомлення. Для повтору надішліть текст знову. Обробка користувача послідовна; мережеві виклики мають обмеження часу.

Локальна SQLite база Python не переноситься в Cloudflare автоматично: після перемикання завантажте фото знову. `bot.py`, `formatter.py` та `tests/` збережені як попередня локальна версія; працюють через `python3 bot.py` лише коли webhook вимкнений. `.env` локально містить тільки `BOT_TOKEN`. Файли `data/`, `.env`, `.dev.vars` і `node_modules/` не комітяться.

Під час підготовки перевірено: 13 JS тестів, зокрема відповідність Python-прикладам, ізоляцію фото, webhook auth і дедуплікацію Durable Objects; 22 Python тести; Wrangler dry-run і локальний HTTP Worker. Production-деплой потребує Cloudflare credentials та `WORKER_URL`.

Офіційна документація: [Cloudflare CI/CD](https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/), [Durable Objects](https://developers.cloudflare.com/durable-objects/), [Telegram Rich Messages](https://core.telegram.org/bots/api#sendrichmessage).
