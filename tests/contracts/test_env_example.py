""".env.example lists every variable of docs/environment.md."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[2]


class EnvExampleTests(unittest.TestCase):
    def test_it_lists_every_documented_variable_and_no_other(self):
        rows = re.findall(r'^\|([^|]+)\|', (ROOT / 'docs/environment.md').read_text(encoding='utf-8'), re.M)
        documented = {v for row in rows for v in re.findall(r'`([A-Z][A-Z_]+)[`=]', row)} - {'GOOGLE_API_KEY', 'AI_CAR_BLOCKING'}
        lines = (ROOT / '.env.example').read_text(encoding='utf-8').splitlines()
        listed = {m[1] for line in lines if (m := re.match(r'#?([A-Z][A-Z_]+)=', line))} - {'AI_SEED_STRICT'}
        self.assertEqual(listed, documented)

    def test_no_comment_follows_a_value(self):
        """docker run --env-file reads it as part of the value: a key with a comment is a wrong key."""
        for line in (ROOT / '.env.example').read_text(encoding='utf-8').splitlines():
            if re.match(r'#?[A-Z][A-Z_]+=', line):
                self.assertNotRegex(line, r'\s')
