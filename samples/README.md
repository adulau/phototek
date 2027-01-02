<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Leica DNG integration test

The [four sample photographs](https://foo.be/phototek/sample/) are © Alexandre Dulaunoy
and licensed under [CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).
Each theme shows the three embedded Leica M11 Monochrom previews and the
JPEG that Phototek renders from the Leica M Monochrom (Typ 246) DNG.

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
Allow about 500 MiB for the samples and temporary archive.
Use Python 3.11+ and ExifTool as described in the [README](../README.md).
Install the optional raw renderer to exercise all the JPEG cache tests.

```sh
python3 -m pip install rawpy Pillow
export PHOTOTEK_SAMPLES="$(mktemp -d)"
while read -r checksum file; do
    curl -fsSL "https://foo.be/phototek/sample/$file" -o "$PHOTOTEK_SAMPLES/$file"
done < samples/SHA256SUMS
python3 -m unittest -v
```

To verify a local download on Linux, run
`(cd "$PHOTOTEK_SAMPLES" && sha256sum --check -) < samples/SHA256SUMS`
from the repository root.

The test imports the directory, checks that a second run skips all four DNGs,
forces a reimport and checks that the next run skips them again. It verifies
dates, original bytes, camera and lens data, custom fields, JPEG credits and
contact sheet links. The [Typ 246 photograph](https://foo.be/phototek/sample/3f33b6f675aa8299_L1000228.DNG)
has a 160 × 120 thumbnail and a 1472 × 976 Leica preview. The test checks
that Phototek extracts the larger preview and automatically renders a
3840-pixel JPEG from the raw image when the renderer is installed.
The test removes the temporary archive and leaves the downloads in place.

## Recreate the contact sheet

Use the four downloads and the raw renderer from the steps above. Allow
about 700 MiB for the downloads, temporary copies and archive. The Typ 246
download already has a Phototek checksum prefix. To match the screenshots,
give a temporary copy its camera filename, `L1000228.DNG`, and import into a
fresh archive. The verified downloads keep their original names.

```sh
card="$(mktemp -d)"
cp "$PHOTOTEK_SAMPLES"/L*.DNG "$card/"
cp "$PHOTOTEK_SAMPLES/3f33b6f675aa8299_L1000228.DNG" "$card/L1000228.DNG"
python3 phototek.py "$card" ~/Pictures/Phototek-sample \
    --author "Alexandre Dulaunoy" --license "CC BY-SA 4.0"
```

After import, you can discard the temporary copies in `$card`.
Open `~/Pictures/Phototek-sample/index.html` and use **Theme** and **Mode**
to switch views. The screenshots use a browser width of 1680 pixels for
Classic, Fondation and Leica, and 1366 pixels for Magnum.
