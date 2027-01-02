<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Phototek — From Camera Card to Exhibition Print

[Read online](https://adulau.github.io/phototek/) · [PDF](https://adulau.github.io/phototek/phototek.pdf) · [EPUB](https://adulau.github.io/phototek/phototek.epub)

The [introduction](index.qmd) and chapters are Quarto Markdown. Edit the
chapter list in [`_quarto.yml`](_quarto.yml) to change the reading order.
Use explicit chapter IDs such as `#sec-print` for links across all three editions.
Give photographs a caption and separate alternative text.

## Build the book

Use [Quarto CLI](https://quarto.org/docs/get-started/) 1.11.10, Python 3 and
DejaVu Sans Mono for the printed commands (`fonts-dejavu-core` on Ubuntu).
Quarto supplies Typst. The book includes its other fonts and builds offline.
Run from the repository root.

```sh
quarto render manual --to all
```

Open `manual/_book/index.html` through a local web server for search, or read
`manual/_book/phototek.pdf` and `manual/_book/phototek.epub` offline. To work
on the HTML with live reload, run `quarto preview manual --to html`. Render
all formats again to update the downloads. Check the print page breaks, especially
the write-in records for card import, gallery handover and the cyanotype bench.

The [pre-render script](prepare.py) copies the published screenshots from
[`samples/`](../samples/) to `figures/` and renders the [cover](design/cover.typ)
and [gallery wiring diagram](design/gallery.typ). It uses the Python standard library.
The book build needs no archive, camera files, Python packages or TeX.
The sample commands are printed without executing them.

The [gallery launcher](raspberry-pi/play.sh) accompanies the
[Raspberry Pi installation guide](exhibition.qmd#sec-pi). It runs on the player
as the desktop user. The book build never starts a slideshow.

## Design and photographs

The book uses an original layout inspired by [Victor Balko’s Steidl
identity](https://www.victorbalko.com/steidl-ci/index.html). The digits on the
cover are the archive prefix of the frontispiece, `L1000713.DNG`.
[`design/`](design/) holds the HTML stylesheet, the print layout and the
EPUB reader stylesheet. Keep the two cover treatments in sync.

The *legible* pairing from Stephen Waits’ [Tasteful Pairings](https://typst.app/universe/package/tasteful-pairings/)
uses Lexend for headings and Literata for prose. The Typst layouts share
[`pairing.typ`](design/pairing.typ). HTML and EPUB share [`fonts.css`](design/fonts.css).
Both use the same local fonts, so readers can open the book without a font service.

The [font files](fonts/) are unmodified static TrueType faces from
[Lexend](https://github.com/googlefonts/lexend/tree/7894f02b2e7eabc48595f1d4eff3b17b48c6e651/fonts/lexend/ttf)
and [Literata](https://github.com/googlefonts/literata/tree/0c2761b727a1b3a7cffd313c37f0f5163dfc7a63/fonts/ttf),
distributed under the [SIL Open Font License 1.1](fonts/OFL.txt).

The four JPEGs in `plates/` are embedded previews of the
[Leica samples](https://foo.be/phototek/sample/). To reproduce them, follow
the [sample import instructions](../samples/README.md), then copy each
`previews/<sha256>.jpg` using the corresponding camera filename with
a `.jpg` extension. Use [the checksum list](../samples/SHA256SUMS)
to match the files. Omit the archive prefix on `L1000228.jpg`.

The text, templates and build scripts are [AGPL-3.0-only](../LICENSE).
Photographs, including reproductions in proofs and screenshots, are
© Alexandre Dulaunoy, [CC BY-SA 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/).

## Publication

The [manual workflow](../.github/workflows/manual.yml) renders all editions,
checks the site and PDF, validates the EPUB with EPUBCheck and uploads the Pages
artifact for review. Pull requests only build. Changes to the book, source
screenshots or workflow on `main` publish the result to GitHub Pages. A manual
run on `main` also republishes the book. In repository settings, the Pages
source must be **GitHub Actions**. Keep the generated files out of Git.
