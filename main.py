# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import sys
import csv
import threading
import time
from pathlib import Path
from datetime import datetime

import numpy as np
from PyQt6.QtCore import Qt, QSize, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon, QAction, QKeySequence, QShortcut
from PyQt6.QtSvgWidgets import QSvgWidget
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QPushButton, QCheckBox, QComboBox, QDialog, QScrollArea,
                             QStackedWidget, QFileDialog, QMessageBox, QDoubleSpinBox, QStyleFactory,
                             QInputDialog, QProgressDialog, QPlainTextEdit)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

import settings
import project_manager as pj
import htris
import controls
import arduino_comm
import simulation
import create_template
import settings_dialog

# =======================================================================================================
# CONSTANTS =============================================================================================
# =======================================================================================================
FOLDER = Path(__file__).resolve().parent
ICON = str(FOLDER / "resources" / "icon.ico")
RUN_ICON = str(FOLDER / "resources" / "Run.svg")

GREY = "background-color: #888888; color: #cccccc; border-radius: 3px; padding: 3px;"
RED = "background-color: #c0392b; color: white; border-radius: 3px; padding: 3px;"
BLUE = "background-color: #4a90d9; color: white; border-radius: 3px; padding: 4px 10px;"
TEST_TODO = "background-color: #e85f5f; color: white; border-radius: 3px; padding: 3px;"
TEST_DONE = "background-color: #57de69; color: white; border-radius: 3px; padding: 3px;"
HEADING = "font-weight: bold; font-size: 13px; padding: 4px 0px;"
BOLD = "font-weight: bold; padding: 0 4px;"
ACTIVITY = "font-style: italic; font-size: 12px; padding: 0px 8px; color: "

BUSY = "#e67e22"
INFO = "#2c7db0"
SUCCESS = "#27ae60"
ERROR = "#c0392b"

BUTTON_WIDTH = 200

CENTRE = Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter

