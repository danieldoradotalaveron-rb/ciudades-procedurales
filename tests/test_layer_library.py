"""Plugin layers (src/layers/library): discovery, opt-in, reserved ids, shader splicing (GPU-free)."""
from __future__ import annotations

import pytest

from src.layers import REGISTRY, Layer, LibraryLayer, layer_names, register
from src.layers.shader_hooks import fx_code, material_code


def test_library_layers_are_discovered_but_opt_in():
    assert "dust_motes" not in layer_names({})                       # a scene without the block does not get it
    assert "dust_motes" in REGISTRY and issubclass(REGISTRY["dust_motes"], LibraryLayer)
    assert "dust_motes" in layer_names({"dust_motes": {}})


def test_library_ids_are_reserved():
    with pytest.raises(ValueError, match="outside 100-199"):
        @register
        class Bad(LibraryLayer):
            name = "bad_lib_test"
            fx_kinds = {42}
    with pytest.raises(ValueError, match="reserved for the library"):
        @register
        class Bad2(Layer):
            name = "bad_core_test"
            materials = {150}


def test_plugin_glsl_is_spliced_with_dispatchers():
    fx = fx_code()
    assert "int lib_dust_motes_fx(" in fx and "r = lib_dust_motes_fx(" in fx and "int lib_fx(" in fx
    assert "int lib_material(" in material_code()
