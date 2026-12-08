# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import threading
import time

import numpy as np
import serial
import serial.tools.list_ports

import controls

# =======================================================================================================
# CONSTANTS =============================================================================================
# =======================================================================================================
BAUD = 115200                       # must match Serial.begin(...) in the sketch

ARDUINO_VIDS = (0x2341, 0x2A03)     # Arduino LLC / Arduino.org (genuine Uno)
CLONE_VIDS = (0x1A86,)              # CH340 (clone Uno)

MIN_SPEED = 20                      # steps/s - must match stepper_control.ino
MAX_SPEED = 40000                   # steps/s - must match stepper_control.ino
TIMER_CLOCK = 1000000               # Hz
FALLBACK_MAX_SPEED = 20.0           # mm/s (120 rpm)

TOLERANCE = 0.05                    # mm, smaller moves are not sent

clock = time.time

# =======================================================================================================
# SECONDARY FUNCTIONS ===================================================================================
# =======================================================================================================
def arduino_ports(skip=()):
    ports = serial.tools.list_ports.comports()
    return [p.device for vids in (ARDUINO_VIDS, CLONE_VIDS) for p in ports if p.vid in vids and p.device not in skip]

def find_arduino(port="", skip=()):
    # Returns (link, port). Every candidate is pinged, a CH340 RS-485 adapter looks like a clone Uno.
    candidates = [port] if port else arduino_ports(skip)
    if not candidates:
        raise ConnectionError("not found, no Arduino on the COM ports.")
    for port in candidates:
        try:
            link = ArduinoLink(port)
        except serial.SerialException as error:
            print(f"[arduino] could not open {port}: {error}")
            continue
        if link.ping():
            return link, port
        link.close()
    raise ConnectionError(f"no Arduino answered on {', '.join(candidates)}. Is it plugged in, with stepper_control.ino uploaded?")

def timer_speed(speed):
    # Step frequency Timer1 produces, as in stepper_control.ino
    ocr = min(max(int(TIMER_CLOCK / speed) - 1, 2), 65535)
    return TIMER_CLOCK / (ocr + 1)

def segment_speed(distance, duration, accel):
    # Speed for a move with ramps to take `duration`: duration = distance / v + v / accel
    if distance <= 0:
        return 0.0
    if duration <= 0 or accel * duration ** 2 < 4 * distance:
        return None
    return (accel * duration - np.sqrt(accel ** 2 * duration ** 2 - 4 * accel * distance)) / 2

# =======================================================================================================
# CLASS DEFINITIONS =====================================================================================
# =======================================================================================================
class ArduinoLink:
    def __init__(self, port, baud=BAUD, timeout=1.0):
        self.ser = serial.Serial(port, baud, timeout=timeout)
        time.sleep(2)                       # Uno resets when the port opens - let it boot
        self.ser.reset_input_buffer()
        self.buffer = bytearray()

    def send(self, cmd):
        self.ser.write((cmd.strip() + "\n").encode())

    def read_line(self):
        return self.ser.readline().decode(errors="ignore").strip()

    def read_lines(self):
        self.buffer.extend(self.ser.read(self.ser.in_waiting))
        lines = []
        while True:
            i = self.buffer.find(b"\n")
            if i < 0:
                return lines
            lines.append(bytes(self.buffer[:i]).decode(errors="ignore").strip())
            del self.buffer[:i + 1]

    def ping(self):
        self.ser.reset_input_buffer()
        self.send("PING")
        end = time.time() + 2
        while time.time() < end:
            if self.read_line() == "PONG":
                return True
        return False

    def close(self):
        if self.ser.is_open:
            self.ser.close()


