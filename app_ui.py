"""Shared user interface of the neaSNOM apps: main window, pages, connection handling and widgets.

An app is an AppWindow showing one or more Page subclasses as tabs, started with run_app().
All pages share one microscope connection, and only one page can use the microscope at a time.
Colors, style sheet and icons are in vs_theme.py.
"""

import os
import sys
import traceback

from PyQt5 import QtCore, QtWidgets
import pyqtgraph as pg

from config_file import SETTINGS, load_settings, save_settings
from vs_theme import THEMES, apply_theme, button_icon, set_dark_title_bar, style_axes

LEFT, RIGHT = QtCore.Qt.LeftDockWidgetArea, QtCore.Qt.RightDockWidgetArea


# Widgets

class WrappedLabel(QtWidgets.QLabel):
    """Word-wrapped label that is never squeezed to less than the height of its text."""

    def __init__(self, text):
        super().__init__(text)
        self.setWordWrap(True)

    def setText(self, text):
        super().setText(text)
        self.setMinimumHeight(self.heightForWidth(self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setMinimumHeight(self.heightForWidth(self.width()))


def push_button(text, slot, tooltip="", checkable=False):
    """Button calling slot() when clicked, or slot(checked) when toggled if it is checkable."""
    button = QtWidgets.QPushButton(text)
    button.setToolTip(tooltip)
    button.setCheckable(checkable)
    (button.toggled if checkable else button.clicked).connect(slot)
    return button


def number_box(low, high, value, decimals, suffix=" s", zero_text=None):
    """Number field with a unit; zero_text replaces the lowest value, e.g. 'never'."""
    box = QtWidgets.QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    if zero_text:
        box.setSpecialValueText(zero_text)
    return box


def choose_folder(field):
    """Let the user pick the folder shown in a line edit."""
    path = QtWidgets.QFileDialog.getExistingDirectory(field.window(), "Select folder", field.text())
    if path:
        field.setText(path)


def folder_row(field):
    """Return a widget holding the line edit and a browse button."""
    row = QtWidgets.QWidget()
    layout = QtWidgets.QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    button = push_button("...", lambda: choose_folder(field), "Browse...")
    button.setFixedWidth(34)
    button.setStyleSheet("padding: 4px 0;")
    layout.addWidget(field)
    layout.addWidget(button)
    return row


def destination_error(folder, name):
    """Return the (title, text) of a warning if files cannot be saved under this folder and name, else None."""
    if not os.path.isdir(folder):
        return "Folder required", "Choose an existing folder."
    if not name or any(char in '<>:"/\\|?*' or ord(char) < 32 for char in name):
        return "Invalid name", "Enter a name without path separators or < > : \" | ? *"
    return None


# Panels

def tool_panel(layout_class):
    """Return (panel, layout) for the content of a tool window."""
    panel = QtWidgets.QFrame()
    panel.setObjectName("toolWindow")
    return panel, layout_class(panel)


def form_panel():
    """Return (panel, form layout) with every label above its field."""
    panel, form = tool_panel(QtWidgets.QFormLayout)
    form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapAllRows)
    form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
    return panel, form


def connection_panel():
    """Return (panel, line edits). The line edits hold the arguments of Instrument.connect(), in the same order."""
    panel, form = form_panel()
    sdk_dir = QtWidgets.QLineEdit(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Neaspec", "neaSCAN", "Python"))
    sdk_dir.setPlaceholderText("Empty = use nea_tools")
    sdk_dir.setToolTip("Only used if the SDK DLL folder is given as well.")
    host = QtWidgets.QLineEdit()
    host.setPlaceholderText("Server name or address")
    fingerprint = QtWidgets.QLineEdit()
    fingerprint.setPlaceholderText("Controller fingerprint / UUID")
    dll_dir = QtWidgets.QLineEdit()
    dll_dir.setPlaceholderText("Empty = find local neaSCAN")
    form.addRow("Database host", host)
    form.addRow("Controller fingerprint", fingerprint)
    form.addRow("SDK Python folder", folder_row(sdk_dir))
    form.addRow("SDK DLL folder", folder_row(dll_dir))
    return panel, (sdk_dir, host, fingerprint, dll_dir)


# Plots

def plot_widget(bottom, left):
    """Plot with a grid; bottom and left are the (label, unit) of the axes."""
    plot = pg.PlotWidget()
    plot.setLabel("bottom", bottom[0], units=bottom[1])
    plot.setLabel("left", left[0], units=left[1])
    show_grid(plot)
    return plot


def show_grid(plot):
    plot.showGrid(x=True, y=True, alpha=0.25)


def style_plot_widget(plot, colors):
    plot.setBackground(colors["editor"])
    style_axes(plot.getPlotItem(), colors)


# Main window

class Worker(QtCore.QObject):
    """Runs one function at a time outside the GUI thread."""

    finished = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)

    @QtCore.pyqtSlot(object, object)
    def run(self, function, args):
        try:
            result = function(*args)
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.finished.emit(result)


class Page(QtWidgets.QWidget):
    """One tab of an AppWindow, with its own tool windows, toolbar buttons and File menu entries.

    The constructor of a subclass sets tools, microscope_buttons and file_entries, and calls set_content() and
    add_tool_window(). Slow work is passed to start(), whose outcome arrives in on_finished() or on_failed();
    the window updates all controls and reports the error afterwards.
    """

    title = ""
    save_actions = ()  # if one of these fails, the window stays open even if it was about to close

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.tools = ()  # toolbar widgets, see AppWindow.add_tools()
        self.microscope_buttons = ()  # tools that explain in their tooltip if another page uses the microscope
        self.file_entries = ()  # (text, slot) of File menu entries
        self.file_actions = []  # their actions, set by the window
        self.tool_windows = []
        self.note = ""  # last result worth repeating after disconnecting

    def set_content(self, widget):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(widget)

    def add_tool_window(self, title, widget, area):
        dock = self.main.add_tool_window(title, widget, area)
        self.tool_windows.append(dock)
        return dock

    # Shortcuts to the window

    @property
    def colors(self):
        return self.main.colors

    @property
    def busy(self):
        return self.main.busy

    @property
    def closing(self):
        return self.main.closing

    @property
    def current_action(self):
        return self.main.current_action

    @property
    def available(self):
        """Whether this page may use the microscope."""
        return self.main.connected and not self.closing and self.main.blocker(self) is None

    def show_status(self, message):
        self.main.show_status(message)

    def start(self, action, function, args, message):
        """Run function(*args) outside the GUI thread. The function must not touch any widget."""
        self.main.start(action, function, args, message, self)

    def set_icon(self, button, shape, color="text"):
        """Set one of the button_icon() shapes in a color of the theme."""
        button.setIcon(button_icon(shape, self.colors[color], self.colors["disabled"]))

    def show_toggle(self, button, active, start_text, stop_text, shape, color):
        """Make the button offer to stop what is active, or else to start it."""
        button.setText(stop_text if active else start_text)
        self.set_icon(button, "stop" if active else shape, "stop" if active else color)

    # To be implemented by the pages

    @property
    def active(self):
        """Whether the page is using the microscope, which keeps the other pages from doing so."""
        return self.main.current_page is self

    @property
    def recording_active(self):
        """Whether data is being saved continuously, shown by the color of the status bar."""
        return False

    @property
    def locks_connection(self):
        """Whether the user must stop the page's measurement before disconnecting."""
        return False

    def arrange(self, connection):
        """Set the initial sizes of the tool windows; connection is the one shared by all pages."""

    def theme_changed(self):
        """Update whatever the style sheet does not cover, such as plots."""

    def update_controls(self):
        """Enable and label the controls according to the current state."""

    def stop(self):
        """End continuous measurements, because the window is about to disconnect."""

    def connection_changed(self):
        """React to a new or lost connection."""

    def on_finished(self, action, result):
        """React to the result of an action."""

    def on_failed(self, action, error):
        """React to a failed action. The error is shown by the window."""


class AppWindow(QtWidgets.QMainWindow):
    """Main window with one tab per page, a shared connection, a theme menu and a colored status bar.

    A worker thread performs one action at a time for the window itself (current_page is None) or for a page.
    """

    request = QtCore.pyqtSignal(object, object)

    def __init__(self, title, instrument, page_classes, connection_note=None):
        """connection_note replaces the connection settings if they have no effect."""
        super().__init__()
        self.setWindowTitle(title)
        self.resize(1250, 800)
        self.instrument = instrument
        self.source_name = ""
        self.colors = THEMES["Dark"]
        self.connected = False
        self.closing = False
        self.current_action = None
        self.current_page = None

        self.status = QtWidgets.QLabel()
        # A long message must not force the window wider; the tooltip shows the full text.
        self.status.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.statusBar().addWidget(self.status, 1)
        self.show_status("Disconnected")
        self.setCorner(QtCore.Qt.BottomLeftCorner, LEFT)
        self.setCorner(QtCore.Qt.BottomRightCorner, RIGHT)

        self.worker = Worker()
        self.worker_thread = QtCore.QThread(self)
        self.worker.moveToThread(self.worker_thread)
        self.request.connect(self.worker.run)
        self.worker.finished.connect(self.on_worker_finished)
        self.worker.failed.connect(self.on_worker_failed)
        self.worker_thread.start()

        self.connect_button = push_button("Connect", self.toggle_connection)
        self.connection_panel, self.connection_fields = connection_panel()
        self.uses_settings = not connection_note
        self.saved_settings = {}
        shown = self.connection_panel
        if self.uses_settings:
            self.load_connection_settings()
        else:
            shown, form = form_panel()
            form.addRow(WrappedLabel(connection_note))
        self.connection_window = self.add_tool_window("Connection", shown, RIGHT)

        self.tabs = QtWidgets.QTabWidget()
        self.setCentralWidget(self.tabs)
        self.pages = [page_class(self) for page_class in page_classes]
        for page in self.pages:
            self.tabs.addTab(page, page.title)
        self.add_tool_bar()
        self.add_menus()
        self.shown_page = None
        self.layouts = {}
        self.show_page(0)
        self.tabs.currentChanged.connect(self.show_page)
        self.restore_theme()

    # Layout

    def add_tool_window(self, title, widget, area):
        dock = QtWidgets.QDockWidget(title, self)
        dock.setObjectName(title)  # identifies it in saveState()
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def add_tool_bar(self):
        """Add a fixed toolbar with the tools of all pages; None inserts a separator and a string a label."""
        bar = self.addToolBar("Toolbar")
        bar.setObjectName("Toolbar")
        bar.setMovable(False)
        bar.setContextMenuPolicy(QtCore.Qt.PreventContextMenu)  # it holds the main controls, so it cannot be hidden
        bar.addWidget(self.connect_button)
        self.page_actions = {}  # whatever is only visible together with the page
        self.tooltips = {}
        for page in self.pages:
            self.page_actions[page] = [
                bar.addSeparator() if tool is None
                else bar.addWidget(QtWidgets.QLabel(tool) if isinstance(tool, str) else tool)
                for tool in (None, *page.tools)]
            self.tooltips.update((button, button.toolTip()) for button in page.microscope_buttons)

    def add_menus(self):
        file_menu = self.menuBar().addMenu("&File")
        for page in self.pages:
            page.file_actions = [file_menu.addAction(text, slot) for text, slot in page.file_entries]
            self.page_actions[page] += page.file_actions
        file_menu.addSeparator()
        file_menu.addAction("E&xit", self.close)

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.connection_window.toggleViewAction())
        for page in self.pages:
            actions = [dock.toggleViewAction() for dock in page.tool_windows]
            view_menu.addActions(actions)
            self.page_actions[page] += actions
        view_menu.addSeparator()
        theme_menu = view_menu.addMenu("Theme")
        themes = QtWidgets.QActionGroup(self)
        self.theme_actions = {}
        for name in THEMES:
            action = theme_menu.addAction(name)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked, name=name: self.set_theme(name))
            themes.addAction(action)
            self.theme_actions[name] = action

    def show_page(self, index):
        """Show the tools and tool windows of this page only, arranged as they were left."""
        if self.shown_page is not None:
            self.layouts[self.shown_page] = self.saveState()
        self.shown_page = self.pages[index]
        for page in self.pages:
            shown = page is self.shown_page
            for action in self.page_actions[page]:
                action.setVisible(shown)
            for dock in page.tool_windows:
                dock.setVisible(shown)
        if self.shown_page in self.layouts:
            self.restoreState(self.layouts[self.shown_page])
        else:
            self.connection_window.show()
            self.shown_page.arrange(self.connection_window)
        self.update_controls()  # Qt enables hidden toolbar buttons when it shows them again

    # Theme

    def restore_theme(self):
        name = QtCore.QSettings().value("theme", "Dark")
        self.set_theme(name if name in THEMES else "Dark")

    def set_theme(self, name):
        self.colors = apply_theme(QtWidgets.QApplication.instance(), name)
        self.theme_actions[name].setChecked(True)
        QtCore.QSettings().setValue("theme", name)
        set_dark_title_bar(self, name == "Dark")
        for page in self.pages:
            page.theme_changed()
        self.update_controls()  # redraws the button icons

    # Status and controls

    def show_status(self, message):
        self.status.setText(message)
        self.status.setToolTip(message)

    def blocker(self, page):
        """Return another page that is using the microscope, or None."""
        return next((other for other in self.pages if other is not page and other.active), None)

    def update_controls(self):
        """Update the controls of the window and of all pages, because what one page does can block the others."""
        recording = any(page.recording_active for page in self.pages)
        self.connect_button.setEnabled(not self.busy and not any(page.locks_connection for page in self.pages))
        self.connect_button.setText("Disconnect" if self.connected else "Connect")
        self.connect_button.setIcon(button_icon("plug", self.colors["text"], self.colors["disabled"]))
        self.connection_panel.setEnabled(not self.connected and not self.busy)
        bar = self.statusBar()
        bar.setProperty("state", "recording" if recording else "connected" if self.connected else "idle")
        bar.style().unpolish(bar)
        bar.style().polish(bar)
        for page in self.pages:
            page.update_controls()
            blocker = self.blocker(page)
            for button in page.microscope_buttons:
                button.setToolTip(f'Not available while "{blocker.title}" is using the microscope.' if blocker
                                  else self.tooltips[button])

    # Worker

    @property
    def busy(self):
        return self.current_action is not None

    def start(self, action, function, args, message, page=None):
        self.current_action = action
        self.current_page = page
        self.show_status(message)
        self.update_controls()
        self.request.emit(function, args)

    def end_action(self):
        action, page = self.current_action, self.current_page
        self.current_action = self.current_page = None
        return action, page

    @QtCore.pyqtSlot(object)
    def on_worker_finished(self, result):
        action, page = self.end_action()
        if page is not None:
            page.on_finished(action, result)
        elif action == "connect":
            self.source_name = result
            self.set_connected(True)
            self.show_status("Connected to " + result + self.save_connection_settings())
        else:
            self.set_connected(False)
            self.show_status(". ".join(["Disconnected", *(page.note for page in self.pages if page.note)]))
        self.update_controls()
        if self.closing and not self.busy:
            self.close()

    @QtCore.pyqtSlot(str)
    def on_worker_failed(self, error):
        action, page = self.end_action()
        if page is None:
            self.set_connected(False)
        else:
            page.on_failed(action, error)
            if action in page.save_actions:
                self.closing = False
        title = action.replace("_", " ").capitalize() + " failed"
        self.show_status(f"{title}: {error}")
        self.update_controls()
        if self.closing:
            self.close()
        else:
            QtWidgets.QMessageBox.critical(self, title, error)

    # Connection

    def connection_settings(self):
        return {name: field.text().strip() for name, field in zip(SETTINGS, self.connection_fields)}

    def load_connection_settings(self):
        """Fill in the connection settings saved in config.ini, if any."""
        try:
            self.saved_settings = load_settings()
        except RuntimeError as exc:
            self.show_status(str(exc))
        for name, field in zip(SETTINGS, self.connection_fields):
            if name in self.saved_settings:
                field.setText(self.saved_settings[name])
                field.setCursorPosition(0)  # show its beginning when it does not fit

    def save_connection_settings(self):
        """Save settings that have just worked. Return a text to add to the status, empty if nothing was saved."""
        settings = self.connection_settings()
        if not self.uses_settings or settings == self.saved_settings:
            return ""
        try:
            save_settings(settings)
        except OSError as exc:
            return f". Could not save the connection settings: {exc}"
        self.saved_settings = settings
        return ". Connection settings saved to config.ini"

    def connection_settings_complete(self):
        """Return whether the required settings are given; if not, tell the user which ones are missing."""
        settings = self.connection_settings()
        labels = {"host": "Database host", "fingerprint": "Controller fingerprint"}
        missing = [name for name in labels if not settings[name]]
        if not missing:
            return True
        self.connection_window.show()
        self.connection_fields[SETTINGS.index(missing[0])].setFocus()
        QtWidgets.QMessageBox.critical(
            self, "Connection settings missing",
            "Not set: " + ", ".join(labels[name] for name in missing) + ".\n\n"
            "Enter the missing values in the Connection panel. They are saved to config.ini on this computer "
            "after the first successful connection.")
        return False

    def set_connected(self, connected):
        self.connected = connected
        for page in self.pages:
            page.connection_changed()

    def toggle_connection(self):
        if self.connected:
            self.disconnect_instrument()
        elif not self.uses_settings or self.connection_settings_complete():
            self.start("connect", self.instrument.connect, tuple(self.connection_settings().values()),
                       "Connecting...")

    def disconnect_instrument(self):
        for page in self.pages:
            page.stop()
        self.start("disconnect", self.instrument.disconnect, (), "Disconnecting...")

    def closeEvent(self, event):
        """Finish the current action and disconnect before closing; both end by calling close() again."""
        if self.busy:
            event.ignore()
            self.closing = True
            for page in self.pages:
                page.stop()
            self.update_controls()
            self.show_status("Finishing the current operation before closing...")
        elif self.connected:
            event.ignore()
            self.closing = True
            self.disconnect_instrument()
        else:
            self.worker_thread.quit()
            self.worker_thread.wait()
            event.accept()


def run_app(name, title, instrument, page_classes, connection_note=None):
    """Show the window and return the exit code. The theme is remembered under the app's name."""
    app = QtWidgets.QApplication(sys.argv[:1])
    app.setOrganizationName("NeaSNOMdataLogger")
    app.setApplicationName(name)
    window = AppWindow(title, instrument, page_classes, connection_note)
    window.show()
    return app.exec_()
