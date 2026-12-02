"""
Facade between the browser and the core.

`Engine` holds one session and exposes the workflow as plain calls: arguments and
results are JSON-compatible values, bytes and NumPy arrays. It imports nothing from
the browser, so it runs, and is tested, in ordinary Python. The JavaScript side
(web/src/engine) converts arrays to typed arrays and bytes to ArrayBuffers.

`msmbg_web.pool` is what a pool worker needs to run refits. It does not need
pandas.
"""

from msmbg_web.engine import Engine, EngineError  # noqa: F401
