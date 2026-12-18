# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
PartScribe Core Engine: Fluent ShapeWrapper with procedural ergonomics,
transform chaining, operator-overloaded CSG booleans, shelling, arrays,
and direct multi-format export/import for FreeCAD.
"""

import math
import os
import sys
from typing import Union, Tuple, List, Optional, Any, Callable, Dict

try:
    import FreeCAD as App
    import Part
    import Mesh
except ImportError:
    App = None
    Part = None
    Mesh = None

# Global flag to control automatic PartDesign Body generation
_DEFAULT_AS_BODY = True

PARTSCRIBE_SCRIPT_FILENAME = "<partscribe_script>"

# Maps (doc_name, obj_name) -> {"provenance": List[Tuple[Any, int]], "show_lineno": Optional[int]}
_PROVENANCE_REGISTRY: Dict[Tuple[str, str], Dict[str, Any]] = {}


def clear_provenance_registry(doc_name: Optional[str] = None) -> None:
    """Clear recorded geometry-to-script provenance entries."""
    if doc_name is None:
        _PROVENANCE_REGISTRY.clear()
        return
    stale = [k for k in _PROVENANCE_REGISTRY if k[0] == doc_name]
    for k in stale:
        _PROVENANCE_REGISTRY.pop(k, None)


def _capture_script_lineno() -> Optional[int]:
    """Return the innermost 1-based line number from <partscribe_script> on the call stack."""
    try:
        frame = sys._getframe(1)
    except Exception:
        return None
    while frame is not None:
        if frame.f_code.co_filename == PARTSCRIBE_SCRIPT_FILENAME:
            return frame.f_lineno
        frame = frame.f_back
    return None


def _normalize_lines(lines_or_int: Any) -> Tuple[int, ...]:
    """Normalize a line number or collection of line numbers into a deduplicated tuple."""
    if isinstance(lines_or_int, int):
        return (lines_or_int,) if lines_or_int > 0 else ()
    out: List[int] = []
    for ln in (lines_or_int or ()):
        if isinstance(ln, int) and ln > 0 and ln not in out:
            out.append(ln)
    return tuple(out)


def remap_provenance_lines(doc_name: Optional[str], line_map: Dict[int, int]) -> None:
    """Remap recorded provenance line numbers (e.g., after statement reordering or transpilation)."""
    if not line_map:
        return
    seen_entries: set[int] = set()
    for (d_name, _obj_name), entry in _PROVENANCE_REGISTRY.items():
        if doc_name is not None and d_name != doc_name:
            continue
        eid = id(entry)
        if eid in seen_entries:
            continue
        seen_entries.add(eid)
        show_ln = entry.get("show_lineno")
        if isinstance(show_ln, int) and show_ln in line_map:
            entry["show_lineno"] = line_map[show_ln]
        new_prov: List[Tuple[Any, Tuple[int, ...]]] = []
        for prov_shape, lines_val in entry.get("provenance") or []:
            norm = _normalize_lines(lines_val)
            mapped = _normalize_lines([line_map.get(ln, ln) for ln in norm])
            new_prov.append((prov_shape, mapped))
        entry["provenance"] = new_prov


def _transform_provenance(
    provenance: List[Tuple[Any, Any]],
    op: Callable[[Any], None],
    extra_lineno: Optional[int] = None,
) -> List[Tuple[Any, Tuple[int, ...]]]:
    """Return a copy of provenance entries with a spatial transform applied to each shape."""
    transformed: List[Tuple[Any, Tuple[int, ...]]] = []
    for prov_shape, lines_val in provenance:
        if prov_shape is None:
            continue
        lines_tuple = _normalize_lines(lines_val)
        if extra_lineno is not None and extra_lineno > 0 and extra_lineno not in lines_tuple:
            lines_tuple = lines_tuple + (extra_lineno,)
        try:
            copied = prov_shape.copy()
            op(copied)
            transformed.append((copied, lines_tuple))
        except Exception:
            transformed.append((prov_shape, lines_tuple))
    return transformed


def _sample_subshape_points(subshape: Any) -> List[Any]:
    """Sample representative 3D points on a Part.Vertex, Part.Edge, or Part.Face."""
    pts: List[Any] = []
    stype = getattr(subshape, "ShapeType", "")
    if stype == "Vertex":
        return [subshape.Point]
    if stype == "Edge":
        try:
            u0, u1 = subshape.ParameterRange
            pts.append(subshape.valueAt((u0 + u1) / 2.0))
        except Exception:
            pass
        for v in getattr(subshape, "Vertexes", [])[:2]:
            pts.append(v.Point)
        return pts
    if stype == "Face":
        try:
            u0, u1, v0, v1 = subshape.ParameterRange
            um, vm = (u0 + u1) / 2.0, (v0 + v1) / 2.0
            if not hasattr(subshape, "isPartOfDomain") or subshape.isPartOfDomain(um, vm):
                pts.append(subshape.valueAt(um, vm))
        except Exception:
            pass
        for e in getattr(subshape, "Edges", [])[:4]:
            try:
                u0, u1 = e.ParameterRange
                pts.append(e.valueAt((u0 + u1) / 2.0))
            except Exception:
                pass
        return pts
    if hasattr(subshape, "CenterOfMass"):
        return [subshape.CenterOfMass]
    return pts


def resolve_selection_to_lines(
    doc_name: str,
    obj_name: str,
    sub_name: str = "",
    pos: Optional[Tuple[float, float, float]] = None,
    doc: Any = None,
) -> List[int]:
    """
    Resolve a FreeCAD 3D selection (document, object, sub-element, optional 3D point)
    to all 1-based line numbers in the active PartScribe script that created/transformed it.
    """
    entry = _PROVENANCE_REGISTRY.get((doc_name, obj_name))
    target_doc = doc
    if target_doc is None and App is not None:
        try:
            target_doc = App.getDocument(doc_name)
        except Exception:
            target_doc = getattr(App, "ActiveDocument", None)

    if not entry and target_doc is not None:
        obj = target_doc.getObject(obj_name)
        if obj is not None:
            body = getattr(obj, "_Body", None)
            if body is None:
                for parent in getattr(obj, "InList", []):
                    if getattr(parent, "TypeId", "") == "PartDesign::Body":
                        body = parent
                        break
            if body is not None:
                entry = _PROVENANCE_REGISTRY.get((doc_name, getattr(body, "Name", "")))

    if not entry:
        return []

    show_lineno: Optional[int] = entry.get("show_lineno")
    provenance: List[Tuple[Any, Any]] = entry.get("provenance") or []

    if not sub_name:
        if show_lineno is not None:
            return [show_lineno]
        if provenance:
            return list(_normalize_lines(provenance[0][1]))
        return []

    if Part is None or App is None or not provenance:
        return [show_lineno] if show_lineno is not None else []

    obj = target_doc.getObject(obj_name) if target_doc is not None else None
    subshape = None
    elem_name = sub_name.split(".")[-1]
    if obj is not None and hasattr(obj, "Shape") and obj.Shape is not None:
        try:
            subshape = obj.Shape.getElement(elem_name)
        except Exception:
            subshape = None

    if subshape is None and pos is not None:
        try:
            subshape = Part.Vertex(App.Vector(float(pos[0]), float(pos[1]), float(pos[2])))
        except Exception:
            subshape = None

    if subshape is not None and obj is not None:
        try:
            gpl = None
            if hasattr(obj, "getGlobalPlacementOf"):
                parents = getattr(obj, "Parents", None)
                if parents:
                    root_obj, sub_path = parents[0]
                    gpl = obj.getGlobalPlacementOf(obj, root_obj, sub_path)
            elif hasattr(obj, "getGlobalPlacement"):
                gpl = obj.getGlobalPlacement()
            if gpl is not None:
                local_pl = getattr(obj, "Placement", None)
                parent_pl = gpl * local_pl.inverse() if local_pl is not None else gpl
                if not parent_pl.isIdentity():
                    subshape = subshape.transformed(parent_pl.toMatrix())
        except Exception:
            pass

    if subshape is None:
        return [show_lineno] if show_lineno is not None else []

    pts = _sample_subshape_points(subshape)
    if not pts:
        return [show_lineno] if show_lineno is not None else []

    vtxs = [Part.Vertex(p) for p in pts]
    try:
        sub_bb = subshape.BoundBox
    except Exception:
        sub_bb = None

    tol = 0.05
    best_d = float("inf")
    best_lines: List[int] = []

    for leaf_shape, lines_val in provenance:
        if leaf_shape is None:
            continue
        try:
            if leaf_shape.isNull():
                continue
        except Exception:
            pass

        if sub_bb is not None:
            try:
                lbb = leaf_shape.BoundBox
                if (
                    sub_bb.XMax < lbb.XMin - tol or sub_bb.XMin > lbb.XMax + tol
                    or sub_bb.YMax < lbb.YMin - tol or sub_bb.YMin > lbb.YMax + tol
                    or sub_bb.ZMax < lbb.ZMin - tol or sub_bb.ZMin > lbb.ZMax + tol
                ):
                    continue
            except Exception:
                pass

        targets = getattr(leaf_shape, "Faces", None) or getattr(leaf_shape, "Edges", None) or [leaf_shape]
        if not targets:
            continue

        try:
            max_d = max(min(v.distToShape(t)[0] for t in targets) for v in vtxs)
        except Exception:
            continue

        norm_lines = list(_normalize_lines(lines_val))
        if max_d <= 1e-2 and norm_lines:
            return norm_lines
        if max_d < best_d and norm_lines:
            best_d = max_d
            best_lines = norm_lines

    if best_lines and best_d < 0.5:
        return best_lines
    return [show_lineno] if show_lineno is not None else []


def resolve_selection_to_line(
    doc_name: str,
    obj_name: str,
    sub_name: str = "",
    pos: Optional[Tuple[float, float, float]] = None,
    doc: Any = None,
) -> Optional[int]:
    """
    Resolve a FreeCAD 3D selection to the primary 1-based line number in the active PartScribe script.
    """
    lines = resolve_selection_to_lines(doc_name, obj_name, sub_name=sub_name, pos=pos, doc=doc)
    return lines[0] if lines else None


def _byte_to_char_col(lines: List[str], lineno: int, byte_col: int) -> int:
    """Convert a 1-based line's UTF-8 byte column offset from Python ast to a character column."""
    if lineno < 1 or lineno > len(lines):
        return max(0, byte_col)
    raw = lines[lineno - 1].encode("utf-8")
    return len(raw[:max(0, byte_col)].decode("utf-8", errors="replace"))


