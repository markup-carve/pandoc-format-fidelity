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
