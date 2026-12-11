# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
PartScribe GUI Workbench Module:
Encapsulates native FreeCAD workbench definition, commands, menus, toolbars,
and dock manager according to FreeCAD GUI standards.
"""

import os
import sys
import FreeCAD as App
import FreeCADGui as Gui


def translate(context: str, text: str, disambiguation: str = None) -> str:
    """Translate user-visible string according to FreeCAD Developer Handbook standards."""
    try:
        return App.Qt.translate(context, text, disambiguation)
    except Exception:
        return text


WORKBENCH_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_icon(name: str) -> str:
    """Return normalized absolute path to a workbench SVG icon."""
    return os.path.join(WORKBENCH_DIR, "Resources", "icons", name).replace("\\", "/")


ICON_WORKBENCH = get_icon("PartScribe_Workbench.svg")
ICON_RUN = get_icon("PartScribe_Run.svg")
ICON_NEW = get_icon("PartScribe_New.svg")
ICON_OPEN = get_icon("PartScribe_Open.svg")
ICON_SAVE = get_icon("PartScribe_Save.svg")
ICON_TO_BODY = get_icon("PartScribe_ToBody.svg")
ICON_DECOMPILE = get_icon("PartScribe_Decompile.svg")
ICON_EXPORT = get_icon("PartScribe_Export.svg")
ICON_CLEAR = get_icon("PartScribe_Clear.svg")

# Global dock widget reference and previous workbench tracking
_partscribe_dock = None
_previous_workbench = None
_wb_tracker_connected = False
_NON_MODELING_WORKBENCHES = frozenset({
    "PartScribeWorkbench",
    "ScriptCADWorkbench",
    "BlendCADWorkbench",
    "StartWorkbench",
    "NoneWorkbench",
    "",
})


def _on_workbench_activated_signal(wb_name: str):
    """Track the user's most recent modeling workbench so PartScribe can open as a side panel."""
    global _previous_workbench
    if wb_name and wb_name not in _NON_MODELING_WORKBENCHES:
        _previous_workbench = wb_name


def _ensure_workbench_tracker():
    """Connect to FreeCAD MainWindow.workbenchActivated once if available."""
    global _wb_tracker_connected
    if _wb_tracker_connected:
        return
    try:
        main_win = Gui.getMainWindow() if hasattr(Gui, "getMainWindow") else None
        if main_win is not None and hasattr(main_win, "workbenchActivated"):
            main_win.workbenchActivated.connect(_on_workbench_activated_signal)
            _wb_tracker_connected = True
            # Capture current active workbench if already in one
            if hasattr(Gui, "activeWorkbench"):
                active = Gui.activeWorkbench()
                name = active.name() if active and hasattr(active, "name") else ""
                if name not in _NON_MODELING_WORKBENCHES:
                    _on_workbench_activated_signal(name)
    except Exception:
        pass


def _restore_workbench(wb_name: str):
    """Return to the user's previous modeling workbench while keeping PartScribe dock open."""
    try:
        if wb_name and hasattr(Gui, "activateWorkbench"):
            Gui.activateWorkbench(wb_name)
    except Exception:
        pass


def get_or_create_dock():
    """Retrieve or instantiate the PartScribe scripting dock widget."""
    global _partscribe_dock
    import importlib
    if _partscribe_dock is None:
        try:
            import gui.editor_dock
            importlib.reload(gui.editor_dock)
        except Exception:
            pass
    from gui.editor_dock import PartScribeEditorDock, CustomDockTitleBar
    from gui.qt_compat import Qt

    main_win = Gui.getMainWindow()
    if main_win is None:
        return None

    if _partscribe_dock is None:
        _partscribe_dock = PartScribeEditorDock(main_win)
        main_win.addDockWidget(Qt.RightDockWidgetArea, _partscribe_dock)
    else:
        # Refresh title bar to ensure live updates take effect immediately
        _partscribe_dock.setTitleBarWidget(CustomDockTitleBar(_partscribe_dock))
    return _partscribe_dock


