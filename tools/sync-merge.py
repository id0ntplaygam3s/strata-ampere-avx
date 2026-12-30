#!/usr/bin/env python3
"""Merge an upstream Strata tag into main with the fork's scripted conflict policy.

Used by .github/workflows/sync-upstream.yml. Run from the repo root after
actions/checkout (fetch-depth: 0) and `git fetch upstream --tags`.

Policy:
  - conflicting hunks take upstream (`-X theirs`); the fork's own additions
    normally merge untouched;
  - two fork-only strings are snapshotted from origin/main BEFORE the merge and
    re-spliced if upstream's version of the file dropped them: the README "Seed
    image" list item and the docs/README.md hardware-table row;
  - the fork's key content is verified afterwards; anything missing fails the
    job loudly for a human to resolve (the AGENTS.md fork section, the README
    "About this fork" section and its How-list items, the docs/README.md
    hardware row, the build script's floor/SHAPE knobs);
  - fork-patches/*.patch (the fork's fixes to upstream-owned files) are applied
    to the merged tree and folded into the merge commit; a patch that stops
    applying - upstream rewrote the region - fails the job loudly instead of
    shipping unpatched (see fork-patches/README.md).
"""

import glob
import os
import re
import subprocess
import sys


def run(*cmd, check=True):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if check and p.returncode != 0:
        print(f"::error::{' '.join(cmd)} failed: {p.stderr.strip()}", file=sys.stderr)
        sys.exit(1)
    return p.stdout


def extract_seed_blurb(readme):
    """The README list item that starts with '**Seed image**', with its continuation
    lines, plus the bold title of the list item that followed it (the splice uses it
    to restore the blurb to its original position)."""
    lines = readme.splitlines()
    start = next((i for i, ln in enumerate(lines)
                  if re.match(r"^\d+\. \*\*Seed image\*\*", ln)), None)
    if start is None:
        return "", ""
    end = start + 1
    while end < len(lines) and not re.match(r"^\d+\. ", lines[end]):
        end += 1
    blurb = "\n".join(lines[start:end]).rstrip("\n") + "\n"
    next_title = ""
    if end < len(lines):
        m = re.match(r"^\d+\. \*\*(.+?)\*\*", lines[end])
        if m:
            next_title = m.group(1)
    return blurb, next_title


def splice_blurb(text, blurb, next_title):
    """Restore the blurb where it was: before the list item that followed it.
    Falls back to appending after the last numbered item when that item is gone."""
    lines = text.splitlines()
    if next_title:
        pos = next((i for i, ln in enumerate(lines)
                    if re.match(r"^\d+\. \*\*" + re.escape(next_title), ln)), None)
        if pos is not None:
            lines.insert(pos, blurb.rstrip("\n"))
            return "\n".join(lines) + "\n"
    last = max((i for i, ln in enumerate(lines) if re.match(r"^\d+\. ", ln)), default=None)
    if last is None:
        return text.rstrip("\n") + "\n\n" + blurb
    end = last + 1
    while end < len(lines) and lines[end][:1] in (" ", "\t"):
        end += 1
    lines.insert(end, blurb.rstrip("\n"))
    return "\n".join(lines) + "\n"


def splice_docs_row(text, row):
    """Append the fork's row to the end of the docs/README.md hardware table."""
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == "## Hardware")
    except StopIteration:
        return text  # section moved; the verification below fails loudly
    last = None
    for i in range(start + 1, len(lines)):
        ln = lines[i]
        if ln.lstrip().startswith("|"):
            last = i
        elif last is not None and not ln.strip():
            break
    if last is None:
        return text
    lines.insert(last + 1, row)
    return "\n".join(lines) + "\n"


