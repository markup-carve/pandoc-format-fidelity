import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


class ReportProseTests(unittest.TestCase):
    def report(self, *without, **edits):
        """The page built from the committed results, less some files and with
        others edited."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'docs').mkdir()
            shutil.copytree(ROOT / 'resources', root / 'resources')
            shutil.copytree(ROOT / 'results', root / 'results')
            for name in without:
                (root / f'results/{name}.json').unlink()
            for name, edit in edits.items():
                path = root / f'results/{name}.json'
                data = json.loads(path.read_text())
                edit(data)
                path.write_text(json.dumps(data))
            for script in ('gen_report', 'gen_overview'):
                result = subprocess.run([sys.executable, str(ROOT / f'src/{script}.py')], cwd=root,
                                        capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
            return (root / 'docs/index.html').read_text()

    def test_a_pandoc_only_run_gets_a_report_without_carve_claims(self):
        page = self.report('carve', 'carve-rt', 'delta')
        self.assertIn('Six things the matrix says', page)
        self.assertIn('was not part of this run', page)
        self.assertEqual(page.count('Not run.'), 1)
        for text in ('class="hi"', 'carve&#8209;ast', 'highlighted rows', 'Carve source returns',
                     'Carve at the bridge boundary', '<!--', '{{', 'None'):
            self.assertNotIn(text, page)
        self.assertIn('Seven things the matrix says', self.report())

    def test_the_pages_say_how_a_rounded_column_width_scores(self):
        dashboard = (ROOT / 'resources/dashboard.html').read_text()
        site = (ROOT / 'site/index.html').read_text()
        for page in (self.report(), dashboard, site):
            self.assertIn('width that comes back rounded', re.sub(r'\s+', ' ', page))
        self.assertNotIn('except in the probe about that very feature', site)

    def test_counts_in_the_prose_come_from_the_grids(self):
        def edit(data):
            data['odt'] = dict.fromkeys(data['odt'], 'same')
            data['odt']['table'] = 'diff'
            data['muse']['rawblock_tex'] = 'same'
        page = self.report(matrix=edit)
        prose = re.sub(r'\s+', ' ', page)
        self.assertIn('ODT 1, asciidoc', prose)
        raw = re.search(r'raw, are (.*?)\. Pandoc Markdown', prose).group(1)
        self.assertIn('<code>djot</code>', raw)
        self.assertNotIn('<code>muse</code>', raw)

    def test_missing_features_are_read_per_probe(self):
        def finding(edit):
            page = re.sub(r'\s+', ' ', self.report(matrix=edit))
            return page.split('HTML is the ceiling for real formats</h3>')[1].split('</div>')[0]
        now = finding(lambda d: None)
        self.assertIn('<code>html5</code>', now.split('express')[0])
        self.assertIn('also misses <code>softbreak</code>;', now)
        tied = finding(lambda d: d['html'].update(emph='same'))
        self.assertNotIn('<code>epub</code>', tied.split('express')[0])
        self.assertNotIn('also misses', tied)
        self.assertIn('also misses <code>softbreak</code> (<code>emph</code> could not be measured);',
                      finding(lambda d: d['epub'].update(emph='err')))
        self.assertIn('misses nothing else that was measured (<code>softbreak</code> could not be measured);',
                      finding(lambda d: d['epub'].update(softbreak='err')))
        failed = finding(lambda d: d['html'].update({n: 'err' for n, v in d['html'].items() if v == 'same'}))
        self.assertIn('miss none of the measured others (<code>rawinline_tex</code>', failed)

    def test_carve_losses_follow_the_measured_verdicts(self):
        def losses(page):
            return page.split('<h3>What does not come back exactly</h3>')[1].split('</ul>')[0]
        now = losses(self.report())
        carve = json.loads((ROOT / 'results/carve.json').read_text())
        for probe in ('table_multibody', 'ol_example'):
            self.assertEqual(carve['source'][probe], 'exact')
            self.assertNotIn(f'<code>{probe}</code>', now)
        self.assertIn('<code>header</code>', now.split('</li>')[0])
        changed = losses(self.report(carve=lambda d: d['source'].update(ol_example='same', header='exact')))
        self.assertIn('<code>ol_example</code>', changed)
        self.assertNotIn('<code>header</code>', changed.split('</li>')[0])

    def test_a_failed_bridge_conversion_is_shown_as_err(self):
        def fail(data):
            for grid in (data['source'], data['rt']['source']):
                grid['emph'] = 'err'
        row = re.search(r'<td class="l fmt">emph</td>(.*?)</tr>', self.report(carve=fail)).group(1)
        self.assertEqual(row.count('>err<'), 1)

    def test_changed_measurements_update_headlines_and_comparisons(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'results').mkdir()
            (root / 'docs').mkdir()
            shutil.copytree(ROOT / 'resources', root / 'resources')
            for name in ['matrix', 'roundtrip', 'exact', 'meta', 'formats', 'run', 'carve', 'carve-rt']:
                shutil.copy(ROOT / f'results/{name}.json', root / f'results/{name}.json')

            def change(name, edit):
                path = root / f'results/{name}.json'
                data = json.loads(path.read_text())
                edit(data)
                path.write_text(json.dumps(data))

            def degrade_source(data):
                data['source'] = dict.fromkeys(data['source'], 'same')
                data['source']['emph'] = 'exact'
                data['ast'] = dict.fromkeys(data['ast'], 'same')
                data['ast']['emph'] = 'exact'
                data['ast']['strong'] = 'exact'

            change('carve', degrade_source)
            change('meta', lambda d: d.update(markdown=dict.fromkeys(d['markdown'], 'lost')))
            def one_html_feature(data):
                data['html'] = dict.fromkeys(data['html'], 'lossy')
                data['html']['emph'] = 'exact'

            change('exact', one_html_feature)
            change('matrix', lambda d: d.update(djot=dict.fromkeys(d['djot'], 'same')))
            result = subprocess.run([sys.executable, str(ROOT / 'src/gen_report.py')], cwd=root,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = (root / 'docs/index.html').read_text()
            self.assertIn('<span class="num">2 / 1</span>', output)
            self.assertIn('html returns 1', output)
            self.assertIn('scores out of ten are: markdown 0', output)
            self.assertNotIn('10.0', output)
            self.assertNotIn('None', output)
            self.assertIn('Carve source returns 0 of 16 attribute', output)
            self.assertNotIn('Carve tops the round-trip', output)
            self.assertNotIn('Carve is ahead on both counts', output)
            section = output.split('<h2>Where Carve lands</h2>')[1].split('<h3>Carve source round trips</h3>')[0]
            html_row = re.search(r'<td class="l fmt">html</td>(.*?)</tr>', section).group(1)
            self.assertEqual(re.findall(r'<b>([^<]+)</b>', html_row)[1], '1')
            self.assertIn('djot 0 /', output)
            self.assertIn('via <code>.crv</code> source, 1 and', output)
            self.assertNotIn('{{', output)
            change('meta', lambda d: d.update(markdown={'_err': 'reader failed'}))
            missing = subprocess.run([sys.executable, str(ROOT / 'src/gen_report.py')], cwd=root,
                                     capture_output=True, text=True)
            self.assertEqual(missing.returncode, 0, missing.stderr)
            output = (root / 'docs/index.html').read_text()
            self.assertIn('scores out of ten are: markdown not measured', output)
            self.assertNotIn('not measured/10', output)
            self.assertNotIn('None', output)
