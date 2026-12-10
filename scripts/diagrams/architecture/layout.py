"""Shared canvas of the architecture page: zones and the slots where a scene may place its nodes.

Every scene draws its own nodes (ids carry a scene prefix), but all scenes share these zones, so a
node is always drawn inside the boundary it really lives in. The backend has no VPC: the only
boundaries are the AWS account and Region of the environment. A zone is shown only while one of its
nodes is visible.
"""

from typing import Any

SIZE = [1400, 700]
NODE = [180, 56]

ZONES: list[dict[str, Any]] = [
    {"id": "out", "x": 10, "y": 10, "w": 166, "h": 680, "label": "Internet and GitHub"},
    {
        "id": "other",
        "x": 184,
        "y": 10,
        "w": 164,
        "h": 680,
        "label": "Other repositories",
        "inner": True,
    },
    {
        "id": "aws",
        "x": 356,
        "y": 10,
        "w": 1034,
        "h": 680,
        "label": "AWS account of the environment, Region us-east-2 (no VPC)",
        "icon": "region",
    },
]


def _slot(x: int, y: int, w: int) -> dict[str, int]:
    return {"x": x, "y": y, "w": w}


def OUT(y: int) -> dict[str, int]:  # noqa: N802 - slot helpers read like coordinates in the scene files
    """Left column: browser, owner, GitHub."""
    return _slot(16, y, 156)


def OTH(y: int) -> dict[str, int]:  # noqa: N802
    """Resources of other repositories (grey dashed zone)."""
    return _slot(190, y, 152)


def COL(c: int, y: int) -> dict[str, int]:  # noqa: N802
    """AWS zone, four columns 0 to 3 (left edges 370, 646, 922, 1198), 180 wide, 96 px corridors."""
    return _slot(370 + 276 * c, y, 180)


def X(c: int, side: str = "l") -> int:  # noqa: N802
    """x of the left (l), right (r) or centre (c) of a column, for edge waypoints."""
    left = 370 + 276 * c
    return {"l": left, "r": left + 180, "c": left + 90}[side]
