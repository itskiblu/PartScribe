# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

from .qt_compat import PYSIDE_VERSION
from .highlighter import PythonHighlighter
from .editor_dock import PartScribeEditorDock, BlendCADEditorDock, ScriptCADEditorDock

__all__ = [
    "PYSIDE_VERSION",
    "PythonHighlighter",
    "PartScribeEditorDock",
    "BlendCADEditorDock",
    "ScriptCADEditorDock",
]
