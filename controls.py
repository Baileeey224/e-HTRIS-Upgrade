# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import numpy as np

import device_info
import simulation

# =======================================================================================================
# CONSTANTS =============================================================================================
# =======================================================================================================
FIRST_REGISTER = 512            # first channel of the SIO input modules
CHANNELS = 16                   # channels per SIO input module

MAX_PANEL_TEMP = 860            # deg C
MAX_TC_TEMP = 1372              # deg C

# Used when the safety criteria on the control sheet are empty
FALLBACK_SAFETY = {"max_he_temp": 760.0, "shut_down_temp": 800.0, "min_tc_reading": 10.0, "max_tc_reading": 1200.0}

# q = gamma_d * Tp^4 (kW/m2, K), van Wyk (2024) Table 6.3
GAMMA_DISTANCES = [100, 200, 300, 400, 500]                         # mm
GAMMA_VALUES = [2.801e-11, 1.765e-11, 1.257e-11, 9.189e-12, 6.995e-12]

# =======================================================================================================
# SIO MODULES ===========================================================================================
# =======================================================================================================
def get_modules(port, app_settings):
    if port == simulation.PORT:
        return simulation.get_modules()
    address = app_settings["slave_addresses"]
    output = app_settings["heater_output"]

    panels_module = device_info.SIO_16TC(port=port, slaveaddress=address["panels"], maxtemp=MAX_PANEL_TEMP)        # H01 to H16
    tc_module_1 = device_info.SIO_16TC(port=port, slaveaddress=address["tc_bank_1"], maxtemp=MAX_TC_TEMP)          # TC01 to TC16
    tc_module_2 = device_info.SIO_16TC(port=port, slaveaddress=address["tc_bank_2"], maxtemp=MAX_TC_TEMP)          # TC17 to TC32
    voltage_input_module = device_info.SIO_16AIV(port=port, slaveaddress=address["voltage_inputs"])                # VI01 to VI16
    current_output_module = device_info.SIO_8AOU(port=port, slaveaddress=address["current_outputs"],
                                                 minamp=output["min_mA"], maxamp=output["max_mA"])                 # RC01 to RC06

    return (panels_module, tc_module_1, tc_module_2, voltage_input_module, current_output_module)

def valid_readings(names, readings, index_list):
    # A reading is valid if the module returned a value for it
    valid = True
    for index in index_list:
        try:
            print(f"Valid reading for {names[index]}: {float(readings[index])}")
        except (TypeError, ValueError):
            print(f"Invalid reading for {names[index]}")
            valid = False
    return valid

def config_system(project, port, app_settings):
    modules = get_modules(port, app_settings)
    for module in modules:
        module.config()
    panels_module, tc_module_1, tc_module_2, voltage_input_module = modules[:4]

    # Check if the panels of the toggled relay channels are available
    relays = [rc for rc, control in project.rc_control.items() if control[1]]
    panel_index_list = panels_of(project, relays)

    print("\n--------------------Panel Configuration--------------------\n")
    panel_temps = panels_module.read_temps(FIRST_REGISTER, CHANNELS)
    valid_panel_temps = valid_readings(project.HEs["Name"], panel_temps, panel_index_list)

    # Check if the TCs selected for logging are available
    tc_index_list = [i for i, log in enumerate(project.TCs["Log"]) if log]
    tc_temps = [None] * (2 * CHANNELS)
    if any(i < CHANNELS for i in tc_index_list):
        tc_temps[:CHANNELS] = tc_module_1.read_temps(FIRST_REGISTER, CHANNELS)
    if any(i >= CHANNELS for i in tc_index_list):
        tc_temps[CHANNELS:] = tc_module_2.read_temps(FIRST_REGISTER, CHANNELS)

    print("\n--------------------TC Configuration--------------------\n")
    valid_tc_temps = valid_readings(project.TCs["Name"], tc_temps, tc_index_list)

    # Check if the voltage inputs selected for logging are available
    voltage_index_list = [i for i, log in enumerate(project.VIs["Log"]) if log]

    print("\n--------------------Voltage Configuration--------------------\n")
    voltages = voltage_input_module.read_voltages(FIRST_REGISTER, CHANNELS)
    valid_voltage_values = valid_readings(project.VIs["Name"], voltages, voltage_index_list)

    return valid_panel_temps and valid_tc_temps and valid_voltage_values

