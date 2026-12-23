# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
Unit tests for PartScribe procedural modeling engine and CSG booleans.
"""

import math
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import partscribe as sc
import blendcad as bc


class TestPartScribeCore(unittest.TestCase):
    """Test procedural CAD primitives, boolean operations, and transforms."""

    def test_active_document_creation(self):
        doc = sc.active_document("UnitTest_PartScribe")
        self.assertIsNotNone(doc)
        self.assertTrue(hasattr(doc, "Name"))

    def test_primitives_volume(self):
        box = sc.Box(10, 20, 30)
        self.assertAlmostEqual(box.shape.Volume, 10 * 20 * 30, delta=1.0)

        cube = sc.Cube(10)
        self.assertAlmostEqual(cube.shape.Volume, 1000, delta=1.0)

        cyl = sc.Cylinder(r=5, h=20)
        expected_cyl = math.pi * 5 * 5 * 20
        self.assertAlmostEqual(cyl.shape.Volume, expected_cyl, delta=1.0)

        sph = sc.Sphere(r=5)
        expected_sph = (4.0 / 3.0) * math.pi * 5 * 5 * 5
        self.assertAlmostEqual(sph.shape.Volume, expected_sph, delta=1.0)

    def test_csg_boolean_cut(self):
        box = sc.Box(20, 20, 20, center=True)
        hole = sc.Cylinder(r=4, h=30, center=True)
        diff = box - hole
        expected_vol = (20 * 20 * 20) - (math.pi * 4 * 4 * 20)
        self.assertAlmostEqual(diff.shape.Volume, expected_vol, delta=10.0)

    def test_csg_boolean_fuse_and_common(self):
        b1 = sc.Box(10, 10, 10)
        b2 = sc.Box(10, 10, 10).translate(x=5)
        union = b1 + b2
        self.assertAlmostEqual(union.shape.Volume, 1500, delta=5.0)

        inter = b1 & b2
        self.assertAlmostEqual(inter.shape.Volume, 500, delta=5.0)

    def test_transforms_and_arrays(self):
        b = sc.Box(10, 10, 10).rotate_z(45).at(5, 5, 0)
        self.assertAlmostEqual(b.shape.Volume, 1000, delta=1.0)

        # Linear array
        arr = sc.Box(2, 2, 2).linear_array(count=3, step=(5, 0, 0))
        self.assertAlmostEqual(arr.shape.Volume, 24, delta=1.0)

    def test_mesh_art_ripple(self):
        mesh = sc.MeshArt.ripple_plane(size=20, resolution=10, wave_height=2.0)
        self.assertIsNotNone(mesh)
        self.assertTrue(len(mesh.vertices) > 0)
        solid = mesh.solidify(thickness=4.0)
        self.assertGreater(solid.shape.Volume, 0)

    def test_lowercase_aliases_and_vector_transforms(self):
        # Lowercase primitives
        c = sc.cylinder(r=5, h=20)
        self.assertAlmostEqual(c.shape.Volume, math.pi * 25 * 20, delta=1.0)

        # Conical cylinder with r1/r2
        tapered = sc.cylinder(r1=4.0, r2=2.0, h=10.0)
        self.assertTrue(tapered.is_valid)

        # Vector list translation
        c_moved = c.translate([5, 10, 15])
        self.assertAlmostEqual(c_moved.shape.Volume, c.shape.Volume, delta=1.0)

        # Euler angle list rotation
        c_rot = c.rotate([0, 15, 45])
        self.assertAlmostEqual(c_rot.shape.Volume, c.shape.Volume, delta=1.0)

        # Cube with 3-element list
        b = sc.cube([10, 20, 30], center=True)
        self.assertAlmostEqual(b.shape.Volume, 6000, delta=1.0)

        # Sphere with diameter
        s = sc.sphere(d=10)
        self.assertAlmostEqual(s.shape.Volume, (4.0 / 3.0) * math.pi * 125, delta=1.0)

    def test_blendcad_backward_compatibility(self):
        self.assertEqual(bc.Box, sc.Box)
        self.assertEqual(bc.Cylinder, sc.Cylinder)
        self.assertEqual(bc.active_document, sc.active_document)
        self.assertEqual(bc.clear_document, sc.clear_document)

    def test_order_script_statements_out_of_order(self):
        # Out-of-order hole subtraction and show() before base part definition
        messy = (
            "from partscribe import *\n"
            'body.show("Mount")\n'
            "body -= hole\n"
            "hole = Cylinder(r=5, h=20, center=True)\n"
            "body = Box(40, 40, 10, center=True)\n"
        )
        ordered = sc.order_script_statements(messy)
        scope = {k: getattr(sc, k) for k in sc.__all__}
        exec(ordered, scope)
        expected_vol = 40 * 40 * 10 - math.pi * 25 * 10
        self.assertAlmostEqual(scope["body"].shape.Volume, expected_vol, delta=2.0)

        # Already-ordered script is returned verbatim
        clean = (
            "from partscribe import *\n"
            "body = Box(40, 40, 10, center=True)\n"
            "hole = Cylinder(r=5, h=20, center=True)\n"
            "body -= hole\n"
        )
        self.assertEqual(sc.order_script_statements(clean), clean)

    def test_text_custom_font(self):
        """Verify Text() resolves custom font paths and installed system font filenames."""
        from partscribe.primitives import _resolve_font_path

        default_font = _resolve_font_path()
        if default_font:
            # Resolving by full path and by bare filename (case-insensitive)
            self.assertEqual(_resolve_font_path(font=default_font), default_font)
            fname = os.path.basename(default_font)
            resolved_by_name = _resolve_font_path(font=fname.lower())
            self.assertIsNotNone(resolved_by_name)
            self.assertTrue(os.path.isfile(resolved_by_name))

            solid = sc.Text("AO", size=12.0, thickness=2.0, font=fname, center=True)
            self.assertIsNotNone(solid.shape)
            self.assertFalse(solid.shape.isNull())
            self.assertGreater(solid.volume, 0.0)


if __name__ == "__main__":
    unittest.main()
