"""Game log (1.2.0): writes saves/log.txt next to the save files.

The file is recreated on every launch; the previous log is kept as log.old.txt.
Logging never crashes the game: on any I/O error the log just goes silent.
Usage:  from . import gamelog;  gamelog.log("text", "INFO")
(Log lines are in English on purpose: they are for developers and bug reports, not shown in the UI.)
"""
import sys
import threading
import time
import traceback
from pathlib import Path

from .settings import SAVE_DIR, VERSION

LOG_NAME = "log.txt"
MAX_LINES_PER_SECOND = 200      # защита от «залипшего» события, которое заспамило бы файл

_lock = threading.Lock()
_file = None
_path = None
_t0 = time.time()
_window = [0.0, 0]              # начало окна, число строк в нём
_dropped = 0


def path():
    return _path


def start(save_dir=None, version=VERSION):
    """Открыть журнал. Можно вызывать повторно (старый файл закрывается)."""
    global _file, _path, _t0, _dropped
    close()
    folder = Path(save_dir) if save_dir else SAVE_DIR
    _t0, _dropped = time.time(), 0
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _path = folder / LOG_NAME
        if _path.exists():
            try:
                _path.replace(folder / "log.old.txt")
            except OSError:
                pass
        _file = open(_path, "w", encoding="utf-8", buffering=1)
    except OSError:
        _file = None
        return None
    log(f"=== THE SHINE {version} — game log ===")
    log(f"python {sys.version.split()[0]}, platform {sys.platform}")
    return _path


def close():
    global _file
    with _lock:
        if _file is not None:
            try:
                _file.write(f"[{time.time() - _t0:9.2f}] INFO  log closed\n")
                _file.close()
            except OSError:
                pass
        _file = None


def log(text, level="INFO"):
    """Записать строку: [секунды от запуска] УРОВЕНЬ текст."""
    global _dropped
    if _file is None:
        return
    now = time.time()
    with _lock:
        if now - _window[0] >= 1.0:
            if _dropped:
                _write(now, "WARN ", f"dropped lines (spam guard): {_dropped}")
            _window[0], _window[1], _dropped = now, 0, 0
        _window[1] += 1
        if _window[1] > MAX_LINES_PER_SECOND:
            _dropped += 1
            return
        _write(now, level.upper().ljust(5), text)


def _write(now, level, text):
    try:
        _file.write(f"[{now - _t0:9.2f}] {level} {text}\n")
    except (OSError, ValueError):
        pass


def error(text, exc=None):
    """Ошибка; с исключением — вместе с трассировкой."""
    log(text, "ERROR")
    if exc is not None:
        for line in traceback.format_exception(type(exc), exc, exc.__traceback__):
            for part in line.rstrip().splitlines():
                log("    " + part, "ERROR")


def install_excepthook():
    """Необработанные исключения тоже попадают в журнал."""
    previous = sys.excepthook

    def hook(exc_type, exc, tb):
        error("unhandled exception", exc)
        previous(exc_type, exc, tb)

    sys.excepthook = hook