def _is_simple_param_expr(node: Any) -> bool:
    """Return True if an AST expression represents a scalar/tuple/arithmetic parameter (not a CAD call)."""
    import ast
    if isinstance(node, (ast.Constant, ast.Name)):
        return True
    if isinstance(node, ast.UnaryOp):
        return _is_simple_param_expr(node.operand)
    if isinstance(node, ast.BinOp):
        return _is_simple_param_expr(node.left) and _is_simple_param_expr(node.right)
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(_is_simple_param_expr(e) for e in node.elts)
    return False


def extract_parameter_spans(code: str, target_lines: List[int]) -> List[Tuple[int, int, int, int]]:
    """
    Return deduplicated (start_line, start_col, end_line, end_col) spans (1-based lines,
    0-based character columns) for all call arguments on target_lines, plus any
    referenced simple parameter assignment values.
    """
    if not code or not target_lines:
        return []

    import ast
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []

    lines = code.splitlines()
    target_set = {ln for ln in target_lines if isinstance(ln, int) and ln > 0}
    if not target_set:
        return []

    param_defs: Dict[str, Any] = {}
    for stmt in getattr(tree, "body", []):
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            if _is_simple_param_expr(stmt.value):
                param_defs[stmt.targets[0].id] = stmt.value

    spans: set[Tuple[int, int, int, int]] = set()

    def _add_node_span(n: Any) -> None:
        sl = getattr(n, "lineno", None)
        sc = getattr(n, "col_offset", None)
        el = getattr(n, "end_lineno", None)
        ec = getattr(n, "end_col_offset", None)
        if sl is None or sc is None or el is None or ec is None:
            return
        spans.add((
            sl,
            _byte_to_char_col(lines, sl, sc),
            el,
            _byte_to_char_col(lines, el, ec),
        ))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        arg_nodes = list(node.args) + [kw.value for kw in node.keywords]
        for arg in arg_nodes:
            arg_line = getattr(arg, "lineno", None)
            if arg_line not in target_set:
                continue
            _add_node_span(arg)
            for sub in ast.walk(arg):
                if isinstance(sub, ast.Name) and sub.id in param_defs:
                    _add_node_span(param_defs[sub.id])

    return sorted(spans)


def set_partdesign_mode(enabled: bool = True):
    """Enable or disable automatic wrapping of solids into PartDesign Bodies."""
    global _DEFAULT_AS_BODY
    _DEFAULT_AS_BODY = enabled


def convert_to_body(obj_or_name=None, doc=None):
    """
    Convert an existing Part::Feature in the document to an active PartDesign::Body.
    If obj_or_name is omitted, converts the current FreeCAD selection or latest object.
    """
    if App is None:
        return None
    if doc is None:
        doc = App.ActiveDocument
    if doc is None:
        return None

    target_obj = None
    if obj_or_name is None:
        try:
            import FreeCADGui as Gui
            sel = Gui.Selection.getSelection()
            if sel:
                target_obj = sel[0]
        except Exception:
            pass

        if target_obj is None and doc.Objects:
            for o in reversed(doc.Objects):
                if getattr(o, "TypeId", "") == "Part::Feature":
                    target_obj = o
                    break
    elif isinstance(obj_or_name, str):
        target_obj = doc.getObject(obj_or_name)
    else:
        target_obj = obj_or_name

    if target_obj is None or not hasattr(target_obj, "Shape"):
        return None

    body_name = f"{target_obj.Name}_Body"
    body = doc.getObject(body_name) or doc.addObject("PartDesign::Body", body_name)
    body.BaseFeature = target_obj
    target_obj.Visibility = False
    doc.recompute()

    _activate_body_in_gui(body)
    return body


def _activate_body_in_gui(body):
    """Set the given PartDesign::Body as the active body in FreeCAD GUI."""
    try:
        import FreeCADGui as Gui
        if Gui.runMode() == "Cmd":
            return

        # 1. Direct C++ PartDesign activation
        try:
            import PartDesignGui
            if hasattr(PartDesignGui, "setActiveBody"):
                PartDesignGui.setActiveBody(body)
        except Exception:
            pass

        # 2. View 3D active object activation
        active_view = None
        if hasattr(Gui, "activeView") and callable(Gui.activeView):
            active_view = Gui.activeView()
        elif hasattr(Gui, "ActiveDocument") and Gui.ActiveDocument and hasattr(Gui.ActiveDocument, "ActiveView"):
            active_view = Gui.ActiveDocument.ActiveView

        if active_view and hasattr(active_view, "setActiveObject"):
            active_view.setActiveObject("pdbody", body)

        if hasattr(Gui, "Selection"):
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(body)
    except Exception:
        pass


