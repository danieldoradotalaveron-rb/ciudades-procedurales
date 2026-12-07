"""Fixtures of the plugin-layer tests: a fake FrameContext (no GL, no scene context) and a fake camera view."""
from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest


def make_fc(cfg):
    cfg = {"seed": 1891, "output": {"width": 1080, "height": 1920, "pixel_scale": 2}, **cfg}
    fwd = np.array([0.0, 0.98, -0.12]); fwd /= np.linalg.norm(fwd)
    right = np.array([1.0, 0.0, 0.0])
    return SimpleNamespace(cfg=cfg, cam0={"pos": np.array([0.0, -300.0, 60.0]), "yaw": math.pi / 2, "vfov": math.radians(30)},
                           fwd0=fwd, right0=right, up0=np.cross(right, fwd))


@pytest.fixture
def fc_factory():
    return make_fc


@pytest.fixture
def view():
    from src.layers import FrameView
    return FrameView(pos=np.array([0.0, -300.0, 60.0]), fwd=np.array([0.0, 1.0, 0.0]), right=np.array([1.0, 0.0, 0.0]),
                     up=np.array([0.0, 0.0, 1.0]))
