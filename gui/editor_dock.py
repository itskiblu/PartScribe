# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
PartScribe Interactive Scripting Dock:
Native FreeCAD dockable code editor with live sync, syntax highlighting,
line numbers, file management (New/Open/Save/Save As), in-editor find/replace,
font zoom, direct export (STEP/STL/OBJ), and instant execution.
Fully integrated with FreeCAD's native UI elements, theme palette, and preferences.
"""

import sys
import os
import time
import traceback
import io
import json
import re
import weakref
from typing import Any, Optional
from contextlib import redirect_stdout, redirect_stderr

from .qt_compat import (
    QtCore, QApplication, QWidget, QDockWidget, QPlainTextEdit, QTextEdit, QPushButton,
    QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QCheckBox, QSplitter,
    QToolBar, QToolButton, QColor, QFont, QPainter, QPen, QRect, QRectF, QSize, QTextFormat,
    Qt, QTimer, QKeySequence, QShortcut, QFileDialog, QMessageBox,
    QLineEdit, QMenu, QAction, QIcon, QSizePolicy, QPalette, QStyle
)
from .highlighter import PythonHighlighter

try:
    import FreeCAD as App
    import FreeCADGui as Gui
except ImportError:
    App = None
    Gui = None


def translate(context: str, text: str, disambiguation: str = None) -> str:
    """Translate user-visible string according to FreeCAD Developer Handbook standards."""
    if App is not None and hasattr(App, "Qt") and hasattr(App.Qt, "translate"):
        try:
            return App.Qt.translate(context, text, disambiguation)
        except Exception:
            pass
    return text


WORKBENCH_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_icon_path(name: str) -> str:
    """Return normalized path to an icon in Resources/icons."""
    return os.path.join(WORKBENCH_DIR, "Resources", "icons", name).replace("\\", "/")


def get_workbench_icon(local_name: str, *freecad_names: str) -> str:
    """Return native FreeCAD icon resource path if registered in Qt, otherwise local SVG path."""
    for fn in freecad_names:
        if fn:
            res_path = f":/icons/{fn}" if not fn.startswith(":/") else fn
            if not QIcon(res_path).isNull():
                return res_path
    return get_icon_path(local_name)


ICON_RUN = get_workbench_icon("PartScribe_Run.svg", "media-playback-start.svg", "Std_DlgMacroExecuteDirect.svg")
ICON_LIVE = get_workbench_icon("PartScribe_Live.svg")
ICON_NEW = get_workbench_icon("PartScribe_New.svg", "document-new.svg")
ICON_OPEN = get_workbench_icon("PartScribe_Open.svg", "document-open.svg")
ICON_SAVE = get_workbench_icon("PartScribe_Save.svg", "document-save.svg")
ICON_TO_BODY = get_workbench_icon("PartScribe_ToBody.svg", "PartDesign_Body.svg")
ICON_DECOMPILE = get_workbench_icon("PartScribe_Decompile.svg", "document-revert.svg", "applications-python.svg")
ICON_AUTO_SYNC = get_workbench_icon("PartScribe_AutoSync.svg", "view-refresh.svg")
ICON_OPENSCAD = get_workbench_icon("PartScribe_OpenSCAD.svg", "OpenSCAD_Workbench.svg", "applications-engineering.svg")
ICON_NORMALIZE = get_workbench_icon("PartScribe_Normalize.svg", "format-indent-more.svg", "accessories-text-editor.svg")
ICON_EXPORT = get_workbench_icon("PartScribe_Export.svg", "Std_Export.svg")
ICON_CLEAR = get_workbench_icon("PartScribe_Clear.svg")
ICON_FIND = get_workbench_icon("PartScribe_Find.svg", "edit-find.svg", "zoom-fit-best.svg")
ICON_TEMPLATES = get_workbench_icon("PartScribe_Templates.svg", "MacroEditor.svg", "applications-python.svg")
ICON_CONSOLE = get_workbench_icon("PartScribe_Console.svg")
ICON_MENU_ARROW = get_icon_path("menu_arrow.svg")
ICON_WORKBENCH = get_workbench_icon("PartScribe_Workbench.svg", "PartScribe_Workbench.svg", "freecad.svg")
ICON_DOCK_OVERLAY = get_icon_path("dock_overlay.svg")
ICON_DOCK_OVERLAY_HOVER = get_icon_path("dock_overlay_hover.svg")
ICON_DOCK_FLOAT = get_icon_path("dock_float.svg")
ICON_DOCK_FLOAT_HOVER = get_icon_path("dock_float_hover.svg")
ICON_DOCK_CLOSE = get_icon_path("dock_close.svg")
ICON_DOCK_CLOSE_HOVER = get_icon_path("dock_close_hover.svg")


def _get_editor_pref(key: str, default: Any) -> Any:
    """Read a setting from FreeCAD's user editor preferences."""
    if App is None:
        return default
    try:
        pref = App.ParamGet("User parameter:BaseApp/Preferences/Editor")
        if isinstance(default, str):
            val = pref.GetString(key, "")
            return val if val else default
        elif isinstance(default, int):
            val = pref.GetInt(key, 0)
            return val if val > 0 else default
        elif isinstance(default, bool):
            return pref.GetBool(key, default)
    except Exception:
        pass
    return default


def _get_pref_color(name: str) -> Optional[QColor]:
    """Retrieve syntax color from FreeCAD preferences if available."""
    if App is None:
        return None
    try:
        p = App.ParamGet("User parameter:BaseApp/Preferences/Editor")
        val = p.GetUnsigned(name, 0)
        if val > 0:
            r = (val >> 24) & 0xFF
            g = (val >> 16) & 0xFF
            b = (val >> 8) & 0xFF
            return QColor(r, g, b)
    except Exception:
        pass
    return None


class LineNumberArea(QWidget):
    """Gutter widget displaying line numbers for the CodeEditor."""

    def __init__(self, editor: 'CodeEditor'):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.line_number_paint_event(event)


