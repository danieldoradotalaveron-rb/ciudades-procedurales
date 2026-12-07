import numpy as np

from src.post.colour import aces_fitted, asc_cdl, linear_rgb_to_oklab, oklab_to_linear_rgb


def test_aces_is_bounded_monotonic_and_float32():
    image = np.array([[[0.0, 0.18, 1.0], [2.0, 4.0, 16.0]]], dtype=np.float32)
    result = aces_fitted(image)
    assert result.dtype == np.float32
    assert np.all((result >= 0) & (result <= 1))
    assert np.all(np.diff(result.reshape(-1)) >= 0)


def test_identity_cdl_and_saturation():
    image = np.array([[[0.2, 0.4, 0.8]]], dtype=np.float32)
    np.testing.assert_allclose(asc_cdl(image), image, atol=1e-7)
    grey = asc_cdl(image, saturation=0.0)
    np.testing.assert_allclose(grey[..., 0], grey[..., 1])
    np.testing.assert_allclose(grey[..., 1], grey[..., 2])


def test_oklab_round_trip():
    rgb = np.array([[0.0, 0.0, 0.0], [0.18, 0.5, 1.0], [2.0, 0.1, 0.3]], dtype=np.float32)
    np.testing.assert_allclose(oklab_to_linear_rgb(linear_rgb_to_oklab(rgb)), rgb, atol=2e-5)
