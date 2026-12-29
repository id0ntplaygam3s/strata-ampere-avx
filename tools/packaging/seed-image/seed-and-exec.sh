#!/bin/sh
# Make the components mount match the engine this image carries, then hand
# over to the stock entrypoint.
#
# The stock image ships ready-made engine packages at /opt/strata/components.
# This image keeps the custom Ampere/AVX-floor ones (sm_61 Pascal machine
# code included) at /opt/strata-seed (a path
# NO mount shadows). On every start the wrapper reconciles the two:
#
#   - mount empty                    -> seed the custom packages in;
#   - mount has a DIFFERENT version  -> replace engine + shape with the
#                                        image's, so an image update is just
#                                        `docker compose pull && up -d`;
#   - mount already has this version -> leave it exactly as it is.
#
# The engine package directory name carries the engine version, e.g.
# 0.1.96-linux-x86_64-cuda-cuda12; the image ships exactly one.
#
# Keep the components mount a BIND MOUNT: a named volume arrives pre-filled
# from the stock image's own components, which would shadow the seed and make
# every update a no-op.
#
# The paths below are the image's fixed layout. Each has an environment
# override, which tools/test_seed_image.py uses to exercise the script
# off-image; in the container none is set and the defaults apply.
set -e
SEED=${STRATA_SEED_PACKAGES:-/opt/strata-seed}
DEST=${STRATA_SEED_DEST:-/opt/strata/components}
ENTRYPOINT=${STRATA_SEED_ENTRYPOINT:-/opt/strata/entrypoint.sh}
mkdir -p "$DEST"

SEED_ENGINE=$(ls "$SEED/engine" 2>/dev/null | head -1)

if [ -z "$SEED_ENGINE" ]; then
  echo "[seed] no engine package in $SEED - leaving $DEST as is"
elif [ -d "$DEST/engine/$SEED_ENGINE" ]; then
  echo "[seed] $DEST already carries engine $SEED_ENGINE - leaving as is"
else
  if [ -d "$DEST/engine" ]; then
    echo "[seed] $DEST carries a different engine than the image's - replacing with $SEED_ENGINE"
  else
    echo "[seed] $DEST empty - seeding custom engine + q4_lite shape packages (sm_61 + sm_86 / AVX floor)"
  fi
  rm -rf "$DEST/engine" "$DEST/shapes"
  cp -a "$SEED/." "$DEST/"
fi

# tini ships with the stock image at /usr/bin/tini (apt-installed). Prefer
# whatever is on PATH so a base-image bump that moves it does not break
# startup silently; fall back to the known path.
TINI=$(command -v tini || true)
[ -n "$TINI" ] || TINI=/usr/bin/tini
exec "$TINI" -- "$ENTRYPOINT" "$@"
