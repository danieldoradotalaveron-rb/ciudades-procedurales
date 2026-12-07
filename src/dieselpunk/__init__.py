"""Dieselpunk / retro-futurist layer: invented faction insignia, 1930s-style
aircraft and an airship, faction banners, flight choreography and the GLSL
material snippets that go with them.

Everything here is additive: new material ids (see MATERIALS_DP), new vertex
groups, new textures. Nothing in the existing pipeline is modified; see
INTEGRATION.md for the hook points.
"""
from .materials import MATERIALS_DP, EAST, WEST

__all__ = ["MATERIALS_DP", "EAST", "WEST"]
