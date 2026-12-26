"""Visual Studio style colors, style sheet and icons in dark and light. The widgets are in app_ui.py."""

import os
import sys

from PyQt5 import QtCore, QtGui

# "series" are the colors of curves sharing a plot. Their order keeps neighbors distinct for color-blind users.
THEMES = {
    "Dark": {
        "frame": "#2d2d30", "panel": "#252526", "editor": "#1e1e1e", "field": "#333337",
        "border": "#3f3f46", "field_border": "#555558", "text": "#f1f1f1", "muted": "#a0a0a0", "disabled": "#6d6d6d",
        "hover": "#3e3e40", "pressed": "#007acc", "selection": "#094771", "selection_text": "#ffffff",
        "accent": "#007acc", "go": "#8ae28a", "stop": "#f48771", "curve": "#4fc3f7", "axis": "#b0b0b0",
        "curve2": "#ffb74d", "marker": "#66e6a3",
        "series": ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
    },
    "Light": {
        "frame": "#eeeef2", "panel": "#f6f6f6", "editor": "#ffffff", "field": "#ffffff",
        "border": "#cccedb", "field_border": "#a5a8b8", "text": "#1e1e1e", "muted": "#5f6068", "disabled": "#a2a4a5",
        "hover": "#c9def5", "pressed": "#007acc", "selection": "#cce4f7", "selection_text": "#1e1e1e",
        "accent": "#007acc", "go": "#2f7d32", "stop": "#c62828", "curve": "#0063b1", "axis": "#4a4a4a",
        "curve2": "#b35900", "marker": "#1b7f4b",
        "series": ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
    },
}

