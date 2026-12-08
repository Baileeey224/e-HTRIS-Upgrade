# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import warnings
import openpyxl
import pandas as pd
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

# =======================================================================================================
# SECONDARY FUNCTIONS ===================================================================================
# =======================================================================================================
def cell(wb, address):
    # "SHEET!CELL" -> value, "" -> None
    if not address:
        return None
    sheet, ref = address.split("!")
    return wb[sheet][ref].value

def convert(value, default):
    # Cell value as the type of the default. Empty cells and Excel errors (#N/A) give the default.
    if value is None or str(value).strip() == "" or str(value).startswith("#"):
        return default
    if isinstance(default, bool):
        return value if isinstance(value, bool) else str(value).strip().upper() == "TRUE"
    if isinstance(default, (int, float)):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, list):
        return [name.strip() for name in str(value).split(",") if name.strip()]
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    return str(value).strip()

def read_rows(wb, table, data):
    # {key: [values]} filled row by row, columns in list order
    ws = wb[table["sheet"]]
    for i, key in enumerate(data):
        row = table["first_row"] + i
        data[key] = [convert(ws[f"{col}{row}"].value, default) for col, default in zip(table["columns"], data[key])]

def read_columns(wb, table, data):
    # {field: [values]} filled column by column
    ws = wb[table["sheet"]]
    for field, col in table["columns"].items():
        data[field] = [convert(ws[f"{col}{table['first_row'] + i}"].value, default) for i, default in enumerate(data[field])]

def read_data_sheet(ws, table):
    columns = []
    group = ""
    for col in range(1, ws.max_column + 1):
        if ws.cell(table["group_row"], col).value:
            group = str(ws.cell(table["group_row"], col).value).strip()
        name = ws.cell(table["channel_row"], col).value or ws.cell(table["title_row"], col).value
        if name is None:
            break
        name = str(name).strip()
        if name in columns:                     # e.g. RC01 temperature and RC01 amps
            name = f"{name} ({group})"
        columns.append(name)

    rows = [row for row in ws.iter_rows(min_row=table["first_data_row"], max_col=len(columns), values_only=True)
            if any(value is not None for value in row)]
    return pd.DataFrame(rows, columns=columns)

