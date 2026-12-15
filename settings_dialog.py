# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import copy
import re
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QTabWidget,
                             QLabel, QPushButton, QCheckBox, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox,
                             QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QListWidget,
                             QFileDialog, QMessageBox, QScrollArea, QDialogButtonBox)

import settings

# =======================================================================================================
# CONSTANTS =============================================================================================
# =======================================================================================================
FOLDER = Path(__file__).resolve().parent

# Tabs and the settings.json sections on each. Sections not listed here get a tab of their own.
TABS = [
    ("Devices", ["communication", "slave_addresses", "heater_output"]),
    ("Control", ["control", "rate_check", "run_test"]),
    ("Calibration", ["calibration"]),
    ("Program", ["program"]),
    ("Cell map", ["__cell_map__"]),
]

# Kept in settings.json as they are, not shown or changed here
HIDDEN = {"linear_motion"}

SECTION_TITLES = {
    "communication": "Communication",
    "slave_addresses": "Modbus slave addresses",
    "heater_output": "Heater output (4-20 mA)",
    "control": "Temperature control",
    "rate_check": "Heating rate check",
    "run_test": "Run Test",
    "calibration": "Calibration",
    "program": "Program",
}

# (section, key): (label, kind, unit, tooltip, options)
# kinds: int, float, float_opt (None = not measured), bool, text, choice, method, port, file, folder
FIELDS = {
    ("communication", "brainchild_port"): ("BrainChild modules COM port", "port", "", "Port of the RS-485 adapter to the control box. Blank = search every COM port.", None),
    ("communication", "arduino_port"): ("Arduino COM port", "port", "", "Blank = find the Arduino automatically.", None),

    ("slave_addresses", "panels"): ("Panels (SIO-16TC)", "int", "", "Modbus address of the panel thermocouple module.", (1, 247)),
    ("slave_addresses", "tc_bank_1"): ("TC01-TC16 (SIO-16TC)", "int", "", "", (1, 247)),
    ("slave_addresses", "tc_bank_2"): ("TC17-TC32 (SIO-16TC)", "int", "", "", (1, 247)),
    ("slave_addresses", "voltage_inputs"): ("Voltage inputs (SIO-16AIV)", "int", "", "", (1, 247)),
    ("slave_addresses", "current_outputs"): ("Current outputs (SIO-8AOU)", "int", "", "4-20 mA outputs to the heater relays.", (1, 247)),

    ("heater_output", "min_mA"): ("Minimum output", "float", "mA", "Output with the heaters off.", (0.0, 24.0)),
    ("heater_output", "max_mA"): ("Maximum output", "float", "mA", "Output at full heater power.", (0.0, 24.0)),

    ("control", "method"): ("Control method", "method", "", "PID or Threshold for every relay channel.", ["PID", "Threshold"]),
    ("control", "threshold"): ("Threshold band", "float", "°C", "Band used by the Threshold method.", (0.0, 1000.0)),
    ("control", "loop_period_s"): ("Loop period", "float", "s", "Time between control updates.", (0.05, 60.0)),
    ("control", "safety_buffer"): ("Safety buffer", "float", "", "Heaters are cut at this fraction of the shut down temperature.", (0.0, 1.0)),
    ("control", "safety_on_average"): ("Safety cut-off on channel average (override)", "bool", "", "Checks the panel average of each relay channel instead of every panel. Switched off when the program closes.", None),

    ("rate_check", "enabled"): ("Check heating rate", "bool", "", "Same as Settings > Heating rate check.", None),
    ("rate_check", "margin"): ("Margin", "float", "", "Alarm above the calibrated rate x (1 + margin). 0.2 = 20 %.", (0.0, 10.0)),
    ("rate_check", "window_s"): ("Fit window", "float", "s", "Straight line fit over this time.", (0.5, 600.0)),
    ("rate_check", "hold_s"): ("Hold time", "float", "s", "Above the limit for this long before the alarm.", (0.0, 600.0)),
    ("rate_check", "prompt_s"): ("Answer time", "int", "s", "Time to answer the alarm before the shut down.", (1, 600)),

    ("run_test", "duration_s"): ("Duration", "int", "s", "", (1, 36000)),
    ("run_test", "time_step_s"): ("Time step", "int", "s", "", (1, 3600)),

    ("program", "last_project"): ("Last project", "file", "", "Control sheet opened at start.", None),
    ("program", "log_folder"): ("Log folder", "folder", "", "Blank = next to the control sheet.", None),
    ("program", "simulate"): ("Simulate the rig", "bool", "", "Run without the hardware (testing only).", None),
}


