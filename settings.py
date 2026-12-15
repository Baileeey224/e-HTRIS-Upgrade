# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import copy
import json
from pathlib import Path

# =======================================================================================================
# FILE LOCATIONS ========================================================================================
# =======================================================================================================
FOLDER = Path(__file__).resolve().parent
SETTINGS_FILE = FOLDER / "settings.json"
CELL_MAP_FILE = FOLDER / "cell_map.json"

# =======================================================================================================
# DEFAULT SETTINGS ======================================================================================
# =======================================================================================================
# None = not yet measured
DEFAULT_SETTINGS = {
    "communication": {"arduino_port": "", "brainchild_port": ""},      # "" = find automatically
    "slave_addresses": {
        "panels": 1,                    # SIO-16TC
        "tc_bank_1": 2,                 # SIO-16TC, TC01-TC16
        "tc_bank_2": 3,                 # SIO-16TC, TC17-TC32
        "voltage_inputs": 4,            # SIO-16AIV
        "current_outputs": 5,           # SIO-8AOU, 4-20 mA
    },
    "heater_output": {"min_mA": 4.0, "max_mA": 20.0},
    "control": {
        "threshold": 30.0,
        "method": "PID",                # "PID", "Threshold" or per channel {"RC01": "PID", ...}
        "loop_period_s": 0.5,
        "safety_buffer": 0.95,          # heaters cut at this fraction of the shut down temperature
        "safety_on_average": False,     # override: check the relay channel averages, switched off on close
    },
    "run_test": {"duration_s": 120, "time_step_s": 5},
    "rate_check": {
        "enabled": True,                # off in Settings > Heating rate check, e.g. for a faulty thermocouple
        "margin": 0.2,                  # alarm above the calibrated rate x (1 + margin)
        "window_s": 10.0,               # straight line fit over this time
        "hold_s": 3.0,                  # above the limit for this long before the alarm
        "prompt_s": 10,                 # time to answer before the shut down
    },
    "linear_motion": {
        "track_length_mm": 1350.0,
        "steps_per_mm": None,
        "max_speed_mm_s": 20.0,         # 120 rpm, below the driver alarms at 160 rpm
        "min_specimen_gap_mm": None,
        "pulses_per_rev": 3200,         # HBS57 DIP switches
        "lead_mm": 10.0,                # SFU2010 ball screw
        "acceleration_steps_s2": 8000,
        "forward_direction": 1,         # DIR level that moves the carriage away from home
        "retract_position_mm": 0.0,
        "retract_speed_mm_s": 20.0,
        "standoff_at_track_end_mm": None,
    },
    # Dates YYYY-MM-DD. heating_rates from Run Test: {panel: {"rate": deg C/s, "coast": deg C, "date"}}
    "calibration": {"panels": "", "motor": "", "run_tests": {}, "heating_rates": {}},
    "program": {"last_project": "", "log_folder": "", "simulate": False},
}

# =======================================================================================================
# DEFAULT CELL MAP ======================================================================================
# =======================================================================================================
# Keys match the project attributes. Single cells are written as "SHEET!CELL", "" = not mapped.
DEFAULT_CELL_MAP = {
    "project_info": {
        "experiment_name": "SYSTEM!E2",
        "operator_name": "SYSTEM!E3",
        "project_name": "SYSTEM!E4",
        "ambient": "SYSTEM!E5",
        "experiment_length": "SYSTEM!E6",
        "time_step": "SYSTEM!E7",
    },
    "safety": {
        "max_he_temp": "SYSTEM!E10",
        "shut_down_temp": "SYSTEM!E11",
        "min_tc_reading": "SYSTEM!E12",
        "max_tc_reading": "SYSTEM!E13",
    },
    # Written by the program only
    "calibration": {"panels": "SYSTEM!E8", "motor": "SYSTEM!G8"},

    # Columns in the order of the project lists
    "rc_control": {"sheet": "SYSTEM", "first_row": 18, "columns": ["C", "D", "E", "G", "H"]},
    "rc_control_method": {"sheet": "SYSTEM", "first_row": 27, "columns": ["C", "E", "G"]},
    "PIDs": {"sheet": "PID", "first_row": 3, "columns": {"Kp": "C", "Ki": "D", "Kd": "E"}},

    # First heating element cell of RC01 to RC06
    "panel_config": {"sheet": "SYSTEM", "slots": 5, "first_cells": ["L3", "L8", "L13", "P3", "P8", "P13"]},

    "motion_control": {
        "Trigger": "SYSTEM!K20",
        "Device": "SYSTEM!K21",
        "Value": "SYSTEM!K22",
        "Profile": "SYSTEM!P20",
        "Control Var": "SYSTEM!P21",
        "Stop Position": "SYSTEM!P22",
    },

    "HEs": [
        {"sheet": "SYSTEM", "first_row": 37,
         "columns": {"Name": "A", "Status": "B", "Log": "C", "Max Temp": "D", "Position": "E"}},
        {"sheet": "SPEC SHEET", "first_row": 3, "columns": {"Spec": "B"}},
    ],
    "TCs": [
        {"sheet": "SYSTEM", "first_row": 37,
         "columns": {"Name": "F", "Status": "G", "Log": "H", "Max Temp": "I", "Position": "J"}},
        {"sheet": "SPEC SHEET", "first_row": 3, "columns": {"Spec": "F"}},
    ],
    "VIs": [
        {"sheet": "SYSTEM", "first_row": 37,
         "columns": {"Name": "K", "Status": "L", "Log": "M", "Calibration Factor": "O",
                     "Sensitivity": "P", "Position": "Q"}},
        {"sheet": "SPEC SHEET", "first_row": 3, "columns": {"Spec": "J"}},
    ],

    # Curve names above each (Time, Ratio) column pair
    "profiles": {"sheet": "PROFILES", "name_row": 6, "first_data_row": 8, "first_column": "A"},

    # "DATA" and every "DATA-..." sheet
    "data_sheets": {"name": "DATA", "title_row": 1, "group_row": 2, "channel_row": 3, "first_data_row": 4},
}

# =======================================================================================================
# SECONDARY FUNCTIONS ===================================================================================
# =======================================================================================================
def fill_missing(data, default):
    for key, value in default.items():
        if key not in data:
            data[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(data[key], dict):
            fill_missing(data[key], value)
    return data

def read(path, default):
    with open(path, encoding="utf-8") as f:
        return fill_missing(json.load(f), default)

def save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

def load(path, default):
    try:
        return read(path, default)
    except FileNotFoundError:
        print(f"[settings] {path.name} not found, created it with the defaults")
        save(path, default)
    except (ValueError, TypeError, AttributeError) as error:
        print(f"[settings] {path.name} could not be read ({error}), using the defaults")
    return copy.deepcopy(default)

# =======================================================================================================
# MAIN FUNCTIONS ========================================================================================
# =======================================================================================================
def load_settings():
    return load(SETTINGS_FILE, DEFAULT_SETTINGS)

def load_cell_map():
    return load(CELL_MAP_FILE, DEFAULT_CELL_MAP)

def save_settings(data):
    save(SETTINGS_FILE, data)

def save_cell_map(data):
    save(CELL_MAP_FILE, data)

def import_settings(path):
    data = read(path, DEFAULT_SETTINGS)
    save_settings(data)
    return data

def import_cell_map(path):
    data = read(path, DEFAULT_CELL_MAP)
    save_cell_map(data)
    return data


if __name__ == "__main__":
    print(json.dumps(load_settings(), indent=4))
    print(json.dumps(load_cell_map(), indent=4))
