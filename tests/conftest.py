"""Always isolate pytest from the user's private library."""

import os
from tempfile import TemporaryDirectory

workspace = TemporaryDirectory()
os.environ["PANTRY_DB"] = workspace.name + "/library.sqlite3"