# =======================================================================================================
# SECONDARY FUNCTIONS ===================================================================================
# =======================================================================================================
def pretty(key):
    return key.replace("_", " ").capitalize()

def flatten(data, prefix=""):
    out = {}
    for key, value in data.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict) and value and not name.startswith(("calibration.heating_rates", "calibration.run_tests")):
            out.update(flatten(value, name + "."))
        else:
            out[name] = value
    return out

def changes(old, new):
    a, b = flatten(old), flatten(new)
    return [key for key in sorted(set(a) | set(b)) if a.get(key) != b.get(key)]

def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# =======================================================================================================
# FIELD WIDGETS =========================================================================================
# =======================================================================================================
class Field:
    """One setting: a widget plus get/set for its settings.json value."""

    def __init__(self, section, key, value):
        spec = FIELDS.get((section, key))
        if spec is None:
            spec = (pretty(key), self.guess(value), "", "", None)
        self.label, self.kind, self.unit, tooltip, self.options = spec
        self.extra = None                       # value kept as is (per channel method)
        self.widget = self.build()
        if tooltip:
            self.widget.setToolTip(tooltip)
        self.set(value)

    @staticmethod
    def guess(value):
        if isinstance(value, bool):
            return "bool"
        if isinstance(value, int):
            return "int"
        if isinstance(value, float) or value is None:
            return "float_opt" if value is None else "float"
        return "text"

    def build(self):
        kind = self.kind
        if kind == "bool":
            return QCheckBox()
        if kind == "int":
            box = QSpinBox()
            low, high = self.options or (-10 ** 9, 10 ** 9)
            box.setRange(low, high)
            if self.unit:
                box.setSuffix(f" {self.unit}")
            return box
        if kind in ("float", "float_opt"):
            box = QDoubleSpinBox()
            low, high = self.options or (-1e9, 1e9)
            box.setRange(low, high)
            box.setDecimals(3)
            if self.unit:
                box.setSuffix(f" {self.unit}")
            if kind == "float":
                return box
            # Checkbox in front: unticked = not measured (None)
            self.spin = box
            self.set_box = QCheckBox("Set")
            self.set_box.toggled.connect(box.setEnabled)
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.set_box)
            layout.addWidget(box, 1)
            return row
        if kind in ("choice", "method"):
            return QComboBox()
        if kind == "port":
            box = QComboBox()
            box.setEditable(True)
            box.lineEdit().setPlaceholderText("Automatic")
            box.addItem("")
            try:
                import serial.tools.list_ports
                for port in serial.tools.list_ports.comports():
                    box.addItem(port.device)
                    box.setItemData(box.count() - 1, port.description, Qt.ItemDataRole.ToolTipRole)
            except Exception:
                pass
            return box
        if kind in ("file", "folder"):
            self.line = QLineEdit()
            button = QPushButton("Browse...")
            button.clicked.connect(self.browse)
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.line, 1)
            layout.addWidget(button)
            return row
        return QLineEdit()

    def browse(self):
        start = self.line.text() or str(FOLDER)
        if self.kind == "file":
            path, _ = QFileDialog.getOpenFileName(self.widget, self.label, start, "Excel Files (*.xlsx *.xlsm)")
        else:
            path = QFileDialog.getExistingDirectory(self.widget, self.label, start)
        if path:
            self.line.setText(path)

    def set(self, value):
        kind, w = self.kind, self.widget
        if kind == "bool":
            w.setChecked(bool(value))
        elif kind == "int":
            w.setValue(int(value or 0))
        elif kind == "float":
            w.setValue(float(value or 0.0))
        elif kind == "float_opt":
            self.set_box.setChecked(value is not None)
            self.spin.setEnabled(value is not None)
            if value is not None:
                self.spin.setValue(float(value))
        elif kind == "choice":
            w.clear()
            for text, data in self.options:
                w.addItem(text, data)
            index = w.findData(value)
            if index < 0:
                w.addItem(str(value), value)
                index = w.count() - 1
            w.setCurrentIndex(index)
        elif kind == "method":
            w.clear()
            for option in self.options:
                w.addItem(option, option)
            self.extra = None
            if isinstance(value, dict):
                self.extra = copy.deepcopy(value)
                w.addItem("Per channel (" + ", ".join(f"{k}: {v}" for k, v in value.items()) + ")", "__per_channel__")
                w.setCurrentIndex(w.count() - 1)
            else:
                index = w.findData(value)
                w.setCurrentIndex(index if index >= 0 else 0)
        elif kind == "port":
            w.setCurrentText(value or "")
        elif kind in ("file", "folder"):
            self.line.setText(value or "")
        else:
            w.setText("" if value is None else str(value))

    def get(self):
        kind, w = self.kind, self.widget
        if kind == "bool":
            return w.isChecked()
        if kind == "int":
            return w.value()
        if kind == "float":
            return round(w.value(), 6)
        if kind == "float_opt":
            return round(self.spin.value(), 6) if self.set_box.isChecked() else None
        if kind == "choice":
            return w.currentData()
        if kind == "method":
            data = w.currentData()
            return copy.deepcopy(self.extra) if data == "__per_channel__" else data
        if kind == "port":
            return w.currentText().strip()
        if kind in ("file", "folder"):
            return self.line.text().strip()
        return w.text()

    def label_text(self):
        return self.label + ":"


