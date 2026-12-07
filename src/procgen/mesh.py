"""Engine-independent triangle-mesh interchange type."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
from numpy.typing import NDArray


FloatVertices = NDArray[np.float32]
TriangleIndices = NDArray[np.int32]


@dataclass(frozen=True, slots=True)
class Mesh:
    """A material-homogeneous triangle mesh in metres, with Z pointing up."""

    positions: FloatVertices
    normals: FloatVertices
    faces: TriangleIndices
    material: str

    def __post_init__(self) -> None:
        positions = np.ascontiguousarray(self.positions, dtype=np.float32)
        normals = np.ascontiguousarray(self.normals, dtype=np.float32)
        faces = np.ascontiguousarray(self.faces, dtype=np.int32)
        if positions.ndim != 2 or positions.shape[1:] != (3,):
            raise ValueError("positions must have shape float32[N, 3]")
        if normals.shape != positions.shape:
            raise ValueError("normals must have the same shape as positions")
        if faces.ndim != 2 or faces.shape[1:] != (3,):
            raise ValueError("faces must have shape int32[M, 3]")
        if positions.shape[0] == 0 or faces.shape[0] == 0:
            raise ValueError("a Mesh must contain vertices and faces")
        if faces.min() < 0 or faces.max() >= positions.shape[0]:
            raise ValueError("faces contain an out-of-range vertex index")
        if not np.isfinite(positions).all() or not np.isfinite(normals).all():
            raise ValueError("positions and normals must be finite")
        if not isinstance(self.material, str) or not self.material.strip():
            raise ValueError("material must be a non-empty string")
        object.__setattr__(self, "positions", positions)
        object.__setattr__(self, "normals", normals)
        object.__setattr__(self, "faces", faces)

    @property
    def bounds(self) -> tuple[FloatVertices, FloatVertices]:
        return self.positions.min(axis=0), self.positions.max(axis=0)


def vertex_normals(
    positions: NDArray[np.floating], faces: NDArray[np.integer]
) -> FloatVertices:
    """Compute deterministic area-weighted vertex normals."""

    vertices = np.asarray(positions, dtype=np.float64)
    triangles = np.asarray(faces, dtype=np.int64)
    a = vertices[triangles[:, 0]]
    b = vertices[triangles[:, 1]]
    c = vertices[triangles[:, 2]]
    face_normals = np.cross(b - a, c - a)
    normals = np.zeros_like(vertices)
    np.add.at(normals, triangles[:, 0], face_normals)
    np.add.at(normals, triangles[:, 1], face_normals)
    np.add.at(normals, triangles[:, 2], face_normals)
    lengths = np.linalg.norm(normals, axis=1)
    valid = lengths > 1e-12
    normals[valid] /= lengths[valid, None]
    normals[~valid] = (0.0, 0.0, 1.0)
    return normals.astype(np.float32)


def make_mesh(
    positions: NDArray[np.floating],
    faces: NDArray[np.integer],
    material: str,
) -> Mesh:
    """Build a validated mesh and derive its vertex normals."""

    vertices = np.asarray(positions, dtype=np.float32)
    triangles = np.asarray(faces, dtype=np.int32)
    return Mesh(vertices, vertex_normals(vertices, triangles), triangles, material)


def merge_meshes(meshes: Iterable[Mesh], material: str | None = None) -> Mesh:
    """Merge meshes while preserving deterministic input order."""

    parts = tuple(meshes)
    if not parts:
        raise ValueError("merge_meshes requires at least one mesh")
    selected_material = material or parts[0].material
    if material is None and any(part.material != selected_material for part in parts):
        raise ValueError("meshes have different materials; pass material explicitly")
    positions: list[FloatVertices] = []
    faces: list[TriangleIndices] = []
    offset = 0
    for part in parts:
        positions.append(part.positions)
        faces.append(part.faces + np.int32(offset))
        offset += part.positions.shape[0]
    vertices = np.concatenate(positions).astype(np.float32, copy=False)
    triangles = np.concatenate(faces).astype(np.int32, copy=False)
    return make_mesh(vertices, triangles, selected_material)
