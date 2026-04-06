"""Real-world anchor: `styles` writes it into setting.md; the bible and casting read the book in its era."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from lib.core.prompts import world_anchor
from lib.studio.bible.stylist import WORLD_ANCHOR_SCHEMA, analyze_anchor, anchor_markdown, with_anchor

ANCHOR = {'analog': 'Japan, Sengoku period, 1581 (Tensho 9)', 'evidence': ['Эпоха Тэнсё… Девятый год эпохи'],
          'departures': ['resurrection (fukkatsu) is a karmic law'],
          'material_culture': ['tatami floors', 'paper lanterns'],
          'not_in_this_world': ['armchairs', 'fireplaces', 'revolvers']}
SETTING = "# World & Setting Reference\n\n## Setting\nFeudal Japan\n\n## Protagonist\n- **Name**: Reiden\n"


class WorldAnchorTests(unittest.TestCase):
    def test_section_round_trips_and_is_empty_when_absent(self):
        body = world_anchor(with_anchor(SETTING, ANCHOR))
        self.assertTrue(body.startswith('- **Analog**: Japan, Sengoku period, 1581 (Tensho 9)'))
        self.assertIn('- **Not in this world**: armchairs; fireplaces; revolvers', body)
        self.assertEqual(world_anchor(SETTING), '')

    def test_rewrite_replaces_the_section_and_keeps_the_rest(self):
        once = with_anchor(SETTING, ANCHOR)
        twice = with_anchor(once, {**ANCHOR, 'analog': 'Japan, 1582'})
        self.assertEqual(twice.count('## Real-world anchor'), 1)
        self.assertIn('Japan, 1582', world_anchor(twice))
        self.assertIn('## Protagonist\n- **Name**: Reiden', twice)
        middle = SETTING.replace('## Protagonist', anchor_markdown(ANCHOR) + '\n## Protagonist')
        self.assertEqual(with_anchor(middle, ANCHOR).count('## Protagonist'), 1)
        self.assertIn('## Protagonist', with_anchor(middle, ANCHOR))

    def test_anchor_only_analysis_asks_for_evidence_and_rejects_an_empty_reply(self):
        class Fake:
            def __init__(self, reply):
                self.reply, self.prompt = reply, None

            def make_json(self, prompt, schema):
                self.prompt, self.schema = prompt, schema
                return self.reply
        llm = Fake(ANCHOR)
        self.assertEqual(analyze_anchor('Эпоха Тэнсё. ' * 3, llm), ANCHOR)
        self.assertIs(llm.schema, WORLD_ANCHOR_SCHEMA)
        self.assertIn('quoting the lines that date or place it', llm.prompt)
        self.assertIn('Эпоха Тэнсё.', llm.prompt)
        self.assertIsNone(analyze_anchor('x', Fake({})))
        self.assertIsNone(analyze_anchor('x', Fake(None)))


class MarkdownReplyTests(unittest.TestCase):
    def test_style_md_is_plain_text_without_its_fence(self):
        from lib.studio.bible.stylist import _generate_markdown
        for reply in ('# Style\n\n```\nlens\n```\nend', '```markdown\n# Style\n\n```\nlens\n```\nend\n```\n'):
            llm = mock.Mock(**{'make_text.return_value': reply})
            self.assertEqual(_generate_markdown(llm, 'p'), '# Style\n\n```\nlens\n```\nend')
            llm.make_json.assert_not_called()

    def style_md(self, *replies, old=None):
        """(style.md after the replies, None without one; how many were asked for)."""
        from lib.studio.bible import stylist
        with tempfile.TemporaryDirectory() as d, mock.patch.object(stylist, 'CUSTOM_DIR', Path(d)):
            path, llm = Path(d) / 'style.md', mock.Mock(**{'make_text.side_effect': replies})
            if old:
                path.write_text(old)
            stylist.generate_custom_prompts({}, 'vertical_9_16_generic', llm)
            return path.read_text() if path.exists() else None, llm.make_text.call_count

    def test_a_reply_that_is_no_style_md_is_never_written(self):
        """Oldie: 'Generating your 16:9 action style guide…' became style.md and opened all 78 video prompts."""
        for reply in (' ', 'Generating your 16:9 action style guide — filling the template.'):
            self.assertEqual(self.style_md(reply, reply, old='old'), ('old', 2))
            self.assertEqual(self.style_md(reply, reply), (None, 2))

    def test_a_style_md_is_taken_from_the_first_reply_that_is_one(self):
        style = '# Style\n\n## Rendering Style\nSTYLE: film'
        self.assertEqual(self.style_md('Generating your style guide.', style), (style, 2))
        self.assertEqual(self.style_md(f'```markdown\n{style}\n```'), (style, 1))


class GuideWinsTests(unittest.TestCase):
    """Sevens: a satire of clean 1953 shops got the action preset's teal noir and 'cover and exits readable'."""
    STYLE = '# Style\n\n## Rendering Style\nSTYLE: film'

    def generate(self, note, guide=True, style='action_movie_16_9_wide'):
        """(style.md prompt, setting.md, framing_note of config.json, framing calls)."""
        from lib.studio.bible import stylist
        with tempfile.TemporaryDirectory() as d, mock.patch.object(stylist, 'CUSTOM_DIR', Path(d)):
            if guide:
                (Path(d) / 'screenwriter_guide.md').write_text('Bright and calm.')
            llm = mock.Mock(**{'make_text.return_value': self.STYLE, 'make_json.return_value': note})
            stylist.generate_custom_prompts({}, style, llm)
            config = json.loads((Path(d) / 'config.json').read_text())
            return (llm.make_text.call_args.args[0], (Path(d) / 'setting.md').read_text(),
                    config['format'].get('framing_note'), llm.make_json.call_count)

    def test_the_guide_rewrites_the_preset(self):
        prompt, setting, note, _ = self.generate({'framing_note': 'Calm two-shots.'})
        self.assertIn('the guide wins', prompt)
        self.assertIn('Calm two-shots.', setting)
        self.assertEqual(note, 'Calm two-shots.')

    def test_a_reply_without_a_note_keeps_the_presets(self):
        for reply in (None, {}, {'framing_note': ' '}, ['x']):
            self.assertIn('Widescreen action cinema', self.generate(reply)[2])

    def test_without_a_guide_or_a_note_nothing_is_rewritten(self):
        prompt, setting, note, calls = self.generate({'framing_note': 'x'}, guide=False)
        self.assertNotIn('guide wins', prompt)
        self.assertIn('cinematic_fpov', setting)
        self.assertIn('Widescreen action cinema', note)
        self.assertEqual(calls, 0)
        self.assertEqual(self.generate({'framing_note': 'x'}, style='vertical_9_16_generic')[2:], (None, 0))