# =======================================================================================================
# CALIBRATION PAGE ======================================================================================
# =======================================================================================================
class CalibrationPage(QWidget):
    COLUMNS = ["Panel", "Rate (°C/s)", "Coast (°C)", "Date"]

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        dates = QGroupBox("Calibration dates (YYYY-MM-DD)")
        form = QFormLayout(dates)
        self.panels = QLineEdit()
        self.motor = QLineEdit()
        form.addRow("Panels:", self.panels)
        form.addRow("Motor:", self.motor)
        layout.addWidget(dates)

        rates = QGroupBox("Heating rates (from Run Test)")
        rates_layout = QVBoxLayout(rates)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        rates_layout.addWidget(self.table)
        buttons = QHBoxLayout()
        add = QPushButton("Add panel")
        add.clicked.connect(lambda: self.add_rate("", {}))
        remove = QPushButton("Remove selected")
        remove.clicked.connect(self.remove_rates)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch()
        rates_layout.addLayout(buttons)
        layout.addWidget(rates, 1)

        tests = QGroupBox("Control sheets with a completed Run Test")
        tests_layout = QVBoxLayout(tests)
        self.tests = QListWidget()
        self.tests.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        tests_layout.addWidget(self.tests)
        buttons = QHBoxLayout()
        remove = QPushButton("Remove selected")
        remove.clicked.connect(lambda: [self.tests.takeItem(self.tests.row(i)) for i in self.tests.selectedItems()])
        clear = QPushButton("Clear all")
        clear.clicked.connect(self.tests.clear)
        buttons.addWidget(remove)
        buttons.addWidget(clear)
        buttons.addStretch()
        tests_layout.addLayout(buttons)
        layout.addWidget(tests, 1)

    def add_rate(self, panel, data):
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = [panel, data.get("rate", ""), data.get("coast", ""), data.get("date", "")]
        for column, value in enumerate(values):
            self.table.setItem(row, column, QTableWidgetItem("" if value is None else str(value)))

    def remove_rates(self):
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def set(self, calibration):
        self.calibration = copy.deepcopy(calibration)
        self.panels.setText(calibration.get("panels") or "")
        self.motor.setText(calibration.get("motor") or "")
        self.table.setRowCount(0)
        for panel, data in (calibration.get("heating_rates") or {}).items():
            self.add_rate(panel, data if isinstance(data, dict) else {})
        self.tests.clear()
        self.run_test_dates = dict(calibration.get("run_tests") or {})
        for path, date in self.run_test_dates.items():
            item_text = f"{date}   {path}"
            self.tests.addItem(item_text)
            self.tests.item(self.tests.count() - 1).setData(Qt.ItemDataRole.UserRole, path)

    def get(self):
        # Returns (calibration, errors)
        errors = []
        out = copy.deepcopy(self.calibration)
        out["panels"] = self.panels.text().strip()
        out["motor"] = self.motor.text().strip()
        rates = {}
        for row in range(self.table.rowCount()):
            cell = lambda c: (self.table.item(row, c).text().strip() if self.table.item(row, c) else "")
            panel = cell(0)
            if not panel:
                continue
            rate, coast = number(cell(1)), number(cell(2))
            if rate is None or rate <= 0:
                errors.append(f"Heating rate of {panel} must be a number above 0.")
                continue
            if cell(2) and coast is None:
                errors.append(f"Coast of {panel} must be a number.")
                continue
            if panel in rates:
                errors.append(f"{panel} is listed twice in the heating rates.")
            rates[panel] = {"rate": rate, "coast": coast if coast is not None else 0.0, "date": cell(3)}
        out["heating_rates"] = rates
        out["run_tests"] = {self.tests.item(i).data(Qt.ItemDataRole.UserRole):
                            self.run_test_dates[self.tests.item(i).data(Qt.ItemDataRole.UserRole)]
                            for i in range(self.tests.count())}
        return out, errors