class ShapeWrapper:
    """
    Wraps an OpenCASCADE Part.Shape to provide:
    - Operator overloading: `a - b` (Cut), `a + b` (Union), `a & b` (Intersection)
    - Fluent method chaining: `box.rotate_z(45).at(10, 0, 5).fillet(1.0).shell(2.0)`
    - Array modifiers: `.linear_array()`, `.polar_array()`
    - Export helpers: `.export_stl()`, `.export_step()`, `.export_obj()`
    - Blender-style quick display: `shape.show("MyObject")`
    """

    def __init__(self, shape: Any = None, _provenance: Optional[List[Tuple[Any, int]]] = None):
        if isinstance(shape, ShapeWrapper):
            self._shape = shape.shape.copy() if shape.shape is not None else None
        elif shape is not None:
            self._shape = shape
        else:
            if Part is not None:
                self._shape = Part.Shape()
            else:
                self._shape = None
        self._name = None
        self._color = None
        self._transparency = 0
        if _provenance is not None:
            self._provenance: List[Tuple[Any, Tuple[int, ...]]] = [
                (s, _normalize_lines(lns)) for s, lns in _provenance
            ]
        elif isinstance(shape, ShapeWrapper):
            self._provenance = list(getattr(shape, "_provenance", []))
        elif self._shape is not None:
            lineno = _capture_script_lineno()
            self._provenance = [(self._shape, (lineno,))] if lineno is not None else []
        else:
            self._provenance = []

    def _combine_provenance(self, other: Any) -> List[Tuple[Any, Tuple[int, ...]]]:
        prov = list(self._provenance)
        if isinstance(other, ShapeWrapper):
            prov.extend(other._provenance)
        return prov

    @property
    def shape(self):
        """The underlying FreeCAD Part.Shape."""
        return self._shape

    @property
    def volume(self) -> float:
        try:
            return self._shape.Volume if (self._shape and self._shape.isValid()) else 0.0
        except Exception:
            return 0.0

    @property
    def area(self) -> float:
        try:
            return self._shape.Area if (self._shape and self._shape.isValid()) else 0.0
        except Exception:
            return 0.0

    @property
    def bounding_box(self):
        try:
            return self._shape.BoundBox if self._shape else None
        except Exception:
            return None

    @property
    def center_of_mass(self):
        try:
            return self._shape.CenterOfMass if (self._shape and self._shape.isValid()) else None
        except Exception:
            return None

    @property
    def is_valid(self) -> bool:
        try:
            return self._shape.isValid() if self._shape else False
        except Exception:
            return False

    # --- CSG Operator Overloading (Blender Art Style) ---

    def __sub__(self, other: Union["ShapeWrapper", Any]) -> "ShapeWrapper":
        """Boolean Difference / Cut: `body - tool`"""
        if self._shape is None:
            return self
        other_shape = other.shape if isinstance(other, ShapeWrapper) else other
        if other_shape is None:
            return self
        cut_shape = self._shape.cut(other_shape)
        try:
            cut_shape = cut_shape.removeSplitter()
        except Exception:
            pass
        return ShapeWrapper(cut_shape, _provenance=self._combine_provenance(other))

    def __add__(self, other: Union["ShapeWrapper", Any]) -> "ShapeWrapper":
        """Boolean Union / Fuse: `body + tool`"""
        if self._shape is None:
            return other if isinstance(other, ShapeWrapper) else ShapeWrapper(other)
        other_shape = other.shape if isinstance(other, ShapeWrapper) else other
        if other_shape is None:
            return self
        fused = self._shape.fuse(other_shape)
        try:
            fused = fused.removeSplitter()
        except Exception:
            pass
        return ShapeWrapper(fused, _provenance=self._combine_provenance(other))

    def __and__(self, other: Union["ShapeWrapper", Any]) -> "ShapeWrapper":
        """Boolean Intersection / Common: `body & tool`"""
        if self._shape is None:
            return self
        other_shape = other.shape if isinstance(other, ShapeWrapper) else other
        if other_shape is None:
            return self
        return ShapeWrapper(self._shape.common(other_shape), _provenance=self._combine_provenance(other))

    def __isub__(self, other: Union["ShapeWrapper", Any]) -> "ShapeWrapper":
        """In-place Boolean Cut: `body -= tool`"""
        return self.__sub__(other)

    def __iadd__(self, other: Union["ShapeWrapper", Any]) -> "ShapeWrapper":
        """In-place Boolean Union: `body += tool`"""
        return self.__add__(other)

    def __iand__(self, other: Union["ShapeWrapper", Any]) -> "ShapeWrapper":
        """In-place Boolean Intersection: `body &= tool`"""
        return self.__and__(other)

    # --- Fluent Transforms & Placement ---

    def translate(self, x: Union[float, List[float], Tuple[float, ...], Any] = 0.0,
                  y: float = 0.0,
                  z: float = 0.0) -> "ShapeWrapper":
        """Translate the shape along X, Y, Z axes, or from a list/tuple/vector [x, y, z]."""
        if Part is None or App is None or self._shape is None:
            return self
        if isinstance(x, (list, tuple)):
            tx = float(x[0]) if len(x) > 0 else 0.0
            ty = float(x[1]) if len(x) > 1 else 0.0
            tz = float(x[2]) if len(x) > 2 else 0.0
        elif hasattr(x, "x") and hasattr(x, "y") and hasattr(x, "z"):
            tx, ty, tz = float(x.x), float(x.y), float(x.z)
        else:
            tx, ty, tz = float(x), float(y), float(z)

        vec = App.Vector(tx, ty, tz)
        copied = self._shape.copy()
        copied.translate(vec)
        prov = _transform_provenance(
            self._provenance, lambda s: s.translate(vec), extra_lineno=_capture_script_lineno()
        )
        return ShapeWrapper(copied, _provenance=prov)

    def at(self, x: Union[float, List[float], Tuple[float, ...], Any] = 0.0,
           y: float = 0.0,
           z: float = 0.0) -> "ShapeWrapper":
        """Alias for translate(). Moves shape to specified translation offset."""
        return self.translate(x, y, z)

    def rotate(self, axis: Union[Tuple[float, float, float], List[float], float, Any] = (0, 0, 1),
               angle: Optional[float] = None,
               center: Tuple[float, float, float] = (0, 0, 0)) -> "ShapeWrapper":
        """
        Rotate shape:
        - Euler rotation list/tuple: `rotate([rx, ry, rz])`
        - Single angle (around Z): `rotate(45)`
        - Axis-angle: `rotate(axis=(0, 0, 1), angle=45, center=(0, 0, 0))`
        """
        if Part is None or App is None or self._shape is None:
            return self

        # Case 1: Euler angles list/tuple: e.g. rotate([0, 15, 0])
        if isinstance(axis, (list, tuple)) and angle is None:
            rx = float(axis[0]) if len(axis) > 0 else 0.0
            ry = float(axis[1]) if len(axis) > 1 else 0.0
            rz = float(axis[2]) if len(axis) > 2 else 0.0
            res = self
            if abs(rx) > 1e-6: res = res.rotate_x(rx)
            if abs(ry) > 1e-6: res = res.rotate_y(ry)
            if abs(rz) > 1e-6: res = res.rotate_z(rz)
            return res

        # Case 2: Single numeric angle rotates around Z
        if isinstance(axis, (int, float)) and angle is None:
            return self.rotate_z(float(axis))

        # Case 3: Axis-angle rotation
        rot_ang = angle if angle is not None else 0.0
        base_pt = App.Vector(*center)
        rot_axis = App.Vector(*axis)
        copied = self._shape.copy()
        copied.rotate(base_pt, rot_axis, rot_ang)
        prov = _transform_provenance(
            self._provenance,
            lambda s: s.rotate(base_pt, rot_axis, rot_ang),
            extra_lineno=_capture_script_lineno(),
        )
        return ShapeWrapper(copied, _provenance=prov)

    def rotate_x(self, angle_deg: float) -> "ShapeWrapper":
        """Rotate around X axis by angle in degrees."""
        return self.rotate(axis=(1, 0, 0), angle=angle_deg)

    def rotate_y(self, angle_deg: float) -> "ShapeWrapper":
        """Rotate around Y axis by angle in degrees."""
        return self.rotate(axis=(0, 1, 0), angle=angle_deg)

    def rotate_z(self, angle_deg: float) -> "ShapeWrapper":
        """Rotate around Z axis by angle in degrees."""
        return self.rotate(axis=(0, 0, 1), angle=angle_deg)

    def scale(self, factor: float, center: Tuple[float, float, float] = (0, 0, 0)) -> "ShapeWrapper":
        """Uniformly scale the shape."""
        if Part is None or App is None or self._shape is None:
            return self
        copied = self._shape.copy()
        base_pt = App.Vector(*center)
        copied.scale(factor, base_pt)
        prov = _transform_provenance(
            self._provenance, lambda s: s.scale(factor, base_pt), extra_lineno=_capture_script_lineno()
        )
        return ShapeWrapper(copied, _provenance=prov)

    def mirror(self, plane: str = "XY") -> "ShapeWrapper":
        """Mirror shape across 'XY', 'XZ', or 'YZ' plane."""
        if Part is None or App is None or self._shape is None:
            return self
        copied = self._shape.copy()
        norm_map = {
            "XY": (0, 0, 1),
            "XZ": (0, 1, 0),
            "YZ": (1, 0, 0)
        }
        nx, ny, nz = norm_map.get(plane.upper(), (0, 0, 1))
        origin = App.Vector(0, 0, 0)
        normal = App.Vector(nx, ny, nz)
        copied.mirror(origin, normal)
        prov = _transform_provenance(
            self._provenance, lambda s: s.mirror(origin, normal), extra_lineno=_capture_script_lineno()
        )
        return ShapeWrapper(copied, _provenance=prov)

    def extrude(self, distance: float = 10.0,
                direction: Optional[Tuple[float, float, float]] = None) -> "ShapeWrapper":
        """Extrude a 2D wire or face into a 3D solid along a direction vector or face normal."""
        if Part is None or App is None or self._shape is None:
            return self
        shape = self._shape
        if hasattr(shape, "ShapeType") and shape.ShapeType == "Wire":
            try:
                shape = Part.Face(shape)
            except Exception:
                pass
        elif hasattr(shape, "Wires") and len(getattr(shape, "Faces", [])) == 0 and shape.Wires:
            try:
                shape = Part.Face(shape.Wires[0])
            except Exception:
                pass

        if direction is not None:
            dir_vec = App.Vector(*direction).normalize() * distance
        else:
            if hasattr(shape, "Faces") and shape.Faces:
                try:
                    norm = shape.Faces[0].normalAt(0, 0)
                    dir_vec = norm.normalize() * distance
                except Exception:
                    dir_vec = App.Vector(0, 0, 1) * distance
            else:
                dir_vec = App.Vector(0, 0, 1) * distance

        extruded = shape.extrude(dir_vec)
        prov = list(self._provenance)
        lineno = _capture_script_lineno()
        if lineno is not None:
            prov.append((extruded, lineno))
        return ShapeWrapper(extruded, _provenance=prov)

    def revolve(self, axis: Tuple[float, float, float] = (0, 0, 1),
                angle: float = 360.0,
                center: Tuple[float, float, float] = (0, 0, 0)) -> "ShapeWrapper":
        """Revolve a 2D wire or face around an axis into a 3D solid."""
        if Part is None or App is None or self._shape is None:
            return self
        base_pt = App.Vector(*center)
        dir_vec = App.Vector(*axis)
        revolved = self._shape.revolve(base_pt, dir_vec, angle)
        prov = list(self._provenance)
        lineno = _capture_script_lineno()
        if lineno is not None:
            prov.append((revolved, lineno))
        return ShapeWrapper(revolved, _provenance=prov)

    # --- CAD Engineering Operations ---

    def shell(self,
              thickness: float = 1.5,
              open_faces: Optional[Union[str, List[int], List[Any]]] = "top",
              tolerance: float = 1e-3) -> "ShapeWrapper":
        """
        Hollow out this solid with a uniform wall thickness.
        open_faces:
          - "top" / ">Z": leave the top face open (e.g. cup, enclosure, vase)
          - "bottom" / "<Z": leave bottom open
          - "front" / ">Y", "back" / "<Y", "right" / ">X", "left" / "<X"
          - None / "none": fully enclosed hollow interior
          - List of face index integers or Face objects.
        """
        if self._shape is None or not hasattr(self._shape, "Faces") or not self._shape.Faces:
            return self

        faces_to_open = []
        if isinstance(open_faces, str):
            code = open_faces.lower().strip()
            if code in ("top", ">z"):
                faces_to_open = [max(self._shape.Faces, key=lambda f: f.CenterOfMass.z)]
            elif code in ("bottom", "<z"):
                faces_to_open = [min(self._shape.Faces, key=lambda f: f.CenterOfMass.z)]
            elif code in ("front", ">y"):
                faces_to_open = [max(self._shape.Faces, key=lambda f: f.CenterOfMass.y)]
            elif code in ("back", "<y"):
                faces_to_open = [min(self._shape.Faces, key=lambda f: f.CenterOfMass.y)]
            elif code in ("right", ">x"):
                faces_to_open = [max(self._shape.Faces, key=lambda f: f.CenterOfMass.x)]
            elif code in ("left", "<x"):
                faces_to_open = [min(self._shape.Faces, key=lambda f: f.CenterOfMass.x)]
            elif code in ("none", "closed"):
                faces_to_open = []
        elif isinstance(open_faces, list):
            for item in open_faces:
                if isinstance(item, int) and 0 <= item < len(self._shape.Faces):
                    faces_to_open.append(self._shape.Faces[item])
                elif hasattr(item, "ShapeType") and item.ShapeType == "Face":
                    faces_to_open.append(item)

        try:
            # Negative thickness hollows inwards
            offset_val = -abs(thickness)
            shelled = self._shape.makeThickness(faces_to_open, offset_val, tolerance)
            prov = list(self._provenance)
            lineno = _capture_script_lineno()
            if lineno is not None:
                prov.append((shelled, lineno))
            return ShapeWrapper(shelled, _provenance=prov)
        except Exception as e:
            print(f"[PartScribe Warning] Shell operation failed: {e}")
            return self

    def hollow(self, thickness: float = 1.5, open_faces: Optional[Union[str, List[int]]] = "top") -> "ShapeWrapper":
        """Alias for shell(). Hollowing out solid bodies."""
        return self.shell(thickness=thickness, open_faces=open_faces)

    def fillet(self, radius: float, edge_indices: Optional[List[int]] = None) -> "ShapeWrapper":
        """
        Fillet / round edges.
        If edge_indices is None, rounds all edges.
        """
        if self._shape is None or not self._shape.Edges:
            return self

        if edge_indices is None:
            target_edges = self._shape.Edges
        else:
            target_edges = [self._shape.Edges[i] for i in edge_indices if i < len(self._shape.Edges)]

        try:
            res = self._shape.makeFillet(radius, target_edges)
            prov = list(self._provenance)
            lineno = _capture_script_lineno()
            if lineno is not None:
                prov.append((res, lineno))
            return ShapeWrapper(res, _provenance=prov)
        except Exception as e:
            print(f"[PartScribe Warning] Fillet failed: {e}")
            return self

    def chamfer(self, distance: float, edge_indices: Optional[List[int]] = None) -> "ShapeWrapper":
        """Chamfer / bevel edges."""
        if self._shape is None or not self._shape.Edges:
            return self

        if edge_indices is None:
            target_edges = self._shape.Edges
        else:
            target_edges = [self._shape.Edges[i] for i in edge_indices if i < len(self._shape.Edges)]

        try:
            res = self._shape.makeChamfer(distance, target_edges)
            prov = list(self._provenance)
            lineno = _capture_script_lineno()
            if lineno is not None:
                prov.append((res, lineno))
            return ShapeWrapper(res, _provenance=prov)
        except Exception as e:
            print(f"[PartScribe Warning] Chamfer failed: {e}")
            return self

    # --- Array & Pattern Helpers ---

    def linear_array(self,
                     count: int = 3,
                     step: Tuple[float, float, float] = (15.0, 0.0, 0.0),
                     union: bool = True) -> "ShapeWrapper":
        """
        Duplicate the shape linearly along a step vector.
        If union=True, fuses all copies into a single solid.
        """
        if count <= 1 or self._shape is None:
            return self

        copies = [self]
        dx, dy, dz = step
        for i in range(1, count):
            copies.append(self.translate(dx * i, dy * i, dz * i))

        if union:
            result = copies[0]
            for c in copies[1:]:
                result = result + c
            return result
        return copies

    def polar_array(self,
                    count: int = 6,
                    total_angle: float = 360.0,
                    axis: Tuple[float, float, float] = (0, 0, 1),
                    center: Tuple[float, float, float] = (0, 0, 0),
                    union: bool = True) -> "ShapeWrapper":
        """
        Duplicate the shape around an axis (radial pattern).
        If union=True, fuses all copies into a single solid.
        """
        if count <= 1 or self._shape is None:
            return self

        angle_step = float(total_angle) / count
        copies = [self]
        for i in range(1, count):
            copies.append(self.rotate(axis=axis, angle=angle_step * i, center=center))

        if union:
            result = copies[0]
            for c in copies[1:]:
                result = result + c
            return result
        return copies

    # --- Inspection & Feature Filtering ---

    def faces(self, selector: Optional[str] = None) -> List[Any]:
        """Return faces, optionally filtered by direction (e.g. '>Z', '<Z', '>X', '>Y')."""
        if not self._shape or not hasattr(self._shape, "Faces"):
            return []
        f_list = list(self._shape.Faces)
        if not selector:
            return f_list

        sel = selector.upper().strip()
        if sel in (">Z", "TOP"):
            return [max(f_list, key=lambda f: f.CenterOfMass.z)]
        elif sel in ("<Z", "BOTTOM"):
            return [min(f_list, key=lambda f: f.CenterOfMass.z)]
        elif sel in (">X", "RIGHT"):
            return [max(f_list, key=lambda f: f.CenterOfMass.x)]
        elif sel in ("<X", "LEFT"):
            return [min(f_list, key=lambda f: f.CenterOfMass.x)]
        elif sel in (">Y", "FRONT"):
            return [max(f_list, key=lambda f: f.CenterOfMass.y)]
        elif sel in ("<Y", "BACK"):
            return [min(f_list, key=lambda f: f.CenterOfMass.y)]
        return f_list

    def edges(self, selector: Optional[str] = None) -> List[Any]:
        """Return edges, optionally filtered by '|Z' (vertical) or 'CIRCULAR'."""
        if not self._shape or not hasattr(self._shape, "Edges"):
            return []
        e_list = list(self._shape.Edges)
        if not selector:
            return e_list

        sel = selector.upper().strip()
        if sel in ("|Z", "VERTICAL"):
            # Edges whose tangents are along Z
            results = []
            for e in e_list:
                try:
                    bb = e.BoundBox
                    if bb.XLength < 1e-3 and bb.YLength < 1e-3 and bb.ZLength > 1e-3:
                        results.append(e)
                except Exception:
                    pass
            return results
        elif sel in ("CIRCULAR", "CURVED"):
            return [e for e in e_list if hasattr(e, "Curve") and "Circle" in str(type(e.Curve))]
        return e_list

    # --- Direct Export Helpers ---

    def export_step(self, filepath: str) -> bool:
        """Export solid as an ISO standard STEP (.step / .stp) file."""
        if Part is None or self._shape is None:
            return False
        try:
            norm_path = os.path.abspath(filepath).replace("\\", "/")
            os.makedirs(os.path.dirname(norm_path), exist_ok=True)
            if hasattr(self._shape, "exportStep"):
                self._shape.exportStep(norm_path)
            else:
                Part.export([self._shape], norm_path)
            print(f"[PartScribe] Successfully exported STEP to: {norm_path}")
            return True
        except Exception as e:
            print(f"[PartScribe Error] STEP export failed: {e}")
            return False

    def export_stl(self, filepath: str, deflection: float = 0.05) -> bool:
        """Export solid as 3D printable STL file."""
        if self._shape is None:
            return False
        try:
            import Mesh
            os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
            pts, facets = self._shape.tessellate(deflection)
            m = Mesh.Mesh()
            for f in facets:
                p1, p2, p3 = pts[f[0]], pts[f[1]], pts[f[2]]
                m.addFacet(p1.x, p1.y, p1.z, p2.x, p2.y, p2.z, p3.x, p3.y, p3.z)
            m.write(filepath)
            print(f"[PartScribe] Successfully exported STL to: {filepath}")
            return True
        except Exception as e:
            print(f"[PartScribe Error] STL export failed: {e}")
            return False

    def export_obj(self, filepath: str, deflection: float = 0.05) -> bool:
        """Export solid as Wavefront OBJ file."""
        if self._shape is None:
            return False
        try:
            import Mesh
            os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
            pts, facets = self._shape.tessellate(deflection)
            m = Mesh.Mesh()
            for f in facets:
                p1, p2, p3 = pts[f[0]], pts[f[1]], pts[f[2]]
                m.addFacet(p1.x, p1.y, p1.z, p2.x, p2.y, p2.z, p3.x, p3.y, p3.z)
            m.write(filepath)
            print(f"[PartScribe] Successfully exported OBJ to: {filepath}")
            return True
        except Exception as e:
            print(f"[PartScribe Error] OBJ export failed: {e}")
            return False

    def export_brep(self, filepath: str) -> bool:
        """Export native OpenCASCADE BREP file."""
        if self._shape is None:
            return False
        try:
            os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
            self._shape.exportBrep(filepath)
            return True
        except Exception as e:
            print(f"[PartScribe Error] BREP export failed: {e}")
            return False

    def save_stl(self, filepath: str, deflection: float = 0.05) -> bool:
        """Alias for export_stl."""
        return self.export_stl(filepath, deflection=deflection)

    def save_step(self, filepath: str) -> bool:
        """Alias for export_step."""
        return self.export_step(filepath)

    def save_obj(self, filepath: str, deflection: float = 0.05) -> bool:
        """Alias for export_obj."""
        return self.export_obj(filepath, deflection=deflection)

    # --- Presentation & Display ---

    def color(self, r: float, g: float, b: float, a: float = 1.0) -> "ShapeWrapper":
        """Assign RGBA color tuple (values 0.0 to 1.0)."""
        self._color = (r, g, b)
        self._transparency = int((1.0 - a) * 100)
        return self

    def show(self, name: str = "Object",
             color: Optional[Tuple[float, float, float]] = None,
             transparency: Optional[int] = None,
             doc=None,
             as_body: bool = True):
        """
        Instantiate or update this shape in the active FreeCAD document.
        Defaults to generating an active PartDesign::Body so it can be edited
        directly in both Part Design and Part workbenches.
        """
        if App is None:
            print(f"[PartScribe] show({name}) called outside FreeCAD.")
            return None

        if doc is None:
            doc = App.ActiveDocument
            if doc is None:
                doc = App.newDocument("PartScribe_Model")

        # 1. PartDesign Body Mode (Default)
        if as_body or _DEFAULT_AS_BODY:
            body = doc.getObject(name)
            if body is not None and getattr(body, "TypeId", "") != "PartDesign::Body":
                body = doc.getObject(f"{name}_Body")

            # Check if there is an empty uninitialized Body in the document to adopt
            if body is None:
                for o in doc.Objects:
                    if getattr(o, "TypeId", "") == "PartDesign::Body":
                        if not getattr(o, "BaseFeature", None) and len(getattr(o, "Group", [])) == 0:
                            body = o
                            body.Label = name
                            break

            # Create clean new PartDesign Body
            if body is None:
                body = doc.addObject("PartDesign::Body", name)

            # Attach or update geometry
            saved_pl = App.Placement(self._shape.Placement) if hasattr(self._shape, "Placement") else None
            if body.BaseFeature and hasattr(body.BaseFeature, "Shape"):
                body.BaseFeature.Shape = self._shape
                try:
                    body.BaseFeature.Placement = App.Placement()
                except Exception:
                    pass
            else:
                geom_name = f"{body.Name}_Geometry"
                feat = doc.getObject(geom_name) or doc.addObject("Part::Feature", geom_name)
                feat.Shape = self._shape
                try:
                    feat.Placement = App.Placement()
                except Exception:
                    pass
                feat.Visibility = False
                body.BaseFeature = feat
            try:
                body.Placement = saved_pl if saved_pl is not None else App.Placement()
            except Exception:
                pass

            # Appearance
            try:
                import FreeCADGui as Gui
                if Gui.runMode() != "Cmd":
                    col = color or self._color
                    if col and hasattr(body, "ViewObject") and body.ViewObject:
                        body.ViewObject.ShapeColor = col
                    trans = transparency if transparency is not None else self._transparency
                    if trans and hasattr(body, "ViewObject") and body.ViewObject:
                        body.ViewObject.Transparency = trans
            except Exception:
                pass

            doc.recompute()
            _activate_body_in_gui(body)
            self._register_provenance(doc, body, getattr(body, "BaseFeature", None))
            return body

        # 2. Raw Part::Feature Mode (when as_body=False explicitly)
        existing = doc.getObject(name)
        if existing and hasattr(existing, "Shape"):
            obj = existing
        else:
            obj = doc.addObject("Part::Feature", name)

        saved_pl = App.Placement(self._shape.Placement) if hasattr(self._shape, "Placement") else None
        obj.Shape = self._shape
        try:
            if saved_pl is not None and not saved_pl.isIdentity():
                obj.Placement = saved_pl
        except Exception:
            pass

        try:
            import FreeCADGui as Gui
            if Gui.runMode() != "Cmd":
                view_obj = obj.ViewObject
                col = color or self._color
                if col:
                    view_obj.ShapeColor = col
                trans = transparency if transparency is not None else self._transparency
                if trans:
                    view_obj.Transparency = trans
        except Exception:
            pass

        doc.recompute()
        self._register_provenance(doc, obj)
        return obj

    def _register_provenance(self, doc: Any, obj: Any, extra_obj: Any = None) -> None:
        """Store shape-to-script provenance for the displayed FreeCAD object."""
        doc_name = getattr(doc, "Name", None)
        obj_name = getattr(obj, "Name", None)
        if not doc_name or not obj_name:
            return
        entry = {
            "provenance": list(self._provenance),
            "show_lineno": _capture_script_lineno(),
        }
        _PROVENANCE_REGISTRY[(doc_name, obj_name)] = entry
        if extra_obj is not None:
            extra_name = getattr(extra_obj, "Name", None)
            if extra_name:
                _PROVENANCE_REGISTRY[(doc_name, extra_name)] = entry

    def to_body(self, name: str = "PartScribe_Body", doc=None):
        """Directly instantiate this solid as an active PartDesign::Body container."""
        return self.show(name=name, doc=doc, as_body=True)

    def __repr__(self):
        vol = round(self.volume, 2)
        return f"<PartScribe ShapeWrapper(volume={vol})>"


