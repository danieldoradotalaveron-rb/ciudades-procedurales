"""The layer registry (GPU-free)."""
from __future__ import annotations

import pytest


def test_layer_registry_contract():
    """The Paris layers register without id collisions, and every priority table is consistent."""
    from src.layers import REGISTRY, layer_names, register, Layer
    from src.core.common import load_config
    names = layer_names(load_config())
    assert names[:3] == ["fires", "armour", "crowds"] and "rave" in names
    with pytest.raises(ValueError, match="already claimed"):
        @register
        class Clash(Layer):
            name = "clash_test"
            materials = {83}                     # a rave material
    assert "clash_test" not in REGISTRY
    with pytest.raises(ValueError, match="core"):
        @register
        class Core(Layer):
            name = "core_test"
            fx_kinds = {30}                      # flames