class CodeEditor(QPlainTextEdit):
    """
    High-performance code editor widget with line numbering,
    current-line highlight, tab replacement, Ctrl+Wheel zoom,
    and native FreeCAD theme integration.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.line_number_area = LineNumberArea(self)
        self._geometry_highlight_lines: list[int] = []
        self._parameter_highlight_spans: list[tuple[int, int, int, int]] = []

        # Connect signals
        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)

        self.setup_appearance()
        self.update_line_number_area_width(0)

    def setup_appearance(self):
        """Configure font, tab width, and palette styling from FreeCAD."""
        font_family = _get_editor_pref("Family", "Cascadia Code")
        font_size = _get_editor_pref("FontSize", 11)
        tab_spaces = _get_editor_pref("TabSize", 4)

        font = QFont(font_family, font_size)
        font.setStyleHint(QFont.Monospace)
        self.setFont(font)

        # Tab stop width
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(' ') * tab_spaces)

        # Clean stylesheet respecting FreeCAD's active theme
        self.setStyleSheet("""
            QPlainTextEdit {
                background-color: #1e1e1e;
                color: #d4d4d4;
                border: 1px solid #333333;
                border-radius: 4px;
                selection-background-color: #264f78;
                selection-color: #ffffff;
            }
            QPlainTextEdit:focus {
                border: 1px solid #007acc;
            }
        """)

    def wheelEvent(self, event):
        """Ctrl + MouseWheel to zoom in / out."""
        if event.modifiers() == Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoomIn(1)
            elif delta < 0:
                self.zoomOut(1)
            event.accept()
        else:
            super().wheelEvent(event)

    def line_number_area_width(self):
        digits = 1
        max_blocks = max(1, self.blockCount())
        while max_blocks >= 10:
            max_blocks //= 10
            digits += 1
        space = 18 + self.fontMetrics().horizontalAdvance('9') * digits
        return max(32, space)

    def update_line_number_area_width(self, _):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), self.line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.line_number_area.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def line_number_paint_event(self, event):
        is_dark = self.palette().color(QPalette.Base).lightness() < 128
        gutter_bg = QColor("#1c1c1c") if is_dark else QColor("#f6f8fa")
        gutter_fg = QColor("#858585") if is_dark else QColor("#6e7681")
        active_fg = QColor("#ffffff") if is_dark else QColor("#1f2328")
        divider_color = QColor("#383838") if is_dark else QColor("#d0d7de")

        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), gutter_bg)

        # Crisp vertical separator line on the right edge
        painter.setPen(divider_color)
        painter.drawLine(self.line_number_area.width() - 1, event.rect().top(),
                         self.line_number_area.width() - 1, event.rect().bottom())

        curr_block_num = self.textCursor().blockNumber()

        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())

        font = self.font()
        painter.setFont(font)

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                if block_number == curr_block_num:
                    painter.setPen(active_fg)
                    bold_font = QFont(font)
                    bold_font.setBold(True)
                    painter.setFont(bold_font)
                    painter.drawText(0, top, self.line_number_area.width() - 8,
                                     self.fontMetrics().height(), Qt.AlignRight, number)
                    painter.setFont(font)
                else:
                    painter.setPen(gutter_fg)
                    painter.drawText(0, top, self.line_number_area.width() - 8,
                                     self.fontMetrics().height(), Qt.AlignRight, number)
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1

    def set_geometry_highlight_lines(
        self,
        lines: list[int],
        scroll_to_first: bool = True,
        param_spans: Optional[list[tuple[int, int, int, int]]] = None,
    ) -> None:
        """Highlight 1-based script line numbers and parameter spans for selected 3D geometry."""
        unique_lines: list[int] = []
        seen: set[int] = set()
        for ln in lines:
            if isinstance(ln, int) and ln > 0 and ln not in seen:
                seen.add(ln)
                unique_lines.append(ln)
        self._geometry_highlight_lines = unique_lines
        self._parameter_highlight_spans = list(param_spans or [])
        self.highlight_current_line()

        if scroll_to_first and unique_lines:
            self._ensure_line_visible(unique_lines[0])

    def _ensure_line_visible(self, lineno: int) -> None:
        """Scroll viewport so lineno (1-based) is centered in view without moving the text cursor."""
        doc = self.document()
        if doc is None:
            return
        block = doc.findBlockByNumber(lineno - 1)
        if not block.isValid():
            return
        vp = self.viewport()
        vbar = self.verticalScrollBar()
        if vp is None or vbar is None:
            return
        rect = self.blockBoundingGeometry(block)
        line_h = max(1.0, rect.height(), float(self.fontMetrics().lineSpacing()))
        lines_visible = max(1, int(vp.height() / line_h))
        target_val = (lineno - 1) - (lines_visible // 2)
        vbar.setValue(max(vbar.minimum(), min(vbar.maximum(), target_val)))

    def highlight_current_line(self):
        extra_selections = []
        is_dark = self.palette().color(QPalette.Base).lightness() < 128

        if not self.isReadOnly():
            selection = QTextEdit.ExtraSelection()
            # Subtle, comfortable translucent current-line highlight
            line_color = QColor(255, 255, 255, 12) if is_dark else QColor(0, 0, 0, 10)

            selection.format.setBackground(line_color)
            selection.format.setProperty(QTextFormat.FullWidthSelection, True)
            selection.cursor = self.textCursor()
            selection.cursor.clearSelection()
            extra_selections.append(selection)

        if self._geometry_highlight_lines:
            doc = self.document()
            geom_color = QColor(255, 193, 7, 85) if is_dark else QColor(255, 193, 7, 95)
            for lineno in self._geometry_highlight_lines:
                block = doc.findBlockByNumber(lineno - 1)
                if not block.isValid():
                    continue
                sel = QTextEdit.ExtraSelection()
                sel.format.setBackground(geom_color)
                sel.format.setProperty(QTextFormat.FullWidthSelection, True)
                sel.cursor = self.textCursor()
                sel.cursor.setPosition(block.position())
                sel.cursor.clearSelection()
                extra_selections.append(sel)

        if self._parameter_highlight_spans:
            doc = self.document()
            param_bg = QColor(56, 189, 248, 80) if is_dark else QColor(2, 132, 199, 65)
            param_line = QColor(56, 189, 248) if is_dark else QColor(2, 132, 199)
            for sl, sc, el, ec in self._parameter_highlight_spans:
                start_block = doc.findBlockByNumber(sl - 1)
                end_block = doc.findBlockByNumber(el - 1)
                if not start_block.isValid() or not end_block.isValid():
                    continue
                start_pos = start_block.position() + max(0, min(sc, max(0, start_block.length() - 1)))
                end_pos = end_block.position() + max(0, min(ec, max(0, end_block.length() - 1)))
                if end_pos <= start_pos:
                    continue
                sel = QTextEdit.ExtraSelection()
                sel.format.setBackground(param_bg)
                sel.format.setFontUnderline(True)
                sel.format.setUnderlineColor(param_line)
                sel.cursor = self.textCursor()
                sel.cursor.setPosition(start_pos)
                sel.cursor.setPosition(end_pos, type(sel.cursor).KeepAnchor)
                extra_selections.append(sel)

        self.setExtraSelections(extra_selections)
        self.line_number_area.update()
        if self.viewport() is not None:
            self.viewport().update()

    def keyPressEvent(self, event):
        # Auto-indent on Enter / Return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            cursor = self.textCursor()
            current_line = cursor.block().text()
            indentation = len(current_line) - len(current_line.lstrip(' '))
            super().keyPressEvent(event)
            if current_line.rstrip().endswith(':'):
                indentation += 4
            self.insertPlainText(' ' * indentation)
            return
        # Replace Tab key with 4 spaces
        elif event.key() == Qt.Key_Tab:
            self.insertPlainText("    ")
            return
        super().keyPressEvent(event)


class CustomDockTitleBar(QWidget):
    """
    Exact replica of FreeCAD's native Gui::OverlayTitleBar.
    Matches height (18px), solid dark background (#1e1e1e), centered title,
    and 3 buttons on the right matching FreeCAD's exact overlay button styling:
    OBTN_Overlay, OBTN_Float, and OBTN_Close.
    """

    def __init__(self, dock: QDockWidget):
        super().__init__(dock)
        self.dock = dock
        self.setObjectName("OverlayTitle")
        self.setFixedHeight(18)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(1, 1, 6, 1)
        layout.setSpacing(6)

        # Space out the left and center so paintEvent renders the centered title
        layout.addStretch()

        # 1. Overlay Button
        self.btn_overlay = QToolButton(self)
        self.btn_overlay.setObjectName("OBTN_Overlay")
        self.btn_overlay.setFixedSize(16, 16)
        self.btn_overlay.setToolTip(translate("PartScribe", "Toggle overlay"))
        self.btn_overlay.clicked.connect(self._toggle_floating)
        layout.addWidget(self.btn_overlay)

        # 2. Float / Undock Button
        self.btn_float = QToolButton(self)
        self.btn_float.setObjectName("OBTN_Float")
        self.btn_float.setFixedSize(16, 16)
        self.btn_float.setToolTip(translate("PartScribe", "Toggle floating window"))
        self.btn_float.clicked.connect(self._toggle_floating)
        layout.addWidget(self.btn_float)

        # 3. Close Button
        self.btn_close = QToolButton(self)
        self.btn_close.setObjectName("OBTN_Close")
        self.btn_close.setFixedSize(16, 16)
        self.btn_close.setToolTip(translate("PartScribe", "Close dock window"))
        self.btn_close.clicked.connect(self.dock.close)
        layout.addWidget(self.btn_close)

        self.dock.windowTitleChanged.connect(lambda _: self.update())
        self.apply_theme()

    def apply_theme(self):
        is_dark = True
        try:
            is_dark = self.palette().color(QPalette.Window).lightness() < 128
        except Exception:
            pass

        if is_dark:
            bg_bar = "#1e1e1e"
            btn_bg = "#262626"
            btn_border = "#141414"
            btn_hover_bg = "#383838"
            btn_hover_border = "#202020"
            btn_pressed_bg = "#1a1a1a"
            btn_pressed_border = "#0d0d0d"
        else:
            bg_bar = "#e0e0e0"
            btn_bg = "#d4d4d4"
            btn_border = "#a8a8a8"
            btn_hover_bg = "#c8c8c8"
            btn_hover_border = "#909090"
            btn_pressed_bg = "#b8b8b8"
            btn_pressed_border = "#787878"

        self.setStyleSheet(f"""
            QWidget#OverlayTitle {{
                background-color: {bg_bar};
            }}
            QToolButton {{
                background-color: {btn_bg};
                border: 1px solid {btn_border};
                border-radius: 3px;
                padding: 2px;
                margin: 0px;
            }}
            QToolButton:hover {{
                background-color: {btn_hover_bg};
                border: 1px solid {btn_hover_border};
            }}
            QToolButton:pressed {{
                background-color: {btn_pressed_bg};
                border: 1px solid {btn_pressed_border};
            }}
            QToolButton#OBTN_Overlay {{
                image: url({ICON_DOCK_OVERLAY});
            }}
            QToolButton#OBTN_Overlay:hover {{
                image: url({ICON_DOCK_OVERLAY_HOVER});
            }}
            QToolButton#OBTN_Float {{
                image: url({ICON_DOCK_FLOAT});
            }}
            QToolButton#OBTN_Float:hover {{
                image: url({ICON_DOCK_FLOAT_HOVER});
            }}
            QToolButton#OBTN_Close {{
                image: url({ICON_DOCK_CLOSE});
            }}
        """)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing)

        is_dark = True
        try:
            is_dark = self.palette().color(QPalette.Window).lightness() < 128
        except Exception:
            pass

        painter.setPen(QColor("#ffffff" if is_dark else "#000000"))
        font = QFont("Segoe UI", 9)
        font.setBold(False)
        painter.setFont(font)

        title = self.dock.windowTitle() or "PartScribe"
        # Center horizontally and vertically across the title bar
        painter.drawText(self.rect(), Qt.AlignCenter, title)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._toggle_floating()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def _toggle_floating(self):
        self.dock.setFloating(not self.dock.isFloating())


class _PartScribeDocumentObserver:
    """FreeCAD document observer that notifies PartScribeEditorDock of 3D model edits."""

    _IGNORED_PROPS = frozenset({"Visibility", "ViewObject", "Proxy"})

    def __init__(self, dock: "PartScribeEditorDock"):
        self._dock_ref = weakref.ref(dock)

    def _is_active_doc(self, doc) -> bool:
        if doc is None or App is None or App.ActiveDocument is None:
            return True
        doc_name = getattr(doc, "Name", None)
        active_name = getattr(App.ActiveDocument, "Name", None)
        if doc_name is not None and active_name is not None:
            return doc_name == active_name
        return doc == App.ActiveDocument

    def _notify(self, doc=None, check_active: bool = True):
        dock = self._dock_ref()
        if dock is None:
            return
        if check_active and not self._is_active_doc(doc):
            return
        dock.on_model_change_detected()

    def slotCreatedDocument(self, doc):
        self._notify(doc, check_active=False)

    def slotActivateDocument(self, doc):
        self._notify(doc, check_active=False)

    def slotFinishRestoreDocument(self, doc):
        self._notify(doc, check_active=False)

    def slotDeletedDocument(self, doc):
        dock = self._dock_ref()
        if dock is not None and doc is not None:
            dock.on_document_deleted(getattr(doc, "Name", None))
        self._notify(None, check_active=False)

    def slotRecomputedDocument(self, doc):
        self._notify(doc)

    def slotRecomputedObject(self, obj):
        self._notify(getattr(obj, "Document", None))

    def slotCreatedObject(self, obj):
        self._notify(getattr(obj, "Document", None))

    def slotDeletedObject(self, obj):
        self._notify(getattr(obj, "Document", None))


class _PartScribeSelectionObserver:
    """FreeCAD selection observer that highlights corresponding script lines when 3D geometry is selected."""

    def __init__(self, dock: "PartScribeEditorDock"):
        self._dock_ref = weakref.ref(dock)

    def _notify(self, doc_name="", obj_name="", sub_name="", pos=None, cleared: bool = False):
        dock = self._dock_ref()
        if dock is not None:
            dock.on_3d_selection_changed(doc_name, obj_name, sub_name, pos, cleared=cleared)

    def addSelection(self, doc_name, obj_name, sub_name, pos=None):
        self._notify(doc_name, obj_name, sub_name, pos, cleared=False)

    def removeSelection(self, doc_name, obj_name, sub_name):
        self._notify(doc_name, obj_name, sub_name, None, cleared=False)

    def setSelection(self, doc_name):
        self._notify(doc_name, "", "", None, cleared=False)

    def clearSelection(self, doc_name=""):
        self._notify(doc_name, "", "", None, cleared=True)

    def slotChangedObject(self, obj, prop):
        if prop in self._IGNORED_PROPS:
            return
        self._notify(getattr(obj, "Document", None))

    def slotUndoDocument(self, doc):
        self._notify(doc)

    def slotRedoDocument(self, doc):
        self._notify(doc)


class _CircularSpinner(QWidget):
    """Compact theme-aware circular activity indicator styled for FreeCAD."""

    _NUM_SPOKES = 8

    def __init__(self, parent=None, size: int = 14):
        super().__init__(parent)
        self._step = 0
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(75)
        self._timer.timeout.connect(self._advance)
        self.hide()

    def _advance(self):
        self._step = (self._step + 1) % self._NUM_SPOKES
        self.update()

    def start(self):
        """Show and start animating the activity indicator."""
        self._step = 0
        self.show()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self):
        """Stop animating and hide the activity indicator."""
        if self._timer.isActive():
            self._timer.stop()
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        pal = self.palette()
        base_color = QColor(pal.color(QPalette.WindowText))
        if not base_color.isValid():
            base_color = QColor("#cccccc")

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        outer_r = min(cx, cy) - 1.5
        inner_r = outer_r * 0.45

        painter.translate(cx, cy)
        for i in range(self._NUM_SPOKES):
            painter.save()
            painter.rotate(i * (360.0 / self._NUM_SPOKES))
            # Fade trailing spokes behind the active step
            dist = (self._step - i) % self._NUM_SPOKES
            alpha = max(45, int(235 * (1.0 - dist / self._NUM_SPOKES)))
            color = QColor(base_color)
            color.setAlpha(alpha)
            painter.setPen(QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QtCore.QPointF(0, -inner_r), QtCore.QPointF(0, -outer_r))
            painter.restore()


class PartScribeEditorDock(QDockWidget):
    """
    Main Dock Widget housing the PartScribe procedural modeling workspace.
    Adopts native FreeCAD QToolBar, FreeCAD theme palette, icons, and commands.
    """

    def __init__(self, parent=None):
        super().__init__("PartScribe", parent)
        self.setObjectName("PartScribeScriptingDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self.current_filepath: Optional[str] = None
        self.is_modified: bool = False

        # Live model-to-script sync state and loop guards
        self._is_executing_script: bool = False
        self._is_auto_decompiling: bool = False
        self._updating_editor_programmatically: bool = False
        self._ignore_observer_until: float = 0.0
        self._pending_model_sync: bool = False
        self._has_model_synced: bool = False
        self._active_doc_name: Optional[str] = None
        self._doc_scripts: dict[str, dict[str, Any]] = {}
        self._doc_observer: Optional[_PartScribeDocumentObserver] = None
        self._sel_observer: Optional[_PartScribeSelectionObserver] = None

        # Live Sync debouncing timer (Code -> 3D Model)
        self.live_timer = QTimer(self)
        self.live_timer.setSingleShot(True)
        self.live_timer.setInterval(450)
        self.live_timer.timeout.connect(self.on_live_sync_trigger)

        # Live Model Updates debouncing timer (3D Model -> Script)
        self.model_sync_timer = QTimer(self)
        self.model_sync_timer.setSingleShot(True)
        self.model_sync_timer.setInterval(400)
        self.model_sync_timer.timeout.connect(self.on_model_sync_trigger)

        self.setup_ui()
        self.setup_shortcuts()
        self.load_default_script()
        self._register_doc_observer()
        self._register_sel_observer()

        # Custom header matching FreeCAD's Model panel header
        self.title_bar = CustomDockTitleBar(self)
        self.setTitleBarWidget(self.title_bar)
        self.update_dock_title()

    def setup_ui(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Container styling conforming to FreeCAD's native top bar aesthetic
        container.setStyleSheet(f"""
            QToolBar {{
                background-color: #191919;
                border: none;
                border-bottom: 1px solid #282828;
                spacing: 2px;
                padding: 2px 4px;
            }}
            QToolBar::separator {{
                width: 1px;
                background-color: #383838;
                margin: 3px 4px;
            }}
            QToolButton {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
                padding: 2px;
                margin: 0px;
            }}
            QToolButton:hover {{
                background-color: rgba(255, 255, 255, 0.08);
                border: 1px solid rgba(255, 255, 255, 0.16);
            }}
            QToolButton:pressed {{
                background-color: rgba(0, 0, 0, 0.25);
                border: 1px solid rgba(0, 0, 0, 0.4);
            }}
            QToolButton:checked {{
                background-color: rgba(56, 139, 253, 0.22);
                border: 1px solid rgba(56, 139, 253, 0.5);
            }}
            QToolButton#BtnLive:checked {{
                background-color: rgba(234, 179, 8, 0.22);
                border: 1px solid rgba(234, 179, 8, 0.5);
            }}
            QToolButton#BtnBody:checked {{
                background-color: rgba(14, 165, 233, 0.22);
                border: 1px solid rgba(14, 165, 233, 0.5);
            }}
            QToolButton#BtnAutoSync:checked {{
                background-color: rgba(34, 197, 94, 0.22);
                border: 1px solid rgba(34, 197, 94, 0.5);
            }}
            QToolButton#BtnTemplates, QToolButton#BtnExport {{
                padding-left: 2px;
                padding-right: 15px;
            }}
            QToolButton::menu-indicator {{
                image: url({ICON_MENU_ARROW});
                subcontrol-origin: padding;
                subcontrol-position: center right;
                right: 3px;
                width: 9px;
                height: 6px;
            }}
            QMenu {{
                background-color: #222222;
                color: #e0e0e0;
                border: 1px solid #383838;
                padding: 4px;
            }}
            QMenu::item {{
                padding: 5px 18px 5px 22px;
                border-radius: 2px;
            }}
            QMenu::item:selected {{
                background-color: #264f78;
                color: #ffffff;
            }}
            QSplitter::handle:vertical {{
                background-color: #2c2c2c;
                height: 3px;
            }}
        """)

        # =====================================================================
        # Header Toolbar (Ranked Left-to-Right from Most-Used to Least-Used)
        # =====================================================================
        self.toolbar = QToolBar("PartScribe Toolbar", container)
        self.toolbar.setIconSize(QSize(20, 20))
        self.toolbar.setMovable(False)

        # 1. Primary Execution Action: Run (#1 Most Used - Far Left)
        self.btn_run = QToolButton()
        self.btn_run.setObjectName("BtnRun")
        self.btn_run.setIcon(QIcon(ICON_RUN))
        self.btn_run.setToolTip(translate("PartScribe", "Executes the active script (Alt+P or Ctrl+Return)"))
        self.btn_run.clicked.connect(self.execute_script)
        self.toolbar.addWidget(self.btn_run)

        # 2. Live Sync (#2 Most Used Toggle)
        self.btn_live = QToolButton()
        self.btn_live.setObjectName("BtnLive")
        self.btn_live.setIcon(QIcon(ICON_LIVE))
        self.btn_live.setCheckable(True)
        self.btn_live.setToolTip(translate("PartScribe", "Automatically re-executes the script as you type"))
        self.btn_live.toggled.connect(self.on_live_toggle)
        self.toolbar.addWidget(self.btn_live)

        # 3. PartDesign Body Output (#3 Most Used CAD Mode)
        self.btn_body = QToolButton()
        self.btn_body.setObjectName("BtnBody")
        self.btn_body.setIcon(QIcon(ICON_TO_BODY))
        self.btn_body.setCheckable(True)
        self.btn_body.setChecked(True)
        self.btn_body.setToolTip(translate("PartScribe", "Wraps output solids into active PartDesign Body container"))
        self.toolbar.addWidget(self.btn_body)

        # 4. Model Decompiler Action (Generate Script from Model)
        self.btn_decompile = QToolButton()
        self.btn_decompile.setObjectName("BtnDecompile")
        self.btn_decompile.setIcon(QIcon(ICON_DECOMPILE))
        self.btn_decompile.setToolTip(translate("PartScribe", "Decompile 3D model into procedural Python code (Ctrl+Shift+D). Auto-decompiles entire model if nothing is selected."))
        self.btn_decompile.clicked.connect(self.decompile_model_to_editor)
        self.toolbar.addWidget(self.btn_decompile)

        # 4b. Live Model Updates Toggle (3D Model -> Script)
        self.btn_auto_sync = QToolButton()
        self.btn_auto_sync.setObjectName("BtnAutoSync")
        self.btn_auto_sync.setIcon(QIcon(ICON_AUTO_SYNC))
        self.btn_auto_sync.setCheckable(True)
        self.btn_auto_sync.setChecked(True)
        self.btn_auto_sync.setToolTip(translate("PartScribe", "Live Model Updates: automatically generates and updates the script when the 3D model changes"))
        self.btn_auto_sync.toggled.connect(self.on_auto_sync_toggle)
        self.toolbar.addWidget(self.btn_auto_sync)

        # 5. OpenSCAD Transpiler Action
        self.btn_scad = QToolButton()
        self.btn_scad.setObjectName("BtnOpenSCAD")
        self.btn_scad.setIcon(QIcon(ICON_OPENSCAD))
        self.btn_scad.setToolTip(translate("PartScribe", "Convert OpenSCAD script to PartScribe Python (Ctrl+Shift+O)"))
        self.btn_scad.clicked.connect(self.convert_openscad_to_python)
        self.toolbar.addWidget(self.btn_scad)

        self.btn_normalize = QToolButton()
        self.btn_normalize.setObjectName("BtnNormalize")
        self.btn_normalize.setIcon(QIcon(ICON_NORMALIZE))
        self.btn_normalize.setToolTip(translate("PartScribe", "Normalize script to canonical PartScribe format (Ctrl+Shift+N)"))
        self.btn_normalize.clicked.connect(self.normalize_editor_script)
        self.toolbar.addWidget(self.btn_normalize)

        self.toolbar.addSeparator()

        # 5. Templates & Recipes Dropdown (#5 Preset Geometry Generator)
        self.btn_templates = QToolButton()
        self.btn_templates.setObjectName("BtnTemplates")
        self.btn_templates.setIcon(QIcon(ICON_TEMPLATES))
        self.btn_templates.setToolTip(translate("PartScribe", "Loads pre-made procedural CAD scripts and recipes"))
        self.btn_templates.setPopupMode(QToolButton.InstantPopup)
        self.setup_templates_menu()
        self.toolbar.addWidget(self.btn_templates)

        self.toolbar.addSeparator()

        # 5. File Operations: Save, Open, New (Ordered by active coding frequency)
        self.btn_save = QToolButton()
        self.btn_save.setIcon(QIcon(ICON_SAVE))
        self.btn_save.setToolTip(translate("PartScribe", "Saves the active script to disk (Ctrl+S)"))
        self.btn_save.clicked.connect(self.save_script)
        self.toolbar.addWidget(self.btn_save)

        self.btn_open = QToolButton()
        self.btn_open.setIcon(QIcon(ICON_OPEN))
        self.btn_open.setToolTip(translate("PartScribe", "Opens a script from disk (Ctrl+O)"))
        self.btn_open.clicked.connect(self.open_script)
        self.toolbar.addWidget(self.btn_open)

        self.btn_new = QToolButton()
        self.btn_new.setIcon(QIcon(ICON_NEW))
        self.btn_new.setToolTip(translate("PartScribe", "Creates a new blank script (Ctrl+N)"))
        self.btn_new.clicked.connect(self.new_script)
        self.toolbar.addWidget(self.btn_new)

        self.toolbar.addSeparator()

        # 6. Export Model Dropdown (Post-Modeling Action)
        self.btn_export = QToolButton()
        self.btn_export.setObjectName("BtnExport")
        self.btn_export.setIcon(QIcon(ICON_EXPORT))
        self.btn_export.setToolTip(translate("PartScribe", "Exports active 3D model to STEP, STL, or OBJ format"))
        self.btn_export.setPopupMode(QToolButton.InstantPopup)
        self.setup_export_menu()
        self.toolbar.addWidget(self.btn_export)

        self.toolbar.addSeparator()

        # 7. Search / Find (Code Navigation)
        self.btn_find_toggle = QToolButton()
        self.btn_find_toggle.setIcon(QIcon(ICON_FIND))
        self.btn_find_toggle.setToolTip(translate("PartScribe", "Searches text in code (Ctrl+F)"))
        self.btn_find_toggle.clicked.connect(self.toggle_find_bar)
        self.toolbar.addWidget(self.btn_find_toggle)

        layout.addWidget(self.toolbar)

        # =====================================================================
        # 2. In-Editor Find Bar (Toggle with Ctrl+F)
        # =====================================================================
        self.find_container = QWidget()
        find_layout = QHBoxLayout(self.find_container)
        find_layout.setContentsMargins(2, 2, 2, 2)
        find_layout.setSpacing(4)

        find_lbl = QLabel(translate("PartScribe", "Find:"))
        find_layout.addWidget(find_lbl)

        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText(translate("PartScribe", "Search code..."))
        self.find_input.returnPressed.connect(self.find_next)
        find_layout.addWidget(self.find_input)

        self.btn_find_next = QPushButton(translate("PartScribe", "Next"))
        self.btn_find_next.clicked.connect(self.find_next)
        find_layout.addWidget(self.btn_find_next)

        self.btn_find_prev = QPushButton(translate("PartScribe", "Prev"))
        self.btn_find_prev.clicked.connect(self.find_prev)
        find_layout.addWidget(self.btn_find_prev)

        self.btn_find_close = QPushButton("✕")
        self.btn_find_close.setToolTip(translate("PartScribe", "Closes find bar (Esc)"))
        self.btn_find_close.setMaximumWidth(28)
        self.btn_find_close.clicked.connect(self.toggle_find_bar)
        find_layout.addWidget(self.btn_find_close)

        self.find_container.hide()
        layout.addWidget(self.find_container)

        # =====================================================================
        # 3. Splitter: Code Editor (top) & Collapsible Console Drawer (bottom)
        # =====================================================================
        splitter = QSplitter(Qt.Vertical)

        # Code Editor
        self.editor = CodeEditor(self)
        is_dark = self.editor.palette().color(QPalette.Base).lightness() < 128
        self.highlighter = PythonHighlighter(self.editor.document(), is_dark=is_dark)
        self.editor.textChanged.connect(self.on_text_changed)
        self.editor.cursorPositionChanged.connect(self.update_cursor_position)
        splitter.addWidget(self.editor)

        # Output / Console Log Area (Collapsible Drawer)
        log_container = QWidget()
        log_layout = QVBoxLayout(log_container)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.setSpacing(1)

        # Console Header with Drawer Toggle Chevron
        console_header = QHBoxLayout()
        console_header.setContentsMargins(2, 2, 2, 0)

        self.btn_console_drawer_title = QToolButton()
        self.btn_console_drawer_title.setText(translate("PartScribe", "▲ Console Output"))
        self.btn_console_drawer_title.setToolTip(translate("PartScribe", "Expands or collapses output console (Ctrl+` or F8)"))
        self.btn_console_drawer_title.setStyleSheet("border: none; background: transparent; color: #999999; font-weight: 500; font-size: 11px;")
        self.btn_console_drawer_title.clicked.connect(self.toggle_console_drawer)
        console_header.addWidget(self.btn_console_drawer_title)

        console_header.addStretch()

        self.btn_clear_console = QToolButton()
        self.btn_clear_console.setText(translate("PartScribe", "Clear Log"))
        self.btn_clear_console.setToolTip(translate("PartScribe", "Clears the console output log"))
        self.btn_clear_console.clicked.connect(lambda: self.console_output.clear())
        console_header.addWidget(self.btn_clear_console)

        log_layout.addLayout(console_header)

        self.console_output = QPlainTextEdit()
        self.console_output.setReadOnly(True)
        self.console_output.setMaximumHeight(130)
        self.console_output.setFont(QFont("Cascadia Code", 9))
        self.console_output.setStyleSheet("""
            QPlainTextEdit {
                background-color: #161616;
                color: #b0bec5;
                border: 1px solid #2e2e2e;
                border-radius: 4px;
                padding: 2px;
            }
        """)
        # By default start collapsed so editor has maximum vertical space!
        self.console_output.hide()
        log_layout.addWidget(self.console_output)

        splitter.addWidget(log_container)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 0)

        layout.addWidget(splitter)

        # =====================================================================
        # 4. Bottom Status / Coordinate Bar
        # =====================================================================
        status_bar = QHBoxLayout()
        status_bar.setContentsMargins(4, 2, 4, 2)
        status_bar.setSpacing(6)

        self.run_spinner = _CircularSpinner(container, size=14)
        status_bar.addWidget(self.run_spinner)

        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet("color: #888888; font-size: 11px;")
        status_bar.addWidget(self.status_label)

        status_bar.addStretch()

        self.cursor_pos_label = QLabel("Ln 1, Col 1")
        self.cursor_pos_label.setStyleSheet("color: #888888; font-size: 11px; padding-right: 4px;")
        status_bar.addWidget(self.cursor_pos_label)

        layout.addLayout(status_bar)
        self.setWidget(container)

    def setup_shortcuts(self):
        # Execution shortcuts
        self.sc_alt_p = QShortcut(QKeySequence("Alt+P"), self)
        self.sc_alt_p.activated.connect(self.execute_script)

        self.sc_ctrl_ret = QShortcut(QKeySequence("Ctrl+Return"), self)
        self.sc_ctrl_ret.activated.connect(self.execute_script)

        # File I/O shortcuts
        self.sc_ctrl_s = QShortcut(QKeySequence("Ctrl+S"), self)
        self.sc_ctrl_s.activated.connect(self.save_script)

        self.sc_ctrl_o = QShortcut(QKeySequence("Ctrl+O"), self)
        self.sc_ctrl_o.activated.connect(self.open_script)

        self.sc_ctrl_n = QShortcut(QKeySequence("Ctrl+N"), self)
        self.sc_ctrl_n.activated.connect(self.new_script)

        # Decompile shortcut
        self.sc_decompile = QShortcut(QKeySequence("Ctrl+Shift+D"), self)
        self.sc_decompile.activated.connect(self.decompile_model_to_editor)

        # OpenSCAD Convert shortcut
        self.sc_openscad = QShortcut(QKeySequence("Ctrl+Shift+O"), self)
        self.sc_openscad.activated.connect(self.convert_openscad_to_python)

        self.sc_normalize = QShortcut(QKeySequence("Ctrl+Shift+N"), self)
        self.sc_normalize.activated.connect(self.normalize_editor_script)

        # Find shortcut
        self.sc_ctrl_f = QShortcut(QKeySequence("Ctrl+F"), self)
        self.sc_ctrl_f.activated.connect(self.toggle_find_bar)

        # Output console drawer shortcuts
        self.sc_console_backtick = QShortcut(QKeySequence("Ctrl+`"), self)
        self.sc_console_backtick.activated.connect(self.toggle_console_drawer)

        self.sc_console_f8 = QShortcut(QKeySequence("F8"), self)
        self.sc_console_f8.activated.connect(self.toggle_console_drawer)

        # Zoom shortcuts
        self.sc_zoom_in = QShortcut(QKeySequence("Ctrl+="), self)
        self.sc_zoom_in.activated.connect(lambda: self.editor.zoomIn(1))

        self.sc_zoom_out = QShortcut(QKeySequence("Ctrl+-"), self)
        self.sc_zoom_out.activated.connect(lambda: self.editor.zoomOut(1))

    def setup_export_menu(self):
        menu = QMenu(self)

        act_step = QAction(translate("PartScribe", "Export to STEP (.step)..."), self)
        act_step.setIcon(QIcon(ICON_EXPORT))
        act_step.triggered.connect(lambda: self.export_model("step"))
        menu.addAction(act_step)

        act_stl = QAction(translate("PartScribe", "Export to STL (.stl)..."), self)
        act_stl.setIcon(QIcon(ICON_EXPORT))
        act_stl.triggered.connect(lambda: self.export_model("stl"))
        menu.addAction(act_stl)

        act_obj = QAction(translate("PartScribe", "Export to OBJ (.obj)..."), self)
        act_obj.setIcon(QIcon(ICON_EXPORT))
        act_obj.triggered.connect(lambda: self.export_model("obj"))
        menu.addAction(act_obj)

        self.btn_export.setMenu(menu)

    def update_cursor_position(self):
        cursor = self.editor.textCursor()
        line = cursor.blockNumber() + 1
        col = cursor.columnNumber() + 1
        self.cursor_pos_label.setText(f"Ln {line}, Col {col}")

    # --- File Management ---

    def new_script(self):
        if self.is_modified:
            ret = QMessageBox.question(
                self, "Unsaved Changes",
                "Current script has unsaved changes. Clear anyway?",
                QMessageBox.Yes | QMessageBox.No
            )
            if ret != QMessageBox.Yes:
                return

        self._set_editor_text_programmatically("")
        self.current_filepath = None
        self.is_modified = False
        self.update_dock_title()
        self.status_label.setText("New blank script created.")

    def open_script(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Open Script", "",
            "Python Scripts (*.py);;CAD Scripts (*.scad *.py);;All Files (*)"
        )
        if not filepath:
            return

        try:
            with open(filepath, "r", encoding="utf-8") as f:
                code = f.read()
            self._set_editor_text_programmatically(code)
            self.current_filepath = filepath
            self.is_modified = False
            self.update_dock_title()
            self.status_label.setText(f"Opened: {os.path.basename(filepath)}")
            self.console_output.appendPlainText(f"[PartScribe] Opened file: {filepath}")
        except Exception as e:
            QMessageBox.critical(self, "Open Error", f"Could not open file: {e}")

    def save_script(self):
        if not self.current_filepath:
            return self.save_script_as()

        try:
            with open(self.current_filepath, "w", encoding="utf-8") as f:
                f.write(self.editor.toPlainText())
            self.is_modified = False
            self.update_dock_title()
            self.status_label.setText(f"Saved: {os.path.basename(self.current_filepath)}")
            self.console_output.appendPlainText(f"[PartScribe] Saved to: {self.current_filepath}")
            return True
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Could not save file: {e}")
            return False

    def save_script_as(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Save Script As", self.current_filepath or "my_model.py",
            "Python Scripts (*.py);;All Files (*)"
        )
        if not filepath:
            return False

        if not filepath.endswith(".py"):
            filepath += ".py"

        self.current_filepath = filepath
        return self.save_script()

    def update_dock_title(self):
        star = " *" if self.is_modified else ""
        if self.current_filepath:
            self.setWindowTitle(f"PartScribe - {os.path.basename(self.current_filepath)}{star}")
        else:
            self.setWindowTitle(f"PartScribe{star}")

    # --- Find Bar ---

    def toggle_find_bar(self):
        if self.find_container.isVisible():
            self.find_container.hide()
            self.editor.setFocus()
        else:
            self.find_container.show()
            self.find_input.setFocus()
            self.find_input.selectAll()

    def find_next(self):
        query = self.find_input.text()
        if not query:
            return
        found = self.editor.find(query)
        if not found:
            # Wrap around from top
            cursor = self.editor.textCursor()
            cursor.movePosition(cursor.Start)
            self.editor.setTextCursor(cursor)
            found = self.editor.find(query)
        if not found:
            self.status_label.setText(f"Find: '{query}' not found.")

    def find_prev(self):
        query = self.find_input.text()
        if not query:
            return
        found = self.editor.find(query, QTextEdit.FindBackward)
        if not found:
            cursor = self.editor.textCursor()
            cursor.movePosition(cursor.End)
            self.editor.setTextCursor(cursor)
            self.editor.find(query, QTextEdit.FindBackward)

    # --- Console Drawer Management ---

    def toggle_console_drawer(self):
        """Toggle console output drawer visibility to maximize vertical code space."""
        if not self.console_output.isHidden():
            self.console_output.hide()
            self.btn_console_drawer_title.setText("▲ Console Output")
        else:
            self.console_output.show()
            self.btn_console_drawer_title.setText("▼ Console Output")

    # --- Direct Model Export ---

    def export_model(self, fmt: str):
        if App is None or App.ActiveDocument is None:
            QMessageBox.warning(self, "Export", "No active document or objects to export.")
            return

        doc = App.ActiveDocument
        target_obj = None

        # Check GUI selection first
        try:
            if Gui and Gui.Selection:
                sel = Gui.Selection.getSelection()
                if sel and hasattr(sel[0], "Shape"):
                    target_obj = sel[0]
        except Exception:
            pass

        # Fallback to latest shape object in document
        if target_obj is None:
            for o in reversed(doc.Objects):
                if hasattr(o, "Shape"):
                    target_obj = o
                    break

        if target_obj is None or not hasattr(target_obj, "Shape"):
            QMessageBox.warning(self, "Export", "No 3D solid or shape found to export.")
            return

        filter_str = {
            "step": "STEP Files (*.step *.stp);;All Files (*)",
            "stl": "STL 3D Mesh (*.stl);;All Files (*)",
            "obj": "Wavefront OBJ (*.obj);;All Files (*)"
        }.get(fmt, "All Files (*)")

        default_name = f"{target_obj.Name}.{fmt}"
        filepath, _ = QFileDialog.getSaveFileName(self, f"Export as {fmt.upper()}", default_name, filter_str)
        if not filepath:
            return

        try:
            import partscribe
            wrapper = partscribe.ShapeWrapper(target_obj.Shape)
            if fmt == "step":
                success = wrapper.export_step(filepath)
            elif fmt == "stl":
                success = wrapper.export_stl(filepath)
            elif fmt == "obj":
                success = wrapper.export_obj(filepath)
            else:
                success = False

            if success:
                self.status_label.setText(f"Exported {fmt.upper()}: {os.path.basename(filepath)}")
                self.console_output.appendPlainText(f"[PartScribe] Successfully exported: {filepath}")
            else:
                self.status_label.setText("Export failed.")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Export failed: {e}")

    # --- Presets & Execution ---

    def on_text_changed(self):
        if self._updating_editor_programmatically:
            return
        self.editor.set_geometry_highlight_lines([], scroll_to_first=False)
        if not self.is_modified:
            self.is_modified = True
            self.update_dock_title()
        if self.btn_live.isChecked():
            self.live_timer.start()

    def _set_editor_text_programmatically(self, text: str):
        """Replace editor contents without marking the script modified or triggering Live Sync."""
        vbar = self.editor.verticalScrollBar()
        scroll_val = vbar.value() if vbar is not None else 0
        self._updating_editor_programmatically = True
        try:
            self.editor.setPlainText(text)
            if vbar is not None:
                vbar.setValue(min(scroll_val, vbar.maximum()))
        finally:
            self._updating_editor_programmatically = False

    def _register_doc_observer(self):
        """Register the FreeCAD document observer if not already attached."""
        if App is None or not hasattr(App, "addDocumentObserver"):
            return
        if self._doc_observer is None:
            self._doc_observer = _PartScribeDocumentObserver(self)
            try:
                App.addDocumentObserver(self._doc_observer)
            except Exception:
                self._doc_observer = None

    def _register_sel_observer(self):
        """Register the FreeCAD 3D selection observer if not already attached."""
        if Gui is None or not hasattr(Gui, "Selection") or not hasattr(Gui.Selection, "addObserver"):
            return
        if self._sel_observer is None:
            self._sel_observer = _PartScribeSelectionObserver(self)
            try:
                Gui.Selection.addObserver(self._sel_observer)
            except Exception:
                self._sel_observer = None

    def _unregister_sel_observer(self):
        """Detach the FreeCAD 3D selection observer if attached."""
        if self._sel_observer is not None and Gui is not None and hasattr(Gui, "Selection") and hasattr(Gui.Selection, "removeObserver"):
            try:
                Gui.Selection.removeObserver(self._sel_observer)
            except Exception:
                pass
        self._sel_observer = None

    def on_3d_selection_changed(
        self,
        doc_name: str = "",
        obj_name: str = "",
        sub_name: str = "",
        pos: Any = None,
        cleared: bool = False,
    ) -> None:
        """Highlight script lines corresponding to the currently selected 3D geometry."""
        if cleared:
            self.editor.set_geometry_highlight_lines([], scroll_to_first=False)
            return

        if App is not None and getattr(App, "ActiveDocument", None) is not None and doc_name:
            active_name = getattr(App.ActiveDocument, "Name", None)
            if active_name and doc_name != active_name:
                return

        try:
            import partscribe.core as _ps_core
        except Exception:
            return

        resolver_multi = getattr(_ps_core, "resolve_selection_to_lines", None)
        resolver_single = getattr(_ps_core, "resolve_selection_to_line", None)
        if resolver_multi is None and resolver_single is None:
            return

        def _resolve(d_n, o_n, s_n, p_t):
            if resolver_multi is not None:
                return resolver_multi(d_n, o_n, s_n, pos=p_t)
            ln = resolver_single(d_n, o_n, s_n, pos=p_t)
            return [ln] if ln is not None else []

        lines: list[int] = []
        used_sel_ex = False
        if Gui is not None and hasattr(Gui, "Selection") and hasattr(Gui.Selection, "getSelectionEx"):
            try:
                sel_ex_list = (
                    Gui.Selection.getSelectionEx(doc_name)
                    if doc_name
                    else Gui.Selection.getSelectionEx()
                )
                if sel_ex_list:
                    used_sel_ex = True
                for sel_ex in sel_ex_list:
                    sel_obj = getattr(sel_ex, "Object", None)
                    o_name = getattr(sel_obj, "Name", "") or getattr(sel_ex, "ObjectName", "")
                    if not o_name:
                        continue
                    d_name = getattr(getattr(sel_obj, "Document", None), "Name", "") or doc_name
                    sub_names = list(getattr(sel_ex, "SubElementNames", []) or [])
                    picked_pts = list(getattr(sel_ex, "PickedPoints", []) or [])
                    if sub_names:
                        for idx, s_name in enumerate(sub_names):
                            pt = picked_pts[idx] if idx < len(picked_pts) else None
                            if pt is not None and hasattr(pt, "x"):
                                pt = (pt.x, pt.y, pt.z)
                            lines.extend(_resolve(d_name, o_name, s_name, pt))
                    else:
                        lines.extend(_resolve(d_name, o_name, "", None))
            except Exception:
                used_sel_ex = False

        if not used_sel_ex and obj_name:
            pt = pos
            if pt is not None and hasattr(pt, "x"):
                pt = (pt.x, pt.y, pt.z)
            lines.extend(_resolve(doc_name, obj_name, sub_name, pt))

        param_spans = []
        if lines and hasattr(_ps_core, "extract_parameter_spans"):
            param_spans = _ps_core.extract_parameter_spans(self.editor.toPlainText(), lines)

        self.editor.set_geometry_highlight_lines(
            lines,
            scroll_to_first=bool(lines),
            param_spans=param_spans,
        )

    def _unregister_doc_observer(self):
        """Detach the FreeCAD document observer if attached."""
        if self._doc_observer is not None and App is not None and hasattr(App, "removeDocumentObserver"):
            try:
                App.removeDocumentObserver(self._doc_observer)
            except Exception:
                pass
        self._doc_observer = None

    def _register_sel_observer(self):
        """Register the FreeCAD 3D selection observer if not already attached."""
        if Gui is None or not hasattr(Gui, "Selection") or not hasattr(Gui.Selection, "addObserver"):
            return
        if self._sel_observer is None:
            self._sel_observer = _PartScribeSelectionObserver(self)
            try:
                Gui.Selection.addObserver(self._sel_observer)
            except Exception:
                self._sel_observer = None

    def _unregister_sel_observer(self):
        """Detach the FreeCAD 3D selection observer if attached."""
        if self._sel_observer is not None and Gui is not None and hasattr(Gui, "Selection") and hasattr(Gui.Selection, "removeObserver"):
            try:
                Gui.Selection.removeObserver(self._sel_observer)
            except Exception:
                pass
        self._sel_observer = None

    def on_3d_selection_changed(
        self,
        doc_name: str = "",
        obj_name: str = "",
        sub_name: str = "",
        pos: Any = None,
        cleared: bool = False,
    ) -> None:
        """Highlight script lines corresponding to the currently selected 3D geometry."""
        if cleared:
            self.editor.set_geometry_highlight_lines([], scroll_to_first=False)
            return

        if App is not None and getattr(App, "ActiveDocument", None) is not None and doc_name:
            active_name = getattr(App.ActiveDocument, "Name", None)
            if active_name and doc_name != active_name:
                return

        try:
            import partscribe.core as _ps_core
        except Exception:
            return

        resolver_multi = getattr(_ps_core, "resolve_selection_to_lines", None)
        resolver_single = getattr(_ps_core, "resolve_selection_to_line", None)
        if resolver_multi is None and resolver_single is None:
            return

        def _resolve(d_n, o_n, s_n, p_t):
            if resolver_multi is not None:
                return resolver_multi(d_n, o_n, s_n, pos=p_t)
            ln = resolver_single(d_n, o_n, s_n, pos=p_t)
            return [ln] if ln is not None else []

        lines: list[int] = []
        used_sel_ex = False
        if Gui is not None and hasattr(Gui, "Selection") and hasattr(Gui.Selection, "getSelectionEx"):
            try:
                sel_ex_list = (
                    Gui.Selection.getSelectionEx(doc_name)
                    if doc_name
                    else Gui.Selection.getSelectionEx()
                )
                if sel_ex_list:
                    used_sel_ex = True
                for sel_ex in sel_ex_list:
                    sel_obj = getattr(sel_ex, "Object", None)
                    o_name = getattr(sel_obj, "Name", "") or getattr(sel_ex, "ObjectName", "")
                    if not o_name:
                        continue
                    d_name = getattr(getattr(sel_obj, "Document", None), "Name", "") or doc_name
                    sub_names = list(getattr(sel_ex, "SubElementNames", []) or [])
                    picked_pts = list(getattr(sel_ex, "PickedPoints", []) or [])
                    if sub_names:
                        for idx, s_name in enumerate(sub_names):
                            pt = picked_pts[idx] if idx < len(picked_pts) else None
                            if pt is not None and hasattr(pt, "x"):
                                pt = (pt.x, pt.y, pt.z)
                            lines.extend(_resolve(d_name, o_name, s_name, pt))
                    else:
                        lines.extend(_resolve(d_name, o_name, "", None))
            except Exception:
                used_sel_ex = False

        if not used_sel_ex and obj_name:
            pt = pos
            if pt is not None and hasattr(pt, "x"):
                pt = (pt.x, pt.y, pt.z)
            lines.extend(_resolve(doc_name, obj_name, sub_name, pt))

        param_spans = []
        if lines and hasattr(_ps_core, "extract_parameter_spans"):
            param_spans = _ps_core.extract_parameter_spans(self.editor.toPlainText(), lines)

        self.editor.set_geometry_highlight_lines(
            lines,
            scroll_to_first=bool(lines),
            param_spans=param_spans,
        )

    def showEvent(self, event):
        super().showEvent(event)
        self._register_sel_observer()
        if self._pending_model_sync or (
            self.btn_auto_sync.isChecked()
            and not self._has_model_synced
            and not self.is_modified
            and self.current_filepath is None
        ):
            self.sync_from_active_document(silent_if_empty=True)

    def on_workbench_activated(self):
        """Called when switching to the PartScribe workbench."""
        self._register_doc_observer()
        self._register_sel_observer()
        if self.btn_auto_sync.isChecked():
            self.sync_from_active_document(silent_if_empty=True)

    def on_document_deleted(self, doc_name: Optional[str]):
        """Drop cached script state when a FreeCAD document is closed."""
        if not doc_name:
            return
        self._doc_scripts.pop(doc_name, None)
        if self._active_doc_name == doc_name:
            self._active_doc_name = None

    def _switch_active_document_state(self, new_doc_name: str):
        """Save current document's script state and restore or reset for new_doc_name."""
        if self._active_doc_name and self._active_doc_name != new_doc_name:
            self._doc_scripts[self._active_doc_name] = {
                "code": self.editor.toPlainText(),
                "is_modified": self.is_modified,
                "filepath": self.current_filepath,
                "has_synced": self._has_model_synced,
            }

        self._active_doc_name = new_doc_name
        saved = self._doc_scripts.get(new_doc_name)
        if saved and (saved["is_modified"] or saved["filepath"] is not None):
            if self.editor.toPlainText() != saved["code"]:
                self._set_editor_text_programmatically(saved["code"])
            self.is_modified = saved["is_modified"]
            self.current_filepath = saved["filepath"]
            self._has_model_synced = saved["has_synced"]
            self.update_dock_title()
        else:
            self.is_modified = False
            self.current_filepath = None
            self._has_model_synced = False
            self.update_dock_title()

    def on_model_change_detected(self):
        """Schedule a debounced decompile when the active FreeCAD model changes."""
        if self._is_executing_script or self._is_auto_decompiling:
            return
        if time.monotonic() < self._ignore_observer_until:
            return
        if not self.btn_auto_sync.isChecked():
            return
        self.model_sync_timer.start()

    def on_auto_sync_toggle(self, checked: bool):
        if checked:
            self._register_doc_observer()
            if not self.is_modified and self.current_filepath is None:
                self.sync_from_active_document(silent_if_empty=True)
            self.status_label.setText("Live Model Updates active: script tracks 3D model changes")
        else:
            self.model_sync_timer.stop()
            self._pending_model_sync = False
            self.status_label.setText("Live Model Updates paused")

    def on_model_sync_trigger(self):
        self.sync_from_active_document(silent_if_empty=False)

    def sync_from_active_document(self, silent_if_empty: bool = False):
        """Automatically generate or update the script from the active FreeCAD document."""
        self._pending_model_sync = False
        if App is None or App.ActiveDocument is None:
            return
        if self._is_executing_script or self._is_auto_decompiling:
            return
        if not self.btn_auto_sync.isChecked():
            return

        doc = App.ActiveDocument
        doc_name = getattr(doc, "Name", None)
        if doc_name and doc_name != self._active_doc_name:
            self._switch_active_document_state(doc_name)

        if self.is_modified or self.current_filepath is not None:
            if not silent_if_empty:
                self.status_label.setText(
                    "<span style='color: #f59e0b;'>●</span> Model changed (manual edits preserved — click Decompile to refresh)"
                )
            return

        self._is_auto_decompiling = True
        try:
            from partscribe.decompiler import decompile, get_document_models

            targets = get_document_models(doc)
            if not targets:
                if not silent_if_empty and self._has_model_synced:
                    empty_stub = "# Active document has no 3D models.\nfrom partscribe import *\n"
                    if self.editor.toPlainText() != empty_stub:
                        self._set_editor_text_programmatically(empty_stub)
                    self.is_modified = False
                    self.update_dock_title()
                    self.status_label.setText("Live Model Sync: document has no 3D models")
                return

            generated_script = decompile(targets, doc=doc, whole_model=True)
            target_names = ", ".join(getattr(t, "Label", t.Name) for t in targets)

            if generated_script != self.editor.toPlainText():
                self._set_editor_text_programmatically(generated_script)

            self.current_filepath = None
            self.is_modified = False
            self._has_model_synced = True
            self.update_dock_title()
            self.status_label.setText(f"Live Model Sync: updated ({target_names})")
        except Exception as e:
            if App and hasattr(App, "Console"):
                try:
                    App.Console.PrintWarning(f"[PartScribe] Live Model Sync error: {e}\n")
                except Exception:
                    pass
            if not silent_if_empty:
                self.status_label.setText(f"Live Model Sync error: {e}")
        finally:
            self._is_auto_decompiling = False

    def on_live_toggle(self, checked: bool):
        if checked:
            self.status_label.setText("⚡ Live Sync active: updates on typing pause")
        else:
            self.status_label.setText("Ready")

    def on_live_sync_trigger(self):
        self.execute_script(is_live=True)

    def setup_templates_menu(self):
        """Build the Templates dropdown menu with pre-made procedural CAD scripts."""
        menu = QMenu(self)

        act_new = QAction(translate("PartScribe", "New Blank Script"), self)
        act_new.setIcon(QIcon(ICON_NEW))
        act_new.setShortcut(QKeySequence("Ctrl+N"))
        act_new.triggered.connect(self.new_script)
        menu.addAction(act_new)
        menu.addSeparator()

        self.presets = {
            "01 - Welcome: CSG Cutout": PRESET_CSG,
            "02 - Procedural Radial Fins (Polar Array)": PRESET_RADIAL_FINS,
            "03 - Twisted Organic Loft": PRESET_TWISTED_LOFT,
            "04 - Solidified Wave Surface (3D Printable)": PRESET_SOLIDIFIED_WAVE,
            "05 - Parametric Enclosure with Shelling (.shell)": PRESET_SHELL_ENCLOSURE,
            "06 - Swept Curved Pipe & Flange": PRESET_SWEPT_PIPE,
            "07 - Compression Spring (Helical Coil)": PRESET_SPRING,
            "08 - 3D Embossed Text Plaque": PRESET_TEXT_PLAQUE,
            "09 - OpenSCAD: Parametric Mounting Bracket": PRESET_OPENSCAD_BRACKET,
            "10 - OpenSCAD: Radial Array Turbine": PRESET_OPENSCAD_TURBINE
        }
        for name in self.presets:
            act = QAction(name, self)
            act.setIcon(QIcon(ICON_TEMPLATES))
            act.triggered.connect(lambda checked=False, p_name=name: self.load_preset(p_name))
            menu.addAction(act)
        self.btn_templates.setMenu(menu)

    def load_preset(self, preset_name: str):
        """Load a selected template script into the editor."""
        if preset_name in self.presets:
            if self.is_modified and len(self.editor.toPlainText().strip()) > 30:
                ret = QMessageBox.question(
                    self, "Load Preset",
                    f"Replace current script with template '{preset_name}'?",
                    QMessageBox.Yes | QMessageBox.No
                )
                if ret != QMessageBox.Yes:
                    return

            self._set_editor_text_programmatically(self.presets[preset_name])
            self.current_filepath = None
            self.is_modified = False
            self.update_dock_title()
            self.status_label.setText(f"Loaded: {preset_name}")
            self.execute_script()

    def load_default_script(self):
        self._set_editor_text_programmatically(PRESET_CSG)
        self.is_modified = False
        self.update_dock_title()

    def clear_document(self):
        if App is None:
            return
        doc = App.ActiveDocument
        if doc:
            names = [getattr(obj, "Name", None) for obj in doc.Objects]
            for name in names:
                if name and doc.getObject(name) is not None:
                    try:
                        doc.removeObject(name)
                    except Exception:
                        pass
            doc.recompute()
            self.status_label.setText("Document cleared.")
            self.console_output.appendPlainText("[PartScribe] Cleared active document.")

    def convert_selection_to_body(self):
        """Wrap selected Part solid into an active PartDesign Body."""
        try:
            import partscribe
            body = partscribe.convert_to_body()
            if body:
                self.status_label.setText(f"✓ Converted into active Body: {body.Name}")
                self.console_output.appendPlainText(f"[PartScribe] Successfully converted into active PartDesign::Body '{body.Name}'.")
            else:
                self.status_label.setText("Select a Part solid to wrap into Body")
        except Exception as e:
            self.console_output.appendPlainText(f"[PartScribe Error] Could not convert to Body: {e}")

    def decompile_model_to_editor(self):
        """Decompile the selected FreeCAD 3D object or active document into procedural code."""
        if App is None or App.ActiveDocument is None:
            self.console_output.appendPlainText("[PartScribe] No active FreeCAD document to decompile.")
            self.status_label.setText("No active document.")
            return

        try:
            import importlib
            import partscribe.core
            import partscribe.primitives
            import partscribe.decompiler
            importlib.reload(partscribe.core)
            importlib.reload(partscribe.primitives)
            importlib.reload(partscribe.decompiler)
            from partscribe.decompiler import decompile, get_document_models
        except Exception:
            from partscribe.decompiler import decompile, get_document_models

        targets = []
        if Gui is not None:
            try:
                targets = list(Gui.Selection.getSelection())
            except Exception:
                pass

        is_whole_model = False
        if not targets:
            # If no part is selected, auto-decompile the entire model in the document
            targets = get_document_models(App.ActiveDocument)
            is_whole_model = True

        if not targets:
            self.console_output.appendPlainText("[PartScribe] No 3D models found in active document.")
            self.status_label.setText("No 3D models found.")
            return

        target_names = ", ".join(getattr(t, "Label", t.Name) for t in targets)
        if is_whole_model:
            self.console_output.appendPlainText(f"[PartScribe] No part selected: auto-generating script for entire model ({target_names})...")
            self.status_label.setText(f"Auto-decompiling entire model ({target_names})...")
        else:
            self.console_output.appendPlainText(f"[PartScribe] Decompiling selected 3D model: {target_names}...")
            self.status_label.setText(f"Decompiling {target_names}...")

        try:
            generated_script = decompile(targets, doc=App.ActiveDocument, whole_model=is_whole_model)
            if self.is_modified and len(self.editor.toPlainText().strip()) > 30:
                scope_msg = f"the whole model ({target_names})" if is_whole_model else f"'{target_names}'"
                ret = QMessageBox.question(
                    self, "Decompile Model",
                    f"Replace current editor script with code for {scope_msg}?",
                    QMessageBox.Yes | QMessageBox.No
                )
                if ret != QMessageBox.Yes:
                    self.console_output.appendPlainText("[PartScribe] Decompilation cancelled by user.")
                    self.status_label.setText("Decompilation cancelled.")
                    return

            self._set_editor_text_programmatically(generated_script)
            self.current_filepath = None
            self.is_modified = False
            self._has_model_synced = True
            self._active_doc_name = getattr(App.ActiveDocument, "Name", None)
            self.update_dock_title()
            scope_done = f"Entire model ({target_names})" if is_whole_model else f"Model '{target_names}'"
            self.status_label.setText(f"✓ Decompiled: {scope_done}")
            self.console_output.appendPlainText(f"[PartScribe] Successfully generated procedural script for {scope_done}!")
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self.console_output.appendPlainText(f"[PartScribe Error] Decompilation failed: {e}\n{tb}")
            self.status_label.setText("Decompilation error.")

    def convert_openscad_to_python(self):
        """Transpile OpenSCAD script in the editor into idiomatic PartScribe Python code."""
        code = self.editor.toPlainText().strip()
        if not code:
            self.status_label.setText("Editor is empty.")
            return

        try:
            import partscribe
            py_code = partscribe.transpile_openscad(code)
            self.editor.setPlainText(py_code)
            self.is_modified = True
            self.update_dock_title()
            self.status_label.setText("✓ Converted OpenSCAD to PartScribe Python")
            self.console_output.appendPlainText("[PartScribe] Successfully converted OpenSCAD to PartScribe Python script.")
        except Exception as e:
            QMessageBox.critical(self, "OpenSCAD Conversion Error", f"Could not convert OpenSCAD script: {e}")

    def normalize_editor_script(self):
        """Normalize the active script into PartScribe's single canonical Python format."""
        code = self.editor.toPlainText()
        if not code.strip():
            self.status_label.setText("Editor is empty.")
            return

        try:
            import partscribe.core as _ps_core
            normalized = _ps_core.normalize_script(code)
            if normalized == code:
                self.status_label.setText("✓ Script is already in canonical format.")
                return
            # Replace via QTextCursor so Ctrl+Z undoes cleanly
            cursor = self.editor.textCursor()
            cursor.beginEditBlock()
            cursor.select(type(cursor).Document)
            cursor.insertText(normalized)
            cursor.endEditBlock()
            self.is_modified = True
            self.update_dock_title()
            self.status_label.setText("✓ Normalized script to canonical PartScribe format")
            self.console_output.appendPlainText("[PartScribe] Normalized script to canonical PartScribe format.")
        except Exception as e:
            QMessageBox.critical(self, "Normalize Error", f"Could not normalize script: {e}")

    def execute_script(self, is_live: bool = False):
        if self._is_executing_script:
            return

        code = self.editor.toPlainText()
        if not code.strip():
            return

        self.model_sync_timer.stop()
        self._is_executing_script = True
        self.btn_run.setEnabled(False)
        self.run_spinner.start()
        self.status_label.setText(
            "<span style='color: #facc15;'>⚡</span> Live syncing..."
            if is_live else
            "<span style='color: #60a5fa;'>●</span> Running script..."
        )
        app = QApplication.instance()
        if app is not None:
            app.processEvents()

        installed_trace = False
        if app is not None and sys.gettrace() is None:
            last_pump = [time.monotonic()]
            exclude_input = QtCore.QEventLoop.ExcludeUserInputEvents

            def _ui_keepalive_trace(frame, event, arg):
                if event == "line":
                    now = time.monotonic()
                    if now - last_pump[0] >= 0.04:
                        last_pump[0] = now
                        app.processEvents(exclude_input)
                return _ui_keepalive_trace

            sys.settrace(_ui_keepalive_trace)
            installed_trace = True

        try:
            self._execute_script_impl(code, is_live=is_live)
        finally:
            if installed_trace:
                sys.settrace(None)
            self.run_spinner.stop()
            self.btn_run.setEnabled(True)
            self._is_executing_script = False
            self._ignore_observer_until = time.monotonic() + 0.3

    @staticmethod
    def _build_clean_source_payload(code: str, target_label: str) -> Optional[str]:
        """Strip header docstring, imports, and .show() calls so decompiler can replay clean code."""
        import ast
        lines = code.splitlines()
        # Strip leading module docstring if present
        start_idx = 0
        while start_idx < len(lines) and not lines[start_idx].strip():
            start_idx += 1
        if start_idx < len(lines) and lines[start_idx].strip().startswith(('"""', "'''")):
            quote = lines[start_idx].strip()[:3]
            if lines[start_idx].strip().count(quote) >= 2 and len(lines[start_idx].strip()) > 3:
                start_idx += 1
            else:
                start_idx += 1
                while start_idx < len(lines):
                    if quote in lines[start_idx]:
                        start_idx += 1
                        break
                    start_idx += 1

        cleaned = []
        src_var = "body"
        show_re = re.compile(r"^(.+?)\.show\((.*)\)\s*$")
        for line in lines[start_idx:]:
            stripped = line.strip()
            if re.match(r"^(?:from|import)\s+(?:partscribe|scriptcad|blendcad)\b", stripped, re.IGNORECASE):
                continue
            m = show_re.match(stripped)
            if m:
                lhs_expr = m.group(1).strip()
                args_str = m.group(2)
                if not args_str or f'"{target_label}"' in args_str or f"'{target_label}'" in args_str or target_label == "Body":
                    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", lhs_expr):
                        src_var = lhs_expr
                    else:
                        src_var = "body"
                        cleaned.append(f"{src_var} = {lhs_expr}")
                continue
            cleaned.append(line)

        while cleaned and not cleaned[0].strip():
            cleaned.pop(0)
        while cleaned and not cleaned[-1].strip():
            cleaned.pop()

        if not cleaned:
            return None
        try:
            ast.parse("\n".join(cleaned))
        except SyntaxError:
            return None
        return json.dumps({"code": "\n".join(cleaned), "var": src_var})

    def _attach_script_source_to_doc(self, doc, code: str):
        """Store clean PartScribe source on generated Body/Body_Geometry so live edits preserve it."""
        if doc is None or not hasattr(doc, "Objects"):
            return
        for obj in doc.Objects:
            type_id = getattr(obj, "TypeId", "")
            if type_id == "PartDesign::Body":
                # Only attach when BaseFeature is a PartScribe-generated Geometry feature (or empty)
                base_feat = getattr(obj, "BaseFeature", None)
                if base_feat is not None and getattr(base_feat, "TypeId", "") == "Part::Feature":
                    label = getattr(obj, "Label", None) or getattr(obj, "Name", "Body")
                    payload = self._build_clean_source_payload(code, label)
                    if payload:
                        for target in (obj, base_feat):
                            try:
                                if not hasattr(target, "PartScribe_Source"):
                                    target.addProperty(
                                        "App::PropertyString",
                                        "PartScribe_Source",
                                        "PartScribe",
                                        "Original PartScribe procedural source",
                                    )
                                target.PartScribe_Source = payload
                            except Exception:
                                pass

    def _execute_script_impl(self, code: str, is_live: bool = False):

        # Sync PartDesign mode from checkbox
        try:
            import partscribe
            partscribe.set_partdesign_mode(self.btn_body.isChecked())
        except Exception:
            pass

        t0 = time.time()
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()

        doc = None
        if App:
            doc = App.ActiveDocument or App.newDocument("PartScribe_Project")
            doc.openTransaction("PartScribe Run")

        # Prepare execution namespace with partscribe pre-imported
        scope: dict[str, Any] = {
            "__name__": "__main__",
            "App": App,
            "Gui": Gui
        }

        # Inject partscribe module symbols into scope
        try:
            import partscribe
            for attr in partscribe.__all__:
                scope[attr] = getattr(partscribe, attr)
            scope["partscribe"] = partscribe
            scope["PartScribe"] = partscribe
            scope["scriptcad"] = partscribe
            scope["ScriptCAD"] = partscribe
            scope["blendcad"] = partscribe
        except Exception as e:
            stdout_buf.write(f"[PartScribe Warning] Could not pre-import partscribe: {e}\n")

        # Check if input is OpenSCAD code
        is_scad = False
        line_map: dict[int, int] = {}
        try:
            import partscribe
            import partscribe.openscad as _ps_scad
            if partscribe.is_openscad_code(code):
                is_scad = True
                stdout_buf.write("[PartScribe] OpenSCAD script detected — compiling into PartScribe solid...\n")
                if hasattr(_ps_scad, "transpile_openscad_with_line_map"):
                    code, line_map = _ps_scad.transpile_openscad_with_line_map(code)
                else:
                    code = partscribe.transpile_openscad(code)
        except Exception as e:
            stdout_buf.write(f"[PartScribe OpenSCAD Transpiler Warning] {e}\n")

        # Automatically order out-of-order top-level dependencies without changing valid order
        if not is_scad:
            try:
                import partscribe.core as _ps_core
                if hasattr(_ps_core, "order_script_statements_with_line_map"):
                    code, line_map = _ps_core.order_script_statements_with_line_map(code)
                elif hasattr(_ps_core, "order_script_statements"):
                    code = _ps_core.order_script_statements(code)
            except Exception:
                pass

        initial_obj_count = len(doc.Objects) if doc else 0

        self.editor.set_geometry_highlight_lines([], scroll_to_first=False)
        if doc is not None:
            try:
                import partscribe.core as _ps_core
                if hasattr(_ps_core, "clear_provenance_registry"):
                    _ps_core.clear_provenance_registry(doc.Name)
            except Exception:
                pass

        success = True
        error_msg = ""

        try:
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                try:
                    import partscribe.core as _ps_core
                    script_filename = getattr(_ps_core, "PARTSCRIBE_SCRIPT_FILENAME", "<partscribe_script>")
                except Exception:
                    script_filename = "<partscribe_script>"
                compiled = compile(code, script_filename, "exec")
                exec(compiled, scope)

            # Auto-display fallback if script defined a ShapeWrapper without explicitly calling .show()
            if doc and len(doc.Objects) == initial_obj_count:
                candidate = None
                cand_name = "Model"
                preferred = ["rack", "model", "result", "part", "assembly", "solid", "final_part"]
                for p in preferred:
                    if p in scope and isinstance(scope[p], partscribe.ShapeWrapper):
                        candidate = scope[p]
                        cand_name = p.capitalize()
                        break
                if candidate is None:
                    for k, v in reversed(list(scope.items())):
                        if not k.startswith("_") and k not in partscribe.__all__ and isinstance(v, partscribe.ShapeWrapper):
                            candidate = v
                            cand_name = k.capitalize()
                            break
                if candidate is not None:
                    candidate.show(cand_name)
                    stdout_buf.write(f"[PartScribe] Auto-displayed generated solid: '{cand_name}'\n")

            if doc:
                if line_map:
                    try:
                        import partscribe.core as _ps_core
                        if hasattr(_ps_core, "remap_provenance_lines"):
                            _ps_core.remap_provenance_lines(doc.Name, line_map)
                    except Exception:
                        pass
                self._attach_script_source_to_doc(doc, code)
                doc.commitTransaction()
                doc.recompute()
        except Exception as e:
            success = False
            if doc:
                doc.abortTransaction()
            error_msg = traceback.format_exc()

        elapsed_ms = int((time.time() - t0) * 1000)

        # Update Console & Status
        out_str = stdout_buf.getvalue()
        err_str = stderr_buf.getvalue()

        self.console_output.clear()
        if out_str:
            self.console_output.appendPlainText(out_str.strip())
        if err_str:
            self.console_output.appendPlainText(err_str.strip())

        # Also echo to FreeCAD's native Report View / Python Console
        if App and hasattr(App, "Console"):
            try:
                if success:
                    App.Console.PrintMessage(f"[PartScribe] Run finished in {elapsed_ms}ms\n")
                    if out_str:
                        App.Console.PrintMessage(out_str.strip() + "\n")
                else:
                    App.Console.PrintError(f"[PartScribe Error] ({elapsed_ms}ms):\n{error_msg}\n")
            except Exception:
                pass

        if success:
            if doc is not None:
                self._active_doc_name = getattr(doc, "Name", self._active_doc_name)
            if not is_live and self.current_filepath is None:
                self.is_modified = False
                self._has_model_synced = True
                self.update_dock_title()
            mode_prefix = "⚡ OpenSCAD Sync" if (is_live and is_scad) else ("OpenSCAD Run" if is_scad else ("⚡ Live Sync" if is_live else "Run"))
            self.status_label.setText(f"<span style='color: #86efac;'>●</span> {mode_prefix} succeeded in {elapsed_ms}ms")
        else:
            self.console_output.appendPlainText(error_msg)
            self.status_label.setText(f"<span style='color: #ef4444;'>●</span> Error during execution ({elapsed_ms}ms)")
            if self.console_output.isHidden():
                self.toggle_console_drawer()


