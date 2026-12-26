#!/usr/bin/env python3
"""Tests for tools/packaging/seed-image/seed-and-exec.sh, the seed image's
wrapper: empty components mount -> the custom packages are seeded; populated
-> left as is; and the exec line hands tini the stock entrypoint plus the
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
        # fake package tree the image would carry at /opt/strata-seed
        self.seed = self.tmp / "strata-seed"
        (self.seed / "strata-engine-0.1.79-linux-x86_64-cuda-cuda12").mkdir(parents=True)
        (self.seed / "strata-engine-0.1.79-linux-x86_64-cuda-cuda12" / "payload").write_text("engine")
        (self.seed / "strata-q4-lite-0.1.79").mkdir()
        (self.seed / "strata-q4-lite-0.1.79" / "payload").write_text("shape")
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
        # every package copied, contents intact
        self.assertEqual((self.dest / "strata-engine-0.1.79-linux-x86_64-cuda-cuda12" / "payload").read_text(), "engine")
        self.assertEqual((self.dest / "strata-q4-lite-0.1.79" / "payload").read_text(), "shape")

    def test_missing_dest_is_created_then_seeded(self):
        # the mount point may not exist yet when the script runs
        r = self.run_script("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.dest.is_dir())
        self.assertEqual((self.dest / "strata-q4-lite-0.1.79" / "payload").read_text(), "shape")

    def test_populated_dest_is_left_as_is(self):
        self.dest.mkdir()
        (self.dest / "stock-package").write_text("from the image")
        r = self.run_script("run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already populated", r.stdout)
        self.assertEqual((self.dest / "stock-package").read_text(), "from the image")
        self.assertFalse((self.dest / "strata-q4-lite-0.1.79").exists(),
                         "seeded packages must not appear next to a populated mount")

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
