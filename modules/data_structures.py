"""
Moved to msmbg_core.data_structures. Kept so that existing imports, and session
files saved by earlier versions (pickles that name this module), keep working.

The desktop application's single Session lives here.
"""

from msmbg_core.data_structures import *  # noqa: F401,F403
from msmbg_core.data_structures import MSData
from msmbg_core.session import Session

session = Session()


def get_session() -> Session:
    return session


def get_global_msdata_ref() -> MSData:
    return session.spectrum
