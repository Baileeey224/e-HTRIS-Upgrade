# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import csv
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import serial.tools.list_ports

import device_finder
import pid
import controls
import arduino_comm
import simulation
from controls import safety, panels_of, control_devices

# =======================================================================================================
# CONSTANTS =============================================================================================
# =======================================================================================================
MODULES = {"panels": "Heating elements", "tc_bank_1": "Thermocouples TC01-TC16", "tc_bank_2": "Thermocouples TC17-TC32",
           "voltage_inputs": "Voltage inputs", "current_outputs": "Relay current outputs"}

RELAYS = 6
SAFETY_RESET = 20               # deg C below the shut down limit before the heaters come back on

now = time.perf_counter

# =======================================================================================================
# SYSTEM CONFIGURATION ==================================================================================
# =======================================================================================================
def find_devices(app_settings, carriage=None):
    # Returns (port of the BrainChild modules, found lines, missing lines)
    found, missing = [], []
    skip = []
    brainchild_port = app_settings["communication"].get("brainchild_port", "")     # "" = search every port

    # Motor controller first, its port is left out of the Modbus search
    if carriage is not None:
        if not carriage.connected():
            try:
                carriage.connect(skip=[brainchild_port] if brainchild_port else ())
            except ConnectionError as error:
                missing.append(f"Motor controller (Arduino Uno + HBS57 driver): {error}")
        if carriage.connected():
            found.append(f"Motor controller (Arduino Uno + HBS57 driver): {carriage.port}, driver OK")
            skip.append(carriage.port)

    # BrainChild modules on the remaining ports
    print("--------------------BrainChild modules found--------------------\n")
    ports = [p.device for p in serial.tools.list_ports.comports() if p.device not in skip]
    if brainchild_port:
        if brainchild_port in skip:
            missing.append(f"BrainChild modules: {brainchild_port} is the motor controller's port. Check the COM port "
                           f"in Settings > Change settings.")
        elif brainchild_port not in ports:
            missing.append(f"BrainChild modules: {brainchild_port} is not on this PC. Check the COM port in "
                           f"Settings > Change settings, or leave it blank to search every port.")
        ports = [brainchild_port] if brainchild_port in ports else []
    addresses = app_settings["slave_addresses"]
    instances = device_finder.get_instruments(list(addresses.values()), ports, raise_error=False) if ports else {}
    for key, address in addresses.items():
        if address in instances:
            name, port, dev = instances[address]
            found.append(f"{MODULES.get(key, key)} ({name.strip() or 'BrainChild'}, address {address}): {port}")
        else:
            missing.append(f"{MODULES.get(key, key)} (BrainChild, address {address}): not found")

    first = list(addresses.values())[0]
    port = instances[first][1] if len(instances) == len(addresses) else None
    return port, found, missing

def device_report(project, found, missing, carriage=None):
    ports = [p.device for p in serial.tools.list_ports.comports()]
    lines = ["Devices found:"] + [f"  •  {line}" for line in found or ["none"]]
    if missing:
        lines += ["", "Not found:"] + [f"  •  {line}" for line in missing]
    if arduino_comm.enabled(project) and (carriage is None or not carriage.connected()):
        lines += ["", "Linear motion is set up on the control sheet, but the motor controller is not connected."]
    if ports:
        lines += ["", f"COM ports on this PC: {', '.join(ports)}"]
    return "\n".join(lines)

def device_statuses(project):
    # {device name: "Active" or "Inactive"}
    return dict(zip(project.HEs["Name"] + project.TCs["Name"] + project.VIs["Name"],
                    project.HEs["Status"] + project.TCs["Status"] + project.VIs["Status"]))

def inactive_selections(project):
    # Inactive devices selected on the control sheet. Returns ({relay: [inactive control devices]}, [notes])
    status = device_statuses(project)
    relays = {}
    for rc, control in project.rc_control.items():
        inactive = [name for name in control_devices(project, rc) if status.get(name) != "Active"]
        if control[1] and inactive:
            relays[rc] = inactive
    notes = []
    device = project.motion_control["Device"]
    if arduino_comm.enabled(project) and project.motion_control["Trigger"] != "Time" and status.get(device) != "Active":
        notes.append(f"Linear motion: the trigger device {device or '(none)'} is inactive.")
    for devices in (project.TCs, project.VIs):
        logged = [name for name, log in zip(devices["Name"], devices["Log"]) if log and status.get(name) != "Active"]
        if logged:
            notes.append(f"Logged but inactive: {', '.join(logged)}")
    return relays, notes

