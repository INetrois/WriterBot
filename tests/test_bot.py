import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from formatter import render
from bot import APIError, Bot, Telegram


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.fail_rich = False

    def call(self, method, **payload):
        self.calls.append((method, payload))
        if method == 'sendRichMessage' and self.fail_rich:
            raise APIError({'error_code': 400, 'description': 'Invalid markup'})
        return {'message_id': 1}

    def download(self, document):
        return '# File\n\n:::details Read\nContent\n:::'


def message(text='', user=7, **extra):
    return {'message': {'chat': {'id': user, 'type': 'private'}, 'from': {'id': user}, 'text': text, **extra}}


class FormatterTests(unittest.TestCase):
    def test_custom_table_nested_in_details_with_markdown(self):
        result = render('{details: Report\n{title: Large}\n{table: A < B\n'
                        'Name | Value\n**API** | `42`\nPipe \\| literal | yes\n}\n}')['markdown']
        self.assertIn('<details>', result)
        self.assertIn('<h1>Large</h1>', result)
        self.assertIn('<b>A &lt; B</b>', result)
        self.assertIn('| Name | Value |\n| --- | --- |', result)
        self.assertIn('| **API** | `42` |', result)
        self.assertIn('Pipe \\| literal', result)
        self.assertTrue(result.endswith('</details>'))

    def test_table_outer_pipes_and_alignment(self):
        result = render('{table\n| Name | Value |\n| :--- | ---: |\n| A | 1 |\n}')['markdown']
        self.assertEqual(result.count(':---'), 1)
        self.assertIn('| :--- | ---: |', result)
        source = '```text\n{table\nA | B\n1 | 2\n}\n```'
        self.assertEqual(render(source)['markdown'], source)

    def test_invalid_tables(self):
        for source in ('{table\n}', '{table\nA | B\n}', '{table\nA | B\n1\n}',
                       '{table\nA | B\n1 | 2', '{table\nA\n---\n}',
                       '{table\n' + ' | '.join(['x'] * 21) + '\n1\n}'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                render(source)

    def test_brace_format(self):
        result = render('{title: A < B}\n{subtitle: News}\n{details: More\n'
                        '{photo1: Caption}\n{details+: Inner\nText\n}\n}\n'
                        '{button: Open | https://example.com | success}', {'photo1': 'file'})
        self.assertIn('<h1>A &lt; B</h1>', result['markdown'])
        self.assertIn('<h2>News</h2>', result['markdown'])
        self.assertIn('<details open>', result['markdown'])
        self.assertEqual(result['markdown'].count('</details>'), 2)
        self.assertIn('style="success"', result['markdown'])
        self.assertEqual(result['media'][0]['media']['media'], 'file')

    def test_brace_errors_and_literal_code(self):
        for source in ('{details: Open\nBody', '{button: Invalid}',
                       '{button: Open | javascript:alert(1)}'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                render(source)
        source = '```json\n{\n"key": "value"\n}\n```\n\n`{photo1}`'
        self.assertEqual(render(source)['markdown'], source)

    def test_photo_blocks_in_order_and_caption(self):
        result = render('Before\nphoto2\nMiddle\n![A < B](photo1)\nAfter',
                        {'photo1': 'id-1', 'photo2': 'id-2', 'photo3': 'unused'})
        markdown = result['markdown']
        self.assertLess(markdown.index('Before'), markdown.index('tg://photo?id=photo2'))
        self.assertLess(markdown.index('tg://photo?id=photo2'), markdown.index('Middle'))
        self.assertLess(markdown.index('Middle'), markdown.index('tg://photo?id=photo1'))
        self.assertLess(markdown.index('tg://photo?id=photo1'), markdown.index('After'))
        self.assertIn('<figcaption>A &lt; B</figcaption>', markdown)
        self.assertEqual(result['media'], [
            {'id': 'photo2', 'media': {'type': 'photo', 'media': 'id-2'}},
            {'id': 'photo1', 'media': {'type': 'photo', 'media': 'id-1'}}])

    def test_photos_missing_repeated_and_code(self):
        with self.assertRaisesRegex(ValueError, 'photo2'):
            render('photo2', {'photo1': 'id-1'})
        result = render('photo1\n\nphoto1', {'photo1': 'id-1'})
        self.assertEqual(len(result['media']), 1)
        self.assertEqual(result['markdown'].count('tg://photo?id=photo1'), 2)
        self.assertEqual(render('```\nphoto1\n```'), {'markdown': '```\nphoto1\n```'})
        with self.assertRaisesRegex(ValueError, '50 фото'):
            render('\n'.join(['photo1'] * 51), {'photo1': 'id-1'})

    def test_nested_details_and_buttons(self):
        output = render(':::details A < B\n:::details+ Inner\n**Body**\n:::\n:::\n'
                        ':::button primary [Go & read](https://example.com/?a=1&b=2)')['markdown']
        self.assertIn('<summary>A &lt; B</summary>', output)
        self.assertIn('<details open>', output)
        self.assertEqual(output.count('</details>'), 2)
        self.assertIn('**Body**', output)
        self.assertIn('url="https://example.com/?a=1&amp;b=2"', output)
        self.assertIn('Go &amp; read', output)

    def test_code_is_untouched(self):
        for fence in ('```', '~~~~'):
            source = fence + '\n:::details literal\n:::\n' + fence
            self.assertEqual(render(source)['markdown'], source)

    def test_invalid_structure_and_limits(self):
        for source in ('', ':::', ':::details Open\nbody', ':::unknown test', 'x' * 32769,
                       ':::button primary [Oops](javascript:alert(1))'):
            with self.subTest(source=source[:40]), self.assertRaises(ValueError):
                render(source)

    def test_standard_markdown_and_native_details_pass_through(self):
        source = '# Title\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n<details><summary>T</summary>X</details>'
        self.assertEqual(render(source)['markdown'], source)

    def test_example(self):
        source = (Path(__file__).resolve().parents[1] / 'examples/notification.md').read_text()
        payload = render(source)
        self.assertEqual(payload['markdown'].count('<details>'), 4)
        self.assertEqual(payload['markdown'].count('<tg-button-row>'), 2)


class BotTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.db = sqlite3.connect(':memory:')
        self.bot = Bot(self.api, self.db)

    def tearDown(self):
        self.db.close()

    def test_result_goes_to_requesting_user(self):
        self.bot.handle(message('# Hello\n\n:::details Details\nBody\n:::'))
        method, payload = self.api.calls[-1]
        self.assertEqual(method, 'sendRichMessage')
        self.assertEqual(payload['chat_id'], 7)

    def test_start_has_steps_and_photo_syntax(self):
        self.bot.handle(message('/start'))
        method, payload = self.api.calls[-1]
        self.assertEqual(method, 'sendRichMessage')
        markdown = payload['rich_message']['markdown']
        self.assertIn('<h1>✍️ WriterBot</h1>', markdown)
        self.assertEqual(markdown.count('<details>'), 7)
        self.assertIn('```text\n{title: 🔔 Нове сповіщення}', markdown)
        self.assertIn('{photo1}\n\nТекст після фото.', markdown)
        self.assertIn('{details: 📌 Подробиці', markdown)
        self.assertNotIn('media', payload['rich_message'])
        self.assertNotIn('/publish', markdown)
        self.assertEqual(self.db.execute('SELECT count(*) FROM drafts').fetchone()[0], 0)

    def test_help_matches_start_and_example_can_render(self):
        self.bot.handle(message('/help'))
        help_payload = self.api.calls[-1][1]['rich_message']
        self.bot.handle(message('/start'))
        self.assertEqual(self.api.calls[-1][1]['rich_message'], help_payload)
        sample = help_payload['markdown'].split('```text\n', 1)[1].split('\n```', 1)[0]
        result = render(sample)
        self.assertIn('<h1>🔔 Нове сповіщення</h1>', result['markdown'])
        self.assertIn('<details>', result['markdown'])
        self.assertIn('<tg-button-row>', result['markdown'])

    def test_upload_replace_snapshot_and_restart(self):
        variants = [{'file_id': 'small', 'width': 90, 'height': 90},
                    {'file_id': 'large', 'width': 1280, 'height': 960}]
        self.bot.handle(message(photo=variants))
        self.bot.handle(message(photo=[{'file_id': 'second'}]))
        self.assertEqual(self.bot.photos(7), {'photo1': 'large', 'photo2': 'second'})
        restarted = Bot(self.api, self.db)
        restarted.handle(message('# Title\n\nphoto1\n\nText\n\nphoto2'))
        expected = self.api.calls[-1][1]['rich_message']
        restarted.handle(message(photo=[{'file_id': 'replacement'}], caption='photo1'))
        self.assertEqual(restarted.photos(7)['photo1'], 'replacement')
        restarted.handle(message('/clearphotos'))
        self.assertEqual(restarted.photos(7), {})
        saved = json.loads(self.db.execute('SELECT payload FROM drafts WHERE user_id=7').fetchone()[0])
        self.assertEqual(saved, expected)
        self.assertEqual(expected['media'][0]['media']['media'], 'large')

    def test_photo_access_limit_and_user_isolation(self):
        self.bot.handle(message(photo=[{'file_id': 'private'}]))
        public = Bot(self.api, self.db)
        public.handle(message('photo1', user=9))
        self.assertIn('ще не завантажене', self.api.calls[-1][1]['text'])
        public.handle(message(user=9, photo=[{'file_id': 'own'}]))
        self.assertEqual(public.photos(9), {'photo1': 'own'})
        public.handle(message('/clearphotos', user=9))
        self.assertEqual(public.photos(7), {'photo1': 'private'})
        for caption in ('photo51', 'invalid caption', 'photo0'):
            self.bot.handle(message(photo=[{'file_id': 'invalid'}], caption=caption))
        self.assertEqual(self.bot.photos(7), {'photo1': 'private'})

    def test_markdown_document_uses_saved_photos(self):
        self.bot.handle(message(photo=[{'file_id': 'file-photo'}]))
        with patch.object(self.api, 'download', return_value='# File\n\nphoto1\n\nAfter'):
            self.bot.handle(message(document={'file_name': 'notice.md', 'file_id': 'md'}))
        self.assertEqual(self.api.calls[-1][1]['rich_message']['media'][0]['media']['media'], 'file-photo')

    def test_everyone_can_render_but_no_channel_publishing(self):
        self.bot.handle(message('{title: Hello}', user=9))
        self.assertEqual(self.api.calls[-1][0], 'sendRichMessage')
        self.assertEqual(self.api.calls[-1][1]['chat_id'], 9)
        self.api.calls.clear()
        self.bot.handle(message('/publish', user=9))
        self.assertTrue(all(method == 'sendMessage' for method, _ in self.api.calls))

    def test_rejected_preview_keeps_previous_draft(self):
        self.bot.handle(message('# Good'))
        self.api.fail_rich = True
        self.bot.handle(message('# Rejected'))
        saved = json.loads(self.db.execute('SELECT payload FROM drafts WHERE user_id=7').fetchone()[0])
        self.assertEqual(saved, {'markdown': '# Good'})

    def test_file_and_groups(self):
        self.bot.handle(message(document={'file_name': 'notice.md', 'file_id': 'abc'}))
        self.assertEqual(self.api.calls[-1][0], 'sendRichMessage')
        self.api.calls.clear()
        update = message('# Ignore')
        update['message']['chat']['type'] = 'group'
        self.bot.handle(update)
        self.assertEqual(self.api.calls, [])

    def test_network_error_hides_token(self):
        token = '123456:SECRET'
        with patch('urllib.request.urlopen', side_effect=OSError('https://api.telegram.org/bot' + token)):
            with self.assertRaises(APIError) as error:
                Telegram(token).call('getMe')
        self.assertNotIn(token, str(error.exception))


if __name__ == '__main__':
    unittest.main()