# =============================================================================
# Preset Template Scripts
# =============================================================================

PRESET_CSG = '''# PartScribe: Quickstart CSG Solid
from partscribe import *

# 1. Create base body
body = Box(length=40, width=40, height=15, center=True)

# 2. Subtract center hole
bore = Cylinder(r=8, h=25, center=True)
result = body - bore

# 3. Add 4 corner bolt countersinks
for x in [-14, 14]:
    for y in [-14, 14]:
        hole = Cylinder(r=2.5, h=20, center=True).at(x, y, 0)
        result -= hole

# 4. Display in FreeCAD viewport
result.fillet(1.0).color(0.2, 0.6, 0.9).show("ParametricMount")
'''

PRESET_RADIAL_FINS = '''# PartScribe: Radial Heat Sink / Turbofan Blades (.polar_array)
import math
from partscribe import *

# 1. Center hub and motor bore
hub = Cylinder(r=12, h=30, center=True)
bore = Cylinder(r=5, h=35, center=True)
core = hub - bore

# 2. Single blade fin with polar array modifier
fin = Box(length=22, width=2.5, height=28, center=True).at(x=18, y=0, z=0)
fins = fin.polar_array(count=12, total_angle=360.0)

# 3. Fuse assembly
assembly = core + fins
assembly.color(0.85, 0.85, 0.88).show("TurbineRotor")
'''

