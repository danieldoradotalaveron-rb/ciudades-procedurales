# Colour and palettes

Pure NumPy functions accept and return `float32[..., 3]` RGB values in the
linear Rec.709/sRGB-primary working space. `aces_fitted` is the compact filmic
fit (not a full ACES/OCIO transform); `asc_cdl` implements SOP then saturation.

```python
from src.post.colour import aces_fitted, asc_cdl, read_cube, apply_lut3d

graded = asc_cdl(linear_image, slope=(1.05, 1.0, .95), saturation=.9)
display_linear = aces_fitted(graded)
result = apply_lut3d(display_linear, read_cube("look.cube"))
```

`.cube` files use their declared domain and tetrahedral interpolation. HEX and
GIMP GPL files contain display-encoded sRGB and are converted to linear RGB on
read. `ramp` maps linear Rec.709 luminance through a linear-RGB palette.
`extract_palette` performs deterministic k-means in Oklab and returns linear
RGB colours ordered from the largest cluster to the smallest.

No data assets are bundled and there are no data licences. ASC CDL is an open
industry specification; ACES is an Academy standard, while this code uses only
the separately published fitted curve described above.
