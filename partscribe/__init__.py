# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
PartScribe: Procedural Solid Modeling & Mesh Art Scripting Engine for FreeCAD.
"""

import math
import sys
try:
    import FreeCAD as App
    Vector = App.Vector
except ImportError:
    App = None
    Vector = None

from .core import (
    ShapeWrapper,
    show,
    set_partdesign_mode,
    convert_to_body,
    union,
    difference,
    intersection,
    import_step,
    import_brep,
    from_brep,
    order_script_statements,
    normalize_script,
    PARTSCRIBE_SCRIPT_FILENAME,
    clear_provenance_registry,
    resolve_selection_to_line,
    extract_parameter_spans
)
from .primitives import (
    Box, Cube, Cylinder, Sphere, Cone, Torus, Wedge, Pipe, Tube,
    Plane, Rectangle, Circle, Arc, Ellipse, Polygon, Spline, Slot, Text,
    Loft, Extrude, Revolve, Sweep, Helix, Spring, HelixSolid,
    box, cube, cylinder, sphere, cone, torus, wedge, pipe, tube,
    plane, rectangle, circle, arc, ellipse, polygon, spline, slot, text,
    loft, extrude, revolve, sweep, helix, spring, helix_solid
)
from .mesh_art import MeshArt
from .decompiler import decompile, ModelDecompiler, get_document_models
from .openscad import (
    is_openscad_code,
    transpile_openscad,
    run_openscad,
    find_openscad_executable
)


def clear_document(doc=None):
    """Delete all objects from the active document."""
    if App is None:
        return
    if doc is None:
        doc = App.ActiveDocument
    if doc is None:
        return
    names = [getattr(obj, "Name", None) for obj in doc.Objects]
    for name in names:
        if name and doc.getObject(name) is not None:
            try:
                doc.removeObject(name)
            except Exception:
                pass
    doc.recompute()


def active_document(name: str = "PartScribe_Project"):
    """Get or create the active FreeCAD document."""
    if App is None:
        return None
    doc = App.ActiveDocument
    if doc is None:
        doc = App.newDocument(name)
    return doc


__all__ = [
    "ShapeWrapper",
    "show",
    "set_partdesign_mode",
    "convert_to_body",
    "union", "difference", "intersection",
    "import_step", "import_brep", "from_brep", "order_script_statements", "normalize_script",
    "PARTSCRIBE_SCRIPT_FILENAME", "clear_provenance_registry", "resolve_selection_to_line",
    "extract_parameter_spans",
    "Box", "Cube", "Cylinder", "Sphere", "Cone", "Torus", "Wedge", "Pipe", "Tube",
    "Plane", "Rectangle", "Circle", "Arc", "Ellipse", "Polygon", "Spline", "Slot", "Text",
    "Loft", "Extrude", "Revolve", "Sweep", "Helix", "Spring", "HelixSolid",
    "box", "cube", "cylinder", "sphere", "cone", "torus", "wedge", "pipe", "tube",
    "plane", "rectangle", "circle", "arc", "ellipse", "polygon", "spline", "slot", "text",
    "loft", "extrude", "revolve", "sweep", "helix", "spring", "helix_solid",
    "MeshArt",
    "decompile", "ModelDecompiler", "get_document_models",
    "is_openscad_code", "transpile_openscad", "run_openscad", "find_openscad_executable",
    "clear_document",
    "active_document",
    "Vector",
    "math"
]

# Register package aliases so scripts using ScriptCAD, PartScribe, or BlendCAD imports all resolve cleanly
for _alias in ("scriptcad", "ScriptCAD", "PartScribe", "blendcad"):
    sys.modules.setdefault(_alias, sys.modules[__name__])
