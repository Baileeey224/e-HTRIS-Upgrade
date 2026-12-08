"""
Create parent class DeviceInfo and child classes SIO_16TC, SIO_8AOU, SIO_16AIV and SIO_16AIU

The code must be read in conjunction with the user manual of the SIO modules.
The pdf document of the user manual can be found at the following link:
https://www.brainchildtw.com/proimages/pdf/04_IO_Module/02_Smart_IO_Modules/Analog_Output_Modules/UMSIOB.pdf

"""
import minimalmodbus
import numpy as np
import serial
import misc

MAX_ATTEMPTS = 20      # Modbus calls before the module counts as lost (about 1 to 2 s)

class DeviceInfo:
    def __init__(self, port, slaveaddress):
        self.port = port
        self.slaveaddress = slaveaddress
        self.dev = minimalmodbus.Instrument(port=port,slaveaddress=slaveaddress)

    def __str__(self):
        return "COM port: " + str(self.port) + ", dev:" + str(self.dev)


class SIO_16TC(DeviceInfo):

    def __init__(self, port, slaveaddress, maxtemp):
        super().__init__(port, slaveaddress)
        self.maxtemp = maxtemp
        self.module_type = "SIO-16TC"

    def read_temps(self,reg_add, num_of_reg):
        temp = 0

        for attempt in range(MAX_ATTEMPTS):
            try:
                temp = self.dev.read_registers(registeraddress=reg_add, number_of_registers=num_of_reg,
                                                     functioncode=3)  # Alternative way is to type 0x200
                break
            except (minimalmodbus.InvalidResponseError, serial.SerialException, minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")

        return np.divide(temp, 10)


    def config(self):
        selected_unit = 'eng'  # Set to 'eng' or 'hex'
        select_thermocouple_types = []  # Set all TCs to K-type
        for i in range(0,16):
            select_thermocouple_types.append('k')

        # Configure the Input Signal Type Setup (3.8.5.1)
        thermocouple_type_value = {'j': 0x0301, 'k': 0x0302, 't': 0x0303, 'e': 0x0304, 'r': 0x0305, 's': 0x0306,
                                   'b': 0x0307,
                                   'n': 0x0308}  # The register value for each specific thermocouple.
        # Options to pick from the dropdown list: [j,k,t,e,r,s,b,n]

        selected_thermocouple_value = []

        for i in select_thermocouple_types:
            selected_thermocouple_value.append(thermocouple_type_value[i])

        # Configure CJC (Cold Junction Compensation) (3.8.5.3)
        CJC_switch = True  # Set by user (use on/off switch)

        if CJC_switch:
            CJC_value = 1
        else:
            CJC_value = 0

        # Configure the units in Hexadecimal / Engineering Unit (3.8.5.4)

        unit_values = {'hex': 0x0000, 'eng': 0x0001}

        # print("Enter 'hex' (hexadecimal) or 'eng' (engineering):")

        for attempt in range(MAX_ATTEMPTS):
            try:
                self.dev.write_registers(registeraddress=0x02C0,
                                         values=selected_thermocouple_value)  # See 3.8.5.1 in the user manual (Also 704 in dec)
                self.dev.write_bit(registeraddress=523, value=CJC_value, functioncode=5)
                self.dev.write_register(registeraddress=0x02E0, value=unit_values[selected_unit], number_of_decimals=0,
                                        functioncode=16,
                                        signed=False)
                break
            except (minimalmodbus.InvalidResponseError, minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")


class SIO_8AOU(DeviceInfo):

    def __init__(self, port, slaveaddress, minamp, maxamp):
        super().__init__(port, slaveaddress)
        self.minamp = minamp
        self.maxamp = maxamp
        self.module_type = "SIO-8AOU"

    def write_current(self, current_list):
        # Get unit selection
        for attempt in range(MAX_ATTEMPTS):
            try:
                # Read the unit setting from reg address 0x0390 (See section 3.1.5.3 Hexa Decimal / Engineering Unit)
                unit = self.dev.read_register(registeraddress=0x0390,number_of_decimals=0,functioncode=3,signed=False) # 0 = 'hex', 1 = 'eng' 
                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")

        # Convert the current value (mA) from current to what the module require
        current_convert_list = misc.current_convert_list(current_list=current_list, unit=unit)

        for attempt in range(MAX_ATTEMPTS):
            try:
                # Send the required current to the module (dev2) - reg_add 784 for first channel
                self.dev.write_registers(registeraddress=784, values=current_convert_list)
                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")

    def config(self):

        # Get unit selection
        for attempt in range(MAX_ATTEMPTS):
            try:
                # Read the unit setting from reg address 0x0390 (See section 3.1.5.3 Hexa Decimal / Engineering Unit)
                unit = self.dev.read_register(registeraddress=0x0390,number_of_decimals=0,functioncode=3,signed=False) # 0 = 'hex', 1 = 'eng' 
                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")

        # Convert the current value (mA) from current to what the module require
        current_convert_list = misc.current_convert_list(current_list=[4,4,4,4,4,4,4,4], unit=unit)

        for attempt in range(MAX_ATTEMPTS):
            try:
                # Set all the current to 4mA as default
                self.dev.write_registers(registeraddress=784, values=current_convert_list)

                # Configure the Output Signal Type Setup (3.1.5.2) - Set all 8AOU modules to 4~20mA (0x1201)
                self.dev.write_registers(registeraddress=0x0380,
                                         values=[0x1201, 0x1201, 0x1201, 0x1201, 0x1201, 0x1201, 0x1201, 0x1201])
                # Configure Hex decimal/ Engineering Unit (3.1.5.3)
                self.dev.write_register(registeraddress=0x0390, value=0x01, number_of_decimals=0, functioncode=16,
                                        signed=False)  # 0x00: Hex, 0x01: Engineering
                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")


class SIO_16AIV(DeviceInfo):

    def __init__(self, port, slaveaddress):
        super().__init__(port, slaveaddress)
        self.module_type = "SIO-16AIV"

    def read_voltages(self,reg_add, num_of_reg):

        for attempt in range(MAX_ATTEMPTS):
            try:
                # Read voltage - reg_add 512 for first channel
                voltages = self.dev.read_registers(registeraddress=reg_add, number_of_registers=num_of_reg,
                                                     functioncode=3)  # Alternative way is to type 0x200
                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")
        return voltages

    def config(self):

        for attempt in range(MAX_ATTEMPTS):
            try:
                # Configure the Input Signal Type Setup (3.12.5.2) - Set all channels to 0~1V (0x0103)
                self.dev.write_registers(registeraddress=0x02C0,
                                         values=[0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103, 0x0103])
                # Configure Hexadecimal / Engineering Unit (3.12.5.3)
                self.dev.write_register(registeraddress=0x02E0, value=0x0001, number_of_decimals=0, functioncode=16,
                                        signed=False)  # 0x0000: Hex, 0x0001: Engineering

                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")


class SIO_16AIU(DeviceInfo):

    def __init__(self, port, slaveaddress):
        super().__init__(port, slaveaddress)
        self.module_type = "SIO-16AIU"

    def read_voltages(self,reg_add, num_of_reg):

        for attempt in range(MAX_ATTEMPTS):
            try:
                # Read voltage - reg_add 512 for first channel
                voltages = self.dev.read_registers(registeraddress=reg_add, number_of_registers=num_of_reg,
                                                     functioncode=3)  # Alternative way is to type 0x200
                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")
        return voltages

    def config(self):

        for attempt in range(MAX_ATTEMPTS):
            try:
                # Configure the Input Signal Type Setup (3.6.5.1) - Set all channels to 0~100mV (0x0105) (3.6.5.6)
                self.dev.write_registers(registeraddress=0x02C0,
                                         values=[0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105, 0x0105])
                # Configure Hexadecimal / Engineering Unit (3.6.5.4)
                self.dev.write_register(registeraddress=0x02E0, value=0x0001, number_of_decimals=0, functioncode=16,
                                        signed=False)  # 0x0000: Hex, 0x0001: Engineering

                break
            except (minimalmodbus.InvalidResponseError,minimalmodbus.NoResponseError,minimalmodbus.IllegalRequestError) as error:
                if attempt == MAX_ATTEMPTS - 1:
                    raise ConnectionError(f"No reply from {self.module_type} at address {self.slaveaddress} ({error})")
