# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
Unit tests for FreeCAD GUI Workbench and Command registration.
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


class TestWorkbenchRegistration(unittest.TestCase):
    """Test Init.py, InitGui.py, and Workbench definitions."""

    def test_init_module_execution(self):
        import Init
        self.assertIn(REPO_ROOT, sys.path)

    def test_init_gui_module_and_workbench_class(self):
        import InitGui
        self.assertTrue(hasattr(InitGui, "PartScribeWorkbench"))
        wb_cls = getattr(InitGui, "PartScribeWorkbench")
        self.assertTrue(hasattr(wb_cls, "Icon"))
        self.assertTrue(hasattr(wb_cls, "MenuText"))
        self.assertTrue(hasattr(wb_cls, "ToolTip"))
        self.assertTrue(os.path.exists(wb_cls.Icon), f"Workbench icon not found: {wb_cls.Icon}")

    def test_all_gui_commands_defined(self):
        from gui.workbench import ALL_COMMANDS
        self.assertGreater(len(ALL_COMMANDS), 5)
        for cmd_name, cmd_obj in ALL_COMMANDS.items():
            self.assertTrue(hasattr(cmd_obj, "GetResources"), f"Command {cmd_name} missing GetResources")
            res = cmd_obj.GetResources()
            self.assertIn("Pixmap", res, f"Command {cmd_name} missing Pixmap")
            self.assertIn("MenuText", res, f"Command {cmd_name} missing MenuText")
            self.assertIn("ToolTip", res, f"Command {cmd_name} missing ToolTip")
            pixmap = res["Pixmap"]
            # Pixmap can be an absolute path or Qt resource (:/icons/...)
            if not pixmap.startswith(":/"):
                self.assertTrue(os.path.exists(pixmap), f"Pixmap for {cmd_name} not found: {pixmap}")

    def test_previous_workbench_tracking(self):
        import gui.workbench as wb
        wb._previous_workbench = None
        wb._on_workbench_activated_signal("PartDesignWorkbench")
        self.assertEqual(wb._previous_workbench, "PartDesignWorkbench")
        wb._on_workbench_activated_signal("PartScribeWorkbench")
        self.assertEqual(wb._previous_workbench, "PartDesignWorkbench")
        wb._on_workbench_activated_signal("StartWorkbench")
        self.assertEqual(wb._previous_workbench, "PartDesignWorkbench")
        wb._on_workbench_activated_signal("PartWorkbench")
        self.assertEqual(wb._previous_workbench, "PartWorkbench")


