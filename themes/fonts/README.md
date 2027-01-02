<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Contact sheet fonts

The [Steidl theme](../steidl.css) uses WOFF2 copies of three [manual fonts](../../manual/fonts/).
The full character sets are preserved. Phototek embeds the fonts and their
[SIL Open Font License](OFL.txt) directly in the sheet with the Python standard
library. Keep this directory with the theme stylesheets when copying Phototek.

## Updating the fonts

Only maintainers refreshing these files need FontTools with Brotli support.
From the repository root, run the following in a development environment.

```sh
python3 -m pip install 'fonttools[woff]'
for face in Lexend-Regular Lexend-Bold Literata-Regular; do
    python3 -m fontTools.ttLib.woff2 compress "manual/fonts/$face.ttf" \
        -o "themes/fonts/$face.woff2"
done
cp manual/fonts/OFL.txt themes/fonts/OFL.txt
```
