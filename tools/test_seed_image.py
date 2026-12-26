#!/usr/bin/env python3
"""Tests for tools/packaging/seed-image/seed-and-exec.sh, the seed image's
wrapper: it reconciles the components mount with the engine the image carries.
Empty mount -> the custom packages are seeded; a mount already holding that
engine version -> left alone; a mount holding a DIFFERENT version -> engine +
shape replaced. The exec line hands tini the stock entrypoint plus the
container's args.  No docker, no GPU, no image: the script is run with the
path overrides it documents (STRATA_SEED_PACKAGES / STRATA_SEED_DEST /
STRATA_SEED_ENTRYPOINT) and stub tini / entrypoint scripts on PATH.

    python tools/test_seed_image.py
    python -m unittest tools.test_seed_image
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "tools" / "packaging" / "seed-image" / "seed-and-exec.sh"

STUB_TINI = """#!/bin/sh
echo "tini: $*" >> "$SEED_TEST_LOG"
[ "$1" = "--" ] && shift
exec "$@"
"""

STUB_ENTRYPOINT = """#!/bin/sh
echo "entrypoint: $*" >> "$SEED_TEST_LOG"
"""


def write_stub(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class SeedAndExec(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="seed-image-test-"))
        self.script = SCRIPT
        self.assertTrue(self.script.is_file(), "missing %s" % self.script)
        # fake package tree the image would carry at /opt/strata-seed, laid out
        # exactly as the Dockerfile's COPY components/ puts it: the engine
        # package under engine/<pkg>/ and the q4_lite shape under
        # shapes/q4_lite/engine/<pkg>/. The <pkg> name carries the version.
        self.seed = self.tmp / "strata-seed"
        self.seed_engine = "0.1.96-linux-x86_64-cuda-cuda12"
        eng = self.seed / "engine" / self.seed_engine
        eng.mkdir(parents=True)
        (eng / "payload").write_text("engine")
        shape = self.seed / "shapes" / "q4_lite" / "engine" / self.seed_engine
        shape.mkdir(parents=True)
        (shape / "payload").write_text("shape")
        # stubs the script execs: tini logs its argv, the entrypoint logs its
        self.bindir = self.tmp / "bin"
        self.bindir.mkdir()
        write_stub(self.bindir / "tini", STUB_TINI)
        self.entrypoint = self.tmp / "entrypoint.sh"
        write_stub(self.entrypoint, STUB_ENTRYPOINT)
        self.log = self.tmp / "log"
        self.dest = self.tmp / "components"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self, *args):
        env = dict(os.environ)
        env["PATH"] = "%s:%s" % (self.bindir, env.get("PATH", ""))
        env["SEED_TEST_LOG"] = str(self.log)
        env["STRATA_SEED_PACKAGES"] = str(self.seed)
        env["STRATA_SEED_DEST"] = str(self.dest)
        env["STRATA_SEED_ENTRYPOINT"] = str(self.entrypoint)
        return subprocess.run([str(self.script), *args], env=env,
                              capture_output=True, text=True, timeout=30)

    def logged(self):
        return self.log.read_text() if self.log.exists() else ""

    def test_empty_dest_is_seeded(self):
        r = self.run_script("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[seed]", r.stdout)
        self.assertIn("empty - seeding", r.stdout)
        # every package copied, contents intact, in the real components layout
        self.assertEqual((self.dest / "engine" / self.seed_engine / "payload").read_text(), "engine")
        self.assertEqual((self.dest / "shapes" / "q4_lite" / "engine" / self.seed_engine / "payload").read_text(), "shape")

    def test_missing_dest_is_created_then_seeded(self):
        # the mount point may not exist yet when the script runs
        r = self.run_script("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.dest.is_dir())
        self.assertEqual((self.dest / "shapes" / "q4_lite" / "engine" / self.seed_engine / "payload").read_text(), "shape")

    def test_current_dest_is_left_as_is(self):
        # the mount already carries the image's engine version: nothing changes,
        # so a restart must not re-copy (a sentinel inside proves it)
        eng = self.dest / "engine" / self.seed_engine
        eng.mkdir(parents=True)
        (eng / "sentinel").write_text("untouched")
        r = self.run_script("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already carries", r.stdout)
        self.assertEqual((eng / "sentinel").read_text(), "untouched",
                         "a current mount must not be rewritten")

    def test_stale_dest_is_replaced(self):
        # the mount holds an OLDER engine than the image's: it is swapped out
        old = "0.1.79-linux-x86_64-cuda-cuda12"
        (self.dest / "engine" / old).mkdir(parents=True)
        (self.dest / "engine" / old / "payload").write_text("old engine")
        (self.dest / "shapes" / "q4_lite" / "engine" / old).mkdir(parents=True)
        r = self.run_script("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("replacing", r.stdout)
        self.assertFalse((self.dest / "engine" / old).exists(),
                         "the stale engine must be removed")
        self.assertEqual((self.dest / "engine" / self.seed_engine / "payload").read_text(), "engine")
        self.assertEqual((self.dest / "shapes" / "q4_lite" / "engine" / self.seed_engine / "payload").read_text(), "shape")

    def test_foreign_files_survive_a_replace(self):
        # anything else in the mount is not the seed's to delete
        (self.dest / "engine" / "0.1.79-linux-x86_64-cuda-cuda12").mkdir(parents=True)
        (self.dest / "notes.txt").write_text("mine")
        r = self.run_script("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.dest / "notes.txt").read_text(), "mine",
                         "non-engine files must survive a replace")
        self.assertTrue((self.dest / "engine" / self.seed_engine).is_dir())

    def test_exec_passes_tini_entrypoint_and_args(self):
        r = self.run_script("run", "--no-tui", "--port", "8080")
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.logged()
        self.assertIn("tini: -- %s run --no-tui --port 8080" % self.entrypoint, log)
        self.assertIn("entrypoint: run --no-tui --port 8080", log)

    def test_entrypoint_failure_propagates(self):
        write_stub(self.entrypoint, '#!/bin/sh\necho "boom" >&2\nexit 3\n')
        r = self.run_script("run")
        self.assertEqual(r.returncode, 3, "the entrypoint's exit code must reach docker (stop_grace / health)")


if __name__ == "__main__":
    sys.exit(unittest.main())
