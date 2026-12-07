from pathlib import Path

import numpy as np
import pytest

from src.post.colour import apply_lut3d, read_cube


IDENTITY = '''TITLE "identity"
LUT_3D_SIZE 2
DOMAIN_MIN 0 0 0
DOMAIN_MAX 1 1 1
0 0 0
1 0 0
0 1 0
1 1 0
0 0 1
1 0 1
0 1 1
1 1 1
'''


def test_identity_cube_tetrahedral_interpolation(tmp_path: Path):
    path = tmp_path / "identity.cube"
    path.write_text(IDENTITY, encoding="utf-8")
    lut = read_cube(path)
    image = np.array([[[0.1, 0.2, 0.3], [1.5, -0.2, 0.75]]], dtype=np.float32)
    np.testing.assert_allclose(apply_lut3d(image, lut), np.clip(image, 0, 1), atol=1e-6)

    random_image = np.random.default_rng(7).random((11, 13, 3), dtype=np.float32)
    np.testing.assert_allclose(apply_lut3d(random_image, lut), random_image, atol=1e-6)


def test_cube_rejects_wrong_row_count(tmp_path: Path):
    path = tmp_path / "bad.cube"
    path.write_text("LUT_3D_SIZE 2\n0 0 0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected 8"):
        read_cube(path)
