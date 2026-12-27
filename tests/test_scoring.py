"""A fold that erases the probed feature turns a loss into a perfect score.

Each case here was a published verdict: a collapsed list scored `exact`, a
dropped column width `canonical`, and a notebook's random cell id a survival.
"""
import contextlib
import importlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

import common
from probes import PROBES

ROOT = pathlib.Path(__file__).resolve().parent.parent


def lane(name):
    """A lane measures at import, so import it with no formats to measure."""
    with mock.patch.object(sys, "argv", [name]), \
            contextlib.redirect_stdout(io.StringIO()):
        return importlib.import_module(name)


def swap(x, old, new):
    if isinstance(x, list):
        return [swap(i, old, new) for i in x]
    if not isinstance(x, dict):
        return x
    if x.get("t") == old:
        return new(x)
    return {k: swap(v, old, new) for k, v in x.items()}


class TestExactLane(unittest.TestCase):
    def verdict(self, probe, got):
        module = lane("run_exact")
        with mock.patch.object(module, "roundtrip", lambda blocks, fmt: got):
            return module.work(("fmt", probe))[2]

    def test_a_loose_list_that_comes_back_tight_is_lossy(self):
        self.assertEqual(self.verdict("list_loose", PROBES["list_loose"]["degraded"]), "lossy")
        self.assertEqual(self.verdict("list_loose", PROBES["list_loose"]["rich"]), "exact")

    def test_plain_and_para_still_fold_for_every_other_probe(self):
        rich = PROBES["bulletlist"]["rich"]
        loose = swap(rich, "Plain", lambda n: {**n, "t": "Para"})
        self.assertNotEqual(loose, rich)
        self.assertEqual(self.verdict("bulletlist", loose), "exact")

    def test_dropped_column_widths_are_lossy_and_rounded_ones_canonical(self):
        rich = PROBES["table_colwidth"]["rich"]
        dropped = swap(rich, "ColWidth", lambda n: {"t": "ColWidthDefault"})
        rounded = swap(rich, "ColWidth", lambda n: {**n, "c": n["c"] * 0.97})
        self.assertEqual(self.verdict("table_colwidth", dropped), "lossy")
        self.assertEqual(self.verdict("table_colwidth", rounded), "canonical")
        self.assertEqual(self.verdict("table_colwidth", rich), "exact")

    def test_a_measured_width_still_folds_where_the_source_gave_none(self):
        rich = PROBES["table"]["rich"]
        measured = swap(rich, "ColWidthDefault", lambda n: {"t": "ColWidth", "c": 0.5})
        self.assertEqual(self.verdict("table", measured), "canonical")


class TestRoundtripLane(unittest.TestCase):
    def verdict(self, probe, fmt, read):
        """The lane against a converter whose reader answers `read(blocks)`."""
        module = lane("run_roundtrip")

        def run(cmd, input, **_):
            out = input
            if "-o" not in cmd:
                out = json.dumps({"blocks": read(json.loads(input)["blocks"])}).encode()
            return subprocess.CompletedProcess(cmd, 0, out, b"")
        with mock.patch.object(module.subprocess, "run", run):
            return module.work((fmt, probe))[2]

    @staticmethod
    def cell(content):
        return [{"t": "Div", "c": [[str(uuid.uuid4()), ["cell", "markdown"], []], content]}]

    def test_a_random_notebook_cell_id_is_not_a_survival(self):
        text = [{"t": "Para", "c": [{"t": "Str", "c": "Z"}]}]
        self.assertEqual(self.verdict("rawinline_tex", "ipynb", lambda b: self.cell(text)), "same")

    def test_notebook_content_still_counts(self):
        self.assertEqual(self.verdict("emph", "ipynb", self.cell), "diff")

    def test_an_id_the_probe_authored_still_counts(self):
        self.assertEqual(self.verdict("div_attrs", "ipynb", self.cell), "diff")
        self.assertEqual(self.verdict("div_attrs", "html", lambda b: b), "diff")

    def test_only_a_cell_id_the_source_lacks_is_blanked(self):
        given = [{"t": "Div", "c": [["alpha", ["cell", "markdown"], []], []]}]
        self.assertEqual(common.drop_cell_ids(given, given), given)
        self.assertEqual(common.drop_cell_ids(given, [])[0]["c"][0][0], "")