# =======================================================================================================
# CLASS DEFINITIONS =====================================================================================
# =======================================================================================================
class project:
    def __init__(self):
        self.file_path = ""
        self.warnings = []                      # problems found while reading the control sheet

        self.experiment_name = ""
        self.operator_name = ""
        self.project_name = ""

        self.ambient = 0.0              # deg C
        self.experiment_length = 0      # minutes
        self.time_step = 0              # seconds

        self.max_he_temp = 0.0          # deg C
        self.shut_down_temp = 0.0       # deg C
        self.min_tc_reading = 0.0       # deg C
        self.max_tc_reading = 0.0       # deg C

        # Calibration dates, read from settings.json, written to the control sheet for the user
        self.calibration = {"panels": "", "motor": ""}

        # Relay Channel Control                 [Status, Toggle, Cntrl Var, Profile, Target]
        self.rc_control = {"RC01": ["Inactive", False, "", "", 0], 
                            "RC02": ["Inactive", False, "", "", 0], 
                            "RC03": ["Inactive", False, "", "", 0], 
                            "RC04": ["Inactive", False, "", "", 0], 
                            "RC05": ["Inactive", False, "", "", 0], 
                            "RC06": ["Inactive", False, "", "", 0]}

        # Control Method                        [Method, Device Type, Device Names]
        self.rc_control_method = {"RC01": ["", "", []], 
                                    "RC02": ["", "", []], 
                                    "RC03": ["", "", []], 
                                    "RC04": ["", "", []], 
                                    "RC05": ["", "", []], 
                                    "RC06": ["", "", []]}

        # Panel Configuration                   [list of heating elements]
        self.panel_config = {"RC01": [], "RC02": [], "RC03": [], "RC04": [], "RC05": [], "RC06": []}

        # Linear Motion Control
        self.motion_control = {"Trigger":"", "Device":"", "Value":0.0, "Profile":"", "Control Var": "", "Stop Position":1350}

        # Devices
        self.HEs = {"Name":[""]*16, "Status":[""]*16, "Log":[False]*16, "Max Temp":[0]*16, "Position":[""]*16, "Spec":[""]*16, "Calibration Date":[""]*16}
        self.TCs = {"Name":[""]*32, "Status":[""]*32, "Log":[False]*32, "Max Temp":[0]*32, "Position":[""]*32, "Spec":[""]*32}
        self.VIs = {"Name":[""]*16, "Status":[""]*16, "Log":[False]*16, "Position":[""]*16, "Spec":[""]*16, "Calibration Factor":[0.0]*16, "Sensitivity":[0.0]*16}

        # PID
        self.PIDs = [{"Kp": 0.0, "Ki": 0.0, "Kd": 0.0} for _ in range(6)]

        # Profiles          Profile name, Time, Profile values
        self.profiles = {"Profile Name": [], "Time":[], "Profile":[]}

        # Existing Data     {sheet name: data frame} for every data sheet that contains values
        self.Existing_Data = {}

    def get_project_data(self):
        # One "name: value" line per property, in the order they were defined
        lines = []
        for name, value in vars(self).items():
            lines.append(f"{name}: {value}")
        return "\n".join(lines)

    def read_project(self, file_path, cell_map):
        self.__init__()
        self.file_path = str(file_path)

        # Read only, never save with openpyxl (it drops the dropdowns)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = openpyxl.load_workbook(file_path, data_only=True)

        # Project information and safety criteria
        for group in ("project_info", "safety"):
            for name, address in cell_map[group].items():
                setattr(self, name, convert(cell(wb, address), getattr(self, name)))

        # Relay channels
        read_rows(wb, cell_map["rc_control"], self.rc_control)
        read_rows(wb, cell_map["rc_control_method"], self.rc_control_method)

        table = cell_map["PIDs"]
        ws = wb[table["sheet"]]
        for i, pid in enumerate(self.PIDs):
            for key, col in table["columns"].items():
                pid[key] = convert(ws[f"{col}{table['first_row'] + i}"].value, pid[key])

        table = cell_map["panel_config"]
        ws = wb[table["sheet"]]
        for rc, first_cell in zip(self.panel_config, table["first_cells"]):
            col, row = coordinate_from_string(first_cell)
            names = [convert(ws[f"{col}{row + i}"].value, "") for i in range(table["slots"])]
            self.panel_config[rc] = [name for name in names if name]

        # Linear motion
        for key, address in cell_map["motion_control"].items():
            self.motion_control[key] = convert(cell(wb, address), self.motion_control[key])

        # Devices
        for name in ("HEs", "TCs", "VIs"):
            for table in cell_map[name]:
                read_columns(wb, table, getattr(self, name))

        devices = self.HEs["Name"] + self.TCs["Name"] + self.VIs["Name"]
        for rc, method in self.rc_control_method.items():
            unknown = [name for name in method[2] if name not in devices]
            if unknown:
                self.warnings.append(f"{rc} control method: unknown device(s) {', '.join(unknown)}")
                method[2] = [name for name in method[2] if name in devices]

        # Profiles, only those with values
        table = cell_map["profiles"]
        ws = wb[table["sheet"]]
        for col in range(column_index_from_string(table["first_column"]), ws.max_column + 1, 2):
            name = convert(ws.cell(table["name_row"], col).value, "")
            times, values = [], []
            for row in range(table["first_data_row"], ws.max_row + 1):
                t = ws.cell(row, col).value
                v = ws.cell(row, col + 1).value
                if isinstance(t, (int, float)) and isinstance(v, (int, float)):
                    times.append(float(t))
                    values.append(float(v))
            if name and times:
                self.profiles["Profile Name"].append(name)
                self.profiles["Time"].append(times)
                self.profiles["Profile"].append(values)

        # Data sheets, only those with values
        table = cell_map["data_sheets"]
        for sheet in wb.sheetnames:
            if sheet == table["name"] or sheet.startswith(table["name"] + "-"):
                data = read_data_sheet(wb[sheet], table)
                if not data.empty:
                    self.Existing_Data[sheet] = data

        wb.close()


if __name__ == "__main__":
    import settings
    my_project = project()
    my_project.read_project(settings.FOLDER / "HTRIS Control Sheet.xlsx", settings.load_cell_map())
    print(my_project.get_project_data())
