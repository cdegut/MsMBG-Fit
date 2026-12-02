import logging

import dearpygui.dearpygui as dpg

log_string = ""


def log(message: str) -> None:
    global log_string
    log_string += message + "\n"
    dpg.set_value("message_box", log_string)
    print(message)


class _MessageBoxHandler(logging.Handler):
    """Shows the messages of the numerical core (msmbg_core) in the message box."""

    def emit(self, record: logging.LogRecord) -> None:
        log(record.getMessage())


_core_logger = logging.getLogger("msmbg_core")
if not any(isinstance(h, _MessageBoxHandler) for h in _core_logger.handlers):
    _core_logger.addHandler(_MessageBoxHandler())
    _core_logger.setLevel(logging.INFO)
    _core_logger.propagate = False
