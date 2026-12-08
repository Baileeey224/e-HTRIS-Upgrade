class PIDController:
    def __init__(self, output_limits=None, offset=0):
        self.previous_error = None
        self.integral = 0
        self.output_limits = output_limits
        self.offset = offset

    def calculate(self, setpoint, feedback, kp, ki, kd, dt):
        error = setpoint - feedback

        # Proportional term
        proportional = kp * error

        # Integral term
        integral = self.integral + error * dt

        # Derivative term
        derivative = 0
        if self.previous_error is not None and dt > 0:
            derivative = kd * (error - self.previous_error) / dt
        self.previous_error = error

        # Calculate the control output
        control_output = self.offset + proportional + ki * integral + derivative

        # Apply output limits, with anti-windup
        if self.output_limits is not None:
            low, high = self.output_limits
            if low < control_output < high or (control_output >= high and error < 0) or (control_output <= low and error > 0):
                self.integral = integral
            control_output = max(min(control_output, high), low)
        else:
            self.integral = integral

        return control_output
