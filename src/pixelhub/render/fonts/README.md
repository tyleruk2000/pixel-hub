# Bundled bitmap fonts

All fonts were downloaded on 2026-11-28 from the `master` branch of
<https://github.com/hzeller/rpi-rgb-led-matrix/tree/master/fonts>
(raw URLs `https://raw.githubusercontent.com/hzeller/rpi-rgb-led-matrix/master/fonts/<name>.bdf`).
That repository's code is GPL-2.0, but the font files carry their own licences,
recorded below; no GPL-licensed font is bundled.

Each file was reduced with `scripts/subset_bdf.py` to ASCII, Latin-1,
Latin Extended-A, common punctuation, arrows, box drawing/blocks/shapes and
U+FFFD. Glyph bitmaps, metrics, properties and notices are otherwise unchanged.

| File | Cell | Licence | Upstream SHA-256 (before subsetting) |
|---|---|---|---|
| `tom-thumb.bdf` | 3×5 ink in a 4×6 cell | MIT / CC0 / CC-BY 3.0 (see below) | `d07edd9d110a5106d6a19c6bac4897650f1b1a0fba2c6923b75e51dcc2b7ea0b` |
| `4x6.bdf` | 4×6 | Public domain | `14677cf206c468d5cd13e57a7479da635058b3abaa50900249a2b4d88ea97c76` |
| `5x8.bdf` | 5×8 | Public domain | `a126e263c6ee843e8725fa3ad630879e74d3294493ce7a00f9a9a21ae10fc2f3` |
| `6x10.bdf` | 6×10 | Public domain | `290851ed77278a66e12a5b5141c665eb2f916b661d3f8473cff6f70a728366f7` |
| `7x13B.bdf` | 7×13 bold | Public domain | `c6f8318659e57156a550e84c68672f26309660860115260165f52b01ea9bd0be` |
| `9x18B.bdf` | 9×18 bold | Public domain | `08828ab92a4cef3e77fde8b0e18f322b779820f0fc11e80bd829a159f54a85a7` |
| `10x20.bdf` | 10×20 | Public domain | `3c302599929cf4c4ad6a867d11b12d53b2260e02bebb96c8c53f93797f027fa6` |

## X11 misc-fixed (`4x6`, `5x8`, `6x10`, `7x13B`, `9x18B`, `10x20`)

The Unicode versions of the X11 "misc-fixed" fonts maintained by Markus Kuhn
(<http://www.cl.cam.ac.uk/~mgk25/ucs-fonts.html>). Each file's `COPYRIGHT`
property reads "Public domain font. Share and enjoy." (or "Public domain
terminal emulator font. Share and enjoy."), and the upstream README states the
fonts "remain in the public domain for everyone's free use". `4x6` was
contributed by Janne V. Kujala.

## Tom Thumb (`tom-thumb.bdf`)

Created by Robey Pointer, based on a font by Brian J. Swetland, published at
<https://robey.lag.net/2010/01/23/tiny-monospace-font.html>. The file's
`COPYRIGHT` property is "MIT" and the rpi-rgb-led-matrix README lists it as MIT
licensed. The author's page adds (2015): "Brian has authorized his font to be
released under the CC0 or CC-BY 3.0 license. Therefore, this font may also be
used under either CC0 or CC-BY 3.0 license." PixelHub uses it under CC0.