class TestLiveModelUpdates(unittest.TestCase):
    """Test auto-decompile on workbench activation and live updates on model changes."""

    @classmethod
    def setUpClass(cls):
        try:
            import FreeCAD as App
            cls.App = App
        except ImportError:
            cls.App = None

        cls.QApplication = None
        for mod_name in ("PySide6.QtWidgets", "PySide2.QtWidgets"):
            try:
                mod = __import__(mod_name, fromlist=["QApplication"])
                cls.QApplication = mod.QApplication
                break
            except ImportError:
                continue

    def setUp(self):
        if self.App is None or self.QApplication is None:
            self.skipTest("FreeCAD and PySide QtWidgets are required for live dock tests")
        inst = self.QApplication.instance()
        if inst is not None and not isinstance(inst, self.QApplication):
            self.skipTest("Non-widget QGuiApplication already active in process")
        self.qt_app = inst or self.QApplication([])
        self.doc = self.App.newDocument("TestLiveSyncDoc")
        self.App.setActiveDocument(self.doc.Name)
        from gui.editor_dock import PartScribeEditorDock
        self.dock = PartScribeEditorDock()

    def tearDown(self):
        if hasattr(self, "dock") and self.dock is not None:
            self.dock.model_sync_timer.stop()
            self.dock.live_timer.stop()
            self.dock._unregister_doc_observer()
            self.dock.close()
        if hasattr(self, "doc") and self.doc is not None and self.App is not None:
            try:
                self.App.closeDocument(self.doc.Name)
            except Exception:
                pass

    def test_auto_generates_script_on_workbench_activation(self):
        box = self.doc.addObject("Part::Box", "TestBox")
        box.Length = 15.0
        box.Width = 25.0
        box.Height = 35.0
        self.doc.recompute()

        self.dock.on_workbench_activated()
        code = self.dock.editor.toPlainText()
        self.assertIn("Box(", code)
        self.assertIn("15.0", code)
        self.assertIn("25.0", code)
        self.assertIn("35.0", code)
        self.assertFalse(self.dock.is_modified)

    def test_updates_script_when_model_changes(self):
        box = self.doc.addObject("Part::Box", "LiveBox")
        box.Length = 10.0
        box.Width = 10.0
        box.Height = 10.0
        self.doc.recompute()

        self.dock.show()
        self.dock.on_workbench_activated()
        self.assertIn("10.0", self.dock.editor.toPlainText())

        # Modify the 3D part and verify observer schedules and syncs update
        box.Length = 42.0
        self.doc.recompute()
        self.assertTrue(self.dock.model_sync_timer.isActive())
        self.dock.model_sync_timer.stop()
        self.dock.on_model_sync_trigger()

        updated_code = self.dock.editor.toPlainText()
        self.assertIn("42.0", updated_code)
        self.assertFalse(self.dock.is_modified)

    def test_preserves_manual_edits_on_model_change(self):
        box = self.doc.addObject("Part::Box", "ManualBox")
        box.Length = 12.0
        self.doc.recompute()

        self.dock.show()
        self.dock.on_workbench_activated()

        # Simulate user manually editing the script
        custom_code = "from partscribe import *\nBox(99, 99, 99).show('Custom')\n"
        self.dock.editor.setPlainText(custom_code)
        self.assertTrue(self.dock.is_modified)

        box.Length = 77.0
        self.doc.recompute()
        self.dock.model_sync_timer.stop()
        self.dock.on_model_sync_trigger()

        self.assertEqual(self.dock.editor.toPlainText(), custom_code)

    def test_recomputed_object_and_execute_cooldown(self):
        box = self.doc.addObject("Part::Box", "RecomputeBox")
        box.Length = 10.0
        self.doc.recompute()

        self.dock.show()
        self.dock.on_workbench_activated()
        self.assertIn("10.0", self.dock.editor.toPlainText())

        # Direct object recompute should schedule live model sync
        box.Length = 55.0
        self.dock._doc_observer.slotRecomputedObject(box)
        self.assertTrue(self.dock.model_sync_timer.isActive())
        self.dock.model_sync_timer.stop()
        self.dock.on_model_sync_trigger()
        self.assertIn("55.0", self.dock.editor.toPlainText())

        # Executing a script sets cooldown so delayed observer echoes don't overwrite it
        self.dock.execute_script()
        self.dock.model_sync_timer.stop()
        self.dock._doc_observer.slotRecomputedObject(box)
        self.assertFalse(self.dock.model_sync_timer.isActive())

    def test_switching_documents_updates_script_and_preserves_per_doc_edits(self):
        # Doc1 has a manual script edit
        box1 = self.doc.addObject("Part::Box", "Doc1Box")
        box1.Length = 10.0
        self.doc.recompute()
        self.dock.show()
        self.dock.on_workbench_activated()

        custom_doc1_code = "from partscribe import *\nBox(11, 11, 11).show('Doc1Custom')\n"
        self.dock.editor.setPlainText(custom_doc1_code)
        self.assertTrue(self.dock.is_modified)

        # Create and switch to Doc2 with its own part
        doc2 = self.App.newDocument("TestLiveSyncDoc2")
        try:
            box2 = doc2.addObject("Part::Box", "Doc2Box")
            box2.Length = 33.0
            doc2.recompute()
            self.App.setActiveDocument(doc2.Name)
            self.dock.model_sync_timer.stop()
            self.dock.on_model_sync_trigger()

            self.assertIn("33.0", self.dock.editor.toPlainText())
            self.assertFalse(self.dock.is_modified)

            # Edit Doc2 and verify live update works in Doc2
            box2.Length = 66.0
            doc2.recompute()
            self.dock.model_sync_timer.stop()
            self.dock.on_model_sync_trigger()
            self.assertIn("66.0", self.dock.editor.toPlainText())

            # Switch back to Doc1 and verify manual edits were preserved
            self.App.setActiveDocument(self.doc.Name)
            self.dock.model_sync_timer.stop()
            self.dock.on_model_sync_trigger()
            self.assertEqual(self.dock.editor.toPlainText(), custom_doc1_code)
            self.assertTrue(self.dock.is_modified)
        finally:
            self.App.closeDocument(doc2.Name)

    def test_resumes_live_updates_after_paste_and_run(self):
        self.dock.show()
        self.dock.btn_body.setChecked(False)
        self.dock.editor.setPlainText('from partscribe import *\nBox(10, 20, 30).show("PastedBox")\n')
        self.assertTrue(self.dock.is_modified)

        self.dock.execute_script()
        self.assertFalse(self.dock.is_modified)
        self.dock._ignore_observer_until = 0.0

        # Subsequent 3D model edit in FreeCAD should live-update the script
        extra = self.doc.addObject("Part::Box", "ExtraBox")
        extra.Length = 75.0
        self.doc.recompute()
        self.assertTrue(self.dock.model_sync_timer.isActive())
        self.dock.model_sync_timer.stop()
        self.dock.on_model_sync_trigger()
        self.assertIn("75.0", self.dock.editor.toPlainText())

    def test_preserves_clean_script_source_after_partdesign_edit(self):
        self.dock.show()
        self.dock.btn_body.setChecked(True)
        script = (
            "from partscribe import *\n"
            "body = Rectangle(width=60.0, height=60.0, center=True).extrude(8.0)\n"
            "body -= Cylinder(radius=10.0, height=12.0).at(0.0, 0.0, -2.0)\n"
            "body = body.fillet(radius=5.0, edge_indices=[0, 1, 4, 7])\n"
            'body.show("Body")\n'
        )
        self.dock.editor.setPlainText(script)
        self.dock.execute_script()
        self.dock._ignore_observer_until = 0.0

        # Add a PartDesign::Chamfer on top of Body's BaseFeature
        body = self.doc.getObject("Body")
        self.assertIsNotNone(body)
        base_feat = body.BaseFeature
        self.assertIsNotNone(base_feat)
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (base_feat, ["Edge1"])
        chamfer.Size = 1.0
        self.doc.recompute()

        self.dock.model_sync_timer.stop()
        self.dock.on_model_sync_trigger()
        updated = self.dock.editor.toPlainText()
        self.assertIn("Rectangle(width=60.0, height=60.0", updated)
        self.assertIn("Cylinder(radius=10.0", updated)
        self.assertIn("body.fillet(", updated)
        self.assertIn("body.chamfer(distance=1.0", updated)
        self.assertNotIn("Polygon(", updated)


if __name__ == "__main__":
    unittest.main()