# --- Functional CSG & Top-Level Utility Functions ---

def union(*shapes: Union[ShapeWrapper, Any]) -> ShapeWrapper:
    """Boolean fuse / union of multiple shapes."""
    if not shapes:
        return ShapeWrapper()
    res = shapes[0] if isinstance(shapes[0], ShapeWrapper) else ShapeWrapper(shapes[0])
    for s in shapes[1:]:
        res = res + s
    return res


def difference(base: Union[ShapeWrapper, Any], *tools: Union[ShapeWrapper, Any]) -> ShapeWrapper:
    """Boolean difference / cut: subtract all tools from base."""
    res = base if isinstance(base, ShapeWrapper) else ShapeWrapper(base)
    for t in tools:
        res = res - t
    return res


def intersection(*shapes: Union[ShapeWrapper, Any]) -> ShapeWrapper:
    """Boolean common / intersection across all given shapes."""
    if not shapes:
        return ShapeWrapper()
    res = shapes[0] if isinstance(shapes[0], ShapeWrapper) else ShapeWrapper(shapes[0])
    for s in shapes[1:]:
        res = res & s
    return res


def import_step(filepath: str) -> ShapeWrapper:
    """Import a STEP file from disk into a PartScribe ShapeWrapper."""
    if not os.path.exists(filepath):
        return ShapeWrapper()
    try:
        import Import
        norm_path = os.path.abspath(filepath).replace("\\", "/")
        if len(norm_path) > 1 and norm_path[1] == ":":
            norm_path = norm_path[0].upper() + norm_path[1:]
        if App:
            doc = App.newDocument("PartScribe_ImportTemp")
            Import.insert(norm_path, doc.Name)
            doc.recompute()
            shapes = [o.Shape.copy() for o in doc.Objects if hasattr(o, "Shape")]
            doc_name = doc.Name
            App.closeDocument(doc_name)
            if shapes:
                if len(shapes) == 1:
                    return ShapeWrapper(shapes[0])
                else:
                    return union(*[ShapeWrapper(s) for s in shapes])
        return ShapeWrapper()
    except Exception as e:
        print(f"[PartScribe Error] Could not import STEP file '{filepath}': {e}")
        return ShapeWrapper()


