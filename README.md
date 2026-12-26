# neaSNOM data logger

Desktop app for recording data from a neaSNOM microscope:

- **Raw signal and FFT**: records the raw analog inputs once, continuously or at a fixed period, and shows the
  signal, its FFT and the strongest peaks. Additional sensors, such as a temperature controller, are read with
  every recording.
- **Live signals**: plots the demodulated signals (amplitudes, phases and positions) in real time and records them
  to a text file.

Only one of the two can use the microscope at a time.

## Installation

You need Python 3.10 or later. Connecting to a microscope also requires Windows with neaSCAN installed. The demo
mode runs on any system.

```
pip install -r requirements.txt
```

To connect to a microscope, also install `nea_tools`. It is not on PyPI, so install it from its wheel file:

```
pip install path/to/nea_tools-0.6.2-py3-none-any.whl
```

## Starting the app

```
python neasnom_app.py          # connect to the microscope
python neasnom_app.py --demo   # simulated data, no hardware needed
```

## Connecting

Enter these in the **Connection** panel and click **Connect**:

| Field | Value |
|---|---|
| Database host | Name or address of the microscope server (required) |
| Controller fingerprint | UUID of the microscope controller (required) |
| SDK Python folder | Folder with `neaspec.py`. Only used if the DLL folder is given as well |
| SDK DLL folder | Folder with `Nea.Client.PythonSDK.dll`. Leave empty to find the local neaSCAN installation |

After the first successful connection, the app saves them to `config.ini` and fills them in at the next start. You
can also copy `config.example.ini` to `config.ini` and fill it in by hand.

`config.ini` is ignored by git. Do not commit it, and do not enter real values in `config.example.ini`.

## Recording

### Raw signal and FFT

- **Acquire** records once, **Start live** records repeatedly without saving, and **Save...** saves the last
  recording as `.npz` or `.csv`.
- **Start repeat** records and saves automatically at the period set under *Repeated measurements*. With *Save peaks
  only*, one table of FFT peaks is saved instead of the raw data. *Lock freq.* follows the frequencies of the
  current peaks instead of searching for new ones.
- Drag the horizontal line in the FFT plot to set the threshold for peaks.

Keep in mind:

- **The sample rate is not read from the microscope.** Set *Assumed rate* to the actual rate of the hardware.
  Otherwise all times and frequencies are wrong.
- **Long recordings can be incomplete**, because the microscope limits the size of the analog dump. The status bar
  shows a warning if samples are missing.
- **Peak areas depend on the duration and include noise.** Use peak heights to compare recordings of different
  durations.
- **At most 20 peaks are listed, more than 1 kHz apart.** Of peaks closer together, only the strongest is listed.

### Live signals

Choose in the **Channels** panel which signals to plot and to save, click **Start live**, then **Record**. *Save
interval* skips the points in between without averaging them.

All selected amplitudes share one plot, all phases another, and the X, Y, Z and M positions a third. The amplitude
and phase of a signal have the same color. Click the line of a signal in the legend to hide or show its curve.

## Saved files

Existing files are never overwritten by automatic recordings.

| Recording | File name | Content |
|---|---|---|
| Repeated, raw data | `<UTC time>_<name>_<number>.npz` | Same as a raw `.npz` file, see below |
| Repeated, peaks only | `<UTC time>_<name>.csv` | One row per recording: peaks, capture time, settings and sensors |
| Live signals | `<local time>_<name>.txt` | Tab-separated: time in s, then one column per channel |

Raw `.npz` files contain `samples`, `channel`, `sample_rate_hz`, `requested_duration_s`, `captured_at_utc` and one
entry per sensor quantity:

```python
import numpy as np

with np.load("recording.npz") as data:
    samples = data["samples"]
    times = np.arange(len(samples)) / data["sample_rate_hz"]
    temperature = data["lakeshore.temperature_B [K]"]
```

Raw `.csv` files hold the same information in lines starting with `#`, followed by the samples.

Sensor values are named `<section>.<quantity> [unit]`, where the section is the one in `sensors.ini`. Failed readings
are NaN in `.npz` files and empty in `.csv` files.

## Sensors

Sensors are read once after every raw recording, but not with live signals. Each one has a section in `sensors.ini`:

```ini
[lakeshore]
type = lakeshore325
port = COM1
baudrate = 9600
bytesize = 7
parity = O
stopbits = 1
timeout = 2
channels = A, B
```

Changes apply the next time you connect. If you have no sensors, remove all sections. A sensor that cannot be read
does not stop the recording.

### Adding a new kind of sensor

1. Write a subclass of `Sensor` in `sensor_types.py`:

   ```python
   class PressureGauge(Sensor):
       quantities = (Quantity("pressure", "mbar"),)

       def __init__(self, name, settings):
           super().__init__(name, settings)
           self.port = settings["port"]  # from sensors.ini

       def read(self):
           return [query_gauge(self.port)]  # one value per quantity; raise an exception on failure
   ```

   Override `open()` and `close()` as well if the connection should stay open between readings.
2. Add it to `SENSOR_TYPES` at the end of the file, for example `"pressure_gauge": PressureGauge`.
3. Add a section with `type = pressure_gauge` and its settings to `sensors.ini`.

## Development

Run the tests, which need neither a microscope nor `nea_tools`:

```
python -m unittest
```

| File | Content |
|---|---|
| `neasnom_app.py` | Start of the app |
| `app_ui.py`, `vs_theme.py` | Main window, shared widgets and themes |
| `raw_page.py`, `live_page.py` | The two pages |
| `instrument.py` | The microscope connection shared by both pages, and its simulation |
| `acquisition.py` | Raw data recording, FFT, peaks and file export |
| `live_stream.py` | Live signals: streaming, history and recording |
| `sensors.py`, `sensor_types.py` | Generic sensor classes, and the supported hardware |
| `config_file.py` | Reading and writing `config.ini` |

## License

MIT, see [LICENSE](LICENSE).