def status_report(project, readings=None):
    # readings = {"HEs": [...], "TCs": [...], "VIs": [...]}, shown next to each device name
    low, high = controls.safety(project, "min_tc_reading"), controls.safety(project, "max_tc_reading")
    limits = f"active from {low:g} to {high:g} °C"
    lines = []
    for title, key, rule in (("Heating elements", "HEs", limits), ("Thermocouples", "TCs", limits),
                             ("Voltage inputs", "VIs", "active if not 0 mV")):
        devices = getattr(project, key)
        names = list(devices["Name"])
        if readings:
            names = [f"{name} ({value:.1f})" for name, value in zip(names, readings[key])]
            title = f"{title} ({rule})"
        active = [name for name, status in zip(names, devices["Status"]) if status == "Active"]
        inactive = [name for name, status in zip(names, devices["Status"]) if status != "Active"]
        lines.append(f"{title}\n  Active: {', '.join(active) or 'none'}\n  Inactive: {', '.join(inactive) or 'none'}")

    # Devices in use that gave no reading
    relays = [rc for rc, control in project.rc_control.items() if control[1]]
    names = [name for rc in relays for name in control_devices(project, rc) + project.panel_config[rc]]
    names += [name for devices in (project.TCs, project.VIs) for name, log in zip(devices["Name"], devices["Log"]) if log]
    status = device_statuses(project)
    unused = sorted({name for name in names if status.get(name) != "Active"})
    if unused:
        lines.append(f"In use but inactive: {', '.join(unused)}")
    return "\n\n".join(lines)

def update_status(project, port, app_settings, cell_map):
    # Reads every channel, sets the Status columns and writes them to the control sheet.
    # Returns a message for the user.
    statuses, readings = controls.device_status(project, port, app_settings)
    for name, status in statuses.items():
        getattr(project, name)["Status"] = status
    try:
        write_status(project, cell_map)
        written = "Device status written to the control sheet."
    except Exception as error:
        written = f"The device status could NOT be written to the control sheet ({error})."
    return f"{written}\n\n{status_report(project, readings)}"

def configure_system(project, app_settings, carriage=None, cell_map=None):
    # Returns (configured, port, [title, message])
    if project.file_path == "":
        return (False, None, ["Alert", "Open an H-TRIS Control Sheet first."])

    if app_settings["program"]["simulate"]:
        simulation.start(project)
        found = [f"{name} (simulated): {simulation.PORT}" for name in MODULES.values()]
        if carriage is not None:
            if not carriage.connected():
                carriage.connect(simulation.ArduinoLink())
            found.append(f"Motor controller (simulated): {carriage.port}, driver OK")
        message = "Simulated rig ready. No hardware is connected.\n\n" + device_report(project, found, [], carriage)
        if cell_map is not None:
            message += "\n\n" + update_status(project, simulation.PORT, app_settings, cell_map)
        return (True, simulation.PORT, ["Simulation", message])

    print("Searching the COM ports...")
    port, found, missing = find_devices(app_settings, carriage)
    report = device_report(project, found, missing, carriage)
    print("\n" + report + "\n")
    if port is None:
        return (False, None, ["Devices not found", "Not all BrainChild modules were found. Check that the control box "
                                                   "is on and its USB cable is plugged in.\n\n" + report])

    print("Configuring system...")
    try:
        valid_config = controls.config_system(project, port, app_settings)
        if cell_map is not None:
            report += "\n\n" + update_status(project, port, app_settings, cell_map)
    except ConnectionError as error:
        return (False, None, ["Connection error", f"An error occurred: {error}\n\n{report}"])

    if valid_config:
        return (True, port, ["Success", "System ready to run.\n\n" + report])
    return (False, None, ["Control box", "Ensure that all panel and thermocouple (TC) plugs are plugged in.\n\n" + report])

# =======================================================================================================
# DATA LOGGING ==========================================================================================
# =======================================================================================================
def log_folder(project, app_settings):
    # Log folder from the settings, otherwise next to the control sheet
    folder = app_settings["program"]["log_folder"]
    folder = Path(folder) if folder else Path(project.file_path).parent
    folder.mkdir(parents=True, exist_ok=True)
    return folder

def plain(value):
    if value is None or isinstance(value, str):
        return value
    value = float(value)
    return None if value != value else value

def header(project):
    # Same column order as the DATA sheet
    relays = list(project.rc_control)
    return (["Step", "Time (s)", "Time (min)"] + [f"{rc} (avg)" for rc in relays] + project.HEs["Name"]
            + project.TCs["Name"] + project.VIs["Name"] + [f"{rc} (mA)" for rc in relays]
            + ["Position (mm)", "Trolley Speed (mm/s)", "Motor Speed (rpm)"])

def csv_path(project, app_settings, name):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return log_folder(project, app_settings) / f"{Path(project.file_path).stem}_{name}_{stamp}.csv"

