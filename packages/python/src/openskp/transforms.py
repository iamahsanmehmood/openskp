"""3-D matrix and point transforms used during SKP parsing.

SketchUp stores instance placement as 4×4 affine transformation matrices
in column-major order.  This module provides helpers to multiply those
matrices, apply them to points, and convert between coordinate systems
(SketchUp uses inches / Z-up; many renderers expect metres / Y-up).

All matrices are stored as flat 16-element lists in **column-major** order
matching the layout found in the binary file.
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from ._face_groups import (
    VERTICAL_TOLERANCE as UV_VERTICAL_TOLERANCE,
    compute_face_uv,
    face_uv_basis,
)

# ── Constants ─────────────────────────────────────────────────────────────

INCHES_TO_METRES: float = 0.0254
"""Conversion factor from SketchUp inches to SI metres."""

IDENTITY_MATRIX: List[float] = [
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
]
"""4×4 identity matrix in column-major order."""


# ── Matrix helpers ────────────────────────────────────────────────────────


def multiply_matrices(a: List[float], b: List[float]) -> List[float]:
    """Multiply two 4×4 column-major matrices.

    Args:
        a: First matrix (16 floats, column-major).
        b: Second matrix (16 floats, column-major).

    Returns:
        The product ``a × b`` as a 16-element column-major list.
    """
    result: List[float] = [0.0] * 16
    for row in range(4):
        for col in range(4):
            s = 0.0
            for k in range(4):
                # column-major indexing: element (row, col) at index col*4+row
                s += a[k * 4 + row] * b[col * 4 + k]
            result[col * 4 + row] = s
    return result


def transform_point(
    matrix: List[float],
    x: float,
    y: float,
    z: float,
) -> Tuple[float, float, float]:
    """Apply a 4×4 affine transform to a 3-D point.

    Args:
        matrix: 16-element column-major transformation matrix.
        x: X coordinate.
        y: Y coordinate.
        z: Z coordinate.

    Returns:
        The transformed ``(x', y', z')`` tuple.
    """
    # M is column-major: column c starts at index c*4
    tx = matrix[0] * x + matrix[4] * y + matrix[8] * z + matrix[12]
    ty = matrix[1] * x + matrix[5] * y + matrix[9] * z + matrix[13]
    tz = matrix[2] * x + matrix[6] * y + matrix[10] * z + matrix[14]
    return (tx, ty, tz)


def z_up_to_y_up(x: float, y: float, z: float) -> Tuple[float, float, float]:
    """Convert from SketchUp's Z-up to a Y-up coordinate system.

    The mapping is ``(x, y, z) → (x, z, -y)``.

    Args:
        x: X coordinate.
        y: Y coordinate (originally "depth" in SketchUp).
        z: Z coordinate (originally "up" in SketchUp).

    Returns:
        Re-oriented ``(x', y', z')`` tuple.
    """
    return (x, z, -y)


def inches_to_metres(x: float, y: float, z: float) -> Tuple[float, float, float]:
    """Convert a point from inches to metres.

    Args:
        x: X in inches.
        y: Y in inches.
        z: Z in inches.

    Returns:
        ``(x, y, z)`` in metres.
    """
    return (x * INCHES_TO_METRES, y * INCHES_TO_METRES, z * INCHES_TO_METRES)


def decompose_translation(matrix: List[float]) -> Tuple[float, float, float]:
    """Extract the translation component from a 4×4 column-major matrix.

    Args:
        matrix: 16-element column-major transformation matrix.

    Returns:
        ``(tx, ty, tz)`` translation vector.
    """
    return (matrix[12], matrix[13], matrix[14])


def is_identity(matrix: List[float], tol: float = 1e-9) -> bool:
    """Check whether a 4×4 matrix is (approximately) the identity.

    Args:
        matrix: 16-element column-major transformation matrix.
        tol: Absolute tolerance for floating-point comparison.

    Returns:
        ``True`` if every element matches the identity within *tol*.
    """
    for i in range(16):
        expected = 1.0 if (i % 5 == 0) else 0.0
        if abs(matrix[i] - expected) > tol:
            return False
    return True


def instance_matrix_to_4x4(matrix: Sequence[float]) -> List[float]:
    """Convert an :attr:`~openskp.model.Instance.matrix` to a 16-element column-major 4×4 matrix.

    SketchUp instances parsed by OpenSKP store a 13-element list: indices
    ``0..8`` are the 3×3 linear rotation/scale matrix in row-major order,
    ``9..11`` are the translation ``(tx, ty, tz)`` in inches, and index ``12``
    is a uniform scale multiplier ``s = 1/w`` applied to both the 3×3 block
    and translation (``s * (R p + t)``). Legacy 12-element lists omit ``s``
    (implicit ``1.0``), empty lists represent the identity, and 16-element
    lists are treated as already column-major 4×4 matrices.

    The returned 16-element list is directly compatible with
    :func:`transform_point`, :func:`multiply_matrices`,
    :func:`decompose_translation`, and :func:`is_identity`.

    Args:
        matrix: Instance matrix sequence (0, 12, 13, or 16 elements).

    Returns:
        A 16-element column-major 4×4 affine transformation matrix.

    Raises:
        ValueError: If *matrix* does not have length 0, 12, 13, or 16.
    """
    n = len(matrix)
    if n == 0:
        return list(IDENTITY_MATRIX)
    if n == 16:
        return [float(v) for v in matrix]
    if n not in (12, 13):
        raise ValueError(
            f"expected instance matrix of length 0, 12, 13, or 16; got {n}"
        )
    s = float(matrix[12]) if n == 13 else 1.0
    m0 = float(matrix[0]) * s
    m1 = float(matrix[1]) * s
    m2 = float(matrix[2]) * s
    m3 = float(matrix[3]) * s
    m4 = float(matrix[4]) * s
    m5 = float(matrix[5]) * s
    m6 = float(matrix[6]) * s
    m7 = float(matrix[7]) * s
    m8 = float(matrix[8]) * s
    tx = float(matrix[9]) * s
    ty = float(matrix[10]) * s
    tz = float(matrix[11]) * s
    return [
        m0, m3, m6, 0.0,
        m1, m4, m7, 0.0,
        m2, m5, m8, 0.0,
        tx, ty, tz, 1.0,
    ]


__all__ = [
    "INCHES_TO_METRES",
    "IDENTITY_MATRIX",
    "UV_VERTICAL_TOLERANCE",
    "multiply_matrices",
    "transform_point",
    "z_up_to_y_up",
    "inches_to_metres",
    "decompose_translation",
    "is_identity",
    "instance_matrix_to_4x4",
    "face_uv_basis",
    "compute_face_uv",
]