STYLE = """
* { font-size: %(font_size)s; }
QMainWindow, QDialog, QMessageBox { background: %(frame)s; }
QWidget { color: %(text)s; }
QWidget:disabled { color: %(disabled)s; }
QToolTip { background: %(panel)s; color: %(text)s; border: 1px solid %(border)s; padding: 3px; }

QMenuBar { background: %(frame)s; padding: 2px; }
QMenuBar::item { background: transparent; padding: 4px 9px; }
QMenuBar::item:selected { background: %(hover)s; }
QMenu { background: %(panel)s; border: 1px solid %(border)s; padding: 2px; }
QMenu::item { padding: 5px 28px 5px 26px; }
QMenu::item:selected { background: %(hover)s; }
QMenu::separator { height: 1px; background: %(border)s; margin: 3px 6px 3px 26px; }

QToolBar { background: %(frame)s; border: none; border-bottom: 1px solid %(border)s; padding: 4px 6px; spacing: 6px; }
QToolBar::separator { background: %(border)s; width: 1px; margin: 3px 5px; }
QToolBar QLabel { background: transparent; }

QMainWindow::separator { background: %(frame)s; width: 5px; height: 5px; }
QMainWindow::separator:hover { background: %(accent)s; }
QDockWidget { titlebar-close-icon: url("%(icons)s/close.svg"); titlebar-normal-icon: url("%(icons)s/float.svg"); }
QDockWidget::title { background: %(frame)s; padding: 6px 8px; border: 1px solid %(border)s; border-bottom: 2px solid %(accent)s; }
QDockWidget::close-button, QDockWidget::float-button { background: transparent; border: none; padding: 1px; }
QDockWidget::close-button:hover, QDockWidget::float-button:hover { background: %(hover)s; }
#toolWindow { background: %(panel)s; border: 1px solid %(border)s; border-top: none; }
#toolWindow QLabel { color: %(muted)s; background: transparent; }

QTabWidget::pane { border: 1px solid %(border)s; border-top: 2px solid %(accent)s; background: %(editor)s; }
QTabBar { background: %(frame)s; }
QTabBar::tab { background: %(frame)s; padding: 5px 14px; border: none; }
QTabBar::tab:selected { background: %(accent)s; color: #ffffff; }
QScrollArea { background: %(editor)s; border: none; }

QPushButton { background: %(field)s; border: 1px solid %(field_border)s; padding: 4px 12px; }
QPushButton:hover { background: %(hover)s; border-color: %(accent)s; }
QPushButton:pressed { background: %(pressed)s; color: #ffffff; }
QPushButton:focus { border-color: %(accent)s; }
QPushButton:disabled { background: %(frame)s; border-color: %(border)s; }

QLineEdit, QDoubleSpinBox { background: %(field)s; border: 1px solid %(field_border)s; padding: 3px 4px;
    selection-background-color: %(accent)s; selection-color: #ffffff; }
QLineEdit:hover, QDoubleSpinBox:hover, QLineEdit:focus, QDoubleSpinBox:focus { border-color: %(accent)s; }
QLineEdit:disabled, QDoubleSpinBox:disabled { background: %(frame)s; border-color: %(border)s; }
QDoubleSpinBox { padding-right: 20px; }
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { subcontrol-origin: border; width: 18px; border: none;
    background: transparent; }
QDoubleSpinBox::up-button { subcontrol-position: top right; }
QDoubleSpinBox::down-button { subcontrol-position: bottom right; }
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover { background: %(hover)s; }
QDoubleSpinBox::up-arrow { image: url("%(icons)s/up.svg"); width: 9px; height: 9px; }
QDoubleSpinBox::down-arrow { image: url("%(icons)s/down.svg"); width: 9px; height: 9px; }

QComboBox { background: %(field)s; border: 1px solid %(field_border)s; padding: 3px 4px; }
QComboBox:hover, QComboBox:focus { border-color: %(accent)s; }
QComboBox:disabled { background: %(frame)s; border-color: %(border)s; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox::down-arrow { image: url("%(icons)s/down.svg"); width: 9px; height: 9px; }
QComboBox QAbstractItemView { background: %(panel)s; border: 1px solid %(border)s; outline: none;
    selection-background-color: %(selection)s; selection-color: %(selection_text)s; }

QCheckBox, QRadioButton { background: transparent; spacing: 6px; }
QCheckBox::indicator, QRadioButton::indicator { width: 13px; height: 13px; border: 1px solid %(field_border)s;
    background: %(field)s; }
QRadioButton::indicator { border-radius: 7px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: %(accent)s; }
QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s; image: url("%(icons)s/check.svg"); }
QRadioButton::indicator:checked { border-color: %(accent)s; image: url("%(icons)s/dot.svg"); }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color: %(border)s; }
QCheckBox::indicator:checked:disabled { background: %(disabled)s; }

QTableView { background: %(panel)s; border: 1px solid %(border)s; gridline-color: %(border)s; outline: none; }
QTableView::item:selected { background: %(selection)s; color: %(selection_text)s; }
QTableCornerButton::section { background: %(panel)s; border: none; }
QSplitter::handle { background: %(frame)s; }
QSplitter::handle:hover { background: %(accent)s; }

QTreeView { background: %(panel)s; border: 1px solid %(border)s; border-top: none; outline: none; }
QTreeView::item { padding: 2px 0; }
QTreeView::item:hover { background: %(hover)s; }
QTreeView::item:selected { background: %(selection)s; color: %(selection_text)s; }
QTreeView::branch { background: transparent; }
QTreeView::branch:has-children:closed { image: url("%(icons)s/right.svg"); }
QTreeView::branch:has-children:open { image: url("%(icons)s/down.svg"); }
QTreeView::indicator { width: 13px; height: 13px; border: 1px solid %(field_border)s; background: %(field)s; }
QTreeView::indicator:hover { border-color: %(accent)s; }
QTreeView::indicator:checked { background: %(accent)s; border-color: %(accent)s; image: url("%(icons)s/check.svg"); }
QHeaderView { background: %(panel)s; border: none; }
QHeaderView::section { background: %(panel)s; color: %(muted)s; border: none; border-bottom: 1px solid %(border)s;
    padding: 4px 6px; }

QScrollBar { background: %(frame)s; border: none; }
QScrollBar:vertical { width: 14px; }
QScrollBar:horizontal { height: 14px; }
QScrollBar::handle { background: %(field_border)s; margin: 3px; }
QScrollBar::handle:vertical { min-height: 28px; }
QScrollBar::handle:horizontal { min-width: 28px; }
QScrollBar::handle:hover { background: %(muted)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QStatusBar { background: #68217a; }
QStatusBar[state="connected"] { background: #007acc; }
QStatusBar[state="recording"] { background: #b84a00; }
QStatusBar QLabel { color: #ffffff; background: transparent; padding: 2px 6px; }
QStatusBar::item { border: none; }
"""

_ICONS = {  # 12 x 12 stroked paths
    "up": "M2.5 8 L6 4.5 L9.5 8", "down": "M2.5 4.5 L6 8 L9.5 4.5", "right": "M4.5 2.5 L8 6 L4.5 9.5",
    "check": "M2.5 6.2 L5 8.7 L9.5 3.5", "close": "M3 3 L9 9 M9 3 L3 9", "float": "M2.5 3 H9.5 V9.5 H2.5 Z M2.5 4 H9.5",
    "dot": "M6 5.2 A0.8 0.8 0 1 1 5.99 5.2 Z",
}
_icon_folder = None


