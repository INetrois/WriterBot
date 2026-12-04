export const MAX_BYTES = 128 * 1024;
const escape = (text) => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#x27;');

function tableMarkdown(rows, title) {
  const parsed = rows.map(([number, line]) => {
    let value = line.trim().replace(/^\|/, '');
    if (value.endsWith('|') && !value.endsWith('\\|')) value = value.slice(0, -1);
    return [number, value.split(/(?<!\\)\|/).map((cell) => cell.trim())];
  });
  if (parsed.length < 2) throw new Error('Таблиця потребує заголовків і рядка даних.');
  const width = parsed[0][1].length;
  if (width > 20) throw new Error('Максимум 20 колонок у таблиці.');
  for (const [number, cells] of parsed) {
    if (cells.length !== width) throw new Error(`Рядок ${number}: очікується ${width} колонок, отримано ${cells.length}.`);
  }
  const values = parsed.map(([, cells]) => cells);
  if (values[1].every((cell) => /^:?-{3,}:?$/.test(cell))) {
    if (values.length < 3) throw new Error('Додай рядок даних після заголовків таблиці.');
  } else values.splice(1, 0, Array(width).fill('---'));
  return (title ? `<b>${escape(title)}</b>\n\n` : '') + values.map((cells) => `| ${cells.join(' | ')} |`).join('\n');
}

export function render(source, photos = {}) {
  if (new TextEncoder().encode(source).length > MAX_BYTES) throw new Error('Файл завеликий: максимум 128 КіБ.');
  if (!source.trim()) throw new Error('Markdown порожній.');
  const output = [], stack = [], used = new Map();
  let fence = null, table = null, count = 0;
  const lines = source.replaceAll('\r\n', '\n').split('\n');
  for (let i = 0; i < lines.length; i++) {
    let line = lines[i];
    const number = i + 1;
    if (table) {
      if (line.trim() === '}') {
        output.push('', tableMarkdown(table.rows, table.title), '');
        table = null;
      } else if (line.trim()) table.rows.push([number, line]);
      continue;
    }
    const marker = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if (marker) {
      if (!fence) fence = marker[1];
      else if (marker[1][0] === fence[0] && marker[1].length >= fence.length && !marker[2].trim()) fence = null;
      output.push(line);
      continue;
    }
    if (fence) { output.push(line); continue; }
    const tableStart = line.trim().match(/^\{table(?:\s*:\s*(.*))?$/);
    if (tableStart) { table = { rows: [], title: (tableStart[1] || '').trim(), number }; continue; }
    const details = line.trim().match(/^\{details(\+)?\s*:\s*(.+)$/) || line.match(/^:::details(\+)?\s+(.+)$/);
    if (details) {
      if (stack.length >= 8) throw new Error('Максимум 8 вкладених блоків.');
      stack.push({ number, close: line.trim().startsWith('{') ? '}' : ':::' });
      output.push(`<details${details[1] ? ' open' : ''}><summary>${escape(details[2])}</summary>`, '');
      continue;
    }
    if (line.trim() === '}' && stack.at(-1)?.close === '}' || line.trim() === ':::') {
      if (stack.at(-1)?.close !== line.trim()) throw new Error(`Рядок ${number}: зайвий закривальний блок.`);
      stack.pop(); output.push('', '</details>', ''); continue;
    }
    const heading = line.trim().match(/^\{(title|subtitle|text)\s*:\s*(.+)\}$/);
    if (heading) {
      const [, kind, content] = heading;
      const tag = kind === 'title' ? 'h1' : 'h2';
      output.push(kind === 'text' ? content : `\n<${tag}>${escape(content)}</${tag}>\n`);
      continue;
    }
    const bracePhoto = line.trim().match(/^\{(photo[1-9]\d*)(?:\s*:\s*(.*))?\}$/);
    const oldPhoto = line.trim().match(/^(photo[1-9]\d*)$/);
    const mdPhoto = line.trim().match(/^!\[([^\]\n]*)\]\((photo[1-9]\d*)\)$/);
    if (bracePhoto || oldPhoto || mdPhoto) {
      const alias = bracePhoto?.[1] || oldPhoto?.[1] || mdPhoto[2];
      const caption = bracePhoto?.[2] || mdPhoto?.[1] || '';
      if (!Object.hasOwn(photos, alias)) throw new Error(`Рядок ${number}: фото ${alias} ще не завантажене. Надішли фото з підписом ${alias}, потім повтори текст.`);
      if (++count > 50) throw new Error('Максимум 50 фото у повідомленні.');
      used.set(alias, photos[alias]);
      const image = `<img src="tg://photo?id=${alias}"/>`;
      output.push('', caption ? `<figure>${image}<figcaption>${escape(caption)}</figcaption></figure>` : image, '');
      continue;
    }
    const braceButton = line.trim().match(/^\{button\s*:\s*(.+)\}$/);
    if (braceButton) {
      const parts = braceButton[1].split('|').map((part) => part.trim());
      if (![2, 3].includes(parts.length) || parts.some((part) => !part)) throw new Error(`Рядок ${number}: формат {button: Текст | https://адреса | primary}.`);
      const [label, url, style = 'primary'] = parts;
      line = `:::button ${style} [${label}](${url})`;
    }
    if (line.startsWith(':::button ')) {
      const button = line.match(/^:::button (primary|success|danger|default) \[([^\]\n]+)\]\(([^\s]+)\)$/);
      if (!button) throw new Error(`Рядок ${number}: некоректний формат кнопки.`);
      const [, style, label, url] = button;
      let parsed;
      try { parsed = new URL(url); } catch { throw new Error(`Рядок ${number}: некоректне посилання.`); }
      if (!['http:', 'https:', 'tg:'].includes(parsed.protocol) || !parsed.host) throw new Error('Кнопка потребує HTTP(S) або tg:// URL.');
      output.push(`<tg-button-row><tg-button type="url"${style === 'default' ? '' : ` style="${style}"`} url="${escape(url)}">${escape(label)}</tg-button></tg-button-row>`);
    } else if (line.startsWith(':::')) throw new Error(`Рядок ${number}: невідома директива.`);
    else output.push(line);
  }
  if (table) throw new Error(`Не закрито таблицю з рядка ${table.number}. Додай }.`);
  if (stack.length) throw new Error(`Не закрито блок з рядка ${stack.at(-1).number}. Додай ${stack.at(-1).close}.`);
  const markdown = output.join('\n').trim();
  if ([...markdown].length > 32768) throw new Error('Скороти повідомлення до 32768 символів.');
  const payload = { markdown };
  if (used.size) payload.media = [...used].map(([id, media]) => ({ id, media: { type: 'photo', media } }));
  return payload;
}
