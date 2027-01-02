#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# Run from the exhibition user's desktop session. Quit with Q or Esc.
cd "$(dirname "$0")" || exit 1
for attempt in 1 2 3; do
    echo "$(date) — Phototek start $attempt" >&2
    /usr/bin/python3 slideshow.py show --monitor primary --interval 8 "$@" && exit 0
    if [ "$attempt" -lt 3 ]; then
        sleep 5
    fi
done
exit 1