class Carriage:
    def __init__(self, app_settings):
        self.app_settings = app_settings
        self.link = None
        self.lock = threading.Lock()

        self.port = ""
        self.homed = False
        self.position_mm = 0.0              # position at the end of the last move
        self.moving = False
        self.alarm = False
        self.error = ""
        self.read_settings()

    def read_settings(self):
        motion = self.app_settings["linear_motion"]
        self.pulses_per_rev = motion["pulses_per_rev"]
        self.steps_per_mm = motion["steps_per_mm"] or motion["pulses_per_rev"] / motion["lead_mm"]
        self.accel = motion["acceleration_steps_s2"]
        self.accel_mm = self.accel / self.steps_per_mm
        self.max_speed = motion["max_speed_mm_s"] or FALLBACK_MAX_SPEED
        self.forward = 1 if motion["forward_direction"] else 0
        self.track = motion["track_length_mm"]
        self.limit = self.track - (motion["min_specimen_gap_mm"] or 0)
        self.retract_position = motion["retract_position_mm"]
        self.retract_speed = min(motion["retract_speed_mm_s"], self.max_speed)
        self.standoff_at_end = motion["standoff_at_track_end_mm"]

    # ---- CONNECTION -----------------------------------------------------------------------------
    def connect(self, link=None, skip=()):
        # Raises a ConnectionError if the Arduino or the driver is not ready
        self.read_settings()
        ports = self.app_settings["communication"]
        if link is None:
            link, self.port = find_arduino(ports["arduino_port"], skip)
        else:
            self.port = "SIM"
            if not link.ping():
                raise ConnectionError("no reply from the simulated Arduino.")
        if self.alarm:
            self.homed = False              # steps may have been lost in the alarm
        self.link = link
        self.alarm = False
        self.error = ""

        ok, message = self.check_alarm()
        if not ok:
            self.link.close()
            self.link = None
            raise ConnectionError(f"found on {self.port}, but {message}")

    def check_alarm(self):
        # Returns (ok, message)
        if self.link is None:
            return False, "the motor controller is not connected."
        if self.moving:
            return not self.alarm, "the driver is in alarm."
        with self.lock:
            self.link.send("ALM?")
        reply = ""
        end = time.time() + 1
        while time.time() < end and not reply.startswith("ALM"):
            with self.lock:
                reply = (self.link.read_lines() or [""])[-1]
            time.sleep(0.02)
        if not reply.startswith("ALM"):
            return False, "no reply to ALM?. Re-upload stepper_control.ino (it needs the alarm update)."
        if reply.endswith("ALARM"):
            self.alarm = True
            return False, "the driver is in alarm. Power-cycle the driver and configure again."
        return True, "driver OK"

    def connected(self):
        return self.link is not None

    def close(self):
        if self.link is not None:
            self.halt()
            self.link.close()
            self.link = None

    # ---- SPEED PROFILE (ramp up, hold, ramp down) -------------------------------------------------
    def ramp_time(self, speed):
        return max(speed - MIN_SPEED, 0) / self.accel

    def ramp_steps(self, speed):
        t = self.ramp_time(speed)
        return MIN_SPEED * t + 0.5 * self.accel * t * t

    def estimate(self):
        # (steps sent, steps/s) since the move was sent
        if not self.moving:
            return 0, 0
        t = clock() - self.t_move
        tr = self.ramp_time(self.speed)
        if t <= tr:
            return MIN_SPEED * t + 0.5 * self.accel * t * t, MIN_SPEED + self.accel * t
        th = t - tr
        if th <= self.hold:
            return self.ramp_steps(self.speed) + self.cruise * th, self.cruise
        td = min(th - self.hold, tr)
        steps = self.ramp_steps(self.speed) + self.cruise * self.hold + self.speed * td - 0.5 * self.accel * td * td
        return min(steps, self.target), self.speed - self.accel * td

    def position(self):
        # mm from home
        return self.position_mm + self.sign * self.estimate()[0] / self.steps_per_mm if self.moving else self.position_mm

    def speed_mm_s(self):
        return self.sign * self.estimate()[1] / self.steps_per_mm if self.moving else 0.0

    def motor_rpm(self):
        return abs(self.speed_mm_s()) * self.steps_per_mm / self.pulses_per_rev * 60

    def standoff(self, position=None):
        if not self.homed or self.standoff_at_end is None:
            return None
        return self.standoff_at_end + self.track - (self.position() if position is None else position)

    # ---- MOVES ----------------------------------------------------------------------------------
    def move_by(self, distance_mm, speed_mm_s):
        # Returns False if nothing was sent
        if self.link is None or self.moving or self.alarm:
            return False
        self.target = round(abs(distance_mm) * self.steps_per_mm)
        if self.target < 1:
            return False

        speed = round(min(speed_mm_s, self.max_speed) * self.steps_per_mm)
        speed = min(max(speed, MIN_SPEED), MAX_SPEED)
        if self.target <= 2 * self.ramp_steps(speed):       # too short to reach full speed
            speed = max(MIN_SPEED, int((self.target * self.accel) ** 0.5))
            hold = 0
        else:
            # Hold time from the frequency the timer really produces (overrun correction)
            hold = (self.target - 2 * self.ramp_steps(speed)) / timer_speed(speed)

        self.sign = 1 if distance_mm > 0 else -1
        direction = self.forward if distance_mm > 0 else 1 - self.forward
        self.speed, self.hold, self.cruise = speed, hold, timer_speed(speed)
        with self.lock:
            self.link.send(f"ACCEL {self.accel}")
            self.link.send(f"MOVE {speed} {max(1, round(hold * 1000))} {direction}")
        self.t_move = clock()
        self.deadline = self.t_move + hold + 2 * self.ramp_time(speed) + 3
        self.moving = True
        return True

    def move_to(self, position_mm, speed_mm_s):
        if not self.homed:
            return False
        position_mm = min(max(position_mm, 0.0), self.limit)
        return self.move_by(position_mm - self.position_mm, speed_mm_s)

    def retract(self):
        return self.move_to(self.retract_position, self.retract_speed)

    def halt(self):
        if self.link is not None:
            with self.lock:
                self.link.send("HALT")

    def reset(self):
        # Stop: halts the move, then clears the alarm and the message if the driver is OK again
        self.halt()
        time.sleep(0.2)
        self.update()
        if self.link is None or self.moving:
            return
        was_alarm = self.alarm
        self.alarm = False
        ok, message = self.check_alarm()
        if ok:
            self.error = ""
            if was_alarm:
                self.homed = False          # steps may have been lost in the alarm
        elif self.alarm:
            self.error = "Driver still in alarm. Power-cycle the driver, then press Stop again."
        else:
            self.error = message

    def set_home(self):
        self.set_position(0.0)

    def set_position(self, position_mm):
        # mm from home, given by the user
        self.position_mm = float(position_mm)
        self.homed = True

    def update(self):
        if self.link is None:
            return
        with self.lock:
            lines = self.link.read_lines()
        for line in lines:
            if line.startswith(("DONE", "ALARM")):
                if self.moving:
                    self.position_mm += self.sign * int(line.split()[1]) / self.steps_per_mm       # true step count
                self.moving = False
                if line.startswith("ALARM"):
                    self.alarm = True
                    self.error = "Driver alarm: motor overloaded or lost position. Power-cycle the driver."
            elif line.startswith("ERR"):
                self.moving = False
                self.error = f"Arduino error: {line}"

        if self.moving and clock() > self.deadline:
            self.halt()
            self.deadline = clock() + 2
            self.error = "The Arduino did not report the end of the move."

