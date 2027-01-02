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
- Steidl ([light](steidl-light.png) and [dark](steidl-dark.png))

Other screenshots show the [full-screen viewer](viewer.png), the metadata
table [on a card](metadata.png) and [in full screen](viewer-metadata.png),
[photo statistics](breakdown.png), [archive size by folder](archive-size.png) and
the Linux slideshow in [Classic](slideshow.png) and [Steidl](slideshow-steidl.png).
The Steidl screenshot comes from the exported Raspberry Pi kit with
`--theme steidl --captions`.
To demonstrate both download links in the viewer, we also imported a
full-resolution JPEG rendered from the Typ 246 DNG as `L1000228.JPG`,
with the same camera model and capture time. Importing the four DNGs
alone gives each photo a single **Original ↓** link.

The [PDF extension](../extensions/README.md#pdf-contact-sheets) uses the same
four photos on A4 landscape paper, four frames per page. The [text-free
sheet](pdf-raw.png) centre-crops the photos. The [tilted negative prints](pdf-negative.png)
invert the tones. The [Steidl-inspired proof](pdf-steidl.png) keeps the whole
frame and adds the capture date, camera and lens.

The [A5 cyanotype step test](cyanotype-steps.pdf) compares 12 strengths
using the [PDF extension's grayscale curve](../extensions/README.md#cyanotype-negatives).
Use the [mirrored step test](cyanotype-steps-mirrored.pdf) for ink-side-down
contact printing with printer mirroring off.
To regenerate both test sheets, install Pillow and ReportLab and run
`python3 -m samples.cyanotype_steps` from the repository root.

The [single-photo strength test](cyanotype-photo-test.png) repeats Alexandre
Dulaunoy's Typ 246 photograph at six negative strengths. To recreate it,
run `python3 extensions pdf ~/Pictures/Phototek-sample strengths.pdf --cyanotype-test --photo L1000228.DNG`.
See [how to choose a strength](../extensions/README.md#compare-strengths-on-one-photo)
for a mirrored test and a finer comparison.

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

Import the four downloads directly into a fresh archive with the raw
renderer installed. Phototek recognises the checksum prefix on the Typ 246
sample, stores it as `2016/05/14/3f33b6f675aa8299_L1000228.DNG` and shows
`L1000228.DNG` in the caption.

```sh
python3 phototek.py "$PHOTOTEK_SAMPLES" ~/Pictures/Phototek-sample \
    --author "Alexandre Dulaunoy" --license "CC BY-SA 4.0"
```

Open `~/Pictures/Phototek-sample/index.html` and use **Theme** and **Mode**
to switch views. The screenshots use a browser width of 1680 pixels for
Classic, Fondation, Leica and Steidl, and 1366 pixels for Magnum.