def import_brep(filepath: str) -> ShapeWrapper:
    """Import an OpenCASCADE BREP file from disk."""
    if Part is None or not os.path.exists(filepath):
        return ShapeWrapper()
    try:
        sh = Part.Shape()
        sh.read(filepath)
        return ShapeWrapper(sh)
    except Exception as e:
        print(f"[PartScribe Error] Could not import BREP file '{filepath}': {e}")
        return ShapeWrapper()


def from_brep(encoded_brep: str) -> ShapeWrapper:
    """Reconstruct an exact ShapeWrapper from a zlib-compressed base64 B-Rep string."""
    if Part is None or not encoded_brep:
        return ShapeWrapper()
    try:
        import base64
        import zlib
        raw = zlib.decompress(base64.b64decode(encoded_brep.encode("ascii"))).decode("utf-8")
        sh = Part.Shape()
        sh.importBrepFromString(raw)
        return ShapeWrapper(sh)
    except Exception as e:
        print(f"[PartScribe Error] Could not decode B-Rep geometry: {e}")
        return ShapeWrapper()


def order_script_statements_with_line_map(code: str) -> Tuple[str, Dict[int, int]]:
    """
    Topologically order top-level Python statements by variable dependencies
    and return (reordered_code, new_to_old_line_map).
    """
    import ast
    import heapq

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code, {}

    stmts = tree.body
    n = len(stmts)
    if n <= 1:
        return code, {}

    def _stmt_info(stmt):
        reads = set()
        writes = set()
        aug_targets = set()
        is_import = isinstance(stmt, (ast.Import, ast.ImportFrom))
        is_docstring = (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        )
        is_show = False
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            fn = stmt.value.func
            if (isinstance(fn, ast.Attribute) and fn.attr == "show") or (
                isinstance(fn, ast.Name) and fn.id == "show"
            ):
                is_show = True

        for node in ast.walk(stmt):
            if isinstance(node, ast.Name):
                if isinstance(node.ctx, ast.Load):
                    reads.add(node.id)
                elif isinstance(node.ctx, ast.Store):
                    writes.add(node.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                writes.add(node.name)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    writes.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                aug_targets.add(node.target.id)
                reads.add(node.target.id)
                writes.add(node.target.id)

        pure_defs = writes - reads - aug_targets
        mutates = (writes & reads) | aug_targets
        return {
            "reads": reads,
            "writes": writes,
            "pure_defs": pure_defs,
            "mutates": mutates,
            "is_import": is_import,
            "is_docstring": is_docstring,
            "is_show": is_show,
        }

    infos = [_stmt_info(s) for s in stmts]
    all_defined = set()
    for info in infos:
        all_defined.update(info["writes"])

    # Fast check: if nothing is used/mutated before its definition, keep verbatim
    seen_defs = set()
    out_of_order = False
    for info in infos:
        for r in info["reads"]:
            if r not in seen_defs and r in all_defined:
                out_of_order = True
                break
        if out_of_order:
            break
        seen_defs.update(info["writes"])
    if not out_of_order:
        return code, {}

    # Map each variable to its initial definition statement
    init_def: dict[str, int] = {}
    for idx, info in enumerate(infos):
        for v in info["pure_defs"]:
            if v not in init_def:
                init_def[v] = idx
    for idx, info in enumerate(infos):
        for v in info["writes"]:
            if v not in init_def:
                init_def[v] = idx

    adj: list[set[int]] = [set() for _ in range(n)]
    indeg = [0] * n

    def _add_edge(u: int, v: int):
        if u != v and v not in adj[u]:
            adj[u].add(v)
            indeg[v] += 1

    # Keep docstring & imports at the top
    header_idxs = [i for i, inf in enumerate(infos) if inf["is_import"] or (i == 0 and inf["is_docstring"])]
    for hi in header_idxs:
        for j in range(n):
            if j not in header_idxs:
                _add_edge(hi, j)

    # Track mutation chains per variable so mutations stay in relative order after init_def
    last_mut: dict[str, int] = {}
    for idx, info in enumerate(infos):
        for r in info["reads"]:
            if r in init_def and init_def[r] != idx:
                _add_edge(init_def[r], idx)
            # .show() or other reads should follow prior mutations of r when possible
            if info["is_show"] and r in last_mut:
                _add_edge(last_mut[r], idx)
        for m in info["mutates"]:
            if m in init_def and init_def[m] != idx:
                _add_edge(init_def[m], idx)
            if m in last_mut:
                _add_edge(last_mut[m], idx)
            last_mut[m] = idx

    # Non-show statements reading a variable that is mutated should follow its init_def;
    # show statements already follow last_mut.
    heap = [i for i in range(n) if indeg[i] == 0]
    heapq.heapify(heap)
    order: list[int] = []
    while heap:
        u = heapq.heappop(heap)
        order.append(u)
        for v in adj[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                heapq.heappush(heap, v)

    if len(order) != n or order == list(range(n)):
        return code, {}

    lines = code.splitlines()
    blocks: list[str] = []
    prev_end = 0
    stmt_blocks: list[str] = []
    stmt_start_lines: list[int] = []
    for stmt in stmts:
        start = stmt.lineno - 1
        end = getattr(stmt, "end_lineno", stmt.lineno)
        # Attach contiguous comment lines immediately above this statement
        c_start = start
        while c_start > prev_end and lines[c_start - 1].strip().startswith("#"):
            c_start -= 1
        stmt_blocks.append("\n".join(lines[c_start:end]))
        stmt_start_lines.append(c_start + 1)
        prev_end = end

    line_map: Dict[int, int] = {}
    new_line = 1
    for idx in order:
        blk = stmt_blocks[idx]
        old_start = stmt_start_lines[idx]
        blk_line_count = len(blk.splitlines()) if blk else 1
        for offset in range(blk_line_count):
            line_map[new_line + offset] = old_start + offset
        new_line += blk_line_count
        blocks.append(blk)

    return "\n".join(blocks) + ("\n" if code.endswith("\n") else ""), line_map


def order_script_statements(code: str) -> str:
    """
    Topologically order top-level Python statements by variable dependencies
    when a script defines or mutates parts out of order (e.g., `body -= hole`
    or `part = body - hole` written before `body = Box(...)`).
    Returns `code` verbatim if already ordered, on syntax errors, or on cycles.
    """
    reordered, _ = order_script_statements_with_line_map(code)
    return reordered


_CANONICAL_PRIMITIVE_NAMES: Dict[str, str] = {
    "box": "Box",
    "cube": "Cube",
    "cylinder": "Cylinder",
    "sphere": "Sphere",
    "cone": "Cone",
    "torus": "Torus",
    "wedge": "Wedge",
    "pipe": "Pipe",
    "tube": "Tube",
    "plane": "Plane",
    "rectangle": "Rectangle",
    "circle": "Circle",
    "arc": "Arc",
    "ellipse": "Ellipse",
    "polygon": "Polygon",
    "spline": "Spline",
    "slot": "Slot",
    "text": "Text",
    "loft": "Loft",
    "extrude": "Extrude",
    "revolve": "Revolve",
    "sweep": "Sweep",
    "helix": "Helix",
    "spring": "Spring",
    "helix_solid": "HelixSolid",
}

_CANONICAL_METHOD_NAMES: Dict[str, str] = {
    "translate": "at",
    "hollow": "shell",
}


def normalize_script(code: str) -> str:
    """
    Convert a PartScribe Python or OpenSCAD script into a clean, step-by-step
    list of instructions in canonical PartScribe Python while preserving semantics.
    """
    if not code or not code.strip():
        return code

    import ast

    # 1. Transpile OpenSCAD if detected
    try:
        from .openscad import is_openscad_code, transpile_openscad
        if is_openscad_code(code):
            code = transpile_openscad(code)
    except Exception:
        pass

    # 2. Order out-of-order statements first (preserving comments)
    code = order_script_statements(code)

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code

    def _is_false_const(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and node.value is False

    class _ScriptNormalizer(ast.NodeTransformer):
        def visit_Call(self, node: ast.Call) -> Any:
            self.generic_visit(node)
            has_star = any(isinstance(a, ast.Starred) for a in node.args) or any(
                kw.arg is None for kw in node.keywords
            )

            # Functional CSG -> operator CSG
            if isinstance(node.func, ast.Name) and not has_star and not node.keywords and len(node.args) >= 2:
                op_map = {
                    "union": ast.Add(),
                    "difference": ast.Sub(),
                    "intersection": ast.BitAnd(),
                }
                if node.func.id in op_map:
                    expr = node.args[0]
                    for arg in node.args[1:]:
                        expr = ast.BinOp(left=expr, op=type(op_map[node.func.id])(), right=arg)
                    return ast.fix_missing_locations(expr)

            # Lowercase primitive aliases -> PascalCase
            if isinstance(node.func, ast.Name) and node.func.id in _CANONICAL_PRIMITIVE_NAMES:
                node.func = ast.Name(id=_CANONICAL_PRIMITIVE_NAMES[node.func.id], ctx=ast.Load())

            # Method aliases (.translate -> .at, .hollow -> .shell)
            if isinstance(node.func, ast.Attribute) and node.func.attr in _CANONICAL_METHOD_NAMES:
                node.func.attr = _CANONICAL_METHOD_NAMES[node.func.attr]

            # Simplify verbose keyword arguments into clean positional instructions
            if not has_star and isinstance(node.func, ast.Name):
                fname = node.func.id
                kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                # Drop redundant center=False
                if "center" in kw_map and _is_false_const(kw_map["center"]):
                    node.keywords = [kw for kw in node.keywords if kw.arg != "center"]
                    kw_map.pop("center", None)

                if fname == "Box" and not node.args and {"length", "width", "height"}.issubset(kw_map):
                    node.args = [kw_map["length"], kw_map["width"], kw_map["height"]]
                    node.keywords = [kw for kw in node.keywords if kw.arg not in ("length", "width", "height")]
                elif fname == "Cube" and not node.args and "size" in kw_map:
                    node.args = [kw_map["size"]]
                    node.keywords = [kw for kw in node.keywords if kw.arg != "size"]
                elif fname == "Cylinder" and not node.args:
                    r_node = kw_map.get("r") or kw_map.get("radius")
                    h_node = kw_map.get("h") or kw_map.get("height")
                    if r_node is not None and h_node is not None:
                        node.args = [r_node, h_node]
                        node.keywords = [
                            kw for kw in node.keywords if kw.arg not in ("r", "radius", "h", "height")
                        ]
                elif fname == "Sphere" and not node.args:
                    r_node = kw_map.get("r") or kw_map.get("radius")
                    if r_node is not None:
                        node.args = [r_node]
                        node.keywords = [kw for kw in node.keywords if kw.arg not in ("r", "radius")]
                elif fname == "Cone" and not node.args:
                    r1_node = kw_map.get("r1") or kw_map.get("radius1")
                    r2_node = kw_map.get("r2") or kw_map.get("radius2")
                    h_node = kw_map.get("h") or kw_map.get("height")
                    if r1_node is not None and r2_node is not None and h_node is not None:
                        node.args = [r1_node, r2_node, h_node]
                        node.keywords = [
                            kw for kw in node.keywords
                            if kw.arg not in ("r1", "radius1", "r2", "radius2", "h", "height")
                        ]
                elif fname == "Torus" and not node.args and {"radius1", "radius2"}.issubset(kw_map):
                    node.args = [kw_map["radius1"], kw_map["radius2"]]
                    node.keywords = [kw for kw in node.keywords if kw.arg not in ("radius1", "radius2")]
            elif not has_star and isinstance(node.func, ast.Attribute) and node.func.attr == "shell":
                kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                if not node.args and "thickness" in kw_map:
                    node.args = [kw_map["thickness"]]
                    node.keywords = [kw for kw in node.keywords if kw.arg != "thickness"]

            return node

    # Collect all existing names to avoid collisions when creating step variables
    used_names: set[str] = {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name)
    }
    step_counter = [0]

    def _next_step_var(prefix: str = "part") -> str:
        while True:
            step_counter[0] += 1
            cand = f"{prefix}_{step_counter[0]}"
            if cand not in used_names:
                used_names.add(cand)
                return cand

    _TRANSFORM_METHODS = frozenset({"at", "translate", "rotate", "rotate_x", "rotate_y", "rotate_z", "scale", "mirror"})
    _PRIM_NAMES = set(_CANONICAL_PRIMITIVE_NAMES.values())

    def _is_primitive_or_placed_primitive(node: ast.AST) -> bool:
        cur = node
        while isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute) and cur.func.attr in _TRANSFORM_METHODS:
            cur = cur.func.value
        return isinstance(cur, ast.Call) and isinstance(cur.func, ast.Name) and cur.func.id in _PRIM_NAMES

    def _flatten_to_steps(expr: ast.AST, target_var: Optional[str], emitted: List[str]) -> str:
        """Flatten nested CSG / modifier chains into sequential instruction lines."""
        # Simple name
        if isinstance(expr, ast.Name):
            if target_var and target_var != expr.id:
                emitted.append(f"{target_var} = {expr.id}")
                return target_var
            return expr.id

        # Primitive or primitive with placement (e.g., Cylinder(4, 20).at(15, 15, 0))
        if _is_primitive_or_placed_primitive(expr):
            v = target_var or _next_step_var("part")
            emitted.append(f"{v} = {ast.unparse(expr)}")
            return v

        # Binary CSG operation: a + b, a - b, a & b
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Add, ast.Sub, ast.BitAnd)):
            op_str = {ast.Add: "+", ast.Sub: "-", ast.BitAnd: "&"}[type(expr.op)]
            left_var = (
                expr.left.id
                if isinstance(expr.left, ast.Name)
                else _flatten_to_steps(expr.left, None, emitted)
            )
            right_var = (
                expr.right.id
                if isinstance(expr.right, ast.Name)
                else _flatten_to_steps(expr.right, None, emitted)
            )
            v = target_var or _next_step_var("result")
            emitted.append(f"{v} = {left_var} {op_str} {right_var}")
            return v

        # Chained method call on a non-primitive or multi-step modifier (e.g. .shell(), .fillet(), .show())
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
            receiver = expr.func.value
            method = expr.func.attr
            # Only split if receiver is itself a Call or BinOp (avoid splitting simple `var.show(...)` into two lines)
            if isinstance(receiver, (ast.Call, ast.BinOp)):
                base_var = _flatten_to_steps(receiver, target_var if method != "show" else None, emitted)
                args_parts = [ast.unparse(a) for a in expr.args] + [
                    f"{kw.arg}={ast.unparse(kw.value)}" if kw.arg else f"**{ast.unparse(kw.value)}"
                    for kw in expr.keywords
                ]
                call_str = f"{base_var}.{method}({', '.join(args_parts)})"
                if method == "show":
                    emitted.append(call_str)
                    return base_var
                v = target_var or base_var
                emitted.append(f"{v} = {call_str}")
                return v

        # Fallback: assign expression to target_var or a fresh step variable
        v = target_var or _next_step_var("result")
        emitted.append(f"{v} = {ast.unparse(expr)}")
        return v

    lines = code.splitlines()
    out_blocks: List[str] = []
    prev_end = 0
    has_partscribe_import = False

    for stmt in tree.body:
        start = stmt.lineno - 1
        end = getattr(stmt, "end_lineno", stmt.lineno)
        c_start = start
        while c_start > prev_end and lines[c_start - 1].strip().startswith("#"):
            c_start -= 1
        leading_comments = "\n".join(lines[c_start:start])
        orig_stmt_src = "\n".join(lines[start:end])

        if isinstance(stmt, ast.ImportFrom) and stmt.module in ("partscribe", "scriptcad", "blendcad"):
            if any(a.name == "*" for a in stmt.names):
                has_partscribe_import = True
                new_stmt_src = "from partscribe import *"
            else:
                stmt.module = "partscribe"
                new_stmt_src = ast.unparse(stmt)
        else:
            orig_unparsed = ast.unparse(stmt)
            norm_stmt = _ScriptNormalizer().visit(stmt)
            ast.fix_missing_locations(norm_stmt)

            # Flatten top-level CAD assignments & chained .show() expressions into step-by-step instructions
            step_lines: List[str] = []
            if (
                isinstance(norm_stmt, ast.Assign)
                and len(norm_stmt.targets) == 1
                and isinstance(norm_stmt.targets[0], ast.Name)
                and isinstance(norm_stmt.value, (ast.BinOp, ast.Call))
            ):
                _flatten_to_steps(norm_stmt.value, norm_stmt.targets[0].id, step_lines)
                new_stmt_src = "\n".join(step_lines)
            elif (
                isinstance(norm_stmt, ast.Expr)
                and isinstance(norm_stmt.value, ast.Call)
                and isinstance(norm_stmt.value.func, ast.Attribute)
                and norm_stmt.value.func.attr == "show"
                and isinstance(norm_stmt.value.func.value, (ast.Call, ast.BinOp))
            ):
                _flatten_to_steps(norm_stmt.value, None, step_lines)
                new_stmt_src = "\n".join(step_lines)
            else:
                norm_unparsed = ast.unparse(norm_stmt)
                new_stmt_src = norm_unparsed if norm_unparsed != orig_unparsed else orig_stmt_src

        block = f"{leading_comments}\n{new_stmt_src}" if leading_comments else new_stmt_src
        out_blocks.append(block)
        prev_end = end

    if prev_end < len(lines):
        trailing = "\n".join(lines[prev_end:]).strip()
        if trailing:
            out_blocks.append(trailing)

    if not has_partscribe_import:
        insert_idx = 0
        if tree.body and isinstance(tree.body[0], ast.Expr) and isinstance(tree.body[0].value, ast.Constant) and isinstance(tree.body[0].value.value, str):
            insert_idx = 1
        out_blocks.insert(insert_idx, "from partscribe import *")

    normalized = "\n".join(out_blocks)
    if code.endswith("\n") and not normalized.endswith("\n"):
        normalized += "\n"

    try:
        ast.parse(normalized)
    except SyntaxError:
        return code

    return order_script_statements(normalized)


def show(shape_or_obj: Any,
         name: str = "Object",
         color: Optional[Tuple[float, float, float]] = None,
         transparency: Optional[int] = None,
         doc=None,
         as_body: bool = True):
    """
    Top-level helper function to display any solid or shape in FreeCAD:
    `show(model, "MyPart")` or `model.show("MyPart")`.
    """
    if isinstance(shape_or_obj, ShapeWrapper):
        return shape_or_obj.show(name=name, color=color, transparency=transparency, doc=doc, as_body=as_body)
    elif hasattr(shape_or_obj, "shape"):
        return ShapeWrapper(shape_or_obj.shape).show(name=name, color=color, transparency=transparency, doc=doc, as_body=as_body)
    elif hasattr(shape_or_obj, "Shape"):
        return ShapeWrapper(shape_or_obj.Shape).show(name=name, color=color, transparency=transparency, doc=doc, as_body=as_body)
    return None