# =======================================================================================================
# CELL MAP PAGE =========================================================================================
# =======================================================================================================
CELL_MAP_TITLES = {
    "project_info": "Project information",
    "safety": "Safety limits",
    "calibration": "Calibration (written by the program)",
    "rc_control": "Relay channel control",
    "rc_control_method": "Relay channel control method",
    "PIDs": "PID gains",
    "panel_config": "Panel configuration",
    "motion_control": "Motion control",
    "HEs": "Heating elements",
    "TCs": "Thermocouples",
    "VIs": "Voltage inputs",
    "profiles": "Profiles",
    "data_sheets": "Data sheets",
}
CELL_MAP_LABELS = {
    "max_he_temp": "Max HE temperature",
    "shut_down_temp": "Shut down temperature",
    "min_tc_reading": "Min TC reading",
    "max_tc_reading": "Max TC reading",
}
SINGLE_CELLS = {"project_info", "safety", "calibration", "motion_control"}     # "SHEET!CELL" values
CELL_RE = re.compile(r"^[^!]+![A-Z]{1,3}[0-9]+$")
COLUMN_RE = re.compile(r"^[A-Z]{1,3}$")
ADDRESS_RE = re.compile(r"^[A-Z]{1,3}[0-9]+$")


class CellMapPage(QWidget):
    """Edits cell_map.json: where the program reads and writes in the HTRIS Control Sheet."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        note = QLabel("Where the program reads and writes in the HTRIS Control Sheet. Single cells as SHEET!CELL "
                      "(e.g. SYSTEM!E2, blank = not mapped), columns as letters (e.g. C). "
                      "Reload the project after saving to use the new map.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)

        buttons = QHBoxLayout()
        for text, slot in (("Import cell map...", self.import_file), ("Export cell map...", self.export_file),
                           ("Restore default cell map", self.restore_defaults)):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)

    # ---- BUILDING -----------------------------------------------------------------------------------
    def set(self, cell_map):
        self.loaded = copy.deepcopy(cell_map)
        self.inputs = {}                        # path: (kind, widget)
        page = QWidget()
        page_layout = QVBoxLayout(page)
        for key, value in cell_map.items():
            page_layout.addWidget(self.group(CELL_MAP_TITLES.get(key, pretty(key)), (key,), value))
        page_layout.addStretch()
        self.scroll.setWidget(page)

    def group(self, title, path, value):
        group = QGroupBox(title)
        form = QFormLayout(group)
        if isinstance(value, list) and all(isinstance(v, dict) for v in value):
            # One block per sheet, e.g. HEs on SYSTEM and on SPEC SHEET
            for i, item in enumerate(value):
                form.addRow(self.group(f"Part {i + 1}" + (f" ({item['sheet']})" if "sheet" in item else ""),
                                       path + (i,), item))
            return group
        for key, item in value.items():
            label = CELL_MAP_LABELS.get(key, pretty(key) if "_" in key or key.islower() else key) + ":"
            if isinstance(item, dict) or (isinstance(item, list) and item and all(isinstance(v, dict) for v in item)):
                form.addRow(self.group(pretty(key) if key.islower() else key, path + (key,), item))
            else:
                form.addRow(label, self.field(path + (key,), item))
        return group

    def field(self, path, value):
        if isinstance(value, bool) or not isinstance(value, (int, str, list)):
            box = QLineEdit(str(value))
            box.setEnabled(False)               # unknown type, kept as is
            return box
        if isinstance(value, int):
            box = QSpinBox()
            box.setRange(1, 1048576)
            box.setValue(value)
            self.inputs[path] = ("int", box)
            return box
        if isinstance(value, list):
            box = QLineEdit(", ".join(str(v) for v in value))
            box.setPlaceholderText("comma separated, e.g. C, D, E")
            self.inputs[path] = ("list", box)
            return box
        box = QLineEdit(value)
        if path[0] in SINGLE_CELLS:
            box.setPlaceholderText("not mapped")
        self.inputs[path] = ("str", box)
        return box

    # ---- VALUES -------------------------------------------------------------------------------------
    @staticmethod
    def check(path, value):
        # Returns an error message or None
        name = " > ".join(str(p + 1) if isinstance(p, int) else str(p) for p in path)
        key = path[-1]
        parent = path[-2] if len(path) > 1 else None
        if path[0] in SINGLE_CELLS and len(path) == 2:
            if value and not CELL_RE.match(value):
                return f"{name}: '{value}' is not SHEET!CELL (e.g. SYSTEM!E2)."
        elif parent == "columns" or key == "first_column":
            if not COLUMN_RE.match(value):
                return f"{name}: '{value}' is not a column letter."
        elif key == "sheet" or key == "name":
            if not value:
                return f"{name}: the sheet name is empty."
        return None

    def get(self):
        # Returns (cell_map, errors)
        data = copy.deepcopy(self.loaded)
        errors = []
        for path, (kind, widget) in self.inputs.items():
            if kind == "int":
                value = widget.value()
            elif kind == "list":
                value = [v.strip().upper() for v in widget.text().split(",") if v.strip()]
                for v in value:
                    pattern = ADDRESS_RE if path[-1] == "first_cells" else COLUMN_RE
                    if not pattern.match(v):
                        errors.append(f"{' > '.join(map(str, path))}: '{v}' is not valid.")
            else:
                value = widget.text().strip()
                if path[0] in SINGLE_CELLS and "!" in value:
                    sheet, cell = value.rsplit("!", 1)
                    value = f"{sheet}!{cell.upper()}"
                elif path[-2:-1] == ("columns",) or path[-1] == "first_column":
                    value = value.upper()
                error = self.check(path, value)
                if error:
                    errors.append(error)
            target = data
            for p in path[:-1]:
                target = target[p]
            target[path[-1]] = value
        return data, errors

    # ---- BUTTONS ------------------------------------------------------------------------------------
    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import cell map", str(FOLDER), "JSON Files (*.json)")
        if not path:
            return
        try:
            data = settings.read(Path(path), settings.DEFAULT_CELL_MAP)
        except Exception as error:
            QMessageBox.warning(self, "Import Error", f"Could not read the cell map:\n\n{error}")
            return
        self.set(data)
        QMessageBox.information(self, "Import", f"Loaded {Path(path).name}. Check the cells, then Save to apply them.")

    def export_file(self):
        data, errors = self.get()
        if errors:
            QMessageBox.warning(self, "Export", "Fix these first:\n\n" + "\n".join(f"- {e}" for e in errors))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export cell map", str(FOLDER / "cell_map_export.json"),
                                              "JSON Files (*.json)")
        if not path:
            return
        try:
            settings.save(Path(path), data)
        except Exception as error:
            QMessageBox.warning(self, "Export Error", f"Could not write the file:\n\n{error}")
            return
        QMessageBox.information(self, "Export", f"Cell map written to {Path(path).name}.")

    def restore_defaults(self):
        answer = QMessageBox.question(self, "Restore default cell map",
                                      "Reset the cell map to the layout of a new HTRIS Control Sheet?\n\n"
                                      "Nothing is saved until you press Save.")
        if answer == QMessageBox.StandardButton.Yes:
            self.set(copy.deepcopy(settings.DEFAULT_CELL_MAP))


# =======================================================================================================
# SETTINGS DIALOG =======================================================================================
# =======================================================================================================
class SettingsDialog(QDialog):
    """Edits copies of the settings and the cell map. After Save: result_settings and result_cell_map."""

    def __init__(self, app_settings, cell_map, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change settings")
        self.setMinimumSize(680, 600)
        self.original = copy.deepcopy(app_settings)
        self.original_cell_map = copy.deepcopy(cell_map)
        self.result_settings = None
        self.result_cell_map = None
        self.fields = {}            # (section, key): Field

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        shown = {s for _, sections in TABS for s in sections} | HIDDEN
        tabs = TABS + [(SECTION_TITLES.get(s, pretty(s)), [s]) for s in app_settings
                       if s not in shown and isinstance(app_settings[s], dict)]
        for title, sections in tabs:
            if sections == ["calibration"]:
                self.calibration = CalibrationPage()
                self.tabs.addTab(self.calibration, title)
                continue
            if sections == ["__cell_map__"]:
                self.cell_map = CellMapPage()
                self.tabs.addTab(self.cell_map, title)
                continue
            page = QWidget()
            page_layout = QVBoxLayout(page)
            for section in sections:
                if section in app_settings:
                    page_layout.addWidget(self.section_box(section, app_settings[section]))
            page_layout.addStretch()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.tabs.addTab(scroll, title)

        # ---- BUTTONS ----
        buttons = QHBoxLayout()
        for text, slot in (("Import settings...", self.import_file), ("Export settings...", self.export_file),
                           ("Restore default settings", self.restore_defaults)):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch()
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        buttons.addWidget(box)
        layout.addLayout(buttons)

        self.load(app_settings)
        self.cell_map.set(cell_map)
        self.fields[("control", "safety_on_average")].widget.toggled.connect(self.warn_average)

    def warn_average(self, checked):
        if not checked:
            return
        reply = QMessageBox.warning(
            self, "Safety override",
            "The safety cut-off will check the average temperature of each relay channel instead of every "
            "single panel.\n\nThis may lead to damage of the equipment: a single panel may exceed the maximum "
            "temperature if another panel in its group is significantly cooler.\n\n"
            "The override is switched off when the program is closed.\n\nSwitch the override on?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            box = self.fields[("control", "safety_on_average")].widget
            box.blockSignals(True)
            box.setChecked(False)
            box.blockSignals(False)

    def section_box(self, section, values):
        group = QGroupBox(SECTION_TITLES.get(section, pretty(section)))
        form = QFormLayout(group)
        keys = [k for (s, k) in FIELDS if s == section and k in values] + \
               [k for k in values if (section, k) not in FIELDS]
        for key in keys:
            value = values[key]
            if isinstance(value, (dict, list)) and (section, key) not in FIELDS:
                continue                                # kept as is
            field = Field(section, key, value)
            self.fields[(section, key)] = field
            form.addRow(field.label_text(), field.widget)
        return group

    # ---- VALUES -------------------------------------------------------------------------------------
    def load(self, data):
        data = settings.fill_missing(copy.deepcopy(data), settings.DEFAULT_SETTINGS)
        for section in HIDDEN:                          # never taken from an import or the defaults
            if section in self.original:
                data[section] = copy.deepcopy(self.original[section])
        for (section, key), field in self.fields.items():
            if key in data.get(section, {}):
                field.set(data[section][key])
        self.calibration.set(data.get("calibration", {}))
        self.loaded = data

    def collect(self):
        # Returns (settings, errors)
        data = copy.deepcopy(self.loaded)
        for (section, key), field in self.fields.items():
            data.setdefault(section, {})[key] = field.get()
        data["calibration"], errors = self.calibration.get()

        ports = data["communication"]
        if ports.get("brainchild_port") and ports.get("brainchild_port") == ports.get("arduino_port"):
            errors.append("The BrainChild modules and the Arduino cannot use the same COM port.")
        used = list(data["slave_addresses"].values())
        if len(set(used)) != len(used):
            errors.append("Every Modbus device needs its own slave address.")
        output = data["heater_output"]
        if output["min_mA"] >= output["max_mA"]:
            errors.append("The minimum heater output must be below the maximum.")
        if data["run_test"]["time_step_s"] > data["run_test"]["duration_s"]:
            errors.append("The Run Test time step is longer than the test.")
        return data, errors

    # ---- BUTTONS ------------------------------------------------------------------------------------
    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import settings", str(FOLDER), "JSON Files (*.json)")
        if not path:
            return
        try:
            data = settings.read(Path(path), settings.DEFAULT_SETTINGS)
        except Exception as error:
            QMessageBox.warning(self, "Import Error", f"Could not read the settings file:\n\n{error}")
            return
        box = self.fields[("control", "safety_on_average")].widget
        data["control"]["safety_on_average"] = box.isChecked()      # an import never switches the override on
        box.blockSignals(True)
        self.load(data)
        box.blockSignals(False)
        QMessageBox.information(self, "Import", f"Loaded {Path(path).name}. Check the values, then Save to apply them.")

    def export_file(self):
        data, errors = self.collect()
        if errors:
            QMessageBox.warning(self, "Export", "Fix these first:\n\n" + "\n".join(f"- {e}" for e in errors))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export settings", str(FOLDER / "settings_export.json"),
                                              "JSON Files (*.json)")
        if not path:
            return
        try:
            settings.save(Path(path), data)
        except Exception as error:
            QMessageBox.warning(self, "Export Error", f"Could not write the file:\n\n{error}")
            return
        QMessageBox.information(self, "Export", f"Settings written to {Path(path).name}.")

    def restore_defaults(self):
        answer = QMessageBox.question(self, "Restore default settings",
                                      "Reset the settings to the program defaults?\n\n"
                                      "The calibration, the last project and the cell map are kept. "
                                      "Nothing is saved until you press Save.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        current, _ = self.collect()
        data = copy.deepcopy(settings.DEFAULT_SETTINGS)
        data["calibration"] = current["calibration"]
        data["program"]["last_project"] = current["program"]["last_project"]
        box = self.fields[("control", "safety_on_average")].widget
        box.blockSignals(True)
        self.load(data)
        box.blockSignals(False)

    def accept(self):
        data, errors = self.collect()
        cell_map, map_errors = self.cell_map.get()
        errors += [f"Cell map: {e}" for e in map_errors]
        if errors:
            QMessageBox.warning(self, "Settings", "Nothing was saved:\n\n" + "\n".join(f"- {e}" for e in errors))
            return
        self.result_settings = data
        self.result_cell_map = cell_map
        super().accept()

    def changed(self):
        # Returns (changed settings, changed cell map entries)
        if self.result_settings is None:
            return [], []
        return (changes(self.original, self.result_settings),
                changes(self.original_cell_map, self.result_cell_map))
