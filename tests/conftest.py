"""Always isolate pytest from the user's private library."""

import os
from tempfile import TemporaryDirectory

workspace = TemporaryDirectory()
os.environ["PANTRY_DB"] = workspace.name + "/library.sqlite3"
os.environ["PANTRY_CATALOG"] = workspace.name + "/none.sqlite3"
os.environ["PANTRY_LOCAL"] = workspace.name + "/local"