PRESET_TWISTED_LOFT = '''# PartScribe: Twisted Organic Vase (Loft Art)
import math
from partscribe import *

profiles = []
layers = 10
height_step = 6.0

for i in range(layers):
    z = i * height_step
    # Pulsing radius & rotation
    rad = 15.0 + 6.0 * math.sin(i * 0.6)
    rot = i * 15.0  # Twist angle
    
    # Octagonal polygon cross-section
    pts = []
    sides = 8
    for s in range(sides):
        ang = math.radians((360.0 / sides) * s + rot)
        pts.append((rad * math.cos(ang), rad * math.sin(ang), z))
    
    profiles.append(Polygon(pts, filled=True))

vase = Loft(profiles, solid=True)
vase.color(0.9, 0.45, 0.2).show("TwistedVase")
'''

PRESET_SOLIDIFIED_WAVE = '''# PartScribe: Procedural Mesh Art Solidified into CAD Solid
from partscribe import *

# 1. Generate 3D procedural wave surface
wave_mesh = MeshArt.ripple_plane(size=60.0, resolution=25, wave_height=4.0, frequency=0.25)

# 2. Solidify into a watertight, manifold 3D-printable solid block!
solid_wave = wave_mesh.solidify(thickness=6.0)

# 3. Drill a mechanical center mounting hole through the procedural wave solid
hole = Cylinder(r=6.0, h=30.0, center=True)
part = solid_wave - hole

part.color(0.15, 0.75, 0.7).show("WatertightArtSolid")
'''

