"""
Calls from JavaScript into an Engine, inside Pyodide.

The worker script hands over a method name and JavaScript arguments. Results come
back either as a JSON text (settings, peaks, matching: anything without binary
data) or as a Python object that Pyodide converts to typed arrays (curves, files,
tasks). Errors meant for the user (EngineError) come back as their message; any
other exception is a bug and propagates.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Tuple

import numpy as np

from msmbg_core.session_file import to_json
from msmbg_web.engine import EngineError


try:  # only inside Pyodide
    from pyodide.ffi import JsProxy
except ImportError:  # ordinary Python: arguments are already Python values
    JsProxy = None

try:  # the value Pyodide gives for a JavaScript null (undefined is None)
    from pyodide.ffi import jsnull
except ImportError:
    jsnull = None


def _without_jsnull(value: Any) -> Any:
    if jsnull is not None and value is jsnull:
        return None
    if isinstance(value, dict):
        return {k: _without_jsnull(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_jsnull(v) for v in value]
    return value


def to_python(value: Any) -> Any:
    """A JavaScript argument as a Python value: typed arrays become bytes, null is None."""
    if jsnull is not None and value is jsnull:
        return None
    if JsProxy is None or not isinstance(value, JsProxy):
        return value  # numbers, strings and booleans are converted by Pyodide
    if hasattr(value, "to_bytes"):  # ArrayBuffer or typed array
        return value.to_bytes()
    return _without_jsnull(value.to_py())  # object or array


def is_binary(result: Any) -> bool:
    if isinstance(result, (bytes, np.ndarray)):
        return True
    if isinstance(result, list):
        return bool(result) and all(isinstance(v, bytes) for v in result)
    if isinstance(result, dict):
        return bool(result) and all(isinstance(v, np.ndarray) for v in result.values())
    return False


def _known_failure(error: Exception) -> Any:
    """A message for the user when a library refuses the data, None for a bug."""
    # Raised by the smoother (whittaker_eilers); recognised by name, so that the
    # bridge does not import the library
    if type(error).__name__ == "NotMonotonicallyIncreasing":
        return (
            "The m/z values of these data are not strictly increasing (repeated or "
            "unsorted values), so they cannot be smoothed. Sort the file by m/z and "
            "remove the repeated m/z values, then open it again."
        )
    return None


def call(target: Any, method: str, arguments: Any) -> Tuple[str, Any]:
    """
    Call a public method of `target`. Returns ("json", text), ("binary", object)
    or ("error", message).
    """
    if method.startswith("_") or not callable(getattr(target, method, None)):
        raise AttributeError(f"no such engine method: {method}")
    try:
        result = getattr(target, method)(*[to_python(a) for a in arguments])
    except EngineError as error:
        return "error", str(error)
    except Exception as error:
        message = _known_failure(error)
        if message is None:
            raise
        return "error", message
    if is_binary(result):
        return "binary", result
    return "json", json.dumps(to_json(result), allow_nan=False)


class _CallbackHandler(logging.Handler):
    def __init__(self, callback: Callable[[str], None]):
        super().__init__(logging.INFO)
        self.callback = callback

    def emit(self, record: logging.LogRecord) -> None:
        self.callback(record.getMessage())


def forward_log(callback: Callable[[str], None]) -> None:
    """Send the messages of the core (what the desktop shows in its message box) to `callback`."""
    logger = logging.getLogger("msmbg_core")
    logger.setLevel(logging.INFO)
    logger.addHandler(_CallbackHandler(callback))