# =======================================================================================================
# MAIN FUNCTIONS ========================================================================================
# =======================================================================================================
def enabled(project):
    return project.motion_control["Trigger"] != ""

def triggered(project, readings, elapsed):
    # readings = {device name: value}
    control = project.motion_control
    if control["Trigger"] == "Time":
        return elapsed >= control["Value"]
    value = readings.get(control["Device"])
    return value is not None and value >= control["Value"]

def build_plan(project, app_settings, start_mm):
    # Returns (times, positions): seconds after the trigger and mm from home
    control = project.motion_control
    motion = app_settings["linear_motion"]
    max_speed = motion["max_speed_mm_s"] or FALLBACK_MAX_SPEED

    if control["Profile"] in ("", "Constant"):
        # Constant: maximum speed to the stop position
        speed = max_speed
        distance = abs(control["Stop Position"] - start_mm)
        accel = motion["acceleration_steps_s2"] / (motion["steps_per_mm"] or motion["pulses_per_rev"] / motion["lead_mm"])
        times = [0.0, distance / speed + (speed / accel if distance > 0 else 0)]
        positions = [start_mm, control["Stop Position"]]
    else:
        i = project.profiles["Profile Name"].index(control["Profile"])
        times = list(project.profiles["Time"][i])
        ratios = np.array(project.profiles["Profile"][i])
        if control["Control Var"] == "Speed":
            # Ratio of the maximum speed
            speeds = ratios * max_speed
            steps = np.diff(times) * (speeds[:-1] + speeds[1:]) / 2
            positions = list(np.clip(start_mm + np.concatenate(([0.0], np.cumsum(steps))), 0.0, control["Stop Position"]))
        else:
            # Ratio of the full track length
            positions = list(ratios * motion["track_length_mm"])
        if times[0] > 0:
            times, positions = [0.0] + times, [start_mm] + positions
    return [float(t) for t in times], [float(p) for p in positions]

