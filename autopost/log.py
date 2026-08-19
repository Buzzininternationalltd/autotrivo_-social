"""Logging that writes to a rotating file and to any registered GUI sink."""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

_GUI_SINKS = []


class _GuiHandler(logging.Handler):
    def emit(self, record):
        try:
            msg = self.format(record)
        except Exception:
            return
        for sink in list(_GUI_SINKS):
            try:
                sink(msg, record.levelname)
            except Exception:
                pass


def add_gui_sink(fn):
    """Register a callable(message, levelname) that receives every log line."""
    _GUI_SINKS.append(fn)


def remove_gui_sink(fn):
    if fn in _GUI_SINKS:
        _GUI_SINKS.remove(fn)


def setup(log_dir, level=logging.INFO):
    os.makedirs(log_dir, exist_ok=True)
    root = logging.getLogger("autopost")
    root.setLevel(level)
    if root.handlers:
        return root

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)-7s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"
    )

    fh = RotatingFileHandler(
        os.path.join(log_dir, "autopost.log"),
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(sh)

    gh = _GuiHandler()
    gh.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
    root.addHandler(gh)

    return root


def get(name):
    return logging.getLogger("autopost." + name)
