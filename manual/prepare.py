# SPDX-License-Identifier: AGPL-3.0-only
"""Stage only the published illustrations. No access to a photo archive is needed."""

import shutil
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent
figures = root / "figures"
figures.mkdir(exist_ok=True)
for name in ("contact-sheet", "archive-size", "viewer-metadata", "steidl-dark", "slideshow-steidl",
             "pdf-raw", "pdf-negative", "cyanotype-photo-test"):
    shutil.copyfile(root.parent / "samples" / f"{name}.png", figures / f"{name}.png")

# Render the cover and wiring diagram with the Typst bundled with Quarto.
for drawing, ppi in (("cover", "185"), ("gallery", "250")):
    subprocess.run(["quarto", "typst", "compile", "--root", ".", "--font-path", "fonts", "--ppi", ppi,
                    f"design/{drawing}.typ", f"figures/{drawing}.png"], cwd=root, check=True)