def device_status(project, port, app_settings):
    # Returns ({"HEs": [...], "TCs": [...], "VIs": [...]} of "Active" or "Inactive", the readings in the same layout)
    # Readings in deg C, voltage inputs in mV
    # A thermocouple is faulty outside the min and max TC reading, an unconnected voltage input reads 0
    panels_module, tc_module_1, tc_module_2, voltage_input_module = get_modules(port, app_settings)[:4]
    he_temps = panels_module.read_temps(FIRST_REGISTER, CHANNELS)
    tc_temps = list(tc_module_1.read_temps(FIRST_REGISTER, CHANNELS)) + list(tc_module_2.read_temps(FIRST_REGISTER, CHANNELS))
    voltages = voltage_input_module.read_voltages(FIRST_REGISTER, CHANNELS)
    low, high = safety(project, "min_tc_reading"), safety(project, "max_tc_reading")

    def status(active):
        return "Active" if active else "Inactive"
    readings = {"HEs": [float(t) for t in he_temps],
                "TCs": [float(t) for t in tc_temps],
                "VIs": [float(v) / 10 for v in voltages]}
    statuses = {"HEs": [status(low <= t <= high) for t in readings["HEs"]],
                "TCs": [status(low <= t <= high) for t in readings["TCs"]],
                "VIs": [status(v != 0) for v in readings["VIs"]]}
    return statuses, readings

def read_sensors(project, modules, needed=()):
    # Returns {device name: value}
    panels_module, tc_module_1, tc_module_2, voltage_input_module = modules[:4]
    readings = dict.fromkeys(project.HEs["Name"] + project.TCs["Name"] + project.VIs["Name"])

    for name, temp in zip(project.HEs["Name"], panels_module.read_temps(FIRST_REGISTER, CHANNELS)):
        readings[name] = float(temp)

    used = [i for i, name in enumerate(project.TCs["Name"]) if project.TCs["Log"][i] or name in needed]
    for module, first in ((tc_module_1, 0), (tc_module_2, CHANNELS)):
        if any(first <= i < first + CHANNELS for i in used):
            temps = module.read_temps(FIRST_REGISTER, CHANNELS)
            for i in range(CHANNELS):
                readings[project.TCs["Name"][first + i]] = float(temps[i])

    # Heat flux (kW/m2) with the gauge sensitivity (microV per W/m2), otherwise mV
    voltages = voltage_input_module.read_voltages(FIRST_REGISTER, CHANNELS)
    for i, name in enumerate(project.VIs["Name"]):
        value = float(voltages[i]) / 10
        if project.VIs["Sensitivity"][i]:
            value = value / 1000 / (project.VIs["Sensitivity"][i] * 10 ** (-6)) / 1000
            value = value * (project.VIs["Calibration Factor"][i] or 1)
        readings[name] = value
    return readings

# =======================================================================================================
# CONTROL ===============================================================================================
# =======================================================================================================
def safety(project, name):
    return getattr(project, name) or FALLBACK_SAFETY[name]

def control_method(app_settings, rc):
    method = app_settings["control"]["method"]
    return method.get(rc, "PID") if isinstance(method, dict) else method

def control_current(sp, pv, threshold, low_limit, high_limit):
    error = sp - pv + threshold * (sp / 800)
    if error <= 0:
        return low_limit
    if error < threshold:
        return low_limit + (high_limit - low_limit) * error / threshold
    return high_limit

def panels_of(project, relays):
    return [project.HEs["Name"].index(name) for rc in relays for name in project.panel_config[rc]
            if name in project.HEs["Name"]]

def control_devices(project, rc):
    # Without devices the heating elements of the panel setup are used
    method, device_type, names = project.rc_control_method[rc]
    names = names or project.panel_config[rc]
    return names[:1] if method == "Specific Device" else names

def process_variable(project, rc, readings):
    low, high = safety(project, "min_tc_reading"), safety(project, "max_tc_reading")
    values = []
    for name in control_devices(project, rc):
        value = readings.get(name)
        if value is None or value != value:
            continue
        if name in project.HEs["Name"] and value >= MAX_PANEL_TEMP:
            continue
        if name in project.TCs["Name"] and not low <= value <= high:
            continue
        values.append(value)
    return float(np.mean(values)) if values else None

def heat_flux_mode(project, rc):
    return project.rc_control[rc][2].startswith("Heat Flux")

def flux_to_temperature(flux, standoff):
    # Equation 2.21 inverted, None outside 100 to 500 mm
    if standoff is None or not GAMMA_DISTANCES[0] <= standoff <= GAMMA_DISTANCES[-1] or flux <= 0:
        return None
    gamma = float(np.interp(standoff, GAMMA_DISTANCES, GAMMA_VALUES))
    return (flux / gamma) ** 0.25 - 273.15

def target_value(project, rc, elapsed):
    status, toggle, control_var, profile, target = project.rc_control[rc]
    if "Curve" in control_var:
        i = project.profiles["Profile Name"].index(profile)
        ratio = np.interp(elapsed, project.profiles["Time"][i], project.profiles["Profile"][i])
        return float(ratio * (target or 1.0))
    return float(target)

def set_point(project, rc, elapsed, standoff=None):
    value = target_value(project, rc, elapsed)
    if heat_flux_mode(project, rc):
        return flux_to_temperature(value, standoff)
    return value
