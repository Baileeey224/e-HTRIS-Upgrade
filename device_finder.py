import minimalmodbus
import serial
from serial import serialutil
import itertools

minimalmodbus.CLOSE_PORT_AFTER_EACH_CALL = False

NAME_ATTEMPTS = 10     # reads of the module name before a (mode, port, id) counts as empty
PORT_ATTEMPTS = 3      # failures to open a port before the whole port is given up
READ_TIMEOUT = 0.3     # s - minimalmodbus defaults to 0.05, too short for the 29 byte name reply at 9600
BAUDRATE = 9600


def get_instruments(device_ids, ports=None, raise_error=True):
    # ports: COM port names to search, None = COM1 to COM10
    instances = {}
    failed = set()         # (mode, port, id) with no module behind it
    port_failures = {}     # port name -> times it could not be opened

    device_ids_to_go = list(device_ids)

    # Most popular things to iterate over must come last. Rare things must come first
    parities = [serial.PARITY_NONE]  # serial.PARITY_EVEN, serial.PARITY_ODD
    stopbits_ = [serial.STOPBITS_ONE]  # serial.STOPBITS_TWO
    bytesizes = [8]  # 7
    modes = ["rtu", "ascii"]
    comrange = ports if ports is not None else [f"COM{i}" for i in range(1, 11)]
    registers = [
        510,
        511,
        512,
        513,
        514,
        515,
        765,
        766,
        767,
        768,
        769,
        770,
    ]  # list(range(500, 800))

    for par, sbit, bsz, mode, comname, id, reg in itertools.product(
        parities, stopbits_, bytesizes, modes, comrange, device_ids, registers
    ):
        if id not in device_ids_to_go or (mode, comname, id) in failed:
            continue
        if mode == "rtu" and bsz == 7:
            continue

        try:
            dev = minimalmodbus.Instrument(port=comname, slaveaddress=id, mode=mode)
            dev.serial.parity = par
            dev.serial.stopbits = sbit
            dev.serial.bytesize = bsz          # was .bytesizes
            dev.serial.baudrate = BAUDRATE
            
            dev.serial.timeout = READ_TIMEOUT

            devname = _get_device_name(dev)

        except (serialutil.SerialException, serial.SerialException) as error:  # port missing or in use
            port_failures[comname] = port_failures.get(comname, 0) + 1
            print(f"{comname}: could not open ({error})")
            if port_failures[comname] >= PORT_ATTEMPTS:
                print(f"{comname}: giving up after {PORT_ATTEMPTS} attempts")
                failed.update((m, comname, i) for m in modes for i in device_ids)
            continue
        except (minimalmodbus.NoResponseError, minimalmodbus.InvalidResponseError,
                minimalmodbus.IllegalRequestError):
            failed.add((mode, comname, id))
            continue

        for f in (dev.read_register, dev.read_string):

            try:
                f(reg, 2)
                print(f"Found dev={id} on {comname}")
                print("register: ", reg)
                instances[id] = (devname, comname, dev)
                device_ids_to_go.remove(id)
                break
            except (
                minimalmodbus.NoResponseError,
                minimalmodbus.InvalidResponseError,
                minimalmodbus.IllegalRequestError,
                UnicodeDecodeError,
            ):
                pass

    not_found = set(device_ids).difference(instances)

    if not_found:
        print("IDs not found: ", list(not_found))
    if not_found and raise_error:
        print()
        ln = "\n"
        errmsg = f"Could not connect to Devices: {list(not_found)}"
        if instances:
            errmsg = (
                errmsg
                + f", but did find: \n{ln.join([str(i) for i in instances.values()])}"
            )
        errmsg = errmsg + "."

        raise ConnectionError(errmsg)

    return instances


def _get_device_name(dev):
    list_of_name = []
    for attempt in range(NAME_ATTEMPTS):
        try:
            # Read the list of the integer values that define the name of the device
            list_of_name = dev.read_registers(
                0x1001, 12, 3
            )  # List of int's that define the module name
            break

        except (minimalmodbus.InvalidResponseError, minimalmodbus.NoResponseError):
            if attempt == NAME_ATTEMPTS - 1:
                raise

    list_of_name_hex = []
    for i in list_of_name:
        list_of_name_hex.append(hex(i))

    name = ""

    for j in list_of_name_hex:
        if j == "0x0":
            pass
        else:
            if len(j) == 6:
                letter_a = chr(int("0x" + j[4:6], 16))
                letter_b = chr(int("0x" + j[2:4], 16))
                name += letter_a + letter_b

            elif len(j) == 4:
                letter_a = chr(int("0x" + j[2:4], 16))
                name += letter_a
    return name
