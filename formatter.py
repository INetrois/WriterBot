"""Custom Markdown -> Telegram Rich Markdown, without third-party packages."""
import html
import re
from urllib.parse import urlsplit

MAX_BYTES = 128 * 1024


def render_table(rows: list[tuple[int, str]], title: str) -> str:
    parsed = []
    for number, line in rows:
        value = line.strip()
        if value.startswith('|'):
            value = value[1:]
        if value.endswith('|') and not value.endswith('\\|'):
            value = value[:-1]
        cells = [cell.strip() for cell in re.split(r'(?<!\\)\|', value)]
        if not parsed and not 1 <= len(cells) <= 20:
            raise ValueError(f'Рядок {number}: у таблиці може бути від 1 до 20 колонок.')
        if parsed and len(cells) != len(parsed[0]):
            raise ValueError(f'Рядок {number}: очікується {len(parsed[0])} колонок, отримано {len(cells)}. '
                             'Розділяй комірки символом |; для символу в тексті використовуй \\|.')
        parsed.append(cells)
    if len(parsed) < 2:
        raise ValueError('Таблиця потребує рядка заголовків і хоча б одного рядка даних.')
    has_separator = all(re.fullmatch(r':?-{3,}:?', cell) for cell in parsed[1])
    if has_separator and len(parsed) < 3:
        raise ValueError('Додай хоча б один рядок даних після заголовків таблиці.')
    if not has_separator:
        parsed.insert(1, ['---'] * len(parsed[0]))
    content = '\n'.join('| ' + ' | '.join(cells) + ' |' for cells in parsed)
    return ('<b>' + html.escape(title) + '</b>\n\n' if title else '') + content


