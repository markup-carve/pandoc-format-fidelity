import json
import os
import pathlib
import runpy
import shutil
import subprocess
import tempfile
import unittest

from gen_dashboard import table_carve_rt

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestCarveRoundtrip(unittest.TestCase):
    @staticmethod
    def install_renderer(root):
        package = root / 'node_modules' / '@markup-carve' / 'carve'
        package.mkdir(parents=True)
        (package / 'package.json').write_text(json.dumps({
            'name': '@markup-carve/carve', 'version': '0.2.0', 'type': 'module',
            'exports': {'.': {'import': './index.js'}, './package.json': './package.json'},
        }))
        (package / 'index.js').write_text('export const VERSION = "0.2.0"; '
                                           'export const render = source => source;')

    def test_fixture_generator_matches_committed_inputs(self):
        fixtures = runpy.run_path(str(ROOT / 'scripts' / 'write-carve-fixtures.py'))['FIXTURES']
        committed = {p.stem: p.read_text() for p in (ROOT / 'fixtures' / 'carve').glob('*.crv')}
        self.assertEqual(fixtures, committed)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Carve runner')
    def test_missing_renderer_stops_measurement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / 'src').mkdir()
            (root / 'fixtures' / 'carve').mkdir(parents=True)
            for name in ('run_carve_rt.mjs', 'checkout_revision.mjs', 'scrub_paths.mjs'):
                shutil.copy(ROOT / 'src' / name, root / 'src' / name)
            (root / 'bridge.mjs').write_text('export const carveToPandoc = () => ({});')
            env = {**os.environ, 'CARVE_BRIDGE': str(root / 'bridge.mjs')}
            run = subprocess.run(['node', str(root / 'src' / 'run_carve_rt.mjs')],
                                 env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertIn('Carve renderer unavailable', run.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Carve runner')
    def test_bridge_warnings_and_failures_reach_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / 'src').mkdir()
            (root / 'results').mkdir()
            (root / 'fixtures' / 'carve').mkdir(parents=True)
            for name in ('run_carve_rt.mjs', 'checkout_revision.mjs', 'scrub_paths.mjs'):
                shutil.copy(ROOT / 'src' / name, root / 'src' / name)
            source = 'Visible prose. %% a comment\n'
            (root / 'fixtures' / 'carve' / 'comment.crv').write_text(source)
            (root / 'fixtures' / 'carve' / 'failure.crv').write_text('FAIL')
            (root / 'fixtures' / 'carve' / 'warning.crv').write_text('WARN')
            (root / 'fixtures' / 'carve' / 'all-failure.crv').write_text('ALLFAIL')
            bridge = root / 'bridge.mjs'
            self.install_renderer(root)
            bridge.write_text('''
export function carveToPandoc(source) {
    if (source === 'ALLFAIL') throw new Error('forward failure');
    return {doc: {source, blocks: [], meta: {}},
            warnings: source === 'WARN' ? ['forward warning'] : ['comment dropped']};
}
export function pandocToCarve(doc) {
    return {carve: 'Visible prose.\\n',
            warnings: doc.source === 'WARN' ? ['reverse warning'] : []};
}
export function carveToCarveAst(source) { return {source}; }
''')
            pandoc = root / 'pandoc'
            pandoc.write_text('''#!/usr/bin/env python3
import sys
if '--version' in sys.argv:
    print('pandoc test double')
else:
    sys.stdout.write(sys.stdin.read())
''')
            pandoc.chmod(0o755)
            env = {**os.environ, 'CARVE_BRIDGE': str(bridge),
                   'PANDOC': str(pandoc), 'CARVE_RT_FORMATS': 'html'}
            subprocess.run(['node', str(root / 'src' / 'run_carve_rt.mjs')],
                           env=env, check=True, capture_output=True, text=True)
            data = json.loads((root / 'results' / 'carve-rt.json').read_text())
            self.assertNotIn('bridge-preserve', data['lanes'])
            self.assertEqual(data['warnings']['comment'], ['comment dropped'])
            self.assertEqual(data['lanes']['html']['comment'], data['lanes']['bridge']['comment'])
            self.assertNotEqual(data['lanes']['html']['comment'], 'exact')
            self.assertEqual(data['warnings']['warning'], ['forward warning', 'reverse warning'])
            self.assertEqual(data['errors']['html']['all-failure'],
                             {'stage': 'carveToPandoc', 'message': 'forward failure'})

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Carve runner')
    def test_a_failing_converter_is_recorded_without_the_host_path(self):
        """The lane runs pandoc by absolute path; the message must not say where."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / 'src').mkdir()
            (root / 'results').mkdir()
            (root / 'fixtures' / 'carve').mkdir(parents=True)
            for name in ('run_carve_rt.mjs', 'checkout_revision.mjs', 'scrub_paths.mjs'):
                shutil.copy(ROOT / 'src' / name, root / 'src' / name)
            (root / 'fixtures' / 'carve' / 'probe.crv').write_text('Prose.\n')
            bridge = root / 'bridge.mjs'
            self.install_renderer(root)
            bridge.write_text("""
export function carveToPandoc(source) { return {doc: {source, blocks: [], meta: {}}}; }
export function pandocToCarve(doc) { return {carve: doc.source}; }
export function carveToCarveAst(source) { return {source}; }
""")
            # A home-shaped directory, so a leak would read as one. Spelled
            # in pieces, so this file carries no host path of its own and the
            # guard in tests/test_no_host_paths.py covers it like any other.
            home = root / 'home' / 'someone'
            bindir = home / 'bin'
            bindir.mkdir(parents=True)
            pandoc = bindir / 'pandoc'
            pandoc.write_text("""#!/usr/bin/env python3
import sys
if '--version' in sys.argv:
    print('pandoc test double')
    sys.exit(0)
sys.stderr.write('the converter refused this document\\n')
sys.exit(3)
""")
            pandoc.chmod(0o755)
            env = {**os.environ, 'CARVE_BRIDGE': str(bridge),
                   'PANDOC': str(pandoc), 'CARVE_RT_FORMATS': 'html'}
            subprocess.run(['node', str(root / 'src' / 'run_carve_rt.mjs')],
                           env=env, check=True, capture_output=True, text=True)
            data = json.loads((root / 'results' / 'carve-rt.json').read_text())
            failure = data['errors']['html']['probe']
            self.assertEqual(failure['stage'], 'pandoc export/import')
            self.assertIn('Command failed: pandoc ', failure['message'])
            self.assertNotIn(str(bindir), failure['message'])
            self.assertNotIn(str(home.relative_to(root)), failure['message'])

    def measure(self, fixtures, read, formats):
        """Verdicts for fixtures that spell their Pandoc blocks as JSON, with
        `read` (Python source over `blocks` and `fmt`) as the format's reader."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / 'src').mkdir()
            (root / 'results').mkdir()
            (root / 'fixtures' / 'carve').mkdir(parents=True)
            for name in ('run_carve_rt.mjs', 'checkout_revision.mjs', 'scrub_paths.mjs'):
                shutil.copy(ROOT / 'src' / name, root / 'src' / name)
            for name, blocks in fixtures.items():
                (root / 'fixtures' / 'carve' / (name + '.crv')).write_text(
                    json.dumps(blocks, separators=(',', ':')))
            self.install_renderer(root)
            (root / 'bridge.mjs').write_text("""
export const carveToPandoc = (source) => ({doc: {blocks: JSON.parse(source), meta: {}}});
export const pandocToCarve = (doc) => ({carve: JSON.stringify(doc.blocks)});
export const carveToCarveAst = (source) => ({source});
""")
            pandoc = root / 'pandoc'
            pandoc.write_text("""#!/usr/bin/env python3
import json, sys
if '--version' in sys.argv:
    print('pandoc test double')
    sys.exit(0)
doc = json.load(sys.stdin)
fmt = sys.argv[2]
blocks = doc['blocks']
def div(classes, content, id=''):
    return {'t': 'Div', 'c': [[id, classes, []], content]}
if fmt != 'json':
    doc['blocks'] = %s
json.dump(doc, sys.stdout)
""" % read)
            pandoc.chmod(0o755)
            subprocess.run(['node', str(root / 'src' / 'run_carve_rt.mjs')],
                           env={**os.environ, 'CARVE_BRIDGE': str(root / 'bridge.mjs'),
                                'PANDOC': str(pandoc), 'CARVE_RT_FORMATS': ','.join(formats)},
                           check=True, capture_output=True, text=True)
            return json.loads((root / 'results' / 'carve-rt.json').read_text())['lanes']

    PARA = {'t': 'Para', 'c': [{'t': 'Str', 'c': 'text'}]}

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Carve runner')
    def test_an_authored_wrapper_is_not_conversion_chrome(self):
        def div(cls):
            return [{'t': 'Div', 'c': [['', [cls], []], [self.PARA]]}]
        fixtures = {'section': div('section'), 'cell': div('cell'), 'plain': [self.PARA]}
        kept = self.measure(fixtures, 'blocks', ['markdown', 'djot'])
        for fmt in ('markdown', 'djot'):
            self.assertEqual(kept[fmt], dict.fromkeys(fixtures, 'exact'))
        wrapped = self.measure(
            fixtures, "[div(['section' if fmt == 'epub' else 'cell'], blocks, 'x')]", ['epub', 'ipynb'])
        for fmt in ('epub', 'ipynb'):
            self.assertEqual(wrapped[fmt], dict.fromkeys(fixtures, 'exact'))
        # fb2 drops the authored Div and adds one spelled exactly like it.
        swapped = self.measure({'section': div('section')},
                               "[div(['section'], blocks[0]['c'][1])]", ['fb2'])
        self.assertEqual(swapped['fb2']['section'], 'lossy')

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Carve runner')
    def test_heading_sections_come_off_only_where_the_reader_adds_them(self):
        def heading(ident):
            return {'t': 'Header', 'c': [2, [ident, [], []], [{'t': 'Str', 'c': 'T'}]]}
        lanes = self.measure({'heading': [heading('')]}, "[div(['section'], blocks, 'T')]",
                             ['djot', 'djot+east_asian_line_breaks', 'epub-smart', 'markdown'])
        for fmt in ('djot', 'djot+east_asian_line_breaks', 'epub-smart'):
            self.assertEqual(lanes[fmt]['heading'], 'exact')
        self.assertEqual(lanes['markdown']['heading'], 'lossy')
        nested = self.measure({'heading': [heading('')]},
                              "[div(['section'], [div(['section', 'level2'], blocks, 'T')])]", ['epub'])
        self.assertEqual(nested['epub']['heading'], 'exact')

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Carve runner')
    def test_changed_trailing_whitespace_in_a_code_block_is_lossy(self):
        source = '```\nx  \n```\n'
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / 'src').mkdir()
            (root / 'results').mkdir()
            (root / 'fixtures' / 'carve').mkdir(parents=True)
            for name in ('run_carve_rt.mjs', 'checkout_revision.mjs', 'scrub_paths.mjs'):
                shutil.copy(ROOT / 'src' / name, root / 'src' / name)
            (root / 'fixtures' / 'carve' / 'changed.crv').write_text(source)
            (root / 'fixtures' / 'carve' / 'kept.crv').write_text(source + '\n')
            self.install_renderer(root)
            (root / 'bridge.mjs').write_text("""
export const carveToPandoc = (source) => ({doc: {source, blocks: [], meta: {}}});
export const pandocToCarve = ({source}) => ({
    carve: source.endsWith('\\n\\n') ? source : source.replace('x  ', 'x ')});
export const carveToCarveAst = (source) => ({source});
""")
            subprocess.run(['node', str(root / 'src' / 'run_carve_rt.mjs')],
                           env={**os.environ, 'CARVE_BRIDGE': str(root / 'bridge.mjs'),
                                'PANDOC': 'false', 'CARVE_RT_FORMATS': 'none'},
                           check=True, capture_output=True, text=True)
            lanes = json.loads((root / 'results' / 'carve-rt.json').read_text())['lanes']
        self.assertEqual(lanes['bridge'], {'changed': 'lossy', 'kept': 'exact'})

    def test_dashboard_labels_explicit_empty_cell(self):
        data = {'fixtures': {'comment': {}, 'table-ragged': {}, 'table-span': {}, 'table-rowspan': {}}, 'formats': [],
                'lanes': {'bridge': {'comment': 'respelled', 'table-ragged': 'lossy'}}}
        html = table_carve_rt(data)
        self.assertIn('table-ragged has an explicit empty cell', html)
        del data['fixtures']['table-rowspan']
        self.assertNotIn('table-ragged has an explicit empty cell', table_carve_rt(data))

    def test_older_results_do_not_show_an_unmeasured_preservation_lane(self):
        html = table_carve_rt({'fixtures': {'comment': {}}, 'formats': [],
                              'lanes': {'bridge': {'comment': 'respelled'}}})
        self.assertNotIn('bridge-preserve', html)
