"""OpenSKP — Open-source SketchUp binary file parser.

This is the public entry point for the ``openskp`` package.  Import
:class:`SkpFile` to open and parse ``.skp`` files, and :class:`SkpModel`
to work with the resulting data.

Example::

    from openskp import SkpFile

    skp = SkpFile.open("building.skp")
    model = skp.parse()

    for layer in model.layers:
        print(layer.name)
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version as _version

from . import dataset
from .codegen import to_python_code
from .create import ComponentDefinitionBuilder, DocumentOptions, SkpBuilder, SkpWriteError, create
from .create_vff import VffBuilder, VffComponentDefinitionBuilder, create_vff
from .dataset import DatasetBuildSummary, DatasetFailedFile, DatasetPartialFile
from .diff import (
    Bounds,
    DefinitionChange,
    DefinitionSummary,
    DiffReport,
    InstanceChange,
    InstanceSummary,
    MaterialChange,
    MaterialSummary,
    TagChange,
    TagSummary,
    diff,
)
from .edit import open_existing
from .errors import SkpParseError
from .evaluate import (
    ComponentReuseSummary,
    EvaluationReport,
    ModelMetrics,
    ReferenceComparison,
    evaluate_model,
)
from .face_graph import FaceEdge, FaceGraph, FaceNode, build_face_graph
from .health import (
    AttributeDictionarySizeItem,
    BadCrcEntry,
    BrokenReference,
    DamageReport,
    DefinitionHealth,
    DefinitionSizeItem,
    DuplicateMaterialGroup,
    HealthSource,
    MaterialHealthItem,
    ModelHealthReport,
    SizeBreakdown,
    TagHealthItem,
    TextureSizeItem,
    WrongSizeWord,
    health_report,
)
from .instanced_scene import (
    InstancedCurveResource,
    InstancedMeshResource,
    InstancedNode,
    InstancedScene,
    LocalCurve,
    LocalPrimitive,
    SceneBounds,
)
from .model import ArcCurve, Page, SkpFile, SkpModel, Style, StyleItem, ViewCamera, loose_edge_runs
from .point_cloud import LabelledPointCloud, sample_point_cloud
from .provenance import (
    DerivedPathSummary,
    ProvenanceItem,
    ProvenanceReport,
    ProvenanceSource,
    provenance_report,
)
from .purge import PurgeCheck, PurgeResult, purge, purge_check
from .quantities import (
    GROUP_BY_CHOICES,
    QuantitiesReport,
    QuantityRow,
    SkippedNonSolid,
    quantities,
)
from .repair import RepairResult, repair
from .scene import Scene, InstanceNode, MeshMetadata, GlbPrimitive, SceneTexture
from .scrub import (
    ALL_SCRUB_CATEGORIES,
    DEFAULT_SCRUB_CATEGORIES,
    OPTIONAL_SCRUB_CATEGORIES,
    ArchiveEntryDiff,
    ScrubActionItem,
    ScrubResult,
    scrub,
)
from .transforms import (
    compute_face_uv,
    face_uv_basis,
    instance_matrix_to_4x4,
)

logging.getLogger("openskp").addHandler(logging.NullHandler())

try:
    __version__: str = _version("openskp")
except PackageNotFoundError:
    __version__ = "0.0.0+unknown"
__all__: list[str] = [
    "SkpFile",
    "SkpModel",
    "Style",
    "StyleItem",
    "Page",
    "ViewCamera",
    "ArcCurve",
    "Scene",
    "InstanceNode",
    "MeshMetadata",
    "GlbPrimitive",
    "SceneTexture",
    "InstancedScene",
    "InstancedNode",
    "InstancedMeshResource",
    "InstancedCurveResource",
    "LocalPrimitive",
    "LocalCurve",
    "SceneBounds",
    "SkpParseError",
    "create",
    "create_vff",
    "DocumentOptions",
    "SkpBuilder",
    "VffBuilder",
    "VffComponentDefinitionBuilder",
    "ComponentDefinitionBuilder",
    "SkpWriteError",
    "open_existing",
    "to_python_code",
    "loose_edge_runs",
    "provenance_report",
    "ProvenanceReport",
    "ProvenanceItem",
    "ProvenanceSource",
    "DerivedPathSummary",
    "purge",
    "PurgeResult",
    "purge_check",
    "PurgeCheck",
    "quantities",
    "QuantitiesReport",
    "QuantityRow",
    "SkippedNonSolid",
    "GROUP_BY_CHOICES",
    "repair",
    "RepairResult",
    "scrub",
    "ScrubResult",
    "ScrubActionItem",
    "ArchiveEntryDiff",
    "DEFAULT_SCRUB_CATEGORIES",
    "OPTIONAL_SCRUB_CATEGORIES",
    "ALL_SCRUB_CATEGORIES",
    "dataset",
    "DatasetBuildSummary",
    "DatasetPartialFile",
    "DatasetFailedFile",
    "diff",
    "DiffReport",
    "Bounds",
    "DefinitionSummary",
    "DefinitionChange",
    "InstanceSummary",
    "InstanceChange",
    "MaterialSummary",
    "MaterialChange",
    "TagSummary",
    "TagChange",
    "build_face_graph",
    "FaceGraph",
    "FaceNode",
    "FaceEdge",
    "sample_point_cloud",
    "LabelledPointCloud",
    "evaluate_model",
    "EvaluationReport",
    "ModelMetrics",
    "ComponentReuseSummary",
    "ReferenceComparison",
    "health_report",
    "ModelHealthReport",
    "DefinitionHealth",
    "DuplicateMaterialGroup",
    "MaterialHealthItem",
    "TagHealthItem",
    "HealthSource",
    "DefinitionSizeItem",
    "TextureSizeItem",
    "AttributeDictionarySizeItem",
    "SizeBreakdown",
    "BadCrcEntry",
    "WrongSizeWord",
    "DamageReport",
    "BrokenReference",
    "face_uv_basis",
    "compute_face_uv",
    "instance_matrix_to_4x4",
    "__version__",
]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point, delegated to :func:`openskp.cli.main`."""
    from .cli import main as _cli_main

    return _cli_main(argv)
