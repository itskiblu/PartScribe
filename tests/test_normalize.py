# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
Unit tests for PartScribe canonical script normalization.
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import partscribe as sc


class TestScriptNormalization(unittest.TestCase):
    """Test converting mixed-style PartScribe & OpenSCAD scripts into canonical format."""

    def _exec_and_measure(self, code: str, doc_name: str, obj_name: str):
        doc = sc.App.newDocument(doc_name)
        try:
            scope = {"__name__": "__main__", "App": sc.App}
            for attr in sc.__all__:
                scope[attr] = getattr(sc, attr)
            ordered = sc.order_script_statements(code)
            exec(compile(ordered, sc.PARTSCRIBE_SCRIPT_FILENAME, "exec"), scope)
            doc.recompute()
            obj = doc.getObject(obj_name)
            self.assertIsNotNone(obj)
            bb = obj.Shape.BoundBox
            return (
                round(obj.Shape.Volume, 3),
                round(obj.Shape.Area, 3),
                (round(bb.XLength, 3), round(bb.YLength, 3), round(bb.ZLength, 3)),
            )
        finally:
            sc.App.closeDocument(doc.Name)

    def test_normalizes_aliases_functional_csg_and_order_with_identical_geometry(self):
        messy = "\n".join([
            "from scriptcad import *",
            "# Cut bore and holes",
            "result = difference(body, cylinder(8, 25, center=True)) - hole1",
            "hole1 = cylinder(2.5, 20, center=True).translate(-14, -14, 0)",
            "body = box(40, 40, 15, center=True)",
            'result.hollow(1.5).show("Mount")',
        ])

        normalized = sc.normalize_script(messy)

        # Canonical instruction-style syntax checks (concise steps, no property bloat)
        self.assertIn("from partscribe import *", normalized)
        self.assertNotIn("scriptcad", normalized)
        self.assertIn("Box(40, 40, 15, center=True)", normalized)
        self.assertIn("Cylinder(8, 25, center=True)", normalized)
        self.assertIn("Cylinder(2.5, 20, center=True).at(-14, -14, 0)", normalized)
        self.assertIn(".shell(1.5)", normalized)
        self.assertTrue('.show("Mount")' in normalized or ".show('Mount')" in normalized)
        self.assertNotIn("length=", normalized)
        self.assertNotIn("thickness=", normalized)
        self.assertNotIn("difference(", normalized)
        self.assertNotIn(".translate(", normalized)
        self.assertNotIn(".hollow(", normalized)
        # Comments preserved
        self.assertIn("# Cut bore and holes", normalized)

        # Geometry equivalence check
        orig_metrics = self._exec_and_measure(messy, "NormOrig", "Mount")
        norm_metrics = self._exec_and_measure(normalized, "NormClean", "Mount")
        self.assertEqual(orig_metrics, norm_metrics)

    def test_normalizes_openscad_to_canonical_python(self):
        scad_code = "\n".join([
            "difference() {",
            "    cube([30, 30, 10]);",
            "    translate([15, 15, 0])",
            "        cylinder(r=4, h=20);",
            "}",
        ])
        normalized = sc.normalize_script(scad_code)
        self.assertIn("from partscribe import *", normalized)
        self.assertIn("Box(", normalized)
        self.assertIn("Cylinder(", normalized)
        self.assertIn(".at(", normalized)
        self.assertIn(".show(", normalized)

        # Verify executable and produces expected volume (30*30*10 - pi*4^2*10)
        vol, _area, dims = self._exec_and_measure(normalized, "NormScad", "OpenSCAD_Model")
        self.assertAlmostEqual(vol, 9000.0 - 3.14159265 * 16.0 * 10.0, delta=5.0)
        self.assertEqual(dims, (30.0, 30.0, 10.0))

    def test_preserves_loops_and_parametric_variables(self):
        code = "\n".join([
            "from partscribe import *",
            "r_hole = 3.0",
            "plate = box(50, 50, 8, center=True)",
            "for x in [-15, 15]:",
            "    plate -= cylinder(r_hole, 12, center=True).translate(x, 0, 0)",
            'plate.show("Looped")',
        ])
        normalized = sc.normalize_script(code)
        self.assertIn("for x in [-15, 15]:", normalized)
        self.assertIn("r_hole = 3.0", normalized)
        self.assertIn("Box(50, 50, 8, center=True)", normalized)
        self.assertIn("Cylinder(r_hole, 12, center=True).at(x, 0, 0)", normalized)

        orig_metrics = self._exec_and_measure(code, "LoopOrig", "Looped")
        norm_metrics = self._exec_and_measure(normalized, "LoopNorm", "Looped")
        self.assertEqual(orig_metrics, norm_metrics)

    def test_flattens_nested_inline_chain_into_step_by_step_instructions(self):
        nested = 'difference(box(40, 40, 15, center=True), cylinder(8, 25, center=True)).hollow(1.5).fillet(1.0).show("Mount")\n'
        normalized = sc.normalize_script(nested)
        lines = [ln for ln in normalized.splitlines() if ln.strip()]
        # Each step should be on its own clear line
        self.assertGreaterEqual(len(lines), 6)
        self.assertIn("Box(40, 40, 15, center=True)", normalized)
        self.assertIn("Cylinder(8, 25, center=True)", normalized)
        self.assertIn(".shell(1.5)", normalized)
        self.assertIn(".fillet(1.0)", normalized)
        self.assertTrue('.show("Mount")' in normalized or ".show('Mount')" in normalized)

        orig_metrics = self._exec_and_measure(nested, "NestOrig", "Mount")
        norm_metrics = self._exec_and_measure(normalized, "NestNorm", "Mount")
        self.assertEqual(orig_metrics, norm_metrics)


if __name__ == "__main__":
    unittest.main()