def _write_icons(name, colors):
    """Style sheets can only load images from files, so draw them into a temporary folder."""
    global _icon_folder
    if _icon_folder is None:
        _icon_folder = QtCore.QTemporaryDir()
    folder = os.path.join(_icon_folder.path(), name)
    os.makedirs(folder, exist_ok=True)
    for icon, path in _ICONS.items():
        color = {"check": "#ffffff", "dot": colors["accent"]}.get(icon, colors["text"])
        width = 3 if icon == "dot" else 1.4
        with open(os.path.join(folder, icon + ".svg"), "w", encoding="utf-8") as file:
            file.write('<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                       f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}"/></svg>')
    return folder.replace(os.sep, "/")


def apply_theme(app, name):
    """Restyle the whole application and return the theme's colors."""
    colors = THEMES[name]
    app.setStyle("Fusion")
    if "Segoe UI" in QtGui.QFontDatabase().families():
        app.setFont(QtGui.QFont("Segoe UI", 9))
    palette = QtGui.QPalette()
    for role, color in (("Window", "frame"), ("WindowText", "text"), ("Base", "field"), ("AlternateBase", "panel"),
                        ("Text", "text"), ("Button", "frame"), ("ButtonText", "text"), ("ToolTipBase", "panel"),
                        ("ToolTipText", "text"), ("Highlight", "selection"), ("HighlightedText", "selection_text"),
                        ("PlaceholderText", "muted"), ("Link", "accent")):
        palette.setColor(getattr(QtGui.QPalette, role), QtGui.QColor(colors[color]))
    for role in ("WindowText", "Text", "ButtonText"):
        palette.setColor(QtGui.QPalette.Disabled, getattr(QtGui.QPalette, role), QtGui.QColor(colors["disabled"]))
    app.setPalette(palette)
    size = app.font().pointSizeF()
    app.setStyleSheet(STYLE % dict(colors, icons=_write_icons(name, colors), font_size=f"{size:g}pt"))
    return colors


def button_icon(shape, color, disabled_color):
    """Toolbar glyph: 'plug', 'play', 'step', 'stop', 'record', 'save' or 'chart'."""
    icon = QtGui.QIcon()
    for mode, fill in ((QtGui.QIcon.Normal, color), (QtGui.QIcon.Disabled, disabled_color)):
        pixmap = QtGui.QPixmap(48, 48)
        pixmap.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(fill))
        if shape == "play":
            painter.drawPolygon(QtGui.QPolygon([QtCore.QPoint(12, 6), QtCore.QPoint(42, 24), QtCore.QPoint(12, 42)]))
        elif shape == "step":
            painter.drawPolygon(QtGui.QPolygon([QtCore.QPoint(8, 6), QtCore.QPoint(33, 24), QtCore.QPoint(8, 42)]))
            painter.drawRect(35, 6, 6, 36)
        elif shape == "save":
            for rect in ((6, 6, 7, 36), (35, 6, 7, 36), (6, 36, 36, 6), (6, 22, 36, 5), (16, 6, 16, 12)):
                painter.drawRect(*rect)
        elif shape == "chart":
            for rect in ((6, 24, 9, 18), (20, 8, 9, 34), (34, 17, 9, 25)):
                painter.drawRect(*rect)
        elif shape == "plug":
            for rect in ((15, 4, 5, 13), (28, 4, 5, 13), (9, 17, 30, 14), (21, 31, 6, 13)):
                painter.drawRect(*rect)
        elif shape == "stop":
            painter.drawRect(9, 9, 30, 30)
        else:
            painter.drawEllipse(7, 7, 34, 34)
        painter.end()
        icon.addPixmap(pixmap, mode)
    return icon


def set_dark_title_bar(window, dark):
    """Match the Windows title bar to the theme (Windows 10 20H1 and later; ignored elsewhere)."""
    if sys.platform == "win32":
        import ctypes

        use_dark = ctypes.c_int(dark)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(window.winId())), 20, ctypes.byref(use_dark), ctypes.sizeof(use_dark))


def style_axes(plot, colors):
    """Apply the theme to the axes of a pyqtgraph PlotItem."""
    for side in ("left", "bottom"):
        axis = plot.getAxis(side)
        axis.setPen(colors["axis"])
        axis.setTextPen(colors["axis"])