# =============================================================================
# FreeCAD Native Commands
# =============================================================================

class PartScribe_ToggleEditorCommand:
    """FreeCAD Command to show/hide the PartScribe scripting dock."""

    def GetResources(self):
        return {
            'Pixmap': ICON_WORKBENCH,
            'MenuText': translate('PartScribe', 'Script Editor'),
            'ToolTip': translate('PartScribe', 'Toggles the interactive PartScribe code editor panel')
        }

    def IsActive(self):
        return True

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            if dock.isVisible():
                dock.hide()
            else:
                dock.show()
                dock.raise_()


class PartScribe_RunCommand:
    """FreeCAD Command to execute the current script in the editor."""

    def GetResources(self):
        return {
            'Pixmap': ICON_RUN,
            'MenuText': translate('PartScribe', 'Run Script'),
            'ToolTip': translate('PartScribe', 'Executes the active script (Alt+P)'),
            'Accel': 'Alt+P'
        }

    def IsActive(self):
        dock = get_or_create_dock()
        return dock is not None and bool(dock.editor.toPlainText().strip())

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            if not dock.isVisible():
                dock.show()
                dock.raise_()
            dock.execute_script()


class PartScribe_NewCommand:
    """FreeCAD Command to create a new blank script."""

    def GetResources(self):
        return {
            'Pixmap': ICON_NEW,
            'MenuText': translate('PartScribe', 'New Script'),
            'ToolTip': translate('PartScribe', 'Creates a new blank script (Ctrl+N)'),
            'Accel': 'Ctrl+N'
        }

    def IsActive(self):
        return True

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            if not dock.isVisible():
                dock.show()
                dock.raise_()
            dock.new_script()


class PartScribe_OpenCommand:
    """FreeCAD Command to open an existing script file."""

    def GetResources(self):
        return {
            'Pixmap': ICON_OPEN,
            'MenuText': translate('PartScribe', 'Open Script...'),
            'ToolTip': translate('PartScribe', 'Opens a Python CAD script from disk (Ctrl+O)'),
            'Accel': 'Ctrl+O'
        }

    def IsActive(self):
        return True

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            if not dock.isVisible():
                dock.show()
                dock.raise_()
            dock.open_script()


class PartScribe_SaveCommand:
    """FreeCAD Command to save current script."""

    def GetResources(self):
        return {
            'Pixmap': ICON_SAVE,
            'MenuText': translate('PartScribe', 'Save Script'),
            'ToolTip': translate('PartScribe', 'Saves the active script to disk (Ctrl+S)'),
            'Accel': 'Ctrl+S'
        }

    def IsActive(self):
        dock = get_or_create_dock()
        return dock is not None

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            dock.save_script()


class PartScribe_SaveAsCommand:
    """FreeCAD Command to save current script to a new file."""

    def GetResources(self):
        return {
            'Pixmap': ICON_SAVE,
            'MenuText': translate('PartScribe', 'Save Script As...'),
            'ToolTip': translate('PartScribe', 'Saves the current script under a new filename')
        }

    def IsActive(self):
        dock = get_or_create_dock()
        return dock is not None

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            dock.save_script_as()


