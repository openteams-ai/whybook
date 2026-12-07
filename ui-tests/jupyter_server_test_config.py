"""Server configuration for integration tests.

!! Never use this configuration in production because it
opens the server to the world and provide access to JupyterLab
JavaScript objects through the global window variable.
"""
import json
import os
import sqlite3
from contextlib import closing
from tempfile import mkdtemp

from jupyterlab.galata import configure_jupyter_server

configure_jupyter_server(c)

# The view saves the Drag or Click choice and the layout as settings: keep the
# tests' settings out of the user's own settings directory.
c.LabApp.user_settings_dir = mkdtemp(prefix="galata-settings-")

# The screen "Three ways to use models" would show when the first notebook
# opens, over every test: the defaults of the test server leave it out, as
# Binder's do (binder/overrides.json), and its own tests turn it on in their
# settings.
app_settings = mkdtemp(prefix="galata-app-settings-")
with open(os.path.join(app_settings, "overrides.json"), "w", encoding="utf-8") as overrides:
    json.dump({"whybook:welcome": {"when": "never"}}, overrides)
c.LabApp.app_settings_dir = app_settings

# The connected model and the keys of the providers (whybook/server/keystore.py):
# kept out of the user's own Jupyter data folder.
os.environ["WHYBOOK_DATA_DIR"] = mkdtemp(prefix="galata-whybook-")

# Opening a notebook would ask Claude to label its table tiles: the tests
# answer those requests themselves, and the server refuses any that get past.
c.Whybook.describe_tables = False

# The tests were written for the Claude Code login as the connected model, which
# a server offers only with this flag (development only, under Anthropic's terms).
c.Whybook.claude_code_login = True

# No test may call Claude: each test answers the routes that would. A request
# that gets past a test's route, such as one whose pattern does not match the
# URL, reaches a CLI that does not exist and fails, and no model runs.
c.Whybook.claude_cli_path = "/nonexistent/whybook-tests-never-call-claude"

# A database on a server for the Databases panel, which SQLite through
# SQLAlchemy stands in for: the kernels inherit the variable with its URL.
clinic = os.path.join(mkdtemp(prefix="galata-databases-"), "clinic.sqlite")
with closing(sqlite3.connect(clinic)) as db:
    db.execute("CREATE TABLE visits (patient_id TEXT, crp REAL)")
    db.executemany("INSERT INTO visits VALUES (?, ?)", [("P1", 1.0), ("P2", 2.5)])
    db.commit()
os.environ["WHYBOOK_GALATA_CLINIC_URL"] = f"sqlite:///{clinic}"
c.Whybook.databases = {"clinic": "WHYBOOK_GALATA_CLINIC_URL"}

# Uncomment to set server log level to debug level
# c.ServerApp.log_level = "DEBUG"
