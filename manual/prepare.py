# SPDX-License-Identifier: AGPL-3.0-only
"""Stage only the published illustrations. No access to a photo archive is needed."""

import shutil
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent
figures = root / "figures"
figures.mkdir(exist_ok=True)
for name in ("contact-sheet", "archive-size", "viewer-metadata", "steidl-dark", "slideshow",
             "pdf-raw", "pdf-negative", "cyanotype-photo-test"):
    shutil.copyfile(root.parent / "samples" / f"{name}.png", figures / f"{name}.png")

# The print and reader editions share one typeset cover.
subprocess.run(["quarto", "typst", "compile", "--root", ".", "--ppi", "185",
                "design/cover.typ", "figures/cover.png"], cwd=root, check=True)
