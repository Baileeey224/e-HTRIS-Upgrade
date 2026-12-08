# Simulated rig, on with "simulate": true under "program" in settings.json
# =======================================================================================================
# IMPORTS ===============================================================================================
# =======================================================================================================
import time
import numpy as np

# =======================================================================================================
# CONSTANTS =============================================================================================
# =======================================================================================================
PORT = "SIM"

MAX_RISE = 780.0                # deg C above ambient at 20 mA
TIME_CONSTANT = 150.0           # seconds

MIN_SPEED = 20                  # steps/s, as stepper_control.ino
MAX_SPEED = 40000

clock = time.time
rig = None

# =======================================================================================================
# CLASS DEFINITIONS =====================================================================================
# =======================================================================================================
class Rig:
    def __init__(self, project):
        self.ambient = project.ambient or 20.0
        self.temps = [self.ambient] * 16
        self.currents = [4.0] * 6
        self.time = clock()
        self.relay = [None] * 16
        for i, elements in enumerate(project.panel_config.values()):
            for name in elements:
                if name in project.HEs["Name"]:
                    self.relay[project.HEs["Name"].index(name)] = i

    def update(self):
        dt = clock() - self.time
        self.time += dt
        for i, relay in enumerate(self.relay):
            power = 0 if relay is None else (min(max(self.currents[relay], 4), 20) - 4) / 16
            target = self.ambient + MAX_RISE * power
            self.temps[i] = target + (self.temps[i] - target) * np.exp(-dt / TIME_CONSTANT)


class Module:
    def config(self):
        pass

class Panels(Module):
    def read_temps(self, reg_add, num_of_reg):
        rig.update()
        return np.round(rig.temps[reg_add - 512:reg_add - 512 + num_of_reg], 1)

class Thermocouples(Module):
    def read_temps(self, reg_add, num_of_reg):
        rig.update()
        temp = rig.ambient + 0.6 * (np.mean(rig.temps) - rig.ambient)
        return np.round([temp] * num_of_reg, 1)

class Voltages(Module):
    def read_voltages(self, reg_add, num_of_reg):
        rig.update()
        return [int(np.mean(rig.temps) / 50)] * num_of_reg

class Currents(Module):
    def write_current(self, current_list):
        rig.update()
        rig.currents = list(current_list)


class ArduinoLink:
    def __init__(self):
        self.accel = 8000
        self.lines = []                 # (time, text) replies waiting to be read
        self.move = None                # (start, speed, hold)

    def steps(self, t):
        start, speed, hold = self.move
        cruise = 1e6 / int(1e6 / speed)
        tr = max(speed - MIN_SPEED, 0) / self.accel
        ramp = MIN_SPEED * tr + 0.5 * self.accel * tr * tr
        t = t - start
        if t <= tr:
            return MIN_SPEED * t + 0.5 * self.accel * t * t
        if t <= tr + hold:
            return ramp + cruise * (t - tr)
        td = min(t - tr - hold, tr)
        return ramp + cruise * hold + speed * td - 0.5 * self.accel * td * td

    def send(self, cmd):
        now = clock()
        words = cmd.split()
        if words[0] == "PING":
            self.lines.append((now, "PONG"))
        elif words[0] == "ALM?":
            self.lines.append((now, "ALM 1 OK"))
        elif words[0] == "ACCEL":
            self.accel = int(words[1])
            self.lines.append((now, f"ACCEL {self.accel}"))
        elif words[0] == "MOVE":
            if self.move is not None and now < self.end:
                self.lines.append((now, "ERR busy - send HALT first"))
                return
            speed = min(max(int(words[1]), MIN_SPEED), MAX_SPEED)
            hold = int(words[2]) / 1000
            tr = max(speed - MIN_SPEED, 0) / self.accel
            self.move = (now, speed, hold)
            self.end = now + 2 * tr + hold
            self.lines += [(now, f"MOVING {speed}"), (now + tr, "CRUISE"),
                           (self.end, f"DONE {int(self.steps(self.end))}")]
        elif words[0] == "HALT":
            if self.move is not None and now < self.end:
                self.lines = [line for line in self.lines if line[0] <= now]
                self.lines.append((now, f"DONE {int(self.steps(now))}"))
                self.end = now

    def read_lines(self):
        now = clock()
        ready = [text for t, text in sorted(self.lines) if t <= now]
        self.lines = [line for line in self.lines if line[0] > now]
        return ready

    def ping(self):
        self.send("PING")
        return "PONG" in self.read_lines()

    def close(self):
        pass

# =======================================================================================================
# MAIN FUNCTIONS ========================================================================================
# =======================================================================================================
def start(project):
    global rig
    rig = Rig(project)

def get_modules():
    return (Panels(), Thermocouples(), Thermocouples(), Voltages(), Currents())
