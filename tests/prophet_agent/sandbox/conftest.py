"""The sandbox helpers import one another by bare name, as they do inside a run, where they sit in lib/. Their folder goes on the
path here so a test file passes on its own as well as after another file that happened to add it."""
import sys
from pathlib import Path

from prophet_agent.sandbox import runner

HELPERS = str(Path(runner.__file__).parent)
if HELPERS not in sys.path:
    sys.path.append(HELPERS)
