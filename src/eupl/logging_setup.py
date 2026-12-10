"""One logging set-up for every script: console plus a rotating file in logs/."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(log_dir: Path, name: str, level: int = logging.INFO) -> logging.Logger:
    """Send log records to the console and to ``<log_dir>/<name>.log``.

    Parameters
    ----------
    log_dir : Path
        Folder for log files; created if missing.
    name : str
        Script name; used for the file name and the logger name.
    level : int
        Minimum level to record.

    Returns
    -------
    logging.Logger
        Logger for the calling script.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)
    # Remove handlers from an earlier call, so running twice in one process
    # (e.g. in tests or a notebook) does not print every line twice.
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()

    fmt = logging.Formatter(FORMAT)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    # RotatingFileHandler starts a new file at 5 MB and keeps 3 old ones,
    # so logs/ never grows without limit.
    file = RotatingFileHandler(
        log_dir / f"{name}.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    file.setFormatter(fmt)
    root.addHandler(console)
    root.addHandler(file)

    # entsoe-py and urllib3 log every HTTP request at INFO; keep only their warnings.
    for noisy in ("entsoe", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return logging.getLogger(name)