class PartScribe_ToBodyCommand:
    """FreeCAD Command to wrap selected/active Part solid into a PartDesign Body."""

    def GetResources(self):
        return {
            'Pixmap': ICON_TO_BODY,
            'MenuText': translate('PartScribe', 'Convert to PartDesign Body'),
            'ToolTip': translate('PartScribe', 'Wraps selected solid into an active PartDesign Body container')
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            dock.convert_selection_to_body()
        else:
            import partscribe
            partscribe.convert_to_body()


class PartScribe_DecompileCommand:
    """FreeCAD Command to decompile selected model or active document into procedural PartScribe code."""

    def GetResources(self):
        return {
            'Pixmap': ICON_DECOMPILE,
            'MenuText': translate('PartScribe', 'Decompile Model to Script'),
            'ToolTip': translate('PartScribe', 'Generates procedural Python code from selected 3D model, or entire model if nothing is selected (Ctrl+Shift+D)'),
            'Accel': 'Ctrl+Shift+D'
        }

    def IsActive(self):
        return App.ActiveDocument is not None and bool(App.ActiveDocument.Objects)

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            if not dock.isVisible():
                dock.show()
                dock.raise_()
            dock.decompile_model_to_editor()


class PartScribe_ExportSTEPCommand:
    """FreeCAD Command to export active solid to STEP file."""

    def GetResources(self):
        return {
            'Pixmap': ICON_EXPORT,
            'MenuText': translate('PartScribe', 'Export to STEP...'),
            'ToolTip': translate('PartScribe', 'Exports selected or active solid to a STEP CAD file (.step / .stp)')
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            dock.export_model("step")


class PartScribe_ExportSTLCommand:
    """FreeCAD Command to export active solid to STL mesh."""

    def GetResources(self):
        return {
            'Pixmap': ICON_EXPORT,
            'MenuText': translate('PartScribe', 'Export to STL...'),
            'ToolTip': translate('PartScribe', 'Exports selected or active solid to an STL mesh file (.stl)')
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            dock.export_model("stl")


class PartScribe_ExportOBJCommand:
    """FreeCAD Command to export active solid to OBJ mesh."""

    def GetResources(self):
        return {
            'Pixmap': ICON_EXPORT,
            'MenuText': translate('PartScribe', 'Export to OBJ...'),
            'ToolTip': translate('PartScribe', 'Exports selected or active solid to a Wavefront OBJ mesh file (.obj)')
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            dock.export_model("obj")


class PartScribe_ClearDocCommand:
    """FreeCAD Command to clear active document."""

    def GetResources(self):
        return {
            'Pixmap': ICON_CLEAR,
            'MenuText': translate('PartScribe', 'Clear Active Document'),
            'ToolTip': translate('PartScribe', 'Removes all objects from the active document')
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        dock = get_or_create_dock()
        if dock is not None:
            dock.clear_document()
        else:
            from partscribe import clear_document
            clear_document()


# =============================================================================
# FreeCAD Workbench Registration
# =============================================================================

try:
    _BaseWB = Workbench  # type: ignore[name-defined]
except NameError:
    _BaseWB = getattr(Gui, "Workbench", object)


ALL_COMMANDS = {
    'PartScribe_ToggleEditor': PartScribe_ToggleEditorCommand(),
    'PartScribe_Run': PartScribe_RunCommand(),
    'PartScribe_New': PartScribe_NewCommand(),
    'PartScribe_Open': PartScribe_OpenCommand(),
    'PartScribe_Save': PartScribe_SaveCommand(),
    'PartScribe_SaveAs': PartScribe_SaveAsCommand(),
    'PartScribe_ToBody': PartScribe_ToBodyCommand(),
    'PartScribe_Decompile': PartScribe_DecompileCommand(),
    'PartScribe_ExportSTEP': PartScribe_ExportSTEPCommand(),
    'PartScribe_ExportSTL': PartScribe_ExportSTLCommand(),
    'PartScribe_ExportOBJ': PartScribe_ExportOBJCommand(),
    'PartScribe_ClearDoc': PartScribe_ClearDocCommand(),
}


def register_all_commands():
    """Register all PartScribe commands with FreeCAD GUI."""
    _ensure_workbench_tracker()
    if hasattr(Gui, "addCommand"):
        for cmd_name, cmd_obj in ALL_COMMANDS.items():
            try:
                Gui.addCommand(cmd_name, cmd_obj)
            except Exception:
                pass


class PartScribeWorkbench(_BaseWB):
    """The native PartScribe Workbench for FreeCAD."""

    MenuText = translate("PartScribe", "PartScribe")
    ToolTip = translate("PartScribe", "Procedural solid modeling & mesh art scripting workbench")
    Icon = ICON_WORKBENCH

    def __init__(self):
        self.__class__.Icon = ICON_WORKBENCH
        self.__class__.MenuText = translate("PartScribe", "PartScribe")
        self.__class__.ToolTip = translate("PartScribe", "Procedural solid modeling & mesh art scripting workbench")

    def appendToolbar(self, name: str, cmds: list):
        """FreeCAD GUI provides this at runtime; stub ensures headless safety."""
        pass

    def appendMenu(self, name: str, cmds: list):
        """FreeCAD GUI provides this at runtime; stub ensures headless safety."""
        pass

    def appendContextMenu(self, name: str, cmds: list):
        """FreeCAD GUI provides this at runtime; stub ensures headless safety."""
        pass

    def Initialize(self):
        """Construct native FreeCAD toolbars and menus."""
        register_all_commands()

        # 1. PartScribe Scripting Toolbar
        self.appendToolbar("PartScribe Scripting", [
            'PartScribe_ToggleEditor',
            'PartScribe_Run'
        ])

        # 2. PartScribe File Toolbar
        self.appendToolbar("PartScribe File", [
            'PartScribe_New',
            'PartScribe_Open',
            'PartScribe_Save'
        ])

        # 3. PartScribe Solid & Export Toolbar
        self.appendToolbar("PartScribe Solid & Export", [
            'PartScribe_ToBody',
            'PartScribe_Decompile',
            'PartScribe_ExportSTEP',
            'PartScribe_ExportSTL',
            'PartScribe_ExportOBJ',
            'PartScribe_ClearDoc'
        ])

        # 4. Main Menu Bar entry
        self.appendMenu("PartScribe", [
            'PartScribe_ToggleEditor',
            'PartScribe_Run',
            'Separator',
            'PartScribe_New',
            'PartScribe_Open',
            'PartScribe_Save',
            'PartScribe_SaveAs',
            'Separator',
            'PartScribe_ToBody',
            'PartScribe_Decompile',
            'PartScribe_ExportSTEP',
            'PartScribe_ExportSTL',
            'PartScribe_ExportOBJ',
            'Separator',
            'PartScribe_ClearDoc'
        ])

    def Activated(self):
        """Called automatically when switching to PartScribe workbench."""
        try:
            _ensure_workbench_tracker()
            dock = get_or_create_dock()
            if dock is not None:
                dock.show()
                dock.raise_()
                if hasattr(dock, "on_workbench_activated"):
                    dock.on_workbench_activated()
            if _previous_workbench and _previous_workbench not in _NON_MODELING_WORKBENCHES:
                from gui.qt_compat import QTimer
                target_wb = _previous_workbench
                QTimer.singleShot(0, lambda: _restore_workbench(target_wb))
        except Exception as e:
            App.Console.PrintError(f"[PartScribe] Error opening dock on activation: {e}\n")

    def Deactivated(self):
        """Called when user switches away to another workbench."""
        pass

    def ContextMenu(self, recipient):
        self.appendContextMenu("PartScribe", [
            'PartScribe_ToggleEditor',
            'PartScribe_Run',
            'PartScribe_ToBody',
            'PartScribe_Decompile',
            'PartScribe_ClearDoc'
        ])

    def GetClassName(self):
        return "Gui::PythonWorkbench"


# Backward-compatibility / alias exports
BlendCADWorkbench = PartScribeWorkbench
BlendCAD_ToggleEditorCommand = PartScribe_ToggleEditorCommand
BlendCAD_ClearDocCommand = PartScribe_ClearDocCommand
ScriptCADWorkbench = PartScribeWorkbench
ScriptCAD_ToggleEditorCommand = PartScribe_ToggleEditorCommand
ScriptCAD_ClearDocCommand = PartScribe_ClearDocCommand
