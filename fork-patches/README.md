# fork-patches

Carried source patches: the fixes this fork needs in files **upstream owns**.

## Rules

- One `.patch` per fix, numbered (`0001-…`, `0002-…`), standard `git diff`
  output (`git apply -p1` compatible, `a/…` `b/…` prefixes). Generate with
  `git diff <path>` on a scratch branch off the merged tree.
- `tools/sync-merge.py` applies them (sorted) to the tree after every upstream
  merge and folds them into the merge commit, so the pushed tree is the
  verified one. A patch that is already applied is skipped (`git apply
  --reverse --check`), so no-op merges and re-runs are safe.
- A patch that **stops applying** means upstream rewrote the patched region:
  the sync job fails loudly (an `automation-failure` issue is filed) and
  nothing is pushed. Regenerate the patch against the new upstream code and
  replace the old file. **Never edit upstream files directly on `main`** — the
  next merge's `-X theirs` policy may drop such an edit silently; the patch
  file is the single source of truth.
- Every patch must keep the floor builds legal. The CI gate
  `tools/check_floor_inits.py` (run by `.github/workflows/sync-upstream.yml`
  after the floor builds, before anything is pushed) rejects any engine binary
  whose pre-main initializers (`_GLOBAL__sub_I_*`) contain AVX2+ instructions —
  that is the engine-0.1.99-on-Sandy-Bridge SIGILL class, and the gate covers
  the whole class, not just the patched sites.

## Current patches

| Patch | Fixes |
|---|---|
| `0001-force-scalar-init-for-mxfp4-lut` | Upstream 0.2.47 added the `k_mxfp4_e8m0_half` LUT to `engine/src/quant/x86/dot_avx2.cpp` — a TU that `engine/cmake/backends/quant.cmake` compiles per-file with `-mavx2 -mfma -mf16c` **even in `STRATA_ISA_FLOOR=avx` builds** (by design: the AVX2 kernels stay in the binary behind runtime CPU dispatch). GCC ≥ 13 auto-vectorizes the LUT's loop constructor into 66 AVX2 instructions in the pre-main dynamic initializer, which executes unconditionally → SIGILL (exit 132) on pre-AVX2 CPUs such as the E5-2670 (Sandy Bridge). Upstream's stock builds dodge it only by being compiled with GCC 11, whose vectorizer leaves the loop scalar; 0.1.97 was lucky (its only non-trivial static there, `g_ue4m3_table`, has a branchy constructor no GCC version vectorized). The pragma forces the fill loop scalar; the hand-written kernels keep their intrinsics. |
| `0002-check-links-allow-pruned-workflows` | The fork's prune step deletes upstream's workflow files from every merged tree, but upstream's docs legitimately link to them (`AGENTS.md` → `title-area.yml`, `docs/DOCKER.md` → `docker-images.yml`) — so the fork's own docs gate (`tools/check --only docs` → `check_links.py`) fails on the merged tree and blocks the sync pipeline at its Gates step. The patch teaches `check_page` that a local link to a file directly under `.github/workflows/`, outside the fork's KEEP allowlist, is intentionally absent (it resolves in the upstream repo); `.github/workflows/` subdirectories survive the prune and stay checked. |
