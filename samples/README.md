<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Leica DNG integration test

The [three sample photographs](https://foo.be/phototek/sample/) are © Alexandre Dulaunoy
and licensed under [CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).
The screenshots show resized previews in all four themes.

- Classic ([light](contact-sheet.png) and [dark](dark.png))
- Fondation ([light](fondation-light.png) and [dark](fondation-dark.png))
- Leica ([light](leica-light.png) and [dark](leica-dark.png))
- Magnum ([light](magnum-light.png) and [dark](magnum-dark.png))

Other screenshots show the [full-screen viewer](viewer.png),
[metadata view](metadata.png), [archive statistics](breakdown.png) and
[Linux slideshow](slideshow.png).

The [GitHub Actions workflow](../.github/workflows/tests.yml) caches the DNGs
outside the checkout and verifies them against [SHA256SUMS](SHA256SUMS)
on every run.

From the repository root, download the samples into a separate directory.
Allow about 400 MiB for the samples and temporary archive.
Use Python 3.11+ and ExifTool as described in the [README](../README.md).

```sh
export PHOTOTEK_SAMPLES="$(mktemp -d)"
for file in L1000713.DNG L1001035.DNG L1001082.DNG; do
    curl -fsSL "https://foo.be/phototek/sample/$file" -o "$PHOTOTEK_SAMPLES/$file"
done
python3 -m unittest -v
```

To verify a local download on Linux, run
`(cd "$PHOTOTEK_SAMPLES" && sha256sum --check -) < samples/SHA256SUMS`
from the repository root.

The test imports the directory, checks that a second run skips all three DNGs,
forces a reimport and checks that the next run skips them again. It verifies
dates, original bytes, camera and lens data, custom fields, JPEG credits and
contact sheet links. The test removes the temporary archive and leaves the
downloaded files available for another run. To make a sheet you can browse,
use a separate output directory.

```sh
python3 phototek.py "$PHOTOTEK_SAMPLES" ~/Pictures/Phototek-sample \
    --author "Alexandre Dulaunoy" --license "CC BY-SA 4.0"
```
