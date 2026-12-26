"""Record raw analog data and live demodulated signals of a neaSNOM.

    python neasnom_app.py          connect to the microscope (Windows, neaSCAN installed)
    python neasnom_app.py --demo   try the app with simulated data
"""

import argparse
import sys

from app_ui import run_app
from instrument import Instrument, SimulatedInstrument
from live_page import LivePage
from raw_page import RawPage


def main(name="neasnom_app", title="neaSNOM data logger", page_classes=(RawPage, LivePage), description=__doc__):
    """Run the app with the given pages and return its exit code."""
    parser = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--demo", action="store_true", help="use simulated data instead of the microscope")
    if parser.parse_args().demo:
        return run_app(name, title + " - SIMULATED DATA", SimulatedInstrument(), page_classes,
                       "Demo mode: signals are simulated, not measured.")
    return run_app(name, title, Instrument(), page_classes)


if __name__ == "__main__":
    sys.exit(main())
