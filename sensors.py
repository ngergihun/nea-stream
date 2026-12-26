"""Sensors that are read once with every raw data recording (no GUI and no hardware specific code).

To add a sensor, write a subclass of Sensor in sensor_types.py, add it to SENSOR_TYPES there, and add a section
with its settings to sensors.ini.
"""

import configparser
import math
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass


CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sensors.ini")


@dataclass(frozen=True)
class Quantity:
    name: str
    unit: str = ""


@dataclass(frozen=True)
class Reading:
    sensor: str
    quantity: Quantity
    value: float  # NaN if the reading failed
    error: str = ""

    @property
    def name(self):
        return f"{self.sensor}.{self.quantity.name}"

    @property
    def label(self):
        """Name and unit, as used in the saved files."""
        return f"{self.name} [{self.quantity.unit}]" if self.quantity.unit else self.name


class Sensor(ABC):
    """One device measuring one or more quantities. All methods but the constructor may be slow."""

    def __init__(self, name, settings):
        """name: section in sensors.ini; settings: dictionary of the strings in it.

        Subclasses check their settings here, without accessing the hardware. A KeyError is reported as a
        missing setting and a ValueError as an invalid one.
        """
        self.name = name

    @property
    @abstractmethod
    def quantities(self):
        """Every Quantity of this sensor, always the same ones. A class attribute will do if they are fixed."""

    @abstractmethod
    def read(self):
        """Return one value per quantity, in the same order.

        Raise an exception if the sensor cannot be read. If only some quantities failed, return an exception in
        place of each of their values.
        """

    def open(self):
        """Connect to the hardware. Called before the first reading, and again after a failed one."""

    def close(self):
        """Release the hardware. Called after a failed reading and when disconnecting."""


class SensorSet:
    """Reads all sensors, one after another. A failing sensor affects neither the others nor the recording."""

    def __init__(self, sensors=()):
        self.sensors = list(sensors)
        self._opened = set()

    def read(self):
        """Return one Reading per quantity of every sensor, always in the same order. Never fails."""
        return [reading for sensor in self.sensors for reading in self._read_sensor(sensor)]

    def _read_sensor(self, sensor):
        quantities = sensor.quantities
        try:
            if sensor.name not in self._opened:
                self._opened.add(sensor.name)  # also close it if it only opens partly
                sensor.open()
            values = list(sensor.read())
            if len(values) != len(quantities):
                raise ValueError(f"Expected {len(quantities)} value(s) but received {len(values)}")
            values = [value if isinstance(value, Exception) else float(value) for value in values]
        except Exception as exc:
            self._close_sensor(sensor)
            values = [exc] * len(quantities)
        return [Reading(sensor.name, quantity, math.nan, str(value) or type(value).__name__)
                if isinstance(value, Exception) else Reading(sensor.name, quantity, value)
                for quantity, value in zip(quantities, values)]

    def _close_sensor(self, sensor):
        if sensor.name in self._opened:
            self._opened.remove(sensor.name)
            try:
                sensor.close()
            except Exception as exc:
                print(f"Closing sensor {sensor.name} failed: {exc}")

    def close(self):
        for sensor in self.sensors:
            self._close_sensor(sensor)


def load_sensors(sensor_types, path=CONFIG_PATH):
    """Return the SensorSet described by sensors.ini, empty if there is no such file.

    sensor_types: dictionary of the Sensor subclass for every type name.
    """
    config = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8-sig") as file:
            config.read_file(file)
    except FileNotFoundError:
        return SensorSet()
    except (OSError, UnicodeError, configparser.Error) as exc:
        raise RuntimeError(f"Cannot read {path}: {exc}") from exc
    sensors = []
    for name in config.sections():
        settings = dict(config[name])
        try:
            type_name = settings.pop("type")
            if type_name not in sensor_types:
                raise ValueError(f"unknown type '{type_name}', choose from {', '.join(sensor_types)}")
            sensors.append(sensor_types[type_name](name, settings))
        except KeyError as exc:
            raise RuntimeError(f"Sensor [{name}] in {path}: setting {exc} is missing") from exc
        except ValueError as exc:
            raise RuntimeError(f"Sensor [{name}] in {path}: {exc}") from exc
    return SensorSet(sensors)
