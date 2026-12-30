#!/usr/bin/env python3
"""Re-point the fork's version facts at a freshly built seed image.

Used by .github/workflows/sync-upstream.yml. Rewrites the seed-image tag, the
stock-app base tag and the engine version in AGENTS.md, README.md and
docs/DEPLOY-AMPERE-AVX.md to match the environment:

    APP_V=<app version> ENG_V=<engine version> python3 tools/sync-repoint.py

Idempotent: a second run changes nothing. The version-facts replacement drops
the parenthetical it matched, so re-runs cannot match it again. Exits 0 even
when nothing changed; the caller diffs the tree to decide about a commit.
Files touched: AGENTS.md, README.md, docs/DEPLOY-AMPERE-AVX.md and the seed
image Dockerfile (its hand-rebuild default base tracks the current app).
"""

import os
import re
import sys


def sub1(t, pat, rep, flags=0):
    return re.sub(pat, rep, t, count=1, flags=flags)


def agents(t, app, eng, tag):
    t = re.sub(r"(strata-ampere-avx:)[0-9.]+-eng[0-9.]+", rf"\g<1>{tag}", t)
    t = re.sub(r"(ghcr\.io/niko1221/strata:)[0-9.]+(-cuda12)", rf"\g<1>{app}\g<2>", t)
    t = re.sub(r"(custom engine \(`)[0-9.]+(`)", rf"\g<1>{eng}\g<2>", t)
    # The version-facts bullet spans four lines -> DOTALL. Lazy .*? stops at the
    # bullet's own ending. The pattern matches the post-replacement form too, so
    # every re-point refreshes the bullet; a re-run with the same facts is a
    # no-op (the replacement is identical).
    t = sub1(t,
             r"- Version facts: the published engine family is.*?matches this checkout's app\.",
             f"- Version facts: the published engine family is {eng} ([docs/data/release.json](docs/data/release.json));\n"
             f"  the engine **source tree** is {eng} ([engine/CMakeLists.txt](engine/CMakeLists.txt)) and that\n"
             f"  is what the fork's custom packages are built as. The seed image's app base ({app}) comes\n"
             f"  from the upstream image and matches this checkout's app.",
             flags=re.S)
    t = sub1(t, r"\(app [0-9.]+, engine family [0-9.]+;", f"(app {app}, engine family {eng};")
    # The Releases section's example tag ages like everything else -> re-point it too.
    t = re.sub(r"\(e\.g\. `v[0-9.]+-eng[0-9.]+`\)", f"(e.g. `v{app}-eng{eng}`)", t)
    return t


def readme(t, app, eng, tag):
    t = re.sub(r"(strata-ampere-avx:)[0-9.]+-eng[0-9.]+", rf"\g<1>{tag}", t)
    t = sub1(t, r"the stock Strata app \([0-9.]+, cuda12\)", f"the stock Strata app ({app}, cuda12)")
    return t


def deploy(t, app, eng, tag):
    t = re.sub(r"(strata-ampere-avx:)[0-9.]+-eng[0-9.]+", rf"\g<1>{tag}", t)
    t = re.sub(r"(ghcr\.io/niko1221/strata:)[0-9.]+(-cuda12)", rf"\g<1>{app}\g<2>", t)
    t = sub1(t, r"\(app [0-9.]+\)", f"(app {app})")
    t = re.sub(r"(engine `)[0-9.]+(-linux-x86_64-cuda-cuda12`)", rf"\g<1>{eng}\g<2>", t)
    return t


def seed_dockerfile(t, app, eng, tag):
    """The hand-rebuild default base tracks the current upstream app release."""
    return re.sub(r"(ghcr\.io/niko1221/strata:)[0-9.]+(-cuda12)", rf"\g<1>{app}\g<2>", t)


def main():
    try:
        app = os.environ["APP_V"]
        eng = os.environ["ENG_V"]
    except KeyError as e:
        sys.exit(f"sync-repoint.py: missing environment variable {e}")
    tag = f"{app}-eng{eng}"

    changed = []
    for path, fn in (("AGENTS.md", agents), ("README.md", readme),
                     ("docs/DEPLOY-AMPERE-AVX.md", deploy),
                     ("tools/packaging/seed-image/Dockerfile", seed_dockerfile)):
        t = open(path, encoding="utf-8").read()
        n = fn(t, app, eng, tag)
        if n != t:
            open(path, "w", encoding="utf-8").write(n)
            changed.append(path)
    print("re-pointed:", ", ".join(changed) if changed else "(nothing - docs already current)")


if __name__ == "__main__":
    main()