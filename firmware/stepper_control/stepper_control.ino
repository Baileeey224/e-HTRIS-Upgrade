// stepper_control.ino - Arduino Uno: HBS57 stepper (step/dir) + IR distance sensor
// Upload this with the Arduino IDE. Python then sends text commands over USB serial.
//
// Step pulses come from the Uno's hardware Timer1 on D9 (OC1A), not from software,
// so the pulse train stays clean up to tens of kHz and isn't disturbed by serial or the sensor.
// Moves ramp up and down at a set acceleration so the motor doesn't stall at high speed.
//
// Commands (each ends with a newline):
//   PING                          -> PONG
//   START / STOP                  -> start/stop streaming analogRead(A0) every 100 ms
//   ACCEL <steps_per_s2>          -> set acceleration for following moves. Replies ACCEL <value>
//   MOVE <steps_per_s> <ms> <dir> -> ramp up to speed, hold for <ms>, ramp down.  dir: 1 fwd, 0 rev
//                                    Replies MOVING <speed>, CRUISE when at speed, DONE <steps> at the end
//   HALT                          -> stop pulses immediately (no ramp). Replies DONE <steps>
//   ALM?                          -> driver alarm state. Replies ALM <pin level> OK|ALARM
//
// Driver alarm: if the HBS57 ALM output changes during a move (overload / position error),
// the pulses stop at once and the Uno replies ALARM <steps sent before the fault>.
// The pin's normal (healthy) level is read at power-up/reset, so the driver must be
// healthy when the Uno starts (it resets every time Python opens the port).
//
// Wiring - Leadshine HBS57 hybrid servo driver:
//   PUL+ -> D9      DIR+ -> D8      PUL- and DIR- -> Arduino GND
//   ENA+/ENA- left unconnected (driver enabled).  Motor power goes to the DRIVER, not the Arduino.
//   ALM+ -> D2      ALM- -> Arduino GND   (D2 uses the internal pull-up)
//   IR sensor Vo -> A0

const int STEP_PIN   = 9;      // must stay on D9 - it is Timer1's hardware output (OC1A)
const int DIR_PIN    = 8;
const int SENSOR_PIN = A0;
const int ALM_PIN    = 2;      // HBS57 ALM+ (ALM- to GND)
int almNormal = HIGH;          // healthy level, read in setup()
unsigned long almSince = 0;    // micros() when the pin first left its normal level (0 = normal)

const long MAX_SPEED = 40000;  // steps/s cap. At 3200 pulses/rev = 750 rpm
const long MIN_SPEED = 20;     // steps/s - start/stop speed (timer can't go below ~16)
long accel = 8000;             // steps/s^2 default; change with the ACCEL command

const unsigned long STREAM_MS = 100;
bool streaming = false;
unsigned long lastStream = 0;

volatile unsigned long toggles = 0;   // D9 flips twice per step
ISR(TIMER1_COMPA_vect) { toggles++; }

bool moving = false;
bool decelerating = false;
bool cruising = false;
float curSpeed = 0;
float targetSpeed = 0;
unsigned long moveStart = 0;
unsigned long moveDuration = 0;
unsigned long lastRamp = 0;

// ---- Timer1 pulse generator (CTC mode, toggle OC1A, prescaler 8 -> 2 MHz timer clock) ----
void timerSetSpeed(float stepsPerSec) {
  // step frequency = 1 MHz / (OCR1A + 1)
  long ocr = (long)(1000000.0 / stepsPerSec) - 1;
  if (ocr > 65535) ocr = 65535;
  if (ocr < 2) ocr = 2;
  noInterrupts();
  OCR1A = (unsigned int)ocr;
  if (TCNT1 > OCR1A) TCNT1 = 0;      // avoid a long gap if the period shrinks mid-count
  interrupts();
}

void timerStart(float stepsPerSec) {
  TCCR1A = 0;
  TCCR1B = 0;
  TCNT1 = 0;
  noInterrupts();
  toggles = 0;
  interrupts();
  timerSetSpeed(stepsPerSec);
  TCCR1A = _BV(COM1A0);               // toggle D9 on each compare match
  TCCR1B = _BV(WGM12) | _BV(CS11);    // CTC mode, prescaler 8
  TIMSK1 = _BV(OCIE1A);               // count toggles
}

void timerStop() {
  TCCR1B = 0;                         // stop the clock
  TCCR1A = 0;                         // disconnect D9 from the timer
  TIMSK1 = 0;
  digitalWrite(STEP_PIN, LOW);
}

long stepsDone() {
  noInterrupts();
  unsigned long t = toggles;
  interrupts();
  return (long)(t / 2);
}

void finishMove() {
  timerStop();
  moving = false;
  curSpeed = 0;
  Serial.print("DONE ");
  Serial.println(stepsDone());
}

