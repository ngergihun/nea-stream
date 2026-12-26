"""Connection settings of this computer, kept in config.ini, which must stay out of the repository."""

import configparser
import os


CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.ini")
SECTION = "microscope"
SETTINGS = ("sdk_python", "host", "fingerprint", "dll_directory")  # in the order of Instrument.connect()


def load_settings(path=CONFIG_PATH):
    """Return the saved settings as a dictionary, empty if there is no file yet."""
    config = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8-sig") as file:
            config.read_file(file)
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, configparser.Error) as exc:
        raise RuntimeError(f"Cannot read {path}: {exc}") from exc
    if not config.has_section(SECTION):
        return {}
    return {name: config[SECTION][name].strip() for name in SETTINGS if name in config[SECTION]}


def save_settings(settings, path=CONFIG_PATH):
    config = configparser.ConfigParser(interpolation=None)
    config[SECTION] = settings
    with open(path, "w", encoding="utf-8") as file:
        config.write(file)