def render(source: str, photos: dict[str, str] | None = None) -> dict:
    if len(source.encode('utf-8')) > MAX_BYTES:
        raise ValueError('Файл завеликий: максимум 128 КіБ.')
    if not source.strip():
        raise ValueError('Markdown порожній.')
    result, stack = [], []
    used_photos = {}
    photo_count = 0
    fence = None
    table = None
    for number, line in enumerate(source.replace('\r\n', '\n').splitlines(), 1):
        if table is not None:
            if line.strip() == '}':
                result.extend(['', render_table(table['rows'], table['title']), ''])
                table = None
            elif line.strip():
                table['rows'].append((number, line))
            continue
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        if marker:
            chars, rest = marker.groups()
            if fence is None:
                fence = chars
            elif chars[0] == fence[0] and len(chars) >= len(fence) and not rest.strip():
                fence = None
            result.append(line)
            continue
        if fence is not None:
            result.append(line)
            continue
        table_start = re.fullmatch(r'\{table(?:\s*:\s*(.*))?', line.strip())
        if table_start:
            table = {'rows': [], 'title': (table_start.group(1) or '').strip(), 'line': number}
            continue
        # Brace commands are line based, so JSON and inline code stay literal.
        brace_details = re.fullmatch(r'\{details(\+)?\s*:\s*(.+)', line.strip())
        if brace_details:
            opened, title = brace_details.groups()
            if len(stack) >= 8:
                raise ValueError('Забагато вкладених блоків (максимум 8).')
            stack.append((number, 'brace'))
            result.extend(['<details' + (' open' if opened else '') + '><summary>'
                           + html.escape(title) + '</summary>', ''])
            continue
        if line.strip() == '}' and stack and stack[-1][1] == 'brace':
            stack.pop()
            result.extend(['', '</details>', ''])
            continue
        heading = re.fullmatch(r'\{(title|subtitle|text)\s*:\s*(.+)\}', line.strip())
        if heading:
            kind, content = heading.groups()
            if kind == 'text':
                result.append(content)
            else:
                size = 'h1' if kind == 'title' else 'h2'
                result.extend(['', f'<{size}>' + html.escape(content) + f'</{size}>', ''])
            continue
        brace_photo = re.fullmatch(r'\{(photo[1-9]\d*)(?:\s*:\s*(.*))?\}', line.strip())
        if brace_photo:
            alias, caption = brace_photo.groups()
            if caption and (']' in caption or '\n' in caption):
                raise ValueError(f'Рядок {number}: підпис фото не повинен містити ].')
            line = f'![{caption}]({alias})' if caption else alias
        brace_button = re.fullmatch(r'\{button\s*:\s*(.+)\}', line.strip())
        if brace_button:
            parts = [part.strip() for part in brace_button.group(1).split('|')]
            if len(parts) not in (2, 3) or not all(parts):
                raise ValueError(f'Рядок {number}: формат {{button: Текст | https://адреса | primary}}.')
            label, url = parts[:2]
            style = parts[2] if len(parts) == 3 else 'primary'
            line = f':::button {style} [{label}]({url})'
        photo = re.fullmatch(r'\s*(photo[1-9]\d*|!\[([^\]\n]*)\]\((photo[1-9]\d*)\))\s*', line)
        if photo:
            alias = photo.group(3) or photo.group(1)
            caption = photo.group(2) or ''
            if not photos or alias not in photos:
                raise ValueError(f'Рядок {number}: фото {alias} ще не завантажене. '
                                 f'Надішли фото боту з підписом {alias}, потім повтори Markdown.')
            photo_count += 1
            if photo_count > 50:
                raise ValueError('В одному повідомленні можна вставити до 50 фото.')
            used_photos[alias] = photos[alias]
            caption_html = ('<figcaption>' + html.escape(caption) + '</figcaption>') if caption else ''
            image = f'<img src="tg://photo?id={alias}"/>'
            result.extend(['', '<figure>' + image + caption_html + '</figure>' if caption else image, ''])
            continue
        directive = re.fullmatch(r':::details(\+)?\s+(.+)', line)
        if directive:
            if len(stack) >= 8:
                raise ValueError('Забагато вкладених :::details (максимум 8).')
            opened, title = directive.groups()
            stack.append((number, 'legacy'))
            result.extend(['<details' + (' open' if opened else '') + '><summary>'
                           + html.escape(title) + '</summary>', ''])
        elif line.strip() == ':::':
            if not stack or stack[-1][1] != 'legacy':
                raise ValueError(f'Рядок {number}: зайвий закривальний :::.')
            stack.pop()
            result.extend(['', '</details>', ''])
        elif line.startswith(':::button '):
            button = re.fullmatch(r':::button (primary|success|danger|default) \[([^\]\n]+)\]\(([^\s]+)\)', line)
            if not button:
                raise ValueError(f'Рядок {number}: формат :::button primary [Текст](https://адреса).')
            style, label, url = button.groups()
            parsed = urlsplit(url)
            if parsed.scheme not in ('http', 'https', 'tg') or not parsed.netloc:
                raise ValueError(f'Рядок {number}: кнопка потребує HTTP(S) або tg:// URL.')
            style_attr = '' if style == 'default' else f' style="{style}"'
            result.append('<tg-button-row><tg-button type="url"' + style_attr
                          + ' url="' + html.escape(url, quote=True) + '">'
                          + html.escape(label) + '</tg-button></tg-button-row>')
        elif line.startswith(':::'):
            raise ValueError(f'Рядок {number}: невідома директива.')
        else:
            result.append(line)
    if table is not None:
        raise ValueError(f'Не закрито таблицю з рядка {table["line"]}. Додайте }} окремим рядком.')
    if stack:
        start, kind = stack[-1]
        closing = '}' if kind == 'brace' else ':::'
        raise ValueError(f'Не закрито блок з рядка {start}. Додайте {closing}.')
    markdown = '\n'.join(result).strip()
    # Conservative bound: source markup counts too; Telegram checks rendered text.
    if len(markdown) > 32768:
        raise ValueError('Повідомлення задовге: скоротіть до 32768 символів разом із розміткою.')
    payload = {'markdown': markdown}
    if used_photos:
        payload['media'] = [{'id': alias, 'media': {'type': 'photo', 'media': file_id}}
                            for alias, file_id in used_photos.items()]
    return payload
