#!/bin/sh
# Seed the components volume with the custom Pascal/AVX-floor engine
# packages when it is empty, then hand over to the stock entrypoint.
#
# The stock image ships ready-made engine packages at /opt/strata/components.
# This image keeps the custom ones at /opt/strata-seed (a path NO mount
# shadows) and copies them in on first start, when the components mount is
# still empty. Keep the components mount a BIND MOUNT that starts empty:
# a named volume would arrive pre-filled with the stock packages and the
# seed would never run.
#
# The paths below are the image's fixed layout. Each has an environment
# override, which tools/test_seed_image.py uses to exercise the script
# off-image; in the container none is set and the defaults apply.
set -e
SEED=${STRATA_SEED_PACKAGES:-/opt/strata-seed}
DEST=${STRATA_SEED_DEST:-/opt/strata/components}
ENTRYPOINT=${STRATA_SEED_ENTRYPOINT:-/opt/strata/entrypoint.sh}
mkdir -p "$DEST"
if [ -z "$(ls -A "$DEST" 2>/dev/null)" ]; then
  echo "[seed] $DEST empty - seeding custom engine + q4_lite shape packages (sm_61 / AVX floor)"
  cp -a "$SEED/." "$DEST"/
else
  echo "[seed] $DEST already populated - leaving as is"
fi
# tini ships with the stock image at /usr/bin/tini (apt-installed). Prefer
# whatever is on PATH so a base-image bump that moves it does not break
# startup silently; fall back to the known path.
TINI=$(command -v tini || true)
[ -n "$TINI" ] || TINI=/usr/bin/tini
exec "$TINI" -- "$ENTRYPOINT" "$@"
