# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
Unit tests for 3D geometry selection -> script line highlighting.
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import partscribe as sc


class TestSelectionHighlight(unittest.TestCase):
    """Test geometry-to-script provenance tracking and sub-element resolution."""

    def setUp(self):
        self.doc = sc.App.newDocument("UnitTest_SelectionHighlight")
        sc.clear_provenance_registry(self.doc.Name)

    def tearDown(self):
        sc.clear_provenance_registry(self.doc.Name)
        if sc.App is not None and self.doc is not None:
            try:
                sc.App.closeDocument(self.doc.Name)
            except Exception:
                pass

    def _exec_script(self, code: str):
        scope = {"__name__": "__main__", "App": sc.App}
        for attr in sc.__all__:
            scope[attr] = getattr(sc, attr)
        compiled = compile(code, sc.PARTSCRIBE_SCRIPT_FILENAME, "exec")
        exec(compiled, scope)
        return scope

    def test_csg_faces_and_edges_resolve_to_creating_lines(self):
        code = "\n".join([
            "from partscribe import *",                      # line 1
            "base = Box(60, 40, 10)",                        # line 2
            "boss = Cylinder(10, 20).at(30, 20, 10)",        # line 3
            "hole = Cylinder(4, 25).at(30, 20, 0)",          # line 4
            "part = (base + boss) - hole",                   # line 5
            'part.show("Mount", as_body=False)',             # line 6
        ])
        self._exec_script(code)
        obj = self.doc.getObject("Mount")
        self.assertIsNotNone(obj)

        # Whole object selection -> .show() line (6)
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Mount", "", doc=self.doc),
            6,
        )

        # Find specific faces by geometry
        box_face_idx = None
        boss_cyl_face_idx = None
        hole_cyl_face_idx = None

        for idx, face in enumerate(obj.Shape.Faces, 1):
            surf_name = type(face.Surface).__name__
            if surf_name == "Cylinder":
                if abs(face.Surface.Radius - 10.0) < 0.1:
                    boss_cyl_face_idx = f"Face{idx}"
                elif abs(face.Surface.Radius - 4.0) < 0.1:
                    hole_cyl_face_idx = f"Face{idx}"
            elif surf_name == "Plane" and face.CenterOfMass.x < 5.0:
                box_face_idx = f"Face{idx}"

        self.assertIsNotNone(box_face_idx)
        self.assertIsNotNone(boss_cyl_face_idx)
        self.assertIsNotNone(hole_cyl_face_idx)

        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Mount", box_face_idx, doc=self.doc),
            2,
        )
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Mount", boss_cyl_face_idx, doc=self.doc),
            3,
        )
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Mount", hole_cyl_face_idx, doc=self.doc),
            4,
        )

        # Edge on the box (e.g. along X=0, Y=0)
        box_edge_idx = None
        for idx, edge in enumerate(obj.Shape.Edges, 1):
            bb = edge.BoundBox
            if abs(bb.XMax) < 0.01 and abs(bb.YMax) < 0.01:
                box_edge_idx = f"Edge{idx}"
                break
        self.assertIsNotNone(box_edge_idx)
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Mount", box_edge_idx, doc=self.doc),
            2,
        )

    def test_fillet_face_resolves_to_fillet_line(self):
        code = "\n".join([
            "from partscribe import *",                      # line 1
            "b = Box(20, 20, 10)",                           # line 2
            "b = b.fillet(1.5)",                             # line 3
            'b.show("Filleted", as_body=False)',             # line 4
        ])
        self._exec_script(code)
        obj = self.doc.getObject("Filleted")
        self.assertIsNotNone(obj)

        flat_face = None
        fillet_face = None
        for idx, face in enumerate(obj.Shape.Faces, 1):
            surf_name = type(face.Surface).__name__
            if surf_name == "Plane" and flat_face is None:
                flat_face = f"Face{idx}"
            elif surf_name in ("Cylinder", "Toroid") and fillet_face is None:
                fillet_face = f"Face{idx}"

        self.assertIsNotNone(flat_face)
        self.assertIsNotNone(fillet_face)

        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Filleted", flat_face, doc=self.doc),
            2,
        )
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Filleted", fillet_face, doc=self.doc),
            3,
        )

    def test_code_editor_geometry_highlight_preserves_cursor(self):
        try:
            from gui.qt_compat import QApplication
            from gui.editor_dock import CodeEditor
        except Exception as e:
            self.skipTest(f"Qt GUI unavailable in headless test environment: {e}")

        app = QApplication.instance() or QApplication([])
        editor = CodeEditor()
        editor.setPlainText("line1\nline2\nline3\nline4\n")

        # Put cursor on line 1
        cursor = editor.textCursor()
        cursor.setPosition(0)
        editor.setTextCursor(cursor)

        editor.set_geometry_highlight_lines([3], scroll_to_first=False)
        # Current-line highlight + geometry highlight = 2 extra selections
        self.assertEqual(len(editor.extraSelections()), 2)
        # Cursor did not move from line 1 (block 0)
        self.assertEqual(editor.textCursor().blockNumber(), 0)

        # Clearing geometry highlight leaves only current-line highlight
        editor.set_geometry_highlight_lines([], scroll_to_first=False)
        self.assertEqual(len(editor.extraSelections()), 1)

    def test_multiline_transform_returns_all_controlling_lines(self):
        code = "\n".join([
            "from partscribe import *",        # 1
            "b = Box(10, 10, 10)",             # 2
            "b = b.at(20, 0, 0)",              # 3
            'b.show("MovedBox", as_body=False)',  # 4
        ])
        self._exec_script(code)
        lines = sc.core.resolve_selection_to_lines(self.doc.Name, "MovedBox", "Face1", doc=self.doc)
        self.assertEqual(lines, [2, 3])

    def test_out_of_order_statements_remap_provenance_to_original_lines(self):
        code = "\n".join([
            "from partscribe import *",              # 1
            "part = base - hole",                    # 2
            "base = Box(30, 30, 10)",                # 3
            "hole = Cylinder(4, 20).at(15, 15, 0)",  # 4
            'part.show("Reordered", as_body=False)', # 5
        ])
        reordered, line_map = sc.core.order_script_statements_with_line_map(code)
        self.assertTrue(line_map)
        self._exec_script(reordered)
        sc.core.remap_provenance_lines(self.doc.Name, line_map)
        obj = self.doc.getObject("Reordered")
        hole_face = None
        for idx, face in enumerate(obj.Shape.Faces, 1):
            if type(face.Surface).__name__ == "Cylinder":
                hole_face = f"Face{idx}"
                break
        self.assertIsNotNone(hole_face)
        # Must map back to original line 4 in the editor, not reordered line
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Reordered", hole_face, doc=self.doc),
            4,
        )

    def test_openscad_transpilation_maps_back_to_scad_lines(self):
        import partscribe.openscad as scad
        scad_code = "\n".join([
            "// OpenSCAD test",                      # 1
            "difference() {",                        # 2
            "    cube([30, 30, 10]);",               # 3
            "    translate([15, 15, 0])",            # 4
            "        cylinder(r=4, h=20);",          # 5
            "}",                                     # 6
        ])
        py_code, line_map = scad.transpile_openscad_with_line_map(scad_code, model_name="ScadPart")
        self._exec_script(py_code)
        sc.core.remap_provenance_lines(self.doc.Name, line_map)
        obj = self.doc.getObject("ScadPart")
        self.assertIsNotNone(obj)

        cyl_face = None
        for idx, face in enumerate(obj.Shape.Faces, 1):
            if type(face.Surface).__name__ == "Cylinder":
                cyl_face = f"Face{idx}"
                break
        self.assertIsNotNone(cyl_face)
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "ScadPart", cyl_face, doc=self.doc),
            5,
        )

    def test_decompiler_populates_provenance_without_running(self):
        box = self.doc.addObject("Part::Box", "DecompBox")
        box.Length = 25
        box.Width = 15
        box.Height = 10
        self.doc.recompute()

        script = sc.decompile(box, doc=self.doc)
        self.assertIn("Box(", script)
        # Provenance should already be populated for DecompBox without calling exec()
        ln = sc.resolve_selection_to_line(self.doc.Name, "DecompBox", "Face1", doc=self.doc)
        self.assertIsNotNone(ln)
        script_lines = script.splitlines()
        self.assertIn("Box(", script_lines[ln - 1])

    def test_code_editor_always_centers_highlighted_line(self):
        try:
            from gui.qt_compat import QApplication
            from gui.editor_dock import CodeEditor
        except Exception as e:
            self.skipTest(f"Qt GUI unavailable in headless test environment: {e}")

        app = QApplication.instance() or QApplication([])
        editor = CodeEditor()
        editor.resize(400, 160)
        editor.setPlainText("\n".join(f"line_{i} = {i}" for i in range(1, 101)))
        editor.show()
        app.processEvents()

        # Jump to line 50 even if we were scrolled elsewhere
        editor.set_geometry_highlight_lines([50], scroll_to_first=True)
        app.processEvents()

        block = editor.document().findBlockByNumber(49)
        rect = editor.blockBoundingGeometry(block).translated(editor.contentOffset())
        vp_center = editor.viewport().height() / 2.0
        block_center = rect.center().y()
        self.assertLess(abs(block_center - vp_center), rect.height() * 1.5)
        editor.close()

    def test_extract_parameter_spans_inline_and_variables(self):
        code = "\n".join([
            "from partscribe import *",                           # 1
            "r_hole = 4.5",                                       # 2
            "box = Box(length=60, width=40, height=10)",          # 3
            "hole = Cylinder(r_hole, 25).at(30, 20, 0)",          # 4
            "part = box - hole",                                  # 5
        ])
        lines = code.splitlines()

        # Box line (line 3) -> 60, 40, 10
        box_spans = sc.extract_parameter_spans(code, [3])
        box_texts = [lines[sl - 1][sc_:ec] for sl, sc_, el, ec in box_spans if sl == el]
        self.assertEqual(box_texts, ["60", "40", "10"])

        # Hole line (line 4) -> r_hole, 25, 30, 20, 0 AND r_hole definition value 4.5 on line 2
        hole_spans = sc.extract_parameter_spans(code, [4])
        hole_texts = [lines[sl - 1][sc_:ec] for sl, sc_, el, ec in hole_spans if sl == el]
        self.assertEqual(hole_texts, ["4.5", "r_hole", "25", "30", "20", "0"])

    def test_code_editor_parameter_span_highlighting(self):
        try:
            from gui.qt_compat import QApplication
            from gui.editor_dock import CodeEditor
        except Exception as e:
            self.skipTest(f"Qt GUI unavailable in headless test environment: {e}")

        app = QApplication.instance() or QApplication([])
        code = "r_hole = 4.5\nhole = Cylinder(r_hole, 25).at(30, 20, 0)\n"
        editor = CodeEditor()
        editor.setPlainText(code)

        spans = sc.extract_parameter_spans(code, [2])
        editor.set_geometry_highlight_lines([2], scroll_to_first=False, param_spans=spans)
        # 1 current-line + 1 geometry line + 6 parameter spans = 8 extra selections
        self.assertEqual(len(editor.extraSelections()), 8)

        editor.set_geometry_highlight_lines([], scroll_to_first=False)
        self.assertEqual(len(editor.extraSelections()), 1)

    def test_multiline_transform_returns_all_controlling_lines(self):
        code = "\n".join([
            "from partscribe import *",        # 1
            "b = Box(10, 10, 10)",             # 2
            "b = b.at(20, 0, 0)",              # 3
            'b.show("MovedBox", as_body=False)',  # 4
        ])
        self._exec_script(code)
        lines = sc.core.resolve_selection_to_lines(self.doc.Name, "MovedBox", "Face1", doc=self.doc)
        self.assertEqual(lines, [2, 3])

    def test_out_of_order_statements_remap_provenance_to_original_lines(self):
        code = "\n".join([
            "from partscribe import *",              # 1
            "part = base - hole",                    # 2
            "base = Box(30, 30, 10)",                # 3
            "hole = Cylinder(4, 20).at(15, 15, 0)",  # 4
            'part.show("Reordered", as_body=False)', # 5
        ])
        reordered, line_map = sc.core.order_script_statements_with_line_map(code)
        self.assertTrue(line_map)
        self._exec_script(reordered)
        sc.core.remap_provenance_lines(self.doc.Name, line_map)
        obj = self.doc.getObject("Reordered")
        hole_face = None
        for idx, face in enumerate(obj.Shape.Faces, 1):
            if type(face.Surface).__name__ == "Cylinder":
                hole_face = f"Face{idx}"
                break
        self.assertIsNotNone(hole_face)
        # Must map back to original line 4 in the editor, not reordered line
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "Reordered", hole_face, doc=self.doc),
            4,
        )

    def test_openscad_transpilation_maps_back_to_scad_lines(self):
        import partscribe.openscad as scad
        scad_code = "\n".join([
            "// OpenSCAD test",                      # 1
            "difference() {",                        # 2
            "    cube([30, 30, 10]);",               # 3
            "    translate([15, 15, 0])",            # 4
            "        cylinder(r=4, h=20);",          # 5
            "}",                                     # 6
        ])
        py_code, line_map = scad.transpile_openscad_with_line_map(scad_code, model_name="ScadPart")
        self._exec_script(py_code)
        sc.core.remap_provenance_lines(self.doc.Name, line_map)
        obj = self.doc.getObject("ScadPart")
        self.assertIsNotNone(obj)

        cyl_face = None
        for idx, face in enumerate(obj.Shape.Faces, 1):
            if type(face.Surface).__name__ == "Cylinder":
                cyl_face = f"Face{idx}"
                break
        self.assertIsNotNone(cyl_face)
        self.assertEqual(
            sc.resolve_selection_to_line(self.doc.Name, "ScadPart", cyl_face, doc=self.doc),
            5,
        )

    def test_decompiler_populates_provenance_without_running(self):
        box = self.doc.addObject("Part::Box", "DecompBox")
        box.Length = 25
        box.Width = 15
        box.Height = 10
        self.doc.recompute()

        script = sc.decompile(box, doc=self.doc)
        self.assertIn("Box(", script)
        # Provenance should already be populated for DecompBox without calling exec()
        ln = sc.resolve_selection_to_line(self.doc.Name, "DecompBox", "Face1", doc=self.doc)
        self.assertIsNotNone(ln)
        script_lines = script.splitlines()
        self.assertIn("Box(", script_lines[ln - 1])

    def test_code_editor_always_centers_highlighted_line(self):
        try:
            from gui.qt_compat import QApplication
            from gui.editor_dock import CodeEditor
        except Exception as e:
            self.skipTest(f"Qt GUI unavailable in headless test environment: {e}")

        app = QApplication.instance() or QApplication([])
        editor = CodeEditor()
        editor.resize(400, 160)
        editor.setPlainText("\n".join(f"line_{i} = {i}" for i in range(1, 101)))
        editor.show()
        app.processEvents()

        # Jump to line 50 even if we were scrolled elsewhere
        editor.set_geometry_highlight_lines([50], scroll_to_first=True)
        app.processEvents()

        block = editor.document().findBlockByNumber(49)
        rect = editor.blockBoundingGeometry(block).translated(editor.contentOffset())
        vp_center = editor.viewport().height() / 2.0
        block_center = rect.center().y()
        self.assertLess(abs(block_center - vp_center), rect.height() * 1.5)
        editor.close()


if __name__ == "__main__":
    unittest.main()