def check_motion(project, app_settings, carriage):
    # Returns (errors, warnings)
    errors, warnings = [], []
    if carriage is None or not carriage.connected():
        return ["Linear motion: the motor controller is not connected. Configure the system first, "
                "or clear the trigger on the control sheet."], warnings
    if not carriage.homed:
        return ["Linear motion: the carriage has not been homed. Use Home Carriage first."], warnings

    # Driver alarm line
    ok, message = carriage.check_alarm()
    if not ok:
        errors.append(f"Linear motion: {message}")
    plan_errors, warnings = check_plan(project, app_settings, carriage, carriage.position())
    return errors + plan_errors, warnings

def check_plan(project, app_settings, carriage, start):
    # Checks of the motion plan from the start position (mm). Returns (errors, warnings)
    errors, warnings = [], []
    control = project.motion_control
    devices = {"Temperature (HE)": project.HEs["Name"], "Temperature (TC)": project.TCs["Name"], "Heat Flux": project.VIs["Name"]}
    if control["Trigger"] in devices and control["Device"] not in devices[control["Trigger"]]:
        errors.append(f"Linear motion: the trigger device '{control['Device'] or '(none)'}' is not one of the "
                      f"{control['Trigger']} devices.")
    if control["Profile"] not in ["", "Constant"] + project.profiles["Profile Name"]:
        return errors + [f"Linear motion: profile '{control['Profile']}' has no values on the PROFILES sheet."], warnings
    constant = control["Profile"] in ("", "Constant")
    if constant and control["Control Var"] not in ("", "Speed"):
        errors.append(f"Linear motion: a Constant profile is controlled by Speed only, not '{control['Control Var']}'.")

    times, positions = build_plan(project, app_settings, start)

    # Positions inside the track
    outside = [p for p in positions if not -TOLERANCE <= p <= carriage.limit + TOLERANCE]
    if outside:
        errors.append(f"Linear motion: the profile reaches {max(outside, key=abs):.0f} mm, outside the track "
                      f"(0 to {carriage.limit:g} mm).")

    # The profile must start where the carriage is
    if abs(positions[0] - start) > 1.0:
        errors.append(f"Linear motion: the profile starts at {positions[0]:.0f} mm but the carriage is at "
                      f"{start:.0f} mm. Move the carriage there first (Home Carriage).")

    # Each move done in time, ramps and one loop period included
    delay = app_settings["control"]["loop_period_s"]
    for k in range(1, len(times)):
        distance = abs(positions[k] - positions[k - 1])
        if distance < TOLERANCE or constant:
            continue
        duration = times[k] - times[k - 1]
        speed = segment_speed(distance, duration - delay, carriage.accel_mm)
        rpm = (speed or 0) * carriage.steps_per_mm / carriage.pulses_per_rev * 60
        if speed is None or speed > carriage.max_speed + 1e-9:
            errors.append(f"Linear motion: the move from {positions[k - 1]:.0f} to {positions[k]:.0f} mm between "
                          f"{times[k - 1]:g} and {times[k]:g} s can not be completed in time at the "
                          f"{carriage.max_speed:g} mm/s ({carriage.max_speed * carriage.steps_per_mm / carriage.pulses_per_rev * 60:.0f} rpm) limit."
                          + (f" It needs {rpm:.0f} rpm." if speed else ""))

    # Heat flux mode: stand-off within the calibrated range
    flux = [rc for rc, c in project.rc_control.items() if c[1] and controls.heat_flux_mode(project, rc)]
    if flux:
        if carriage.standoff_at_end is None:
            errors.append("Heat flux mode needs the stand-off distance: set standoff_at_track_end_mm under "
                          "linear_motion in settings.json.")
        else:
            low, high = controls.GAMMA_DISTANCES[0], controls.GAMMA_DISTANCES[-1]
            standoffs = [carriage.standoff_at_end + carriage.track - p for p in positions]
            if min(standoffs) < low - TOLERANCE or max(standoffs) > high + TOLERANCE:
                errors.append(f"Heat flux mode ({', '.join(flux)}): the stand-off distance ranges from "
                              f"{min(standoffs):.0f} to {max(standoffs):.0f} mm, outside the calibrated "
                              f"{low} to {high} mm.")
    return errors, warnings

def follow(carriage, times, positions, t):
    # Sends the next move of the plan, t seconds after the trigger
    if carriage.moving:
        return
    later = [k for k, time_k in enumerate(times) if time_k > t]
    target = positions[later[0]] if later else positions[-1]
    time_left = times[later[0]] - t if later else 0
    distance = abs(target - carriage.position())
    if distance < TOLERANCE:
        return
    speed = segment_speed(distance, time_left, carriage.accel_mm)
    carriage.move_to(target, speed if speed else carriage.max_speed)
