import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import gen_dashboard
import gen_site
import scoreboard
from probes import PROBES

ROOT = Path(__file__).resolve().parent.parent


class SiteTests(unittest.TestCase):
    def test_build(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "dist"
            data = gen_site.build(ROOT / "results", output)
            expected = scoreboard.read(ROOT / "results")
            self.assertEqual(data["totals"], expected["totals"])
            carve = scoreboard.carve_rows(ROOT / "results")
            self.assertEqual(set(data["rows"]), set(expected["rows"]) | set(carve))
            for fmt, row in carve.items():
                self.assertTrue(data["rows"][fmt]["carve"])
                self.assertEqual(data["rows"][fmt]["semantic_content"], row["semantic_content"])
                self.assertEqual(sum(data["rows"][fmt]["segments"].values()), len(PROBES))
            self.assertEqual([p["name"] for p in data["probes"]], list(PROBES))
            for key in ("matrix", "roundtrip", "exact"):
                raw = json.loads((ROOT / "results" / gen_site.LANES[key]["file"]).read_text())
                self.assertEqual(data["lanes"][key]["grid"], raw)
                for row in data["lanes"][key]["grid"].values():
                    self.assertTrue(set(PROBES) <= set(row))
            raw_meta = json.loads((ROOT / "results/meta.json").read_text())
            failed = {f for f, row in raw_meta.items() if "_err" in row}
            self.assertEqual(set(data["lanes"]["meta"]["errors"]), failed)
            for fmt in failed:
                self.assertEqual(set(data["lanes"]["meta"]["grid"][fmt].values()), {"err"})
            self.assertNotIn("/tmp/", data["carve_rt"].get("bridge", ""))
            self.assertEqual(data["carve_rt"].get("warnings"), json.loads((ROOT / "results/carve-rt.json").read_text())["warnings"])
            html = (output / "index.html").read_text()
            self.assertRegex(html, r'app.js\?v=[a-f0-9]{12}')
            self.assertRegex(html, r'style.css\?v=[a-f0-9]{12}')
            for source in (ROOT / "results").glob("*.json"):
                self.assertEqual(source.read_bytes(), (output / "data" / source.name).read_bytes())
            self.assertTrue((output / "report.html").exists())

    def test_missing_files_and_probe_mismatch(self):
        for name in ("run.json", "matrix.json", "roundtrip.json", "exact.json", "meta.json"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp) / "results"
                shutil.copytree(ROOT / "results", directory)
                (directory / name).unlink()
                result = subprocess.run([sys.executable, str(ROOT / "src/gen_site.py"), "--results", str(directory), "--output", str(Path(temp) / "dist")], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)
                self.assertIn("missing required input", result.stderr)
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "results"
            shutil.copytree(ROOT / "results", directory)
            path = directory / "matrix.json"
            data = json.loads(path.read_text())
            del data[next(iter(data))][next(iter(PROBES))]
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "keys disagree"):
                gen_site.document(directory)

    def test_the_carve_lane_ranks_every_recorded_verdict(self):
        lane = gen_site.document(ROOT / "results")["lanes"]["carve"]
        recorded = {v for row in lane["grid"].values() for v in row.values()}
        self.assertIn("diff", recorded)
        self.assertLessEqual(recorded, set(lane["rank"]))
        self.assertEqual(lane["order"], ["err", "same", "diff", "exact"])

    def test_the_output_never_replaces_the_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / "base"
            results = base / "results"
            shutil.copytree(ROOT / "results", results)
            before = {p.name: p.read_bytes() for p in results.iterdir()}
            link = Path(temp) / "link"
            link.symlink_to(results)
            for source, output in ((results, results), (results, base), (results, results / "dist"), (results, link),
                                   (results, ROOT / "site" / "dist")):
                with self.subTest(output=output), self.assertRaisesRegex(ValueError, "overlaps the input"):
                    gen_site.build(source, output)
                self.assertEqual({p.name: p.read_bytes() for p in results.iterdir()}, before)

    def test_a_path_may_run_through_the_other_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            results, dist = Path(temp) / "results", Path(temp) / "dist"
            shutil.copytree(ROOT / "results", results)
            gen_site.build(results, results / ".." / "dist")
            for source in (dist / "old/../../results", dist / "link"):
                with self.subTest(source=source):
                    (dist / "old").mkdir()
                    (dist / "link").symlink_to(results)
                    gen_site.build(source, dist)
                    self.assertTrue((dist / "data/run.json").exists())

    def test_a_path_through_nothing_replaces_no_build(self):
        with tempfile.TemporaryDirectory() as temp:
            dist, plain = Path(temp) / "dist", Path(temp) / "plain"
            plain.write_text("a file")
            (Path(temp) / "link").symlink_to("missing/..")
            gen_site.build(ROOT / "results", dist)
            (dist / "old.html").write_text("from an earlier build")
            for source, output in ((ROOT / "results", plain / "../dist"), (ROOT / "missing/../results", dist),
                                   (ROOT / "results", dist / "missing/.."),
                                   (ROOT / "results", dist / "../link/dist")):
                with self.subTest(output=output), self.assertRaises(OSError):
                    gen_site.build(source, output)
                self.assertTrue((dist / "old.html").exists())
            with self.assertRaises(OSError):
                gen_site.build(ROOT / "results", plain / "../fresh")
            self.assertFalse((Path(temp) / "fresh").exists())
            gen_site.build(ROOT / "results", dist / "../new/site")
            self.assertTrue((Path(temp) / "new/site/index.html").exists())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_a_named_pipe_is_not_a_previous_build(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "index.html").write_text("another site")
            (Path(temp) / "data").mkdir()
            os.mkfifo(Path(temp) / "data/site.json")
            self.assertFalse(gen_site.is_generated(Path(temp)))

    def test_only_a_previous_build_is_replaced(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp) / "work"
            work.mkdir()
            (work / "notes.txt").write_text("keep me")
            (work / "index.html").write_text("another site")
            (work / "data").mkdir()
            (work / "data/site.json").write_text("[]")
            result = subprocess.run([sys.executable, str(ROOT / "src/gen_site.py"), "--output", str(work)],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 1)
            self.assertIn("is not a generated site", result.stderr)
            self.assertEqual((work / "notes.txt").read_text(), "keep me")
            dist = Path(temp) / "dist"
            dist.mkdir()
            gen_site.build(ROOT / "results", dist)
            (dist / "old.html").write_text("from an earlier build")
            gen_site.build(ROOT / "results", dist)
            self.assertFalse((dist / "old.html").exists())
            self.assertTrue((dist / "data/site.json").exists())

    def test_optional_carve(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "results"
            shutil.copytree(ROOT / "results", directory)
            for name in ("carve.json", "carve-rt.json"):
                (directory / name).unlink()
            data = gen_site.build(directory, Path(temp) / "dist")
            self.assertFalse(data["carve"]["measured"])
            self.assertFalse(data["carve_rt"]["measured"])
            self.assertNotIn("carve", data["lanes"])

    def test_a_delta_of_an_earlier_run_is_not_shown(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "results"
            shutil.copytree(ROOT / "results", directory)
            run = json.loads((directory / "run.json").read_text())
            delta = json.loads((directory / "delta.json").read_text())
            delta["candidate"]["run"] = run
            (directory / "delta.json").write_text(json.dumps(delta))
            self.assertEqual(gen_site.document(directory)["delta"]["status"], delta["status"])
            delta["rescored"] = "One cell drops."
            self.assertIn("<b>Scoring rules changed.</b> One cell drops.", gen_dashboard.table_delta(delta))
            self.assertIn("scoring rules changed", gen_dashboard.delta_status(delta, run))
            run["date"] = "2030-01-01T00:00:00Z"
            (directory / "run.json").write_text(json.dumps(run))
            self.assertEqual(gen_site.document(directory)["delta"],
                             {"status": "unmeasured", "counts": {}, "changes": []})
            page = Path(temp) / "dashboard.html"
            with mock.patch.object(gen_dashboard, "RESULTS", directory), \
                    mock.patch.object(gen_dashboard, "OUT", page), \
                    contextlib.redirect_stdout(io.StringIO()):
                gen_dashboard.main()
            self.assertIn("no delta recorded for this run", page.read_text())
            self.assertNotIn("within thresholds", page.read_text())