PRESET_SHELL_ENCLOSURE = '''# PartScribe: Parametric Enclosure with Native Shelling (.shell)
from partscribe import *

# 1. Solid outer case with rounded corners
outer = Box(70, 50, 25, center=True).fillet(3.0)

# 2. Native OpenCASCADE Shelling: leaves top open with 2.0mm wall thickness
case = outer.shell(thickness=2.0, open_faces="top")

# 3. Add 4 corner screw standoff bosses and pilot holes
for x in [-28, 28]:
    for y in [-18, 18]:
        boss = Cylinder(r=3.5, h=18, center=True).at(x, y, -2.5)
        hole = Cylinder(r=1.5, h=22, center=True).at(x, y, -2.5)
        case = (case + boss) - hole

case.color(0.3, 0.35, 0.4).show("ShelledEnclosure")
'''

PRESET_SWEPT_PIPE = '''# PartScribe: Swept Curved Pipe & Mounting Flange (Sweep along Spline)
from partscribe import *

# 1. Define a 3D curved guide path using a B-Spline
path_points = [
    (0, 0, 0),
    (0, 0, 30),
    (20, 0, 50),
    (50, 20, 60),
    (80, 20, 60)
]
guide_path = Spline(path_points)

# 2. Sweep a hollow pipe along the path using CSG difference
outer_pipe = Sweep(profile=Circle(6.0), path=guide_path, solid=True)
inner_pipe = Sweep(profile=Circle(4.5), path=guide_path, solid=True)
curved_pipe = outer_pipe - inner_pipe

# 3. Add a circular base flange with bolt holes
flange = Cylinder(r=15.0, h=5.0) - Cylinder(r=4.5, h=10.0)
for a in [0, 90, 180, 270]:
    bolt = Cylinder(r=2.0, h=10.0).at(x=10, y=0, z=0).rotate_z(a)
    flange -= bolt

assembly = curved_pipe + flange
assembly.color(0.8, 0.5, 0.2).show("SweptPipeAssembly")
'''

