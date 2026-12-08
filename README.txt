H-TRIS control software v0.1.8

Requirements
  Windows with Microsoft Excel (desktop)
  Python 3.12 from python.org, "Add python.exe to PATH" ticked

Install
  1. Copy this folder to a user folder, e.g. Documents (not Program Files, the settings are saved here)
  2. Run install.bat once
  3. Start the program with run.bat

Without internet on the PC
  On a PC with internet: pip download -r requirements.txt -d wheels
  Copy the wheels folder here, then: python -m venv .venv
  .venv\Scripts\python -m pip install --no-index --find-links wheels -r requirements.txt

Settings
  settings.json and cell_map.json in this folder. Calibration (panels, heating rates, motor) is stored
  in settings.json, so copy it along when the rig is run from another PC.

Firmware
  firmware\stepper_control\stepper_control.ino is uploaded to the Arduino Uno with the Arduino IDE.
