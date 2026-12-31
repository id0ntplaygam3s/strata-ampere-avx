# Deploy: the Ampere / no-AVX2 seed image (Docker)

This page is the turnkey, disaster-recovery deployment for cards and CPUs the
ready-made images do not fit: **NVIDIA Ampere** (RTX 30 series, compute
capability 8.6 / `sm_86` — `sm_61` Pascal machine code is carried too, so the
same image also runs a GTX 10 series) and **older x86-64 CPUs without AVX2**. One
pull from Docker Hub, one folder of model files, `docker compose up -d` — and
it runs. The guide also covers rebuilding everything from source if you would
rather not trust a stranger's image.

> **On this page:** [Why this fork exists](#why-this-fork-exists) · [Why a custom image](#why-a-custom-image) · [The image](#the-image) · [What you need](#what-you-need) ·
> [The model files](#the-model-files-gguf) · [Deploy](#deploy) · [Check it works](#check-it-works) ·
> [How seeding works](#how-seeding-works) · [Rebuild it yourself](#rebuild-it-yourself) · [More reading](#more-reading)

## Why this fork exists

Three layers, each doing one job:

1. **[Niko1221/Strata](https://github.com/Niko1221/Strata)** (upstream, MIT) —
   the Strata app and its ready-made engine packages. The stock CUDA 12
   engine assumes an AVX2 CPU and declares `min_driver` 575.51: correct for
   supported hardware, fatal on older machines.
2. **[almirjakubaitis/Strata-avx-sse4.2](https://github.com/almirjakubaitis/Strata-avx-sse4.2)** —
   the recipe layer this kit descends from. It adds the `STRATA_ISA_FLOOR` build
   recipe (commits `754c2e1f1`, `5b06382e5`, `f86e299c7`, 2026-12-10): engine
   and shape packages that run on CPUs without AVX2 (AVX or SSE4.2 floor), a
   a CI workflow that builds them (this fork's is
   `engine-ampere-old-cpu.yml`, `ARCHS='61;86'`), and
   `tools/packaging/PASCAL-OLDER-CPU.md`. Everything this kit builds uses
   that recipe **as published** — the floor knobs are native to those build
   scripts, zero recipe edits. Credit where it is due.
3. **This fork** (`id0ntplaygam3s/strata-ampere-avx`) — the delivery layer
   the recipe does not cover: a seed Docker image packaging the floor-built
   engine (`ARCHS='61;86'`: sm_86 machine code for RTX 30, sm_61 carried for
   GTX 10) + `q4_lite` shape with `min_driver` patched for older drivers, a
   bind-mount compose, and this guide. The image
   (`id0ntplaygam3s/strata-ampere-avx` on Docker Hub) is built from layer 2's
   recipe; the driver patch, the seeding wrapper, and the one-command story
   are layer 3's contribution.

Short version: upstream cannot run on an AVX-only CPU behind a sub-575.51
driver; almirjakubaitis made such builds **possible**, this fork makes them
**deployable** — one image aimed at the RTX 30 series, with the Pascal
machine code carried so a GTX 10 runs it too.

## Why a custom image

Two things about the stock `cuda12` image do not fit this hardware:

1. **The CPU.** The ready-made engine binaries assume AVX2. On an AVX-only CPU
   they die with `SIGILL` before saying anything useful. The custom packages
   here are rebuilt with `STRATA_ISA_FLOOR=avx` — they run on anything
   x86-64.
2. **The driver floor.** The stock engine package declares `min_driver`
   575.51. Machines stuck on older drivers — the reference machine runs
   550.142, and newer TrueNAS/Ubuntu releases can drop older cards entirely —
   can never get there. The packages in this image are patched to
   `min_driver` **550.142**, the oldest driver measured to work. If your host
   driver is 550.142 or newer, you are fine; older than that, no engine of
   this generation will run.

The GPU side is the easy half: Ampere (`sm_86`) is fully supported by the
upstream CUDA 12 engine, and the package carries `sm_61` machine code too, so
a GTX 10 series card runs the same image (for what Pascal changes inside the
engine, see [OLDER_GPUS.md](OLDER_GPUS.md)). What is custom here is only the
CPU floor, the driver patch, and the packaging that makes both survivable on a
fresh machine.

## The image

| | |
| --- | --- |
| Image | `id0ntplaygam3s/strata-ampere-avx:0.2.48-eng0.1.100` (Docker Hub, public) |
| Base | `ghcr.io/niko1221/strata:0.2.48-cuda12` (app 0.2.48) |
| Seeded packages | engine `0.1.100-linux-x86_64-cuda-cuda12` (AVX floor, `sm_61` + `sm_86`) + shape `q4_lite` (~1.4 GB), `min_driver` patched to 550.142 |
| Size | ~9.1 GB on disk (base layers + ~2.1 GB of seed) |

The tag pins the **app + engine pair** on purpose: the seed packages are built
against one engine release. When upstream bumps the app or the engine, this
image must be rebuilt and re-pushed — a mismatched pair is the one way to make
it fail in a confusing way.

## What you need

- An NVIDIA card with compute capability 8.6 (RTX 30 series) — `sm_61`
  machine code is carried too, so a GTX 10 series card runs the same image —
  and **driver 550.142 or newer** (`nvidia-smi`).
- Docker with the compose plugin, and the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).
- An x86-64 CPU — **AVX2 is not required** (the reference machine ran an
  AVX-only 8-core at full speed).
- About **70 GB** of free disk: image ~9 GB, GGUFs ~35 GB, the pack the
  container builds from them ~24 GB, plus room to breathe.

## The model files (GGUF)

The image does not ship any model. On first start the entrypoint builds the
~24 GB Strata data pack **from the GGUF files you mount** — driven by the
`FAMILY` / `MODEL` / `CONTEXT` / `KV` / `VISION` settings in the compose env.
So you supply the GGUFs once (from your backup, your sync tool, or
Hugging Face) and never think about the pack again.

For the reference setup (Qwen4-35B-A3B, UD-Q4_K_XL) you need exactly these
files from [unsloth/Qwen4-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/main/UD-Q4_K_XL),
in one folder:

| File | Size | For |
| --- | --- | --- |
| `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf` | 23.0 GiB | the model (shard 1 of 2) |
| `Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf` | 10.7 GiB | the model (shard 2 of 2) |
| `mmproj-BF16.gguf` | 861 MiB | picture reading — only when `VISION=on` |

```sh
# one way to fetch them (hf CLI: pip install -U huggingface_hub)
hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-Q4_K_XL/*" \
  --local-dir /srv/strata/models
# the files land in /srv/strata/models/UD-Q4_K_XL/ - so point
# STRATA_MODELS_DIR at that subfolder (or move the .gguf files flat into
# whichever folder you mount at /models)
```

Any other quant that Strata supports for this family works the same way —
change `MODEL` in `.env` to match what you downloaded.

## Deploy

```sh
# 1. the image
docker pull id0ntplaygam3s/strata-ampere-avx:0.2.48-eng0.1.100

# 2. this repo's compose + env, next to each other
cp tools/docker/compose/docker-compose.ampere-avx.yml .
cp tools/docker/compose/.env.example .env

# 3. edit .env: set API_KEY (openssl rand -hex 24), STRATA_PORT if 3070 is
#    taken, and the three folders (components / data / models) if you want
#    them somewhere other than ./components ./data ./models/qwen4

# 4. put the GGUF files from the table above into the models folder

# 5. up
docker compose -f docker-compose.ampere-avx.yml up -d
docker compose -f docker-compose.ampere-avx.yml logs -f
```

What the log should show, in order:

1. `[seed] /opt/strata/components empty - seeding custom engine + q4_lite
   shape packages (sm_61 + sm_86 / AVX floor)` — the image installing its own engine
   into the (empty) components mount. Seconds. On a later image update the
   same wrapper prints a *replacing* line instead — the mount carries an
   older engine version and the image's packages go in over it (see
   [How seeding works](#how-seeding-works)).
2. The pack build: converting the GGUFs into the ~24 GB Strata pack. Minutes,
   once; it resumes if you interrupt it.
3. The server coming up on port 8080 inside the container (your `STRATA_PORT`
   outside).

One of the lines in between is a stock warning that does not apply here: on an
AVX-only host the entrypoint prints "This computer's CPU has no AVX2. The
engine is built for CPUs with AVX2 and may stop with 'illegal instruction'."
The seeded engine IS a floor build, so on this image the warning is expected
and the engine starts anyway. (The driver line quoting "575+ for cuda12" only
appears on the failure path; the seeded packages accept 550.142 or newer.)

The components mount being a **bind mount that starts empty** is what makes
step 1 happen, and the same wrapper keeps it current on every later image
update — see [How seeding works](#how-seeding-works) before changing it.

The compose default binds the port to `0.0.0.0`, so the server is reachable
from your network (the reference machine serves its LAN on 3070). Set
`STRATA_BIND=127.0.0.1` in `.env` to keep it on this computer only; with
`0.0.0.0`, keep the real `API_KEY` from step 3.

## Check it works

```sh
# chat (qwen4 is a reasoning model: ask for >= 2000 tokens, or it "thinks"
# the whole budget and answers nothing)
curl -s http://127.0.0.1:3070/v1/chat/completions \
  -H "Authorization: Bearer $API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"qwen4-35b-a3b","max_tokens":2000,
       "messages":[{"role":"user","content":"Say OK."}]}' | head -c 400
```

Reference numbers from the machine this image lineage was built and verified
on (GTX 1080 8 GB — the `sm_61` machine code this kit carries — AVX-only
8-core CPU, driver 550.142, 62 GB system RAM): decode around **39 tok/s**,
chat and vision (`VISION=on` + mmproj) both working, whole model resident
without paging. Measured on this recipe's sm_61-only package build;
an RTX 30-series card should beat it comfortably on the same model. Your
numbers will differ with your card and RAM; the shape of it (it answers, it
reads pictures) should not.

## How seeding works

The stock image's entrypoint expects engine packages at
`/opt/strata/components` and exits 3 when that directory is empty. This image:

- keeps the custom packages at **`/opt/strata-seed`** — a path no mount
  shadows, so they survive in the image layers;
- replaces the entrypoint with `seed-and-exec.sh`: it makes the components
  mount match the engine the image carries. An empty mount gets the seed
  copied in; a mount holding a *different* engine version has its engine and
  shape replaced with the image's; a mount that already holds this version is
  left exactly as it is. Then it `exec`s `tini -- /opt/strata/entrypoint.sh
  "$@"` — stock behaviour from there on (pack build, tuning, server).

So updating the image is just `docker compose pull && docker compose up -d`:
on the next start the wrapper sees the mount carries an older engine and swaps
in the new one. You never clean the components directory by hand.

Two consequences worth knowing:

- **Named volumes do not work for components.** Docker pre-fills a fresh named
  volume from the image's own `/opt/strata/components` (the stock packages),
  so the version check never matches the custom engine and it is never seeded.
  Bind mounts start empty, which is exactly what we want.
- **The comparison is on the engine package directory** — its name carries the
  engine version (e.g. `0.1.96-linux-x86_64-cuda-cuda12`). A mount holding
  anything other than the image's exact engine version is replaced; anything
  else you keep in that directory is left alone.

## Rebuild it yourself

Do not want to pull someone else's image? Everything in it is reproducible
from this repo. Two steps: build the packages, then build the image.

**1. The packages** (`sm_61` + `sm_86`, AVX floor):

- *CI (engine only):* the workflow `.github/workflows/engine-ampere-old-cpu.yml`
  in this fork builds four engine packages on manual dispatch — `avx` and
  `sse4.2` floors × linux and windows, `ARCHS='61;86'` (sm_86 machine code
  for RTX 30; sm_61 carried so the same package also runs a GTX 10 series;
  the trailing `compute_86` PTX JIT-forwards to Ada/Blackwell). Download the
  artifacts. The CI does **not** build the shape package — that is a local
  build (next bullet).
- *Locally (engine + shape):* `tools/packaging/build_cuda_linux.sh` and
  `shape_build.sh` with
  `STRATA_ISA_FLOOR=avx VARIANT=cuda12 ARCHS='61;86' SHAPE=q4_lite`. Two notes
  from the verified build: the installed binaries need their RPATH fixed
  (`STRATA_CMAKE_EXTRA="-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON
  -DCMAKE_SKIP_BUILD_RPATH=OFF -DCMAKE_INSTALL_RPATH=\$ORIGIN"`), and a
  `SHAPE=q4_lite` build's standalone host package is **not** a floor build —
  the shape must be built with the floor too. Details:
  [PASCAL-OLDER-CPU.md](../tools/packaging/PASCAL-OLDER-CPU.md).

**2. The driver patch (only if your driver is older than 575.51):** the
packages declare `min_driver` 575.51. On a 550.142 host, patch both
`engine-component.json` files (engine + shape) down to your driver version
before placing them — the image in Docker Hub already has this done for
550.142.

**3. The image:** lay the packages out under `components/` exactly as they
sit on the host (`components/engine/<pkg>/`,
`components/shapes/q4_lite/engine/<pkg>/`), keep `seed-and-exec.sh` next to
the Dockerfile, and:

```sh
cd tools/packaging/seed-image
docker build -t <you>/strata-ampere-avx:<app>-eng<engine> \
  --build-arg ENGINE_LABEL=<engine>-linux-x86_64-cuda-cuda12 .
```

`ENGINE_LABEL` overrides the engine label inherited from the base image so
the image's metadata describes the package it actually seeds, not the engine
upstream baked into the base.

Then point `STRATA_IMAGE` in `.env` at your tag.

## Keeping it up to date

The fork trails upstream Strata on purpose (the floor build, the driver
patch and the carried source patches below are fork-only), so an update
means: merge the new upstream release, rebuild the engine and shape
packages, rebuild the image, re-point the docs.
`.github/workflows/sync-upstream.yml` does all of it:

1. **sync** — finds the newest upstream tag not yet merged into `main` and
   merges it with a scripted conflict policy (`tools/sync-merge.py`),
   applies the fork's carried source patches (`fork-patches/*.patch` —
   fixes the fork needs in upstream-owned files, e.g. the SIGILL landmine
   in the MXFP4 LUT constructor) to the merged tree, then pushes. A patch
   that stops applying (upstream rewrote the region) fails the run loudly
   instead of shipping unpatched. No new tag means a cheap no-op.
2. **build-packages** — rebuilds the engine (`STRATA_ISA_FLOOR=avx`,
   `ARCHS='61;86'`) and the `q4_lite` shape with the same floor, runs the
   SIGILL landmine gate (`tools/check_floor_inits.py`: no AVX2+ code may
   sit in the pre-main initializers of a floor binary — that is how engine
   0.1.99 died on a pre-AVX2 CPU), patches `min_driver` down to 550.142,
   runs the seed-image tests and the docs checks, and uploads the
   assembled seed context. A gate failure stops the pipeline: nothing is
   pushed to Docker Hub and no release moves.
3. **seed-image** — builds the image from that context and pushes the pinned
   `<app>-eng<engine>` tag plus the moving `:latest` to Docker Hub.
4. **re-point** — rewrites the version facts in AGENTS.md, this guide, the
   README and the seed Dockerfile to the new image, and commits.
5. **release** — cuts the GitHub release `v<app>-eng<engine>` for the image
   just pushed, so the update is visible on GitHub as well as Docker Hub.

Trigger: `workflow_dispatch` (the proven path on this fork; the workflow's
`schedule` has never been observed to fire here) with a `tag` input to sync
a specific release and a `force` input to rebuild and push even when there
is no new tag. An external driver fires it daily 06:30 UTC (cheap when
there is nothing to merge).

The push needs the `DOCKERHUB_TOKEN` repository secret (a Docker Hub access
token for user `id0ntplaygam3s`); without it the run fails at the push step
and everything before it still passes.

Rollback: the previous `<app>-eng<engine>` tag stays on Docker Hub, and the
sync merge is one `git revert` (or a reset) away.

## More reading

- [OLDER_GPUS.md](OLDER_GPUS.md) — what Pascal/Volta changes inside the engine
  (fp32 BF16 projections, the P40 kernel switches, measured numbers).
- [DOCKER.md](DOCKER.md) — the stock Docker guide: images, volumes, the API
  key, connecting your apps.
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md) — when something does not start.
- `tools/packaging/PASCAL-OLDER-CPU.md` — the floor/switch documentation that
  travels inside every package tarball.