def apply_fork_patches(tag):
    """Apply fork-patches/*.patch (sorted) to the merged tree.

    A patch already applied is skipped (git apply --reverse --check), so
    re-runs are safe. A patch that no longer applies means upstream rewrote
    the patched region: fail loudly for a human to regenerate the patch -
    never ship the engine unpatched, and never edit upstream files directly
    on main (the -X theirs merge policy may drop such an edit silently).
    Returns the number of patches newly applied (files staged, not committed).
    """
    pdir = "fork-patches"
    if not os.path.isdir(pdir):
        return 0
    applied = 0
    for p in sorted(glob.glob(os.path.join(pdir, "*.patch"))):
        rev = subprocess.run(["git", "apply", "--reverse", "--check", p],
                             capture_output=True, text=True)
        if rev.returncode == 0:
            continue  # already in the tree
        app = subprocess.run(["git", "apply", p], capture_output=True, text=True)
        if app.returncode != 0:
            print(f"::error::{p} does not apply to the tree merged from {tag} - upstream "
                  f"likely rewrote the patched region. Regenerate the patch against the new "
                  f"upstream code (see fork-patches/README.md); the run stops here, nothing "
                  f"is pushed.\n{app.stderr.strip()}", file=sys.stderr)
            sys.exit(1)
        applied += 1
    if applied:
        run("git", "add", "-A")
    return applied


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: sync-merge.py <tag>")
    tag = sys.argv[1]

    # Snapshot the fork-only strings from pre-merge main.
    blurb, next_title = extract_seed_blurb(run("git", "show", "origin/main:README.md"))
    row = next((ln for ln in run("git", "show", "origin/main:docs/README.md").splitlines()
                if "DEPLOY-AMPERE-AVX" in ln), "")

    merge = subprocess.run(["git", "merge", "-X", "theirs", "--no-ff", "--no-edit", f"tags/{tag}"],
                           capture_output=True, text=True)
    unmerged = run("git", "diff", "--name-only", "--diff-filter=U").split()
    if unmerged:
        # -X theirs does not resolve delete/modify; take upstream's side there too.
        for path in unmerged:
            r = subprocess.run(["git", "checkout", "--theirs", "--", path], capture_output=True, text=True)
            if r.returncode != 0:
                subprocess.run(["git", "rm", "-f", "--", path], capture_output=True)
            else:
                subprocess.run(["git", "add", "--", path], capture_output=True)
    elif merge.returncode != 0:
        print(f"::error::git merge tags/{tag} failed: {merge.stderr.strip()}", file=sys.stderr)
        sys.exit(1)
    has_merge = subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"],
                               capture_output=True).returncode == 0
    if has_merge:
        run("git", "commit", "--no-edit")

    # Re-splice the fork-only strings if upstream's version dropped them.
    spliced = False
    now = open("README.md", encoding="utf-8").read()
    if "## About this fork" in now:
        # The fork's section survived; only the seed item could have been
        # dropped. A whole-section clobber is left to the gate below + a human
        # (splicing a lone item into a section-less README would be noise).
        if "strata-ampere-avx" not in now and blurb:
            open("README.md", "w", encoding="utf-8").write(splice_blurb(now, blurb, next_title))
            run("git", "add", "README.md")
            spliced = True
    now = open("docs/README.md", encoding="utf-8").read()
    if "DEPLOY-AMPERE-AVX" not in now and row:
        open("docs/README.md", "w", encoding="utf-8").write(splice_docs_row(now, row))
        run("git", "add", "docs/README.md")
        spliced = True
    if spliced:
        # Fold the re-splice into the merge commit so the pushed tree is the
        # verified one (amend keeps the merge's two parents).
        run("git", "commit", "--amend", "--no-edit")

    # Carry the fork's source patches onto the merged tree.
    n_applied = apply_fork_patches(tag)
    if n_applied:
        if has_merge:
            # Fold into the merge commit (amend keeps its two parents) so the
            # pushed tree is the verified one.
            run("git", "commit", "--amend", "--no-edit")
        else:
            # No merge commit (tag was already merged): a standalone commit.
            run("git", "commit", "-m",
                f"fork: apply {n_applied} patch(es) from fork-patches/")

    # The fork's key content must survive; anything else fails loudly.
    checks = [
        ("AGENTS.md", "## This fork"),
        ("README.md", "## About this fork"),
        ("README.md", "ISA-floor recipe"),
        ("README.md", "Driver-floor patch"),
        ("README.md", "strata-ampere-avx"),
        ("README.md", "Deploy kit"),
        ("docs/README.md", "DEPLOY-AMPERE-AVX"),
        ("tools/packaging/build_cuda_linux.sh", "STRATA_ISA_FLOOR"),
        ("tools/packaging/build_cuda_linux.sh", "SHAPE"),
    ]
    failed = False
    for path, needle in checks:
        try:
            text = open(path, encoding="utf-8").read()
        except OSError:
            text = ""
        if needle not in text:
            print(f"::error::{path} lost {needle!r} after merging {tag} - resolve by hand",
                  file=sys.stderr)
            failed = True
    if failed:
        sys.exit(1)
    print(f"merged {tag}; fork content verified")


if __name__ == "__main__":
    main()