# Side view of the rig for the Set carriage position window
CARRIAGE_DIAGRAM = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 270" font-family="Arial" font-size="14">
<rect width="680" height="270" fill="#ffffff"/>
<g fill="#eeeeee" stroke="#555555" stroke-width="1.2">
<rect x="60" y="190" width="560" height="16"/>
<rect x="60" y="160" width="140" height="30"/>
<rect x="80" y="122" width="72" height="38"/>
<rect x="250" y="150" width="150" height="18"/>
<rect x="282" y="168" width="18" height="22"/>
<rect x="350" y="168" width="18" height="22"/>
<rect x="400" y="44" width="14" height="124"/>
<line x1="258" y1="150" x2="400" y2="56"/>
</g>
<rect x="414" y="50" width="12" height="104" fill="#f0997b" stroke="#993c1d" stroke-width="1.2"/>
<g stroke="#888888" stroke-width="0.8" stroke-dasharray="4 3">
<line x1="262" y1="96" x2="300" y2="121"/>
<line x1="426" y1="100" x2="452" y2="100"/>
</g>
<g fill="#222222">
<text x="116" y="146" text-anchor="middle" font-weight="bold">Motor</text>
<text x="130" y="179" text-anchor="middle" font-size="12">Motor-side base</text>
<text x="258" y="90" text-anchor="end" font-weight="bold">Frame</text>
<text x="458" y="105" font-weight="bold">Heating panels</text>
<text x="620" y="180" text-anchor="end" font-size="12">Specimen end</text>
<text x="560" y="224" text-anchor="middle" font-size="12">Track</text>
</g>
<g stroke="#4c8a12" stroke-width="1.8">
<line x1="200" y1="150" x2="200" y2="238"/>
<line x1="250" y1="140" x2="250" y2="238"/>
<line x1="206" y1="228" x2="244" y2="228"/>
</g>
<polygon points="201,228 209,224 209,232" fill="#4c8a12"/>
<polygon points="249,228 241,224 241,232" fill="#4c8a12"/>
<text x="225" y="258" text-anchor="middle" font-weight="bold" fill="#4c8a12">Carriage position (mm)</text>
</svg>"""


# =======================================================================================================
# SECONDARY FUNCTIONS ===================================================================================
# =======================================================================================================
def notify(title, message, parent=None):
    msg = QMessageBox(parent)
    msg.setWindowTitle(title)
    msg.setText(message)
    msg.setWindowIcon(QIcon(ICON))
    msg.exec()

def notify_scroll(title, message, parent=None):
    # Like notify, for long text: read only and scrollable
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setWindowIcon(QIcon(ICON))
    dialog.resize(900, 600)
    text = QPlainTextEdit(message)
    text.setReadOnly(True)
    text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    button = QPushButton("OK")
    button.clicked.connect(dialog.accept)
    row = QHBoxLayout()
    row.addStretch()
    row.addWidget(button)
    layout = QVBoxLayout(dialog)
    layout.addWidget(text)
    layout.addLayout(row)
    dialog.exec()

def log_change(project, message):
    # Appends to '<project>_changes.log' next to the control sheet
    path = Path(project.file_path)
    log_path = path.with_name(f"{path.stem}_changes.log")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {message}\n")
    except OSError as error:
        print(f"[ui] could not write change log: {error}")

def show(value, unit=""):
    if value is None or value == "":
        return "---"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value} {unit}".strip()

def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())

def styled_label(text, style):
    label = QLabel(text, alignment=CENTRE)
    label.setStyleSheet(style)
    return label

def scroll_area(layout):
    widget = QWidget()
    widget.setLayout(layout)
    area = QScrollArea()
    area.setWidget(widget)
    area.setWidgetResizable(True)
    return area


# =======================================================================================================
# WORKER THREADS ========================================================================================
# =======================================================================================================
class ConfigureWorker(QThread):
    # Runs htris.configure_system in the background
    finished_signal = pyqtSignal(object)
    error_signal = pyqtSignal(str)

    def __init__(self, project, app_settings, carriage, cell_map, parent=None):
        super().__init__(parent)
        self.project = project
        self.app_settings = app_settings
        self.carriage = carriage
        self.cell_map = cell_map

    def run(self):
        try:
            self.finished_signal.emit(htris.configure_system(self.project, self.app_settings, self.carriage, self.cell_map))
        except Exception as error:
            self.error_signal.emit(str(error))


class TestWorker(QThread):
    # Runs htris.run_test in the background
    progress_signal = pyqtSignal(float, float)              # (elapsed_s, avg_temp)
    finished_signal = pyqtSignal(bool, list, list, str, object)     # (success, times, temps, message, heating rates)

    def __init__(self, project, port, app_settings, target_temp, parent=None):
        super().__init__(parent)
        self.project = project
        self.port = port
        self.app_settings = app_settings
        self.target_temp = target_temp
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def run(self):
        try:
            result = htris.run_test(self.project, self.port, self.app_settings, self.target_temp,
                                    progress_cb=self.progress_signal.emit, stop_event=self.stop_event)
        except Exception as error:
            result = (False, [], [], f"Test failed: {error}", {})
        self.finished_signal.emit(*result)


class ExperimentWorker(QThread):
    # Runs htris.run_experiment in the background
    progress_signal = pyqtSignal(object)
    finished_signal = pyqtSignal(object)
    error_signal = pyqtSignal(str)

    def __init__(self, project, port, app_settings, cell_map, carriage, sheet_name, parent=None):
        super().__init__(parent)
        self.project = project
        self.port = port
        self.app_settings = app_settings
        self.cell_map = cell_map
        self.carriage = carriage
        self.sheet_name = sheet_name
        self.stop_event = threading.Event()
        self.halt_event = threading.Event()
        self.alarm = {"answer": None, "dont_ask": False}

    def stop(self):
        self.stop_event.set()

    def run(self):
        try:
            result = htris.run_experiment(self.project, self.port, self.app_settings, self.cell_map,
                                          carriage=self.carriage, sheet_name=self.sheet_name,
                                          stop_event=self.stop_event, progress_cb=self.progress_signal.emit,
                                          halt_event=self.halt_event, alarm=self.alarm)
            self.finished_signal.emit(result)
        except Exception as error:
            self.error_signal.emit(str(error))


# =======================================================================================================
# DIALOGS ===============================================================================================
# =======================================================================================================
class RunTestDialog(QDialog):
    def __init__(self, project, port, app_settings, parent=None):
        super().__init__(parent)
        self.project = project
        self.port = port
        self.app_settings = app_settings
        self.time_data = []
        self.temp_data = []
        self.target_temp = None
        self.worker = None
        self.saved = False
        self.rates = {}

        self.setWindowTitle("Run Test")
        self.setMinimumSize(700, 540)
        self.setWindowIcon(QIcon(ICON))
        self.max_allowed = htris.safety(project, "max_he_temp")

        main_layout = QVBoxLayout(self)

        input_row = QHBoxLayout()
        input_row.addWidget(QLabel("Target temperature (°C):"))
        self.spin_target = QDoubleSpinBox()
        self.spin_target.setRange(1.0, float(self.max_allowed))
        self.spin_target.setValue(min(200.0, float(self.max_allowed)))
        self.spin_target.setSuffix(" °C")
        self.spin_target.setDecimals(1)
        self.spin_target.setFixedWidth(110)
        input_row.addWidget(self.spin_target)

        label = QLabel(f"Max allowed: {show(self.max_allowed)} °C")
        label.setStyleSheet("color: grey;")
        input_row.addWidget(label)
        input_row.addStretch()

        self.btn_run = QPushButton("▶  Run Test")
        self.btn_run.setStyleSheet(BLUE)
        self.btn_run.clicked.connect(self.execute_test)
        input_row.addWidget(self.btn_run)

        self.btn_stop_test = QPushButton("⏹  Stop Test")
        self.btn_stop_test.setEnabled(False)
        self.btn_stop_test.setStyleSheet(GREY)
        self.btn_stop_test.clicked.connect(self.stop_test)
        input_row.addWidget(self.btn_stop_test)
        main_layout.addLayout(input_row)

        self.lbl_status = QLabel("Enter a target temperature and press Run Test.")
        main_layout.addWidget(self.lbl_status)

        self.figure = Figure(figsize=(8, 4), tight_layout=True)
        self.canvas = FigureCanvas(self.figure)
        self.ax = self.figure.add_subplot(111)
        self.plot()
        main_layout.addWidget(self.canvas)

        btn_row = QHBoxLayout()
        self.btn_save = QPushButton("Save results to experiment file…")
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self.save_results)
        btn_row.addWidget(self.btn_save)
        btn_row.addStretch()
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        btn_row.addWidget(btn_close)
        main_layout.addLayout(btn_row)

    def plot(self):
        self.ax.clear()
        self.ax.set_xlabel("Time (s)")
        self.ax.set_ylabel("Temperature (°C)")
        self.ax.grid(True, alpha=0.3)
        if self.target_temp is None:
            self.ax.set_title("Heat vs Time")
        else:
            self.ax.set_title(f"Heat vs Time  (target: {self.target_temp} °C)")
            self.ax.axhline(y=self.target_temp, color="r", linestyle="--", linewidth=1,
                            label=f"Target ({self.target_temp} °C)")
            if self.time_data:
                self.ax.plot(self.time_data, self.temp_data, "b-o", markersize=4, label="Temperature")
            self.ax.legend()
        self.canvas.draw()

    def execute_test(self):
        self.time_data = []
        self.temp_data = []
        self.target_temp = self.spin_target.value()
        self.plot()

        self.lbl_status.setText("Running test…")
        self.btn_run.setEnabled(False)
        self.btn_stop_test.setEnabled(True)
        self.btn_stop_test.setStyleSheet(RED)
        self.btn_save.setEnabled(False)

        self.worker = TestWorker(self.project, self.port, self.app_settings, self.target_temp, parent=self)
        self.worker.progress_signal.connect(self.on_progress)
        self.worker.finished_signal.connect(self.on_finished)
        self.worker.start()

    def stop_test(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.lbl_status.setText("Stopping test…")
        self.btn_stop_test.setEnabled(False)
        self.btn_stop_test.setStyleSheet(GREY)

    def on_progress(self, elapsed, avg_temp):
        self.time_data.append(elapsed)
        self.temp_data.append(avg_temp)
        self.lbl_status.setText(f"Running…  t = {elapsed:.0f} s   temperature = {avg_temp:.1f} °C")
        self.plot()

    def on_finished(self, success, time_data, temp_data, message, rates):
        self.time_data = time_data
        self.temp_data = temp_data
        self.rates = rates
        if rates:
            message += "\nHeating rates: " + ", ".join(f"{name} {value['rate']:.2f} °C/s" for name, value in rates.items())
            message += "\nSave the results to store them as the panel calibration."
        elif success:
            message += "\nNo heating rate found, the panels did not stay at full output long enough."
        self.lbl_status.setText(message)
        self.btn_run.setEnabled(True)
        self.btn_stop_test.setEnabled(False)
        self.btn_stop_test.setStyleSheet(GREY)
        if time_data:
            self.plot()
            self.btn_save.setEnabled(True)
        if not success:
            notify("Test Result", message, self)

    def save_results(self):
        stamp = datetime.now()
        name, ok = QInputDialog.getText(self, "Save Test Results", "Enter a name for the results tab:",
                                        text=f"Test_{stamp.strftime('%Y%m%d_%H%M')}")
        if not ok or not name.strip():
            return
        name = name.strip()[:31]

        rows = [["HTRIS Test Results", None], [f"Target Temperature: {self.target_temp} °C", None],
                [f"Saved: {stamp.strftime('%Y-%m-%d %H:%M:%S')}", None]]
        rows += [[f"{panel}: {value['rate']:.3f} °C/s at full output, coast {show(value['coast'], '°C')}", None]
                 for panel, value in self.rates.items()]
        rows += [[None, None],
                 ["Time (s)", "Temperature (°C)"]] + [list(row) for row in zip(self.time_data, self.temp_data)]

        path = htris.csv_path(self.project, self.app_settings, name)
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([["" if value is None else value for value in row] for row in rows])
        try:
            htris.copy_to_excel(self.project.file_path, name, rows, self.parent().cell_map["data_sheets"], template=False)
            notify("Saved", f"Test results saved to sheet '{name}' and to\n{path}", self)
        except Exception as error:
            notify("Saved to csv only", f"Could not write to the Excel file:\n{error}\n\nThe results are in\n{path}", self)
        self.saved = True

    def closeEvent(self, event):
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait()
        event.accept()


class RateAlarmDialog(QDialog):
    # Heating rate alarm. No answer within the countdown = shut down and retract
    answered = pyqtSignal(str, bool)            # ("continue" or "shutdown", don't ask again)

    def __init__(self, data, seconds, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Heating Rate Alarm")
        self.setWindowIcon(QIcon(ICON))
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowCloseButtonHint)
        self.seconds = seconds
        self.done_ = False

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"{data['panel']} is heating at {data['rate']:.2f} °C/s, above the calibrated limit "
                                f"of {data['limit']:.2f} °C/s.\nThe heaters have been cut.\n\n"
                                f"Continue the experiment, or shut down and retract the carriage?"))
        self.lbl_count = styled_label("", "color: red; font-weight: bold;")
        layout.addWidget(self.lbl_count)
        self.dont_ask = QCheckBox("Don't ask again during this experiment")
        layout.addWidget(self.dont_ask)

        buttons = QHBoxLayout()
        btn_continue = QPushButton("Continue")
        btn_continue.clicked.connect(lambda: self.answer("continue"))
        btn_shutdown = QPushButton("Shut down && retract")
        btn_shutdown.setStyleSheet(RED)
        btn_shutdown.clicked.connect(lambda: self.answer("shutdown"))
        buttons.addWidget(btn_continue)
        buttons.addWidget(btn_shutdown)
        layout.addLayout(buttons)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.update_count()

    def update_count(self):
        self.lbl_count.setText(f"Shutting down and retracting in {self.seconds} s")

    def tick(self):
        self.seconds -= 1
        self.update_count()
        if self.seconds <= 0:
            self.answer("shutdown")

    def answer(self, answer):
        if self.done_:
            return
        self.done_ = True
        self.timer.stop()
        self.answered.emit(answer, self.dont_ask.isChecked())
        self.accept()

    def reject(self):
        pass                                    # Esc does not close it


class HomeDialog(QDialog):
    def __init__(self, carriage, parent=None):
        super().__init__(parent)
        self.carriage = carriage
        self.setWindowTitle("Home Carriage")
        self.setWindowIcon(QIcon(ICON))
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        note = QLabel("Jog the carriage until it is at home, next to the motor, then set that position as home.\n"
                      "There is no limit switch: watch the carriage and keep the steps small near the ends.")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.lbl_position = QLabel()
        self.lbl_position.setStyleSheet(HEADING)
        self.lbl_error = QLabel()
        self.lbl_error.setStyleSheet("color: " + ERROR)
        self.lbl_error.setWordWrap(True)
        for label in (self.lbl_position, self.lbl_error):
            layout.addWidget(label)

        grid = QGridLayout()
        self.spin_distance = QDoubleSpinBox()
        self.spin_distance.setRange(0.1, carriage.limit)
        self.spin_distance.setValue(10.0)
        self.spin_distance.setSuffix(" mm")
        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.1, carriage.max_speed)
        self.spin_speed.setValue(min(10.0, carriage.max_speed))
        self.spin_speed.setSuffix(" mm/s")
        grid.addWidget(QLabel("Step:"), 0, 0)
        grid.addWidget(self.spin_distance, 0, 1)
        grid.addWidget(QLabel("Speed:"), 1, 0)
        grid.addWidget(self.spin_speed, 1, 1)
        layout.addLayout(grid)

        jog_row = QHBoxLayout()
        self.btn_back = QPushButton("◀  Toward home")
        self.btn_back.clicked.connect(lambda: self.jog(-1))
        self.btn_forward = QPushButton("Away from home  ▶")
        self.btn_forward.clicked.connect(lambda: self.jog(1))
        btn_stop = QPushButton("⏹  Stop")
        btn_stop.setStyleSheet(RED)
        btn_stop.clicked.connect(carriage.reset)
        for button in (self.btn_back, btn_stop, self.btn_forward):
            jog_row.addWidget(button)
        layout.addLayout(jog_row)

        home_row = QHBoxLayout()
        self.btn_set_home = QPushButton("Set this position as home (0 mm)")
        self.btn_set_home.clicked.connect(carriage.set_home)
        self.btn_go_home = QPushButton("Go to home")
        self.btn_go_home.clicked.connect(lambda: carriage.move_to(0.0, self.spin_speed.value()))
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        for button in (self.btn_set_home, self.btn_go_home, btn_close):
            home_row.addWidget(button)
        layout.addLayout(home_row)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(100)
        self.refresh()

    def jog(self, sign):
        distance = sign * self.spin_distance.value()
        if self.carriage.homed:
            self.carriage.move_to(self.carriage.position_mm + distance, self.spin_speed.value())
        else:
            self.carriage.move_by(distance, self.spin_speed.value())

    def refresh(self):
        carriage = self.carriage
        carriage.update()
        if carriage.homed:
            self.lbl_position.setText(f"Position: {carriage.position():.1f} mm from home")
        else:
            self.lbl_position.setText(f"Not homed. Moved {carriage.position():+.1f} mm since connecting.")
        self.lbl_error.setText(carriage.error)
        for button in (self.btn_back, self.btn_forward, self.btn_set_home):
            button.setEnabled(not carriage.moving and not carriage.alarm)
        self.btn_go_home.setEnabled(carriage.homed and not carriage.moving and not carriage.alarm)

    def closeEvent(self, event):
        self.timer.stop()
        if self.carriage.moving:
            self.carriage.halt()
        event.accept()


class SetPositionDialog(QDialog):
    # The user gives the gap between the motor-side base and the frame, 0 mm at home
    def __init__(self, carriage, parent=None):
        super().__init__(parent)
        self.carriage = carriage
        self.setWindowTitle("Set carriage position")
        self.setWindowIcon(QIcon(ICON))

        layout = QVBoxLayout(self)
        note = QLabel("Measure the gap between the motor-side base and the nearest point of the frame.")
        note.setWordWrap(True)
        layout.addWidget(note)

        diagram = QSvgWidget()
        diagram.load(CARRIAGE_DIAGRAM)
        diagram.setFixedSize(680, 270)
        layout.addWidget(diagram)

        row = QHBoxLayout()
        self.spin_position = QDoubleSpinBox()
        self.spin_position.setRange(0.0, carriage.limit)
        self.spin_position.setDecimals(1)
        self.spin_position.setSuffix(" mm")
        self.spin_position.setValue(carriage.position() if carriage.homed else 0.0)
        row.addWidget(QLabel("Carriage position:"))
        row.addWidget(self.spin_position)
        row.addWidget(QLabel(f"0 to {carriage.limit:g} mm"))
        row.addStretch()
        layout.addLayout(row)

        current = f"{carriage.position():.1f} mm from home" if carriage.homed else "not homed"
        layout.addWidget(QLabel(f"Current: {current}."))

        buttons = QHBoxLayout()
        buttons.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_set = QPushButton("Set position")
        btn_set.setDefault(True)
        btn_set.clicked.connect(self.accept)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_set)
        layout.addLayout(buttons)

    def accept(self):
        self.carriage.set_position(self.spin_position.value())
        super().accept()


class ExperimentPreviewDialog(QDialog):
    # Intended temperature (or heat flux) of the toggled relays and, with linear motion, the motion plan
    def __init__(self, project, app_settings, carriage, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Experiment Preview")
        self.setWindowIcon(QIcon(ICON))
        motion = arduino_comm.enabled(project)
        # Resizable both ways, with maximise button; the graphs scroll and the buttons stay at the bottom
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(520, 320)
        control = project.motion_control
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # ---- INTENDED TEMPERATURE ----------------------------------------------------------------
        length = project.experiment_length * 60
        times = np.linspace(0, length, 300)
        curves = {}                             # {(heat flux, values): [relays]}, equal curves share a line
        for rc, rc_control in project.rc_control.items():
            if rc_control[1]:
                values = tuple(controls.target_value(project, rc, t) for t in times)
                curves.setdefault((controls.heat_flux_mode(project, rc), values), []).append(rc)

        figure = Figure(figsize=(7, 3.5), tight_layout=True)
        ax = figure.add_subplot(111)
        ax_flux = ax.twinx() if any(flux for flux, values in curves) else None
        lines = []
        for (flux, values), relays in curves.items():
            if flux:
                lines += ax_flux.plot(times / 60, values, "--", label=f"{', '.join(relays)} (heat flux)")
            else:
                lines += ax.plot(times / 60, values, label=", ".join(relays))
        lines.append(ax.axhline(y=controls.safety(project, "max_he_temp"), color="r", linestyle="--", linewidth=1,
                                label=f"Max heater temp ({controls.safety(project, 'max_he_temp'):g} °C)"))
        if motion and control["Trigger"] == "Time":
            lines.append(ax.axvline(x=control["Value"] / 60, color="grey", linestyle=":", label="Motion starts"))
        ax.set_xlabel("Experiment time (min)")
        ax.set_ylabel("Intended temperature (°C)")
        if ax_flux is not None:
            ax_flux.set_ylabel("Intended heat flux (kW/m²)")
        ax.grid(True, alpha=0.3)
        ax.legend(handles=lines, fontsize=8)
        layout.addWidget(QLabel("Intended temperature of the toggled relay channels:" if curves
                                else "No relay channels are toggled: the heaters stay at minimum current."))
        layout.addWidget(self._canvas(figure), 1)

        # ---- LINEAR MOTION -----------------------------------------------------------------------
        if motion:
            times, positions = arduino_comm.build_plan(project, app_settings, carriage.position())
            unit = "s" if control["Trigger"] == "Time" else ("kW/m²" if control["Trigger"] == "Heat Flux" else "°C")
            trigger = f"{control['Trigger']} {control['Device']} reaches {show(control['Value'], unit)}".replace("  ", " ")
            layout.addWidget(QLabel(f"The carriage starts when: {trigger}\n"
                                    f"Profile: {control['Profile'] or 'Constant'} ({control['Control Var'] or 'Speed'}). "
                                    f"Times are counted from the trigger."))

            figure = Figure(figsize=(7, 3.5), tight_layout=True)
            ax = figure.add_subplot(111)
            ax.plot(times, positions, "b-o", markersize=4)
            ax.axhline(y=carriage.limit, color="r", linestyle="--", linewidth=1, label=f"Track limit ({carriage.limit:g} mm)")
            if carriage.standoff_at_end is not None:
                for distance in (controls.GAMMA_DISTANCES[0], controls.GAMMA_DISTANCES[-1]):
                    ax.axhline(y=carriage.standoff_at_end + carriage.track - distance, color="grey", linestyle=":",
                               linewidth=1)
            ax.set_xlabel("Time after trigger (s)")
            ax.set_ylabel("Position from home (mm)")
            ax.grid(True, alpha=0.3)
            ax.legend()
            layout.addWidget(self._canvas(figure), 1)

            layout.addWidget(QLabel(f"Checked: within the track, no faster than {carriage.max_speed:g} mm/s, each move "
                                    f"done before the next, driver alarm line OK."))

        row = QHBoxLayout()
        self.btn_full = QPushButton("Full Screen")
        self.btn_full.setToolTip("Toggle full screen (F11)")
        self.btn_full.clicked.connect(self.toggle_full_screen)
        row.addWidget(self.btn_full)
        row.addStretch()
        btn_start = QPushButton("Start Experiment")
        btn_start.setStyleSheet(BLUE)
        btn_start.clicked.connect(self.accept)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(btn_start)
        row.addWidget(btn_cancel)
        outer.addLayout(row)

        QShortcut(QKeySequence("F11"), self, activated=self.toggle_full_screen)

        # Open at the preferred size, but never larger than the screen it is on
        width, height = 720, 800 if motion else 480
        screen = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
        if screen is not None:
            free = screen.availableGeometry()
            width, height = min(width, free.width() - 40), min(height, free.height() - 80)
        self.resize(width, height)

    @staticmethod
    def _canvas(figure):
        canvas = FigureCanvas(figure)
        canvas.setMinimumHeight(220)        # below this the scroll bar appears instead of squashing the graph
        return canvas

    def toggle_full_screen(self):
        if self.isFullScreen():
            self.showNormal()
            self.btn_full.setText("Full Screen")
        else:
            self.showFullScreen()
            self.btn_full.setText("Exit Full Screen")

    def keyPressEvent(self, event):
        # Esc leaves full screen first instead of cancelling the experiment
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.toggle_full_screen()
            return
        super().keyPressEvent(event)


class MeasureDialog(QDialog):
    # One reading of every heating element, thermocouple and voltage input
    def __init__(self, project, port, app_settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Measure")
        self.setWindowIcon(QIcon(ICON))
        self.project = project
        self.port = port
        self.app_settings = app_settings

        layout = QVBoxLayout(self)
        self.lbl_time = QLabel("")
        layout.addWidget(self.lbl_time)

        # Four blocks of 16 rows: H01-H16, TC01-TC16, TC17-TC32, VI01-VI16
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        blocks = [("Heating Elements", project.HEs["Name"]), ("Thermocouples", project.TCs["Name"][:16]),
                  ("", project.TCs["Name"][16:]), ("Voltage Inputs", project.VIs["Name"])]
        self.value_labels = {}
        for block, (title, names) in enumerate(blocks):
            grid.addWidget(styled_label(title, HEADING), 0, 3 * block, 1, 2)
            for row, name in enumerate(names):
                grid.addWidget(QLabel(name), row + 1, 3 * block)
                self.value_labels[name] = QLabel("")
                self.value_labels[name].setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.value_labels[name].setMinimumWidth(90)
                grid.addWidget(self.value_labels[name], row + 1, 3 * block + 1)
            grid.setColumnMinimumWidth(3 * block + 2, 16)
        layout.addLayout(grid)

        low, high = controls.safety(project, "min_tc_reading"), controls.safety(project, "max_tc_reading")
        layout.addWidget(QLabel(f"Grey: temperature outside {low:g} to {high:g} °C, or a voltage input reading 0."))

        row = QHBoxLayout()
        row.addStretch()
        btn_measure = QPushButton("Measure again")
        btn_measure.clicked.connect(self.measure)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        row.addWidget(btn_measure)
        row.addWidget(btn_close)
        layout.addLayout(row)
        self.measure()

    def measure(self):
        project = self.project
        try:
            modules = controls.get_modules(self.port, self.app_settings)
            readings = controls.read_sensors(project, modules, needed=project.TCs["Name"])
        except Exception as error:
            self.lbl_time.setText(f"The devices could not be read: {error}")
            return
        low, high = controls.safety(project, "min_tc_reading"), controls.safety(project, "max_tc_reading")
        for name, label in self.value_labels.items():
            value = readings.get(name)
            if value is None:
                label.setText("no reading")
                label.setStyleSheet("color: #999999;")
            elif name in project.VIs["Name"]:
                unit = "kW/m²" if project.VIs["Sensitivity"][project.VIs["Name"].index(name)] else "mV"
                label.setText(f"{value:.2f} {unit}")
                label.setStyleSheet("" if value != 0 else "color: #999999;")
            else:
                label.setText(f"{value:.1f} °C")
                label.setStyleSheet("" if low <= value <= high else "color: #999999;")
        self.lbl_time.setText(f"Measured at {datetime.now().strftime('%H:%M:%S')} on {self.port}.")


class LiveTraceDialog(QDialog):
    # Measured temperatures and carriage position drawn over the intended ones while the experiment runs
    def __init__(self, project, app_settings, carriage, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Experiment Trace")
        self.setWindowIcon(QIcon(ICON))
        self.project = project
        self.motion = arduino_comm.enabled(project) and carriage is not None and carriage.connected() and carriage.homed
        self.resize(760, 760 if self.motion else 440)
        self.last_draw = 0.0
        length = project.experiment_length * 60

        self.figure = Figure(tight_layout=True)
        self.ax_temp = self.figure.add_subplot(211 if self.motion else 111)
        self.relays = [rc for rc, control in project.rc_control.items() if control[1]]
        self.flux = [rc for rc in self.relays if controls.heat_flux_mode(project, rc)]

        # Intended curves, equal curves share a line. Heat flux relays get theirs as the run goes (it needs the stand-off)
        times = np.linspace(0, length, 300)
        curves = {}
        for rc in self.relays:
            if rc not in self.flux:
                curves.setdefault(tuple(controls.target_value(project, rc, t) for t in times), []).append(rc)
        for values, relays in curves.items():
            self.ax_temp.plot(times / 60, values, "k--", linewidth=1, label=f"Intended {', '.join(relays)}")

        self.time = []
        self.pv = {rc: [] for rc in self.relays}
        self.sp = {rc: [] for rc in self.flux}
        self.pv_lines = {rc: self.ax_temp.plot([], [], label=f"{rc} measured")[0] for rc in self.relays}
        self.sp_lines = {rc: self.ax_temp.plot([], [], ":", color=self.pv_lines[rc].get_color(),
                                               label=f"{rc} intended")[0] for rc in self.flux}
        self.ax_temp.set_xlim(0, max(length / 60, 0.1))
        self.ax_temp.set_xlabel("Experiment time (min)")
        self.ax_temp.set_ylabel("Temperature (°C)")
        self.ax_temp.grid(True, alpha=0.3)
        self.ax_temp.legend(fontsize=8, loc="lower right")

        if self.motion:
            self.ax_pos = self.figure.add_subplot(212)
            control = project.motion_control
            if control["Trigger"] == "Time":
                plan_times, positions = arduino_comm.build_plan(project, app_settings, carriage.position())
                self.ax_pos.plot((np.array(plan_times) + control["Value"]) / 60, positions, "k--", linewidth=1,
                                 label="Intended position")
            self.position = []
            self.position_line = self.ax_pos.plot([], [], "b-", label="Position (from steps sent)")[0]
            self.ax_pos.axhline(y=carriage.limit, color="r", linestyle="--", linewidth=1, label="Track limit")
            self.ax_pos.set_xlim(0, max(length / 60, 0.1))
            self.ax_pos.set_ylim(-20, carriage.limit + 50)
            self.ax_pos.set_xlabel("Experiment time (min)")
            self.ax_pos.set_ylabel("Position from home (mm)")
            self.ax_pos.grid(True, alpha=0.3)
            self.ax_pos.legend(fontsize=8, loc="lower right")

        self.canvas = FigureCanvas(self.figure)
        layout = QVBoxLayout(self)
        layout.addWidget(self.canvas)

    def add(self, data):
        # data = progress dictionary of htris.run_experiment
        nan = float("nan")
        self.time.append(data["time"] / 60)
        for i, rc in enumerate(self.project.rc_control):
            if rc in self.pv:
                self.pv[rc].append(nan if data["pv"][i] is None else data["pv"][i])
                self.pv_lines[rc].set_data(self.time, self.pv[rc])
            if rc in self.sp:
                self.sp[rc].append(nan if data["sp"][i] is None else data["sp"][i])
                self.sp_lines[rc].set_data(self.time, self.sp[rc])
        if self.motion:
            self.position.append(nan if data["position"] is None else data["position"])
            self.position_line.set_data(self.time, self.position)

        if time.time() - self.last_draw >= 1.0:         # redraw once a second
            self.last_draw = time.time()
            self.ax_temp.relim()
            self.ax_temp.autoscale_view(scalex=False)
            self.canvas.draw_idle()


# =======================================================================================================
# MAIN WINDOW ===========================================================================================
# =======================================================================================================
class MainWindow(QMainWindow):
    def __init__(self, project, app_settings, cell_map):
        super().__init__()
        self.project = project
        self.app_settings = app_settings
        self.cell_map = cell_map
        self.port = None
        self.carriage = None
        self.experiment_worker = None
        self.configured = False
        self.configure_ran = False          # Home Carriage stays off until Configure System has been run
        self.alarm_dialog = None

        self.setWindowTitle("H-TRIS Control Software")
        self.setWindowIcon(QIcon(ICON))
        self.setMinimumSize(600, 400)

        # ---- MENUS -------------------------------------------------------------------------------
        file_menu = self.menuBar().addMenu("File")
        file_menu.addAction("New project...").triggered.connect(self.new_project)
        action = QAction("Open project...", self)
        action.setShortcut(QKeySequence("Ctrl+O"))
        action.triggered.connect(self.choose_project)
        file_menu.addAction(action)
        self.reload_action = QAction("Reload project", self)
        self.reload_action.setShortcut(QKeySequence("Ctrl+R"))
        self.reload_action.setEnabled(False)
        self.reload_action.triggered.connect(self.reload_project)
        file_menu.addAction(self.reload_action)
        file_menu.addSeparator()
        file_menu.addAction("Exit").triggered.connect(self.close)

        settings_menu = self.menuBar().addMenu("Settings")
        settings_menu.addAction("Change settings...").triggered.connect(self.change_settings)
        settings_menu.addSeparator()
        settings_menu.addAction("Set carriage position...").triggered.connect(self.set_carriage_position)
        settings_menu.addAction("Set maximum speed...").triggered.connect(self.set_max_speed)
        settings_menu.addSeparator()
        self.rate_action = QAction("Heating rate check", self, checkable=True)
        self.rate_action.setChecked(self.app_settings["rate_check"]["enabled"])
        self.rate_action.toggled.connect(self.set_rate_check)
        settings_menu.addAction(self.rate_action)
        self.app_settings["control"]["safety_on_average"] = False

        tools_menu = self.menuBar().addMenu("Tools")
        tools_menu.addAction("Measure...").triggered.connect(self.measure)

        help_menu = self.menuBar().addMenu("Help")
        help_menu.addAction("User manual").setEnabled(False)
        help_menu.addAction("About...").triggered.connect(
            lambda: notify("About", "H-TRIS control software v0.1.9", self))

        # ---- START SCREEN ------------------------------------------------------------------------
        self.main_layout = QVBoxLayout()
        central = QWidget()
        central.setLayout(self.main_layout)
        self.setCentralWidget(central)
        self.main_layout.addStretch()
        self.status_label = QLabel("Open an H-TRIS Control Sheet (File > Open project...).",
                                   alignment=Qt.AlignmentFlag.AlignCenter)
        self.main_layout.addWidget(self.status_label)
        self.main_layout.addStretch()

    # ---------------------------------------------------------------------------------------------
    # PROJECT LOADING
    # ---------------------------------------------------------------------------------------------
    def choose_project(self):
        last = self.app_settings["program"]["last_project"]
        start = str(Path(last).parent) if last else str(FOLDER)
        path, _ = QFileDialog.getOpenFileName(self, "Open HTRIS Control Sheet", start, "Excel Files (*.xlsx *.xlsm)")
        if path:
            self.open_project(path)

    def new_project(self):
        last = self.app_settings["program"]["last_project"]
        start = str(Path(last).parent / create_template.TEMPLATE_FILENAME) if last else str(FOLDER / create_template.TEMPLATE_FILENAME)
        path, _ = QFileDialog.getSaveFileName(self, "New H-TRIS Control Sheet", start, "Excel Files (*.xlsx)")
        if not path:
            return
        try:
            created = create_template.create_template(path)
        except Exception as error:
            notify("Error creating template", f"Failed to create the control sheet:\n{error}", self)
            return
        self.open_project(created)

    def reload_project(self):
        if self.project.file_path:
            self.open_project(self.project.file_path)

    def open_project(self, path):
        if self.running():
            notify("Experiment running", "Stop the experiment before loading a project.", self)
            return
        try:
            self.project.read_project(path, self.cell_map)
        except Exception as error:
            notify("Load Error", f"Could not read the control sheet:\n\n{error}", self)
            return
        self.project.calibration = {name: self.app_settings["calibration"][name] for name in self.project.calibration}

        self.app_settings["program"]["last_project"] = str(path)
        settings.save_settings(self.app_settings)
        self.reload_action.setEnabled(True)

        active = [rc for rc, control in self.project.rc_control.items() if control[0] == "Active"]
        log_change(self.project, f"Project loaded: experiment {show(self.project.experiment_name)}, "
                                 f"operator {show(self.project.operator_name)}, "
                                 f"active relays: {', '.join(active) or 'none'}")
        self.build_interface()
        self.status_label.setText(f"Loaded {show(self.project.experiment_name)} ({Path(path).name})")
        timeline = htris.build_timeline(self.project, self.app_settings, self.carriage)
        if self.project.warnings:
            timeline += "\n\nControl sheet\n" + "\n".join(f"  !  {w}" for w in self.project.warnings)
        notify_scroll("Test Verification", timeline, self)

    # ---------------------------------------------------------------------------------------------
    # SETTINGS
    # ---------------------------------------------------------------------------------------------
    def change_settings(self):
        if self.running():
            notify("Change settings", "Stop the experiment before changing the settings.", self)
            return
        if self.carriage is not None and self.carriage.moving:
            notify("Change settings", "Wait for the carriage to stop before changing the settings.", self)
            return
        dialog = settings_dialog.SettingsDialog(self.app_settings, self.cell_map, self)
        if not dialog.exec():
            return
        changed, map_changed = dialog.changed()
        if not changed and not map_changed:
            self.set_status("Settings unchanged.", INFO)
            return
        try:
            if changed:
                settings.save_settings(dialog.result_settings)
            if map_changed:
                settings.save_cell_map(dialog.result_cell_map)
        except Exception as error:
            notify("Settings", f"Could not save the settings:\n\n{error}", self)
            return

        # Updated in place, the carriage and the workers keep a reference to these dicts
        self.app_settings.clear()
        self.app_settings.update(dialog.result_settings)
        self.cell_map.clear()
        self.cell_map.update(dialog.result_cell_map)
        if self.carriage is not None:
            self.carriage.read_settings()
        self.rate_action.blockSignals(True)
        self.rate_action.setChecked(self.app_settings["rate_check"]["enabled"])
        self.rate_action.blockSignals(False)

        listed = changed + [f"cell map: {key}" for key in map_changed]
        if self.project.file_path:
            log_change(self.project, "Settings changed: " + ", ".join(listed))
        notes = []
        if any(key.startswith(("communication.", "slave_addresses.")) for key in changed) and self.port is not None:
            notes.append("Run Configure System again so the device changes are used.")
        if self.project.file_path:
            notes.append("Reload the project (Ctrl+R) to use the new " + ("cell map." if map_changed else "settings."))
        self.set_status(f"Settings saved ({len(listed)} changed).", SUCCESS)
        notify("Settings", "Settings saved. Changed:\n\n" + "\n".join(f"  {key}" for key in listed)
               + ("\n\n" + "\n".join(notes) if notes else ""), self)

    # ---------------------------------------------------------------------------------------------
    # INTERFACE
    # ---------------------------------------------------------------------------------------------
    def build_interface(self):
        project = self.project
        calibration = project.calibration
        clear_layout(self.main_layout)

        # ---- PROJECT INFORMATION -----------------------------------------------------------------
        info = [("File Path:", project.file_path),
                ("Experiment Name:", show(project.experiment_name)),
                ("Operator Name:", show(project.operator_name)),
                ("Project Name:", show(project.project_name)),
                ("Experiment length:", show(project.experiment_length, "minutes")),
                ("Timestep for logging:", show(project.time_step, "sec")),
                ("Ambient Temp:", show(project.ambient, "°C")),
                ("Max heater temp:", show(controls.safety(project, "max_he_temp"), "°C")),
                ("Shut down temp:", show(controls.safety(project, "shut_down_temp"), "°C")),
                ("TC reading range:", f"{show(controls.safety(project, 'min_tc_reading'))} to "
                                      f"{show(controls.safety(project, 'max_tc_reading'), '°C')}"),
                ("Profiles loaded:", ", ".join(project.profiles["Profile Name"]) or "none"),
                ("Existing data:", ", ".join(project.Existing_Data) or "none"),
                ("Calibration:", f"panels {show(calibration['panels'])}, motor {show(calibration['motor'])}"),
                ("Heating rates:", ", ".join(f"{name} {value['rate']:.2f} °C/s" for name, value
                                             in self.app_settings["calibration"]["heating_rates"].items()) or "none")]
        info_grid = QGridLayout()
        info_grid.setColumnStretch(1, 1)
        for row, (name, value) in enumerate(info):
            info_grid.addWidget(QLabel(name), row, 0)
            info_grid.addWidget(QLabel(value), row, 1)

        # ---- ACTION BUTTONS ----------------------------------------------------------------------
        self.port = None
        self.btn_configure = QPushButton("Configure System")
        self.btn_configure.clicked.connect(self.configure_system)
        self.btn_home = QPushButton("Home Carriage")
        self.btn_home.clicked.connect(self.home_carriage)
        self.btn_run_experiment = QPushButton("Run Experiment")
        self.btn_run_experiment.setIcon(QIcon(RUN_ICON))
        self.btn_run_experiment.setIconSize(QSize(18, 18))
        self.btn_run_experiment.clicked.connect(self.run_experiment)
        if self.tested():
            self.btn_run_test = QPushButton("Run Test (Completed)")
            self.btn_run_test.setStyleSheet(TEST_DONE)
        else:
            self.btn_run_test = QPushButton("Run Test (Incomplete)")
            self.btn_run_test.setStyleSheet(TEST_TODO)
        self.btn_run_test.clicked.connect(self.open_run_test)
        self.btn_update_log = QPushButton("↺  Update Log Items")
        self.btn_update_log.clicked.connect(self.update_log_items)
        self.btn_stop_experiment = QPushButton("⏹  Emergency Stop")
        self.btn_stop_experiment.setStyleSheet(GREY)
        self.btn_stop_experiment.clicked.connect(self.stop_experiment)

        buttons = QVBoxLayout()
        for button in (self.btn_configure, self.btn_home, self.btn_run_experiment, self.btn_run_test,
                       self.btn_update_log, self.btn_stop_experiment):
            button.setFixedWidth(BUTTON_WIDTH)
            button.setEnabled(button in (self.btn_configure, self.btn_update_log))
            buttons.addWidget(button)
        buttons.addStretch()

        self.status_label = QLabel("", alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status_label.setStyleSheet(ACTIVITY + INFO)

        # ---- RELAY CHANNEL CONTROLS --------------------------------------------------------------
        headers = ["Relays", "Status", "Toggle", "Target", "Profile", "Control Var",
                   "Ctrl Method", "Device Type", "Devices", "Kp", "Ki", "Kd"]
        relay_grid = QGridLayout()
        relay_grid.setSpacing(4)
        relay_grid.addWidget(styled_label("Relay Channel Controls", HEADING), 0, 0, 1, len(headers))
        for col, text in enumerate(headers):
            relay_grid.addWidget(styled_label(text, BOLD), 1, col)

        self.relay_toggles = {}
        self.device_labels = {}
        self.kept_inactive = set()          # (relay, device) the user chose to keep in the average
        for row, (rc, control) in enumerate(project.rc_control.items(), start=2):
            method = project.rc_control_method[rc]
            pid = project.PIDs[row - 2]
            toggle = QCheckBox()
            toggle.setChecked(control[1])
            toggle.toggled.connect(lambda checked, rc=rc: self.toggle_relay(rc, checked))
            self.relay_toggles[rc] = toggle

            values = [rc, show(control[0]), toggle, show(control[4]), show(control[3]), show(control[2]),
                      show(method[0]), show(method[1]), show(", ".join(method[2])),
                      show(pid["Kp"]), show(pid["Ki"]), show(pid["Kd"])]
            for col, value in enumerate(values):
                widget = value if col == 2 else QLabel(value)
                if col == 8:
                    self.device_labels[rc] = widget
                relay_grid.addWidget(widget, row, col, alignment=CENTRE)

        # ---- LINEAR MOTION CONTROL ---------------------------------------------------------------
        motion = [(f"{key}:", show(value)) for key, value in project.motion_control.items()]
        motion[-1] = ("Stop Position:", show(project.motion_control["Stop Position"], "mm"))
        motion.append(("Track Length:", show(self.app_settings["linear_motion"]["track_length_mm"], "mm")))
        motion_grid = QGridLayout()
        motion_grid.setSpacing(4)
        motion_grid.addWidget(styled_label("Linear Motion Control", HEADING), 0, 0, 1, 2)
        for row, (name, value) in enumerate(motion, start=1):
            motion_grid.addWidget(styled_label(name, BOLD), row, 0)
            motion_grid.addWidget(QLabel(value), row, 1, alignment=CENTRE)
        motion_grid.setRowStretch(len(motion) + 1, 1)

        relay_scroll = scroll_area(relay_grid)
        motion_scroll = scroll_area(motion_grid)
        height = relay_scroll.widget().sizeHint().height() + 40
        for area in (relay_scroll, motion_scroll):
            area.setMinimumHeight(height)
            area.setMaximumHeight(height)

        # ---- SYSTEM SETUP ------------------------------------------------------------------------
        positions = dict(zip(project.HEs["Name"], project.HEs["Position"]))
        setup_grid = QGridLayout()
        for col, text in enumerate(["Relays", "Element", "Position", "Control Devices"]):
            setup_grid.addWidget(styled_label(text, BOLD), 0, col)

        for i, (rc, elements) in enumerate(project.panel_config.items()):
            row = 1 + 2 * i
            values = [rc, "\n".join(elements), "\n".join(show(positions.get(name)) for name in elements),
                      "\n".join(project.rc_control_method[rc][2])]
            for col, value in enumerate(values):
                setup_grid.addWidget(QLabel("---------------"), row, col, alignment=CENTRE)
                setup_grid.addWidget(QLabel(show(value), alignment=CENTRE), row + 1, col, alignment=CENTRE)
        setup_grid.setRowStretch(13, 1)

        setup_layout = QVBoxLayout()
        setup_layout.addWidget(styled_label("System Setup", HEADING))
        setup_layout.addLayout(setup_grid)

        # ---- SPECIFICATION SHEET -----------------------------------------------------------------
        columns = {"Heating Elements": ["Name", "Status", "Log", "Max Temp", "Position", "Spec"],
                   "Thermocouples": ["Name", "Status", "Log", "Max Temp", "Position", "Spec"],
                   "Voltage Inputs": ["Name", "Status", "Log", "Calibration Factor", "Sensitivity", "Position", "Spec"]}
        devices = {"Heating Elements": project.HEs, "Thermocouples": project.TCs, "Voltage Inputs": project.VIs}

        spec_combo = QComboBox()
        spec_combo.addItems(columns)
        spec_combo.setFixedWidth(160)
        spec_combo.setStyleSheet("font-weight: bold;")
        spec_stack = QStackedWidget()
        self.log_checkboxes = {}
        self.status_labels = {}
        self.interface_changes = []
        for name in columns:
            page, self.log_checkboxes[name], self.status_labels[name] = self.spec_page(devices[name], columns[name])
            for i, checkbox in enumerate(self.log_checkboxes[name]):
                checkbox.toggled.connect(lambda checked, d=devices[name], i=i: self.toggle_log(d, i, checked))
            spec_stack.addWidget(page)
        spec_combo.currentIndexChanged.connect(spec_stack.setCurrentIndex)

        spec_header = QHBoxLayout()
        spec_header.addStretch()
        spec_header.addWidget(styled_label("Specification Sheet:", HEADING))
        spec_header.addWidget(spec_combo)
        spec_header.addStretch()

        spec_layout = QVBoxLayout()
        spec_layout.addLayout(spec_header)
        spec_layout.addWidget(spec_stack)

        # ---- ASSEMBLY ----------------------------------------------------------------------------
        top_layout = QHBoxLayout()
        top_layout.setContentsMargins(10, 5, 5, 2)
        top_layout.addLayout(info_grid)
        top_layout.addLayout(buttons)

        mid_layout = QHBoxLayout()
        mid_layout.addWidget(relay_scroll, 3)
        mid_layout.addWidget(motion_scroll, 1)

        bottom_layout = QHBoxLayout()
        bottom_layout.addWidget(scroll_area(setup_layout), 1)
        bottom_layout.addWidget(scroll_area(spec_layout), 1)

        self.main_layout.addLayout(top_layout)
        self.main_layout.addWidget(self.status_label)
        self.main_layout.addLayout(mid_layout)
        self.main_layout.addLayout(bottom_layout, 1)

    def spec_page(self, devices, columns):
        # Returns the page, its log checkboxes and its status labels
        grid = QGridLayout()
        grid.setSpacing(2)
        checkboxes = []
        labels = []
        for col, key in enumerate(columns):
            grid.addWidget(styled_label(key, BOLD), 0, col)
            for row, value in enumerate(devices[key], start=1):
                if key == "Log":
                    widget = QCheckBox()
                    widget.setChecked(value)
                    checkboxes.append(widget)
                else:
                    widget = QLabel(show(value))
                    if key == "Status":
                        labels.append(widget)
                grid.addWidget(widget, row, col, alignment=CENTRE)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(grid)
        layout.addStretch()
        return page, checkboxes, labels

    def toggle_relay(self, rc, checked):
        self.project.rc_control[rc][1] = checked
        self.interface_changes.append(f"{rc}: toggle {'enabled' if checked else 'disabled'}")
        log_change(self.project, f"Relay {rc} toggled {'enabled' if checked else 'disabled'}")

    def toggle_log(self, devices, i, checked):
        devices["Log"][i] = checked
        self.interface_changes.append(f"{devices['Name'][i]}: log {'enabled' if checked else 'disabled'}")
        log_change(self.project, f"{devices['Name'][i]} log {'enabled' if checked else 'disabled'} on the interface")

    def set_status(self, text, colour):
        self.status_label.setStyleSheet(ACTIVITY + colour)
        self.status_label.setText(text)

    # ---------------------------------------------------------------------------------------------
    # SYSTEM CONFIGURATION
    # ---------------------------------------------------------------------------------------------
    def configure_system(self):
        self.btn_configure.setEnabled(False)
        self.btn_home.setEnabled(False)
        self.set_status("Searching the COM ports for the BrainChild modules and the motor controller...", BUSY)

        if self.carriage is None:
            self.carriage = arduino_comm.Carriage(self.app_settings)
        self.configure_worker = ConfigureWorker(self.project, self.app_settings, self.carriage, self.cell_map, parent=self)
        self.configure_worker.finished_signal.connect(self.on_configure_finished)
        self.configure_worker.error_signal.connect(self.on_configure_error)
        self.configure_worker.start()

    def on_configure_finished(self, result):
        # result = (configured, port, [title, message])
        self.btn_configure.setEnabled(True)
        self.configure_ran = True
        self.btn_home.setEnabled(True)
        motor = f" Motor controller on {self.carriage.port}." if self.carriage.connected() else " Motor controller not found."
        if result[0]:
            self.port = result[1]
            self.btn_run_test.setEnabled(True)
            self.btn_run_experiment.setEnabled(True)
            self.set_status(f"System configured, BrainChild modules on {self.port}.{motor}", SUCCESS)
        else:
            self.set_status("Configuration failed." + motor, ERROR)
        self.configured = result[0]
        devices = [line.strip(" •") for line in result[2][1].splitlines() if line.startswith("  •")]
        log_change(self.project, f"Configuration: {result[2][0]}. " + "; ".join(devices))
        active = [name for d in (self.project.HEs, self.project.TCs, self.project.VIs)
                  for name, status in zip(d["Name"], d["Status"]) if status == "Active"]
        log_change(self.project, f"Device status: active {', '.join(active) or 'none'}")
        devices = {"Heating Elements": self.project.HEs, "Thermocouples": self.project.TCs, "Voltage Inputs": self.project.VIs}
        for name, labels in self.status_labels.items():
            for label, status in zip(labels, devices[name]["Status"]):
                label.setText(show(status))
        notify(result[2][0], result[2][1], self)
        if result[0]:
            self.check_selected_devices()

    def on_configure_error(self, message):
        self.btn_configure.setEnabled(True)
        self.btn_home.setEnabled(self.configure_ran)
        self.set_status("Configuration error.", ERROR)
        notify("Configuration Error", f"An unexpected error occurred:\n\n{message}", self)

    def check_selected_devices(self):
        # Inactive devices in a relay's average can be removed, with approval. Returns False to cancel.
        relays, notes = htris.inactive_selections(self.project)
        for rc, inactive in relays.items():
            method, device_type, names = self.project.rc_control_method[rc]
            devices = controls.control_devices(self.project, rc)
            active = [name for name in devices if name not in inactive]
            ask = [name for name in inactive if (rc, name) not in self.kept_inactive]
            if method == "Specific Device" or not active:
                notes.append(f"{rc}: {', '.join(inactive)} inactive and no active device to control with.")
                continue
            if not ask:
                continue
            reply = QMessageBox.question(
                self, "Inactive devices", f"{rc} uses the average of {', '.join(devices)}.\n\n"
                f"{', '.join(inactive)} gave no valid reading at configuration. Remove {'it' if len(inactive) == 1 else 'them'} "
                f"from the {rc} average?\n\n(The control sheet is not changed.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
            if reply == QMessageBox.StandardButton.Cancel:
                return False
            if reply == QMessageBox.StandardButton.Yes:
                self.project.rc_control_method[rc][2] = active
                self.device_labels[rc].setText(", ".join(active))
                log_change(self.project, f"{rc}: {', '.join(inactive)} removed from the average (inactive)")
            else:
                self.kept_inactive.update((rc, name) for name in inactive)
        if notes:
            notify("Inactive devices", "\n".join(notes), self)
        return True

    # ---------------------------------------------------------------------------------------------
    # LOG ITEMS
    # ---------------------------------------------------------------------------------------------
    def update_log_items(self):
        # Changes made on the interface take priority over the control sheet
        if self.interface_changes:
            changes, self.interface_changes = self.interface_changes, []
            notify("Log Items Updated", "Changes made on the interface are applied (the control sheet is not "
                                        "changed):\n\n" + "\n".join(changes), self)
            return

        latest = pj.project()
        try:
            latest.read_project(self.project.file_path, self.cell_map)
        except Exception as error:
            notify("Update Error", f"Could not read the control sheet:\n\n{error}", self)
            return

        changes = []
        for rc, toggle in self.relay_toggles.items():
            new_toggle = latest.rc_control[rc][1]
            if new_toggle != self.project.rc_control[rc][1]:
                changes.append(f"{rc}: toggle {'enabled' if new_toggle else 'disabled'}")
            self.project.rc_control[rc][1] = new_toggle
            toggle.blockSignals(True)           # avoids logging the change twice
            toggle.setChecked(new_toggle)
            toggle.blockSignals(False)

        devices = {"Heating Elements": "HEs", "Thermocouples": "TCs", "Voltage Inputs": "VIs"}
        for name, attribute in devices.items():
            current = getattr(self.project, attribute)
            new_log = getattr(latest, attribute)["Log"]
            for i, checkbox in enumerate(self.log_checkboxes[name]):
                if new_log[i] != current["Log"][i]:
                    changes.append(f"{current['Name'][i]}: log {'enabled' if new_log[i] else 'disabled'}")
                current["Log"][i] = new_log[i]
                checkbox.blockSignals(True)
                checkbox.setChecked(new_log[i])
                checkbox.blockSignals(False)

        for change in changes:
            log_change(self.project, f"Log item update: {change}")
        if changes:
            notify("Log Items Updated", "Changes read from the control sheet:\n\n" + "\n".join(changes), self)
        else:
            notify("Log Items Updated", "No changes found in the control sheet.", self)

    # ---------------------------------------------------------------------------------------------
    # LINEAR MOTION
    # ---------------------------------------------------------------------------------------------
    def home_carriage(self):
        if self.carriage is None:
            self.carriage = arduino_comm.Carriage(self.app_settings)
        if not self.carriage.connected():
            self.set_status("Connecting to the carriage...", BUSY)
            QApplication.processEvents()
            try:
                if self.app_settings["program"]["simulate"]:
                    self.carriage.connect(simulation.ArduinoLink())
                else:
                    self.carriage.connect(skip=[self.port] if self.port else [])
            except ConnectionError as error:
                self.set_status("Carriage not connected.", ERROR)
                notify("Carriage", str(error), self)
                return

        was_homed = self.carriage.homed
        self.carriage.update()
        if was_homed and abs(self.carriage.position()) < arduino_comm.TOLERANCE:
            reply = QMessageBox.question(self, "Home Carriage", "The carriage is already home (0 mm).\n\n"
                                         "Open the Home Carriage window anyway?")
            if reply != QMessageBox.StandardButton.Yes:
                self.set_status("Carriage already home, at 0.0 mm.", SUCCESS)
                return
        HomeDialog(self.carriage, self).exec()
        if self.carriage.homed:
            self.set_status(f"Carriage homed, at {self.carriage.position():.1f} mm.", SUCCESS)
            if not was_homed:
                log_change(self.project, "Carriage homed")
        else:
            self.set_status("Carriage connected, not homed.", INFO)

    def set_carriage_position(self):
        if self.carriage is None:
            self.carriage = arduino_comm.Carriage(self.app_settings)
        carriage = self.carriage
        carriage.update()
        if carriage.moving or carriage.alarm:
            notify("Set carriage position", "The position cannot be set while the carriage is moving or the driver "
                                            "is in alarm.", self)
            return
        if SetPositionDialog(carriage, self).exec():
            self.set_status(f"Carriage position set to {carriage.position():.1f} mm.", SUCCESS)
            if self.project.file_path:
                log_change(self.project, f"Carriage position set to {carriage.position():.1f} mm")

    def measure(self):
        if self.port is None:
            notify("Measure", "Run Configure System first, so the devices are found.", self)
            return
        if not self.btn_configure.isEnabled():
            notify("Measure", "The devices are in use. Measure once the configuration or the experiment is done.", self)
            return
        MeasureDialog(self.project, self.port, self.app_settings, self).exec()

    def set_max_speed(self):
        # Asked in motor rpm, stored in settings.json as mm/s
        if self.carriage is not None and self.carriage.moving:
            notify("Set maximum speed", "The maximum speed cannot be changed while the carriage is moving.", self)
            return
        motion = self.app_settings["linear_motion"]
        mm_per_rev = motion["pulses_per_rev"] / (motion["steps_per_mm"] or motion["pulses_per_rev"] / motion["lead_mm"])
        current = (motion["max_speed_mm_s"] or arduino_comm.FALLBACK_MAX_SPEED) / mm_per_rev * 60
        limit = arduino_comm.FALLBACK_MAX_SPEED / mm_per_rev * 60
        rpm, ok = QInputDialog.getDouble(self, "Set maximum speed", f"Maximum motor speed (rpm), up to {limit:g} rpm.\n"
                                         f"1 rpm = {mm_per_rev / 60:.3f} mm/s of carriage travel.",
                                         round(current, 1), 1.0, limit, 1)
        if not ok:
            return
        motion["max_speed_mm_s"] = round(rpm * mm_per_rev / 60, 3)
        settings.save_settings(self.app_settings)
        if self.carriage is not None:
            self.carriage.read_settings()
        self.set_status(f"Maximum speed set to {rpm:g} rpm ({motion['max_speed_mm_s']:g} mm/s).", SUCCESS)
        if self.project.file_path:
            log_change(self.project, f"Maximum speed set to {rpm:g} rpm ({motion['max_speed_mm_s']:g} mm/s)")

    def ask_home_run(self):
        # Returns False if the run should not start
        carriage = self.carriage
        if carriage is None or not carriage.connected():
            return True
        if not carriage.homed:
            box = QMessageBox(QMessageBox.Icon.Question, "Home run", "The carriage has not been homed. Home it now?",
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No |
                              QMessageBox.StandardButton.Cancel, self)
            btn_already = box.addButton("Carriage already home", QMessageBox.ButtonRole.ActionRole)
            reply = box.exec()
            if box.clickedButton() == btn_already:
                carriage.set_home()
                self.set_status("Carriage homed, at 0.0 mm.", SUCCESS)
                log_change(self.project, "Carriage homed (already home)")
                return True
            if reply == QMessageBox.StandardButton.Cancel:
                return False
            if reply == QMessageBox.StandardButton.Yes:
                self.home_carriage()
            return True
        if abs(carriage.position()) < arduino_comm.TOLERANCE:
            self.set_status("Carriage already home, at 0.0 mm.", SUCCESS)
            return True
        reply = QMessageBox.question(self, "Home run", f"The carriage is at {carriage.position():.0f} mm. "
                                     f"Run it home (0 mm) at {carriage.retract_speed:g} mm/s before starting?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No |
                                     QMessageBox.StandardButton.Cancel)
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.No:
            return True
        return self.home_run()

    def home_run(self):
        # Returns True once the carriage is home
        carriage = self.carriage
        if not carriage.move_to(0.0, carriage.retract_speed):
            notify("Home run", carriage.error or "The carriage could not move.", self)
            return False
        progress = QProgressDialog("Running the carriage home...", "Stop", 0, 0, self)
        progress.setWindowTitle("Home run")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        while carriage.moving:
            QApplication.processEvents()
            if progress.wasCanceled():
                carriage.halt()
            carriage.update()
            progress.setLabelText(f"Running the carriage home... {carriage.position():.0f} mm")
            time.sleep(0.05)
        progress.close()
        if carriage.error or abs(carriage.position()) > 1.0:
            notify("Home run", carriage.error or f"The home run stopped at {carriage.position():.0f} mm.", self)
            return False
        log_change(self.project, "Home run completed")
        return True

    # ---------------------------------------------------------------------------------------------
    # RUN TEST
    # ---------------------------------------------------------------------------------------------
    def tested(self):
        return str(Path(self.project.file_path).resolve()) in self.app_settings["calibration"]["run_tests"]

    def open_run_test(self):
        if not self.ask_home_run():
            return
        dialog = RunTestDialog(self.project, self.port, self.app_settings, self)
        dialog.exec()
        if dialog.saved:
            date = datetime.now().strftime("%Y-%m-%d")
            self.app_settings["calibration"]["panels"] = date
            self.app_settings["calibration"]["run_tests"][str(Path(self.project.file_path).resolve())] = date
            self.app_settings["calibration"]["heating_rates"].update(dialog.rates)
            settings.save_settings(self.app_settings)
            self.project.calibration["panels"] = date
            try:
                htris.write_calibration(self.project, self.cell_map)
            except Exception as error:
                notify("Calibration", f"The calibration date could not be written to the control sheet:\n{error}", self)
            self.btn_run_test.setText("Run Test (Completed)")
            self.btn_run_test.setStyleSheet(TEST_DONE)
            log_change(self.project, "Run test completed and saved")

    # ---------------------------------------------------------------------------------------------
    # EXPERIMENT
    # ---------------------------------------------------------------------------------------------
    def running(self):
        return self.experiment_worker is not None and self.experiment_worker.isRunning()

    def run_experiment(self):
        if self.running():
            notify("Already Running", "An experiment is already in progress.", self)
            return
        if not self.ask_home_run():
            return
        if self.configured and not self.check_selected_devices():
            return

        errors, warnings = htris.check_experiment(self.project, self.app_settings, self.carriage)
        if errors:
            notify("Experiment can not start", "\n".join(errors), self)
            return
        if warnings:
            reply = QMessageBox.question(self, "Start experiment?", "\n".join(warnings) + "\n\nStart the experiment?",
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return

        # Existing data: overwrite the DATA sheet or log to a new timestamped sheet
        sheet_name = self.cell_map["data_sheets"]["name"]
        if sheet_name in self.project.Existing_Data:
            reply = QMessageBox.question(
                self, "Overwrite Existing Data?",
                f"The {sheet_name} sheet already contains logged measurements.\n\n"
                f"• Yes  — clear {sheet_name} and log fresh data there\n"
                f"• No   — keep {sheet_name} and log to a new timestamped sheet",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
            if reply == QMessageBox.StandardButton.Cancel:
                return
            if reply == QMessageBox.StandardButton.No:
                sheet_name = f"{sheet_name}-{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        if ExperimentPreviewDialog(self.project, self.app_settings, self.carriage, self).exec() != QDialog.DialogCode.Accepted:
            return

        missing = htris.uncalibrated(self.project, self.app_settings)
        if self.app_settings["rate_check"]["enabled"] and missing:
            notify("Heating rate check", f"No heating rate calibration for {', '.join(missing)}.\n\n"
                                         f"The heating rate checks cannot be done for these panels, the experiment "
                                         f"will continue as normal. Run Test calibrates the panels.", self)

        self.sheet_name = sheet_name
        self.shown_messages = 0
        if getattr(self, "trace", None) is not None:
            self.trace.close()
        self.trace = LiveTraceDialog(self.project, self.app_settings, self.carriage, self)
        self.trace.show()
        self.experiment_worker = ExperimentWorker(self.project, self.port, self.app_settings, self.cell_map,
                                                  self.carriage, sheet_name, parent=self)
        self.experiment_worker.progress_signal.connect(self.on_experiment_progress)
        self.experiment_worker.finished_signal.connect(self.on_experiment_finished)
        self.experiment_worker.error_signal.connect(self.on_experiment_error)
        self.experiment_worker.start()

        active = [rc for rc, control in self.project.rc_control.items() if control[1]]
        log_change(self.project, f"Experiment started, toggled relays: {', '.join(active) or 'none'}, sheet {sheet_name}")
        self.set_running(True)
        self.set_status("Running experiment...", INFO)

    def set_running(self, running):
        for button in (self.btn_configure, self.btn_home, self.btn_run_test, self.btn_run_experiment):
            button.setEnabled(not running)
        self.btn_run_experiment.setText("Running…" if running else "Run Experiment")
        self.btn_stop_experiment.setText("⏹  Emergency Stop")
        self.btn_stop_experiment.setEnabled(running)
        self.btn_stop_experiment.setStyleSheet(RED if running else GREY)
        self.reload_action.setEnabled(not running)

    def stop_experiment(self):
        # Second press halts the retraction
        if not self.running():
            return
        if self.experiment_worker.stop_event.is_set():
            self.experiment_worker.halt_event.set()
            if self.carriage is not None:
                self.carriage.halt()
            self.btn_stop_experiment.setEnabled(False)
            self.btn_stop_experiment.setStyleSheet(GREY)
            log_change(self.project, "Retraction halted")
            return
        self.experiment_worker.stop()
        if self.carriage is not None:
            self.carriage.halt()
        self.btn_stop_experiment.setText("⏹  Halt Retraction")
        self.set_status("Emergency stop: relays to minimum current, then the carriage retracts...", ERROR)
        log_change(self.project, "Emergency stop pressed")

    def on_experiment_progress(self, data):
        # data = progress dictionary of htris.run_experiment
        if data.get("retracting"):
            self.set_status(f"Retracting the carriage: {data['position']:.0f} mm   (press Halt Retraction to stop it)", ERROR)
            return
        if data.get("rate_alarm"):
            self.on_rate_alarm(data)
            return
        for message in data["messages"][self.shown_messages:]:
            log_change(self.project, f"Experiment: {message}")
        self.shown_messages = len(data["messages"])
        self.trace.add(data)
        if self.experiment_worker.stop_event.is_set():
            return

        minutes, seconds = divmod(int(data["time"]), 60)
        parts = [f"Running {minutes:02d}:{seconds:02d} of {show(self.project.experiment_length)} min"]
        for i, rc in enumerate(self.project.rc_control):
            if rc in data["relays"] and data["pv"][i] is not None:
                parts.append(f"{rc} {data['pv'][i]:.0f}/{data['sp'][i]:.0f}  {data['mA'][i]:.1f} mA")
        if data["position"] is not None:
            parts.append(f"carriage {data['position']:.0f} mm")
        if data["standoff"] is not None:
            parts.append(f"stand-off {data['standoff']:.0f} mm")
        if data["shut_down"]:
            parts.append("SAFETY CUT: heaters off")
        if data["alarm_hold"]:
            parts.append("HEATING RATE ALARM: heaters off")
        self.set_status("   |   ".join(parts), ERROR if data["shut_down"] or data["alarm_hold"] else INFO)

    def on_rate_alarm(self, data):
        log_change(self.project, f"Heating rate alarm: {data['panel']} at {data['rate']:.2f} °C/s "
                                 f"(limit {data['limit']:.2f} °C/s), heaters cut")
        self.alarm_dialog = RateAlarmDialog(data, self.app_settings["rate_check"]["prompt_s"], self)
        self.alarm_dialog.answered.connect(self.on_rate_answer)
        self.alarm_dialog.show()

    def on_rate_answer(self, answer, dont_ask):
        self.alarm_dialog = None
        if not self.running():
            return
        if answer == "continue":
            self.experiment_worker.alarm["dont_ask"] = dont_ask
            self.experiment_worker.alarm["answer"] = "continue"
            log_change(self.project, "Heating rate alarm: continued" + (", don't ask again" if dont_ask else ""))
        else:
            log_change(self.project, "Heating rate alarm: shut down and retract")
            self.stop_experiment()

    def set_rate_check(self, checked):
        self.app_settings["rate_check"]["enabled"] = checked
        settings.save_settings(self.app_settings)
        if self.project.file_path:
            log_change(self.project, f"Heating rate check {'on' if checked else 'off'}")
        if not checked:
            notify("Heating rate check", "The heating rate check is off. The panels are not checked against "
                                         "their calibrated heating rate until it is switched on again.", self)

    def close_alarm(self):
        if self.alarm_dialog is not None:
            self.alarm_dialog.done_ = True
            self.alarm_dialog.timer.stop()
            self.alarm_dialog.accept()
            self.alarm_dialog = None

    def on_experiment_finished(self, result):
        self.close_alarm()
        self.set_running(False)
        if not result["excel_error"]:
            self.project.Existing_Data[self.sheet_name] = result["data"]

        text = "error" if result["error"] else ("stopped" if result["stopped"] else "complete")
        log_change(self.project, f"Experiment {text}, {result['rows']} rows, csv {result['csv_path']}"
                                 + (f", error: {result['error']}" if result["error"] else ""))
        self.set_status(f"Experiment {text}.", ERROR if result["stopped"] or result["error"] else SUCCESS)

        lines = [f"{result['rows']} rows logged to\n{result['csv_path']}"]
        if result["excel_error"]:
            lines.append(f"The data could NOT be copied to the Excel file:\n{result['excel_error']}\nThe csv file holds all the data.")
        else:
            lines.append(f"The data was copied to sheet '{self.sheet_name}' of the control sheet.")
        if result["stopped"]:
            lines.insert(0, "The experiment was stopped. The relay channels were set to minimum current before "
                            "the carriage retracted.")
        if result["error"]:
            lines.insert(0, f"The experiment stopped on an error:\n{result['error']}\n\nThe relay channels were set "
                            f"to minimum current before the carriage retracted.")
        if result["messages"]:
            lines.append("During the run:\n" + "\n".join(result["messages"][-10:]))
        title = "Experiment Error" if result["error"] else ("Experiment Stopped" if result["stopped"] else "Experiment Complete")
        notify(title, "\n\n".join(lines), self)

    def on_experiment_error(self, message):
        self.close_alarm()
        self.set_running(False)
        log_change(self.project, f"Experiment error: {message}")
        self.set_status("Experiment error.", ERROR)
        notify("Experiment Error", f"An error occurred during the experiment:\n\n{message}\n\n"
                                   f"The relay channels were set to minimum current. "
                                   f"The rows logged so far are in the csv file next to the control sheet.", self)

    def closeEvent(self, event):
        if self.running():
            self.stop_experiment()
            self.experiment_worker.wait(10000)
        if self.carriage is not None:
            self.carriage.close()
        if self.app_settings["control"]["safety_on_average"]:
            notify("Safety override", "The safety cut-off was set to the channel averages. It has been switched "
                                      "back to every single panel for the next start.", self)
            self.app_settings["control"]["safety_on_average"] = False
            settings.save_settings(self.app_settings)
        event.accept()


# =======================================================================================================
# MAIN FUNCTIONS ========================================================================================
# =======================================================================================================
def run(project, app_settings, cell_map):
    app = QApplication(sys.argv)
    if "windowsvista" in [s.lower() for s in QStyleFactory.keys()]:
        app.setStyle("WindowsVista")
    window = MainWindow(project, app_settings, cell_map)
    window.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    app_settings = settings.load_settings()
    cell_map = settings.load_cell_map()
    project = pj.project()

    run(project, app_settings, cell_map)