class CsvLog:
    def __init__(self, path, columns):
        self.path = path
        self.file = open(path, "w", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        self.write(columns)

    def write(self, row):
        self.writer.writerow(["" if value is None else value for value in row])
        self.file.flush()

    def close(self):
        self.file.close()

def open_book(file_path):
    # Workbook through Excel (xlwings), so the dropdowns are kept. Returns (workbook, was open)
    import xlwings as xw
    try:
        import pythoncom
        pythoncom.CoInitialize()            # needed when called from a worker thread
    except ImportError:
        pass
    path = Path(file_path).resolve()
    was_open = any(Path(book.fullname) == path for app in xw.apps for book in app.books)
    return xw.Book(str(path)), was_open

def close_book(wb, was_open):
    wb.save()
    if not was_open:
        app = wb.app
        wb.close()
        if len(app.books) == 0:
            app.quit()

def calibration_cells(wb, project, cell_map):
    for name, address in cell_map["calibration"].items():
        if address:
            sheet, ref = address.split("!")
            wb.sheets[sheet].range(ref).value = f"{name.capitalize()}: {project.calibration[name] or '---'}"

def write_calibration(project, cell_map):
    wb, was_open = open_book(project.file_path)
    calibration_cells(wb, project, cell_map)
    close_book(wb, was_open)

def write_status(project, cell_map):
    # Status columns of the device tables and the calibration dates
    wb, was_open = open_book(project.file_path)
    for name in ("HEs", "TCs", "VIs"):
        table = cell_map[name][0]
        ws = wb.sheets[table["sheet"]]
        ws.range(f"{table['columns']['Status']}{table['first_row']}").value = [[status] for status in getattr(project, name)["Status"]]
    calibration_cells(wb, project, cell_map)
    close_book(wb, was_open)

def copy_to_excel(file_path, sheet_name, rows, table, template=True):
    # A new sheet is copied from DATA
    wb, was_open = open_book(file_path)

    if sheet_name not in [sheet.name for sheet in wb.sheets]:
        if template:
            wb.sheets[table["name"]].api.Copy(After=wb.sheets[len(wb.sheets) - 1].api)
            wb.sheets[len(wb.sheets) - 1].name = sheet_name
        else:
            wb.sheets.add(sheet_name, after=wb.sheets[len(wb.sheets) - 1])
    ws = wb.sheets[sheet_name]

    first_row = table["first_data_row"] if template else 1
    if rows:
        last_row = ws.used_range.last_cell.row
        if last_row >= first_row:
            ws.range((first_row, 1), (last_row, len(rows[0]))).clear_contents()
        ws.range((first_row, 1)).value = [[plain(value) for value in row] for row in rows]
    close_book(wb, was_open)

def data_row(project, step, elapsed, relay_avgs, readings, current_list, carriage):
    low, high = safety(project, "min_tc_reading"), safety(project, "max_tc_reading")
    he = [readings[name] if log else None for name, log in zip(project.HEs["Name"], project.HEs["Log"])]
    tc = [readings[name] if log else None for name, log in zip(project.TCs["Name"], project.TCs["Log"])]
    tc = [value if value is not None and low <= value <= high else None for value in tc]       # out of range = faulty
    vi = [readings[name] if log else None for name, log in zip(project.VIs["Name"], project.VIs["Log"])]
    trolley = [None, None, None]
    if carriage is not None and carriage.connected():
        trolley = [round(carriage.position(), 2), round(carriage.speed_mm_s(), 3), round(carriage.motor_rpm(), 2)]
    return ([step, round(elapsed, 2), round(elapsed / 60, 4)] + relay_avgs + he + tc + vi
            + [round(current, 3) for current in current_list] + trolley)

# =======================================================================================================
# SAFETY AND CHECKS =====================================================================================
# =======================================================================================================
def safety_temps(project, app_settings, relays, readings):
    # Panel temperatures, or the panel average of each relay channel when the override is on
    if app_settings["control"]["safety_on_average"]:
        groups = [[readings[project.HEs["Name"][i]] for i in panels_of(project, [rc])] for rc in relays]
        return [float(np.mean(group)) for group in groups if group]
    return [readings[project.HEs["Name"][i]] for i in panels_of(project, relays)]

def safe(project, app_settings, panel_temps, shut_down=False):
    # Returns (shut down, message)
    limit = app_settings["control"]["safety_buffer"] * safety(project, "shut_down_temp")
    if shut_down:
        limit -= SAFETY_RESET
    if len(panel_temps) > 0 and max(panel_temps) >= limit:
        if app_settings["control"]["safety_on_average"]:
            return True, f"Max channel average temperature exceeded! Max channel average: {max(panel_temps):.1f} °C."
        return True, f"Max heater temperature exceeded! Max heater temp: {max(panel_temps):.1f} °C."
    return False, ""

def check_curves(project, relays):
    # Heating set points of the relay channels. Returns (errors, warnings)
    errors, warnings = [], []
    length = project.experiment_length * 60
    for rc in relays:
        status, toggle, control_var, profile, target = project.rc_control[rc]
        unit = "kW/m²" if control_var.startswith("Heat Flux") else "°C"
        if control_var == "":
            errors.append(f"{rc}: toggled but no control variable selected.")
            continue
        if "Curve" not in control_var:
            if control_var.startswith("Temp") and target > safety(project, "max_he_temp"):
                errors.append(f"{rc}: target {target:g} °C is above the max heating element temperature "
                              f"of {safety(project, 'max_he_temp'):g} °C.")
            continue
        if profile not in project.profiles["Profile Name"]:
            errors.append(f"{rc}: profile '{profile}' has no values on the PROFILES sheet.")
            continue
        i = project.profiles["Profile Name"].index(profile)
        times, ratios = project.profiles["Time"][i], project.profiles["Profile"][i]
        if any(b <= a for a, b in zip(times, times[1:])):
            errors.append(f"{rc}: the times of '{profile}' do not increase.")
        if min(ratios) < 0:
            errors.append(f"{rc}: '{profile}' has negative ratios.")
        peak = max(ratios) * (target or 1.0)
        if control_var.startswith("Temp") and peak > safety(project, "max_he_temp"):
            errors.append(f"{rc}: '{profile}' × {target:g} °C peaks at {peak:g} °C, above the max heating element "
                          f"temperature of {safety(project, 'max_he_temp'):g} °C.")
        if length and times[-1] < length:
            warnings.append(f"{rc}: '{profile}' ends at {clock_time(times[-1])} and holds "
                            f"{ratios[-1] * (target or 1.0):g} {unit} until the end at {clock_time(length)}.")
        elif length and times[-1] > length:
            warnings.append(f"{rc}: '{profile}' runs to {clock_time(times[-1])}, after the end of the experiment "
                            f"at {clock_time(length)}.")
    return errors, warnings

def clock_time(seconds):
    minutes, seconds = divmod(int(round(seconds)), 60)
    return f"{minutes}:{seconds:02d}"

def summary(times, values, unit, offset=0.0):
    # "40 °C at 0:00, 400 °C at 5:00, ..." with the first, highest, lowest and last points of long curves
    points = list(range(len(times)))
    if len(points) > 8:
        points = sorted({0, int(np.argmax(values)), int(np.argmin(values)), len(times) - 1})
    return ", ".join(f"{values[k]:g} {unit} at {clock_time(times[k] + offset)}" for k in points)

def build_timeline(project, app_settings, carriage=None):
    # Text for the user: heating and motion over the experiment, and what does not make sense
    length = project.experiment_length * 60
    relays = [rc for rc, control in project.rc_control.items() if control[1]]
    rows = int(length // project.time_step) + 1 if project.time_step else 0
    lines = [f"{project.experiment_name or 'Experiment'}: {clock_time(length)} long, logged every "
             f"{project.time_step:g} s ({rows} rows)", "", "Heating"]

    for rc in relays:
        status, toggle, control_var, profile, target = project.rc_control[rc]
        unit = "kW/m²" if control_var.startswith("Heat Flux") else "°C"
        if "Curve" in control_var and profile in project.profiles["Profile Name"]:
            i = project.profiles["Profile Name"].index(profile)
            times = project.profiles["Time"][i]
            values = [ratio * (target or 1.0) for ratio in project.profiles["Profile"][i]]
            rise = max([(b - a) / (tb - ta) * 60 for a, b, ta, tb in zip(values, values[1:], times, times[1:]) if tb > ta]
                       + [0])
            lines.append(f"  {rc}  {profile} × {target:g}: {summary(times, values, unit)}  (fastest rise {rise:.0f} {unit}/min)")
        elif control_var:
            lines.append(f"  {rc}  {control_var} {target:g} {unit} from 0:00")
        else:
            lines.append(f"  {rc}  no control variable")
    off = [rc for rc in project.rc_control if rc not in relays]
    if off:
        lines.append(f"  {', '.join(off)} off")

    errors, warnings = check_curves(project, relays)
    if project.experiment_length <= 0:
        errors.append("The experiment length is not set.")
    if project.time_step <= 0:
        errors.append("The time step for logging is not set.")

    # Linear motion
    lines += ["", "Linear motion"]
    control = project.motion_control
    if not arduino_comm.enabled(project):
        lines.append("  not set up")
    elif control["Profile"] not in ["", "Constant"] + project.profiles["Profile Name"]:
        errors.append(f"Linear motion: profile '{control['Profile']}' has no values on the PROFILES sheet.")
    else:
        if carriage is None:
            carriage = arduino_comm.Carriage(app_settings)
        start = carriage.position() if carriage.homed else 0.0
        times, positions = arduino_comm.build_plan(project, app_settings, start)
        motion_errors, motion_warnings = arduino_comm.check_plan(project, app_settings, carriage, start)
        errors += motion_errors
        warnings += motion_warnings

        if control["Trigger"] == "Time":
            begin = control["Value"]
            lines.append(f"  starts at {clock_time(begin)}: {summary(times, positions, 'mm', begin)}")
            if begin >= length:
                warnings.append(f"Linear motion: the trigger at {clock_time(begin)} is after the end of the experiment.")
            elif begin + times[-1] > length:
                warnings.append(f"Linear motion: the carriage is still moving at the end of the experiment "
                                f"({clock_time(length)}), the motion ends at {clock_time(begin + times[-1])}.")
        else:
            unit = "kW/m²" if control["Trigger"] == "Heat Flux" else "°C"
            lines.append(f"  starts when {control['Device'] or '(no device)'} reaches {control['Value']:g} {unit}, "
                         f"then: {summary(times, positions, 'mm')} after the trigger")
            if control["Trigger"] == "Temperature (HE)" and control["Value"] > safety(project, "max_he_temp"):
                warnings.append("Linear motion: the trigger temperature is above the max heating element temperature, "
                                "it will not trigger.")
        if not carriage.homed:
            lines.append("  (planned from home, 0 mm)")

    if errors or warnings:
        lines += ["", "Checks"] + [f"  ✗ {e}" for e in errors] + [f"  !  {w}" for w in warnings]
    else:
        lines += ["", "Checks: nothing found."]
    return "\n".join(lines)

def check_experiment(project, app_settings, carriage=None):
    # Returns (errors, warnings)
    errors, warnings = [], list(project.warnings)
    if project.experiment_length <= 0:
        errors.append("The experiment length is not set.")
    if project.time_step <= 0:
        errors.append("The time step for logging is not set.")

    relays = [rc for rc, control in project.rc_control.items() if control[1]]
    if not relays:
        warnings.append("No relay channels are toggled. The panels stay off and the run only logs.")
    for rc in relays:
        status, toggle, control_var, profile, target = project.rc_control[rc]
        method, device_type, names = project.rc_control_method[rc]
        if not control_devices(project, rc):
            errors.append(f"{rc}: no heating elements in the panel configuration and no control devices.")
        if not method:
            warnings.append(f"{rc}: no control method selected, the average of its devices is used.")
        types = {"Heating Elements": project.HEs, "Thermocouples": project.TCs, "Voltage Inputs": project.VIs}
        wrong = [name for name in names if device_type in types and name not in types[device_type]["Name"]]
        if wrong:
            errors.append(f"{rc}: {', '.join(wrong)} not of the device type {device_type}.")
        status = device_statuses(project)
        inactive = [name for name in control_devices(project, rc) if status.get(name) != "Active"]
        if inactive:
            warnings.append(f"{rc}: {', '.join(inactive)} inactive at the last configuration.")
        if "Constant" in control_var and target <= 0:
            errors.append(f"{rc}: no target set.")
        if control_var.startswith("Heat Flux") and device_type not in ("", "Heating Elements"):
            errors.append(f"{rc}: heat flux mode sets a panel temperature, so its control devices must be "
                          f"heating elements.")
    curve_errors, curve_warnings = check_curves(project, relays)
    errors += curve_errors
    warnings += curve_warnings

    # Linear motion
    if arduino_comm.enabled(project):
        motion_errors, motion_warnings = arduino_comm.check_motion(project, app_settings, carriage)
        errors += motion_errors
        warnings += motion_warnings
    elif any(controls.heat_flux_mode(project, rc) for rc in relays):
        standoff = carriage.standoff() if carriage is not None and carriage.connected() else None
        low, high = controls.GAMMA_DISTANCES[0], controls.GAMMA_DISTANCES[-1]
        if standoff is None:
            errors.append("Heat flux mode needs the stand-off distance: configure and home the carriage, and set "
                          "standoff_at_track_end_mm under linear_motion in settings.json.")
        elif not low <= standoff <= high:
            errors.append(f"Heat flux mode: the stand-off distance is {standoff:.0f} mm, outside the calibrated "
                          f"{low} to {high} mm.")

    # Heat flux mode: panel temperature needed at the furthest stand-off
    flux_relays = [rc for rc in relays if controls.heat_flux_mode(project, rc)]
    if flux_relays and carriage is not None and carriage.connected() and carriage.standoff() is not None:
        positions = [carriage.position()]
        if arduino_comm.enabled(project):
            positions += arduino_comm.build_plan(project, app_settings, carriage.position())[1]
        standoffs = [min(max(carriage.standoff(p), controls.GAMMA_DISTANCES[0]), controls.GAMMA_DISTANCES[-1])
                     for p in positions]
        for rc in flux_relays:
            status, toggle, control_var, profile, target = project.rc_control[rc]
            peak = target
            if "Curve" in control_var and profile in project.profiles["Profile Name"]:
                peak = target * max(project.profiles["Profile"][project.profiles["Profile Name"].index(profile)])
            needed = controls.flux_to_temperature(peak, max(standoffs))
            if needed is not None and needed > safety(project, "max_he_temp"):
                errors.append(f"{rc}: {peak:g} kW/m² at {max(standoffs):.0f} mm needs a panel temperature of "
                              f"{needed:.0f} °C, above the max heating element temperature of "
                              f"{safety(project, 'max_he_temp'):g} °C.")
    return errors, warnings

# =======================================================================================================
# RUN TEST AND EXPERIMENT ===============================================================================
# =======================================================================================================
def run_test(project, port, app_settings, target_temp, progress_cb=None, stop_event=None):
    # Returns (success, time_data, temp_data, message)
    max_heater_temp = safety(project, "max_he_temp")
    if target_temp > max_heater_temp:
        return (False, [], [], f"Target temperature {target_temp} °C exceeds the maximum allowed "
                               f"heater temperature of {max_heater_temp} °C.")
    if target_temp <= 0:
        return (False, [], [], "Target temperature must be greater than 0 °C.")

    relays = [rc for rc, control in project.rc_control.items() if control[1]]
    panel_index_list = panels_of(project, relays)
    if not relays:
        return (False, [], [], "No relay channels are toggled. Toggle at least one relay channel before running the test.")
    if not panel_index_list:
        return (False, [], [], "The toggled relay channels have no heating elements in the panel configuration.")

    modules = controls.get_modules(port, app_settings)
    panels_module, current_output_module = modules[0], modules[4]
    low, high = app_settings["heater_output"]["min_mA"], app_settings["heater_output"]["max_mA"]
    threshold = app_settings["control"]["threshold"]
    test_duration = app_settings["run_test"]["duration_s"]
    dt = app_settings["run_test"]["time_step_s"]
    loop_period = app_settings["control"]["loop_period_s"]

    time_data, temp_data = [], []
    samples = []                    # (time, panel temps, current in effect) every loop, for the heating rates
    current_list = [low] * RELAYS
    start = now()
    elapsed = 0.0
    next_record_time = 0.0
    try:
        while elapsed < test_duration:
            if stop_event is not None and stop_event.is_set():
                return (False, time_data, temp_data, "Test stopped by user.", {})

            elapsed = now() - start
            all_temps = panels_module.read_temps(controls.FIRST_REGISTER, controls.CHANNELS)
            panel_temps = [float(all_temps[i]) for i in panel_index_list]
            avg_temp = float(np.mean(panel_temps))
            samples.append((elapsed, panel_temps, current_list[list(project.rc_control).index(relays[0])]))

            if elapsed >= next_record_time:
                time_data.append(round(elapsed, 2))
                temp_data.append(round(avg_temp, 2))
                next_record_time += dt
                if progress_cb is not None:
                    progress_cb(round(elapsed, 2), round(avg_temp, 2))

            checked = [avg_temp] if app_settings["control"]["safety_on_average"] else panel_temps
            if safe(project, app_settings, checked)[0]:
                return (False, time_data, temp_data, "Safety shutdown triggered during test run.", {})

            for rc in relays:
                current_list[list(project.rc_control).index(rc)] = controls.control_current(target_temp, avg_temp, threshold, low, high)
            current_output_module.write_current(current_list=current_list)

            if stop_event is not None:
                stop_event.wait(loop_period)
            else:
                time.sleep(loop_period)
    finally:
        current_output_module.write_current(current_list=[low] * RELAYS)

    rates = heating_rates(project, panel_index_list, samples, high, app_settings["rate_check"]["window_s"])
    return (True, time_data, temp_data, f"Test completed. Final temperature: {temp_data[-1]:.1f} °C  "
                                        f"(target: {target_temp} °C).", rates)

# =======================================================================================================
# HEATING RATE ==========================================================================================
# =======================================================================================================
def rate(history):
    # Slope of a straight line through [(time, temp), ...], deg C/s
    times, temps = zip(*history)
    return float(np.polyfit(times, temps, 1)[0])

def heating_rates(project, panel_index_list, samples, high, window):
    # Per panel: fastest rise at full output over the window (rate, deg C/s) and the rise after the
    # first drop from full output (coast, deg C). Returns {panel name: {"rate", "coast", "date"}}
    times = [sample[0] for sample in samples]
    full = [sample[2] >= high - 0.01 for sample in samples]
    cut = next((k for k in range(1, len(full)) if full[k - 1] and not full[k]), None)
    date = datetime.now().strftime("%Y-%m-%d")
    rates = {}
    for j, i in enumerate(panel_index_list):
        temps = [sample[1][j] for sample in samples]
        best = None
        for k in range(len(times)):
            inside = [m for m in range(k, len(times)) if times[m] <= times[k] + window]
            if times[inside[-1]] - times[k] < 0.8 * window or not all(full[m] for m in inside):
                continue
            slope = rate([(times[m], temps[m]) for m in inside])
            best = slope if best is None else max(best, slope)
        if best is None or best <= 0:
            continue
        coast = round(max(temps[cut:]) - temps[cut], 1) if cut is not None else None
        rates[project.HEs["Name"][i]] = {"rate": round(best, 3), "coast": coast, "date": date}
    return rates

def uncalibrated(project, app_settings):
    # Panels of the toggled relays without a heating rate
    rates = app_settings["calibration"]["heating_rates"]
    relays = [rc for rc, control in project.rc_control.items() if control[1]]
    return [project.HEs["Name"][i] for i in panels_of(project, relays) if project.HEs["Name"][i] not in rates]

class RateCheck:
    # Panel heating rate against the calibrated rate. A panel alarms once it stays above the limit for
    # hold_s, and again only after it has dropped below the limit
    def __init__(self, project, app_settings):
        check = app_settings["rate_check"]
        rates = app_settings["calibration"]["heating_rates"]
        self.window, self.hold = check["window_s"], check["hold_s"]
        self.limits = {name: rates[name]["rate"] * (1 + check["margin"]) for name in project.HEs["Name"]
                       if rates.get(name, {}).get("rate")}
        self.history = {name: [] for name in self.limits}
        self.since = {}
        self.alarmed = set()

    def update(self, t, readings):
        # Returns [(panel name, rate, limit)] of new alarms
        alarms = []
        for name, limit in self.limits.items():
            value = readings.get(name)
            if value is None or value != value or value >= controls.MAX_PANEL_TEMP:
                continue
            history = self.history[name]
            history.append((t, value))
            while history[0][0] < t - self.window:
                history.pop(0)
            if history[-1][0] - history[0][0] < 0.8 * self.window:
                continue
            slope = rate(history)
            if slope <= limit:
                self.since.pop(name, None)
                self.alarmed.discard(name)
                continue
            self.since.setdefault(name, t)
            if t - self.since[name] >= self.hold and name not in self.alarmed:
                self.alarmed.add(name)
                alarms.append((name, slope, limit))
        return alarms

def retract(carriage, halt_event=None, progress_cb=None):
    # Returns a message for the user
    if carriage is None or not carriage.connected():
        return ""
    if carriage.alarm:
        return "The carriage could not retract: the driver is in alarm."
    if not carriage.homed:
        return "The carriage was not retracted because it has not been homed."
    if abs(carriage.position() - carriage.retract_position) < arduino_comm.TOLERANCE:
        return ""
    if not carriage.retract():
        return "The carriage could not retract."
    while carriage.moving:
        if halt_event is not None and halt_event.is_set():
            carriage.halt()
        time.sleep(0.05)
        carriage.update()
        if progress_cb is not None:
            progress_cb({"retracting": True, "position": carriage.position()})
    if halt_event is not None and halt_event.is_set():
        return f"The retraction was halted at {round(carriage.position())} mm."
    return f"The carriage retracted to {round(carriage.position())} mm."

def run_experiment(project, port, app_settings, cell_map, carriage=None, sheet_name="DATA", stop_event=None,
                   progress_cb=None, halt_event=None, alarm=None):
    # alarm = {"answer": None / "continue", "dont_ask": bool}, set by the interface on a heating rate alarm
    # Returns {"stopped", "error", "rows", "csv_path", "excel_error", "data", "messages"}
    modules = controls.get_modules(port, app_settings)
    current_output_module = modules[4]
    low, high = app_settings["heater_output"]["min_mA"], app_settings["heater_output"]["max_mA"]
    control = app_settings["control"]
    duration_sec = project.experiment_length * 60
    time_step = project.time_step
    relay_names = list(project.rc_control)

    controllers = [pid.PIDController((low, high), offset=low) for _ in relay_names]
    current_list = [low] * RELAYS

    connected = carriage is not None and carriage.connected()
    use_motion = connected and carriage.homed and arduino_comm.enabled(project)
    plan = None
    trigger_time = None

    columns = header(project)
    csv_file = csv_path(project, app_settings, sheet_name)
    log = CsvLog(csv_file, columns)
    rows = []
    messages = []
    shut_down = False
    error = ""
    rate_check = RateCheck(project, app_settings)
    alarm = alarm if alarm is not None else {"answer": None, "dont_ask": True}
    alarm_time = None               # time of the alarm waiting for an answer, heaters cut meanwhile

    step = 0
    start_time = now()
    delta_time = 0.0
    previous_time = 0.0
    next_record_time = 0.0
    stopped = False

    try:
        while delta_time < duration_sec:
            if stop_event is not None and stop_event.is_set():
                stopped = True
                break

            loop_start = now()
            delta_time = loop_start - start_time
            dt = delta_time - previous_time
            previous_time = delta_time

            relays = [rc for rc in relay_names if project.rc_control[rc][1]]
            needed = [name for rc in relays for name in control_devices(project, rc)] + [project.motion_control["Device"]]
            readings = controls.read_sensors(project, modules, needed)
            if connected:
                carriage.update()
            standoff = carriage.standoff() if connected else None

            # Per relay current control
            relay_avgs = [None] * RELAYS
            set_points = [None] * RELAYS
            for i, rc in enumerate(relay_names):
                if rc not in relays:
                    current_list[i] = low
                    continue
                process_value = controls.process_variable(project, rc, readings)
                sp = controls.set_point(project, rc, delta_time, standoff)
                if process_value is None or sp is None:
                    current_list[i] = low
                    if sp is None and f"{rc}: stand-off" not in " ".join(messages):
                        messages.append(f"{delta_time:.0f} s: {rc}: stand-off distance outside the calibrated range, "
                                        f"heaters held at {low:g} mA.")
                    continue
                sp = min(sp, safety(project, "max_he_temp"))
                relay_avgs[i] = round(process_value, 2)
                set_points[i] = round(sp, 2)

                if controls.control_method(app_settings, rc) == "Threshold":
                    current_list[i] = controls.control_current(sp, process_value, control["threshold"], low, high)
                else:
                    gains = project.PIDs[i]
                    current_list[i] = controllers[i].calculate(sp, process_value, gains["Kp"], gains["Ki"], gains["Kd"], dt)

            # Heating rate check, can be switched off in Settings while running
            if app_settings["rate_check"]["enabled"]:
                for name, slope, limit in rate_check.update(delta_time, readings):
                    messages.append(f"{delta_time:.0f} s: {name} rising at {slope:.2f} °C/s, above the calibrated "
                                    f"limit of {limit:.2f} °C/s.")
                    if alarm_time is None and not alarm["dont_ask"]:
                        alarm_time = delta_time
                        alarm["answer"] = None
                        messages.append(f"{delta_time:.0f} s: heaters cut to {low:g} mA, waiting for the user.")
                        if progress_cb is not None:
                            progress_cb({"rate_alarm": True, "panel": name, "rate": slope, "limit": limit})
            if alarm_time is not None:
                if alarm["answer"] == "continue":
                    messages.append(f"{delta_time:.0f} s: continued by the user, heaters back on.")
                    alarm_time = None
                elif delta_time - alarm_time > app_settings["rate_check"]["prompt_s"] + 5:
                    messages.append(f"{delta_time:.0f} s: no answer to the heating rate alarm, shut down.")
                    stopped = True
                    break
                else:
                    current_list = [low] * RELAYS

            # Safety check
            panel_temps = safety_temps(project, app_settings, relays, readings)
            unsafe, message = safe(project, app_settings, panel_temps, shut_down)
            if unsafe:
                current_list = [low] * RELAYS
                if not shut_down:
                    messages.append(f"{delta_time:.0f} s: {message} Heaters cut to {low:g} mA until the panels cool down.")
            shut_down = unsafe

            current_output_module.write_current(current_list=current_list)

            # Linear motion
            if use_motion:
                if trigger_time is None and arduino_comm.triggered(project, readings, delta_time):
                    trigger_time = delta_time
                    plan = arduino_comm.build_plan(project, app_settings, carriage.position())
                    messages.append(f"{delta_time:.0f} s: linear motion triggered.")
                if plan is not None and not carriage.alarm:
                    arduino_comm.follow(carriage, plan[0], plan[1], delta_time - trigger_time)
                if carriage.error and carriage.error not in messages:
                    messages.append(carriage.error)

            if delta_time >= next_record_time:
                step += 1
                row = data_row(project, step, delta_time, relay_avgs, readings, current_list, carriage)
                log.write(row)
                rows.append(row)
                next_record_time += time_step

            if progress_cb is not None:
                progress_cb({"time": delta_time, "relays": relays, "pv": relay_avgs, "sp": set_points,
                             "mA": list(current_list), "shut_down": shut_down, "messages": list(messages),
                             "position": carriage.position() if connected and carriage.homed else None,
                             "standoff": standoff, "rate_alarm": False, "alarm_hold": alarm_time is not None})

            wait = max(control["loop_period_s"] - (now() - loop_start), 0)
            if stop_event is not None:
                stop_event.wait(wait)
            else:
                time.sleep(wait)
    except Exception as exception:
        error = str(exception) or type(exception).__name__
    finally:
        # Panels to minimum current first, then the carriage retracts on a stop or an error
        try:
            current_output_module.write_current(current_list=[low] * RELAYS)
        except Exception as exception:
            messages.append(f"Could not set the relays to {low:g} mA ({exception}). "
                            f"Switch the panels off at the control box.")
        if connected:
            carriage.halt()
            time.sleep(0.2)
            carriage.update()
            if stopped or error:
                message = retract(carriage, halt_event, progress_cb)
                if message:
                    messages.append(message)
        log.close()

    excel_error = ""
    try:
        copy_to_excel(project.file_path, sheet_name, rows, cell_map["data_sheets"])
    except Exception as exception:
        excel_error = str(exception)

    return {"stopped": stopped, "error": error, "rows": len(rows), "csv_path": str(csv_file),
            "excel_error": excel_error, "data": pd.DataFrame(rows, columns=columns), "messages": messages}


if __name__ == "__main__":
    import settings
    import project_manager as pj
    my_project = pj.project()
    my_project.read_project(settings.FOLDER / "HTRIS Control Sheet.xlsx", settings.load_cell_map())
    print(configure_system(my_project, settings.load_settings()))