PRESET_SPRING = '''# PartScribe: Parametric Compression Spring (Helix)
from partscribe import *

# Create a solid helical coil spring in 1 line
coil = Spring(pitch=6.0, height=45.0, radius=12.0, wire_radius=1.8)
coil.color(0.3, 0.7, 0.9).show("CompressionSpring")
'''

PRESET_TEXT_PLAQUE = '''# PartScribe: 3D Embossed Text Plaque
from partscribe import *

# 1. Base plaque with beveled chamfer
base = Box(80, 35, 6, center=True).fillet(2.0)

# 2. 3D extruded lettering embossed on the top face
label = Text("PartScribe", size=10.0, thickness=2.5, center=True).at(z=3.0)

# 3. Combine plaque and embossed lettering
plaque = base + label
plaque.color(0.2, 0.6, 0.85).show("TextPlaque")
'''

PRESET_OPENSCAD_BRACKET = '''// PartScribe: Native OpenSCAD Parametric Mounting Bracket
// (Executes directly in PartScribe, or press Ctrl+Shift+O to convert to Python!)

width = 60;
depth = 40;
thickness = 14;
hole_r = 2.5;

difference() {
    // 1. Base solid block
    cube([width, depth, thickness], center=true);

    // 2. Center bore
    cylinder(r=10, h=thickness + 4, center=true);

    // 3. 4 Corner mounting holes
    for (x = [-22, 22]) {
        for (y = [-13, 13]) {
            translate([x, y, 0])
                cylinder(r=hole_r, h=thickness + 2, center=true);
        }
    }
}
'''

PRESET_OPENSCAD_TURBINE = '''// PartScribe: Native OpenSCAD Radial Array Turbine
// (Executes directly in PartScribe, or press Ctrl+Shift+O to convert to Python!)

hub_radius = 12;
hub_height = 24;
shaft_bore = 5;
num_blades = 10;

// Central hub with motor shaft bore
difference() {
    cylinder(r=hub_radius, h=hub_height, center=true);
    cylinder(r=shaft_bore, h=hub_height + 4, center=true);
}

// Radial turbine blades
for (i = [0 : num_blades - 1]) {
    rotate([0, 0, i * (360 / num_blades)])
        translate([16, 0, 0])
            cube([18, 2.5, 20], center=true);
}
'''

# Backward-compatibility / alias exports
BlendCADEditorDock = PartScribeEditorDock
ScriptCADEditorDock = PartScribeEditorDock