class TestProbes(unittest.TestCase):
    def test_nesting_is_the_only_difference_in_the_nested_list_pair(self):
        def items(blocks):
            for b in blocks:
                if b["t"] == "BulletList":
                    for item in b["c"]:
                        yield from items(item)
                else:
                    yield b
        pair = PROBES["list_nested"]
        self.assertNotEqual(pair["rich"], pair["degraded"])
        self.assertEqual(list(items(pair["rich"])), list(items(pair["degraded"])))

    def test_recorded_probes_match_the_probe_set(self):
        """The Carve lanes and the site read this file, and make sees it as up
        to date after a probe changed."""
        recorded = json.loads((ROOT / "results" / "probes.json").read_text())["probes"]
        self.assertEqual(recorded, {n: {k: p[k] for k in ("rich", "degraded")}
                                    for n, p in PROBES.items()})


@unittest.skipUnless(shutil.which("node"), "Node is required for the Carve runner")
class TestCarveLane(unittest.TestCase):
    def measure(self, collapse, probes=None):
        """The bridge lane over a bridge that keeps, or collapses, loose items."""
        probes = probes or {"list_loose": {k: PROBES["list_loose"][k] for k in ("rich", "degraded")}}
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "results").mkdir()
            (root / "results" / "probes.json").write_text(json.dumps({
                "probes": probes, "meta": {}, "metaBlocks": []}))
            package = root / "node_modules" / "@markup-carve" / "carve"
            package.mkdir(parents=True)
            (package / "package.json").write_text('{"name": "@markup-carve/carve", "version": "0.0.0"}')
            (root / "bridge.mjs").write_text("""
const read = (text) => ({doc: JSON.parse(%s)});
export const PANDOC_API_VERSION = [1, 23, 1];
export const pandocToCarve = (doc) => ({carve: doc.blocks[0].t && JSON.stringify(doc), warnings: []});
export const carveToPandoc = read;
export const pandocToCarveAst = (doc) => ({ast: JSON.stringify(doc), warnings: []});
export const carveAstToPandoc = read;
""" % ("text.replaceAll('Para', 'Plain')" if collapse else "text"))
            subprocess.run(["node", str(ROOT / "src" / "run_carve.mjs")], cwd=root, check=True,
                           capture_output=True, env={**os.environ, "CARVE_BRIDGE": "bridge.mjs"})
            return json.loads((root / "results" / "carve.json").read_text())

    def loose(self, collapse):
        got = self.measure(collapse)
        return got["source"]["list_loose"], got["rt"]["source"]["list_loose"]

    def test_a_kept_loose_list_is_exact_and_survives(self):
        self.assertEqual(self.loose(False), ("exact", "diff"))

    def test_a_collapsed_loose_list_is_neither(self):
        self.assertEqual(self.loose(True), ("diff", "same"))

    def test_a_failed_conversion_is_err_in_every_grid(self):
        text = PROBES["emph"]["degraded"]
        got = self.measure(False, {"broken": {"rich": None, "degraded": text},
                                   "half": {"rich": text, "degraded": None},
                                   "fine": {"rich": PROBES["emph"]["rich"], "degraded": text}})
        for probe in ("broken", "half"):
            self.assertEqual(got["source"][probe], "err")
            self.assertEqual(got["rt"]["source"][probe], "err")
            self.assertIn("null", got["errors"]["source"][probe])
        self.assertEqual((got["source"]["fine"], got["rt"]["source"]["fine"]), ("exact", "diff"))


if __name__ == "__main__":
    unittest.main()
