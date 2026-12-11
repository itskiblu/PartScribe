# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
PartScribe FreeCAD Workbench Registration:
Initializes the GUI workbench, commands, toolbars, and dock editor.
"""

import os
import sys
import FreeCAD as App
import FreeCADGui as Gui

# Ensure PartScribe module directory is in sys.path
_wb_dir = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.path.join(App.getUserAppDataDir(), "Mod", "PartScribe")
if _wb_dir not in sys.path:
    sys.path.insert(0, _wb_dir)

try:
    from gui.workbench import (
        PartScribeWorkbench,
        register_all_commands,
        # Backward-compatibility / alias exports
        BlendCADWorkbench,
        BlendCAD_ToggleEditorCommand,
        BlendCAD_ClearDocCommand,
        ScriptCADWorkbench,
        ScriptCAD_ToggleEditorCommand,
        ScriptCAD_ClearDocCommand,
    )

    # Register all native FreeCAD commands
    register_all_commands()

    # Legacy / alias command registrations
    if hasattr(Gui, "addCommand"):
        Gui.addCommand("BlendCAD_ToggleEditor", BlendCAD_ToggleEditorCommand())
        Gui.addCommand("BlendCAD_ClearDoc", BlendCAD_ClearDocCommand())
        Gui.addCommand("ScriptCAD_ToggleEditor", ScriptCAD_ToggleEditorCommand())
        Gui.addCommand("ScriptCAD_ClearDoc", ScriptCAD_ClearDocCommand())

    # Register workbench with FreeCAD GUI
    if hasattr(Gui, "addWorkbench"):
        Gui.addWorkbench(PartScribeWorkbench())
        if hasattr(App, "Console"):
            App.Console.PrintLog("[PartScribe] Workbench successfully registered.\n")
    else:
        if hasattr(App, "Console"):
            App.Console.PrintMessage("[PartScribe] Module loaded.\n")
except Exception as e:
    if hasattr(App, "Console"):
        App.Console.PrintError(f"[PartScribe] Error loading workbench in InitGui.py: {e}\n")
    else:
        print(f"[PartScribe] Error loading workbench in InitGui.py: {e}")
