import logging
import os
import sys
from pathlib import Path
from typing import NoReturn


def panic(message: str) -> NoReturn:
    """Log an unrecoverable error and terminate the entire host process."""
    try:
        logging.critical("OMEGA STOPPING: %s", message)
        logging.shutdown()
    finally:
        os._exit(1)


def ensureProjectRootOnPythonPath() -> None:
    """Make Omega's package imports independent of PeTTa import side effects."""
    project_root = str(Path(__file__).resolve().parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)


def listNew():
    return []

def listAppend(list, item):
    list.append(item)
    return list

def listSlice(list, start, stop=None):
    return list[start:stop]

def no_value(var):
    # True returned if the variable meets an unassigned condition.
    return var is None or var == "" or var == "none"
