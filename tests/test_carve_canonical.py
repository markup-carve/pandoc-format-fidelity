"""The Carve lanes use a JavaScript copy of common.canonical() plus a short list
of bridge additions. Both copies have to agree, and the list must not hide a loss."""
import json
import pathlib
import shutil
import subprocess
import unittest

from common import KEEP, canonical, same
from probes import PROBES

ROOT = pathlib.Path(__file__).resolve().parent.parent


def node(expression, value):
    code = ("import { canonical, isCanonical, KEEP } from %s;\n"
            "import { readFileSync } from 'node:fs';\n"
            "const input = JSON.parse(readFileSync(0, 'utf8'));\n"
            "console.log(JSON.stringify(%s));" % (json.dumps((ROOT / "src/canonical.mjs").as_uri()), expression))
    done = subprocess.run(["node", "--input-type=module", "-e", code], input=json.dumps(value),
                          capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


MATH = {"t": "Para", "c": [{"t": "Math", "c": [{"t": "DisplayMath"}, "x"]}]}


def para(text):
    return {"t": "Para", "c": [{"t": "Str", "c": text}]}


class TestSame(unittest.TestCase):
    def test_a_gained_final_newline_is_the_only_difference_forgiven(self):
        code = lambda text: [{"t": "CodeBlock", "c": [["", [], []], text]}]
        self.assertTrue(same(code("x\n"), code("x")))
        for got, want in (("x", "x\n"), ("x\n\n", "x"), ("y", "x")):
            self.assertFalse(same(code(got), code(want)))
        self.assertFalse(same([para("x\n")], [para("x")]))


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestCarveCanonical(unittest.TestCase):
    def test_both_copies_of_canonical_agree_on_every_probe(self):
        sides = {"%s/%s" % (n, side): [n, p[side]] for n, p in PROBES.items() for side in ("rich", "degraded")}
        got = node("Object.fromEntries(Object.entries(input).map(([k, [n, x]]) => [k, canonical(x, KEEP[n])]))", sides)
        for key, (name, blocks) in sides.items():
            self.assertEqual(got[key], canonical(blocks, keep=KEEP.get(name, ())), key)

    def verdict(self, got, want):
        return node("isCanonical('any', input[0], input[1])", [got, want])

    def test_bridge_additions_are_folded(self):
        code = lambda text, pairs=(): [{"t": "CodeBlock", "c": [["", ["js"], list(pairs)], text]}]
        self.assertTrue(self.verdict(code("x\n", [["carve-title", "t"]]), code("x")))
        wrapped = [{"t": "Div", "c": [["", ["carve-paragraph"], [["carve-block-math", "1"]]], [MATH]]}]
        self.assertTrue(self.verdict(wrapped, [MATH]))

    def test_a_newline_the_input_had_and_key_order_do_not_count(self):
        want = [{"t": "CodeBlock", "c": [["", [], []], "x\n"]}]
        self.assertTrue(self.verdict([{"c": [["", [], [["carve-title", "t"]]], "x\n"], "t": "CodeBlock"}], want))
        raw = lambda text: {"t": "RawBlock", "c": ["html", text]}
        self.assertTrue(self.verdict(want + [raw("<hr>\n")], want + [raw("<hr>")]))

    def test_losses_stay_losses(self):
        code = lambda text, pairs=(): [{"t": "CodeBlock", "c": [["", [], list(pairs)], text]}]
        self.assertFalse(self.verdict(code("x"), code("x\n")))
        self.assertFalse(self.verdict(code("x\n\n"), code("x")))
        self.assertFalse(self.verdict(code("x"), code("x", [["k", "v"]])))
        self.assertFalse(self.verdict([para("a")], [para("b")]))
        for attr in (["id", ["carve-paragraph"], []], ["", ["carve-paragraph", "mine"], []],
                     ["", ["carve-paragraph"], [["k", "v"]]]):
            self.assertFalse(self.verdict([{"t": "Div", "c": [attr, [MATH]]}], [MATH]))
        header = lambda id: [{"t": "Header", "c": [2, [id, [], []], [{"t": "Str", "c": "a"}]]}]
        self.assertTrue(self.verdict(header("a"), header("")))
        self.assertFalse(self.verdict(header(""), header("mine")))
        self.assertFalse(self.verdict(header("other"), header("mine")))
        self.assertFalse(self.verdict(header("b") + header("a"), header("a") + header("b")))
        titled = lambda title, text: [{"t": "CodeBlock", "c": [["", [], [["carve-title", title]]], text]}]
        self.assertTrue(self.verdict(titled("t", "x\n"), titled("t", "x")))
        self.assertFalse(self.verdict(titled("u", "x\n"), titled("t", "x")))
        for block in (para("a"), code("x")[0]):
            self.assertFalse(self.verdict([{"t": "Div", "c": [["", ["carve-paragraph"], []], [block]]}], [block]))

    def test_no_probe_degrades_into_a_canonical_verdict(self):
        """A lane that returned the degraded document must never score."""
        pairs = {n: [p["degraded"], p["rich"]] for n, p in PROBES.items()}
        hidden = node("Object.entries(input).filter(([n, [g, w]]) => isCanonical(n, g, w)).map(([n]) => n)", pairs)
        self.assertEqual(hidden, [n for n, p in PROBES.items()
                                  if canonical(p["degraded"], keep=KEEP.get(n, ())) == canonical(p["rich"], keep=KEEP.get(n, ()))])


if __name__ == "__main__":
    unittest.main()