bool driverAlarm() {
  return digitalRead(ALM_PIN) != almNormal;
}

// Called every loop while moving. Pin must stay in the alarm state for 1 ms (ignores noise).
void checkAlarm() {
  if (!driverAlarm()) { almSince = 0; return; }
  if (almSince == 0) { almSince = micros(); if (almSince == 0) almSince = 1; return; }
  if (micros() - almSince < 1000) return;
  timerStop();
  moving = false;
  curSpeed = 0;
  almSince = 0;
  Serial.print("ALARM ");
  Serial.println(stepsDone());
}

void setup() {
  pinMode(STEP_PIN, OUTPUT);
  pinMode(DIR_PIN, OUTPUT);
  digitalWrite(STEP_PIN, LOW);
  pinMode(ALM_PIN, INPUT_PULLUP);
  delay(10);
  almNormal = digitalRead(ALM_PIN);
  Serial.begin(115200);
}

void handleCommand(String cmd) {
  cmd.trim();
  if (cmd == "PING")  { Serial.println("PONG"); return; }
  if (cmd == "START") { streaming = true;  return; }
  if (cmd == "STOP")  { streaming = false; return; }
  if (cmd == "HALT")  { if (moving) finishMove(); return; }
  if (cmd == "ALM?") {
    Serial.print("ALM ");
    Serial.print(digitalRead(ALM_PIN));
    Serial.println(driverAlarm() ? " ALARM" : " OK");
    return;
  }

  if (cmd.startsWith("ACCEL")) {
    long a = cmd.substring(5).toInt();
    if (a < 100) a = 100;
    if (a > 500000) a = 500000;
    accel = a;
    Serial.print("ACCEL ");
    Serial.println(accel);
    return;
  }

  if (cmd.startsWith("MOVE")) {
    if (moving) { Serial.println("ERR busy - send HALT first"); return; }
    if (driverAlarm()) { Serial.println("ERR driver in alarm - power-cycle the driver"); return; }
    int a = cmd.indexOf(' ');
    int b = cmd.indexOf(' ', a + 1);
    int c = cmd.indexOf(' ', b + 1);
    if (a < 0 || b < 0 || c < 0) { Serial.println("ERR usage: MOVE <steps_per_s> <ms> <dir>"); return; }
    long speed = cmd.substring(a + 1, b).toInt();
    long ms    = cmd.substring(b + 1, c).toInt();
    int  dir   = cmd.substring(c + 1).toInt();
    if (speed <= 0 || ms <= 0) { Serial.println("ERR speed and time must be > 0"); return; }
    if (speed > MAX_SPEED) speed = MAX_SPEED;
    if (speed < MIN_SPEED) speed = MIN_SPEED;

    digitalWrite(DIR_PIN, dir ? HIGH : LOW);
    delayMicroseconds(20);              // direction setup time (HBS57 needs >= 5 us)

    targetSpeed = speed;
    curSpeed = MIN_SPEED;
    moveDuration = ms;
    decelerating = false;
    cruising = false;
    moving = true;
    moveStart = millis();
    lastRamp = micros();
    timerStart(curSpeed);

    Serial.print("MOVING ");
    Serial.println(speed);
    return;
  }
  Serial.println("ERR unknown command");
}

void updateRamp() {
  unsigned long now = micros();
  float dt = (now - lastRamp) * 1e-6;
  if (dt < 0.002) return;               // update speed every 2 ms
  lastRamp = now;

  // Hold time counts from the moment cruise speed is reached, so a 10 s move
  // really spends 10 s at the requested speed.
  if (cruising && !decelerating && millis() - moveStart >= moveDuration) decelerating = true;

  float goal = decelerating ? 0 : targetSpeed;
  float dv = accel * dt;
  if (curSpeed < goal)      { curSpeed += dv; if (curSpeed > goal) curSpeed = goal; }
  else if (curSpeed > goal) { curSpeed -= dv; if (curSpeed < goal) curSpeed = goal; }

  if (!cruising && !decelerating && curSpeed >= targetSpeed) {
    cruising = true;
    moveStart = millis();               // start the hold timer now
    Serial.println("CRUISE");
  }

  if (decelerating && curSpeed <= MIN_SPEED) { finishMove(); return; }
  timerSetSpeed(curSpeed < MIN_SPEED ? MIN_SPEED : curSpeed);
}

void loop() {
  if (Serial.available()) {
    handleCommand(Serial.readStringUntil('\n'));
  }

  if (moving) checkAlarm();
  if (moving) updateRamp();

  if (streaming && millis() - lastStream >= STREAM_MS) {
    lastStream = millis();
    Serial.println(analogRead(SENSOR_PIN));
  }
}
