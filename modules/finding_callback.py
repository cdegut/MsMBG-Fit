import math
import dearpygui.dearpygui as dpg

from modules.data_structures import get_session
from msmbg_core.settings import FindingSettings


def get_smoothing_window():
    return 10 ** dpg.get_value("smoothing_window")


def set_smoothing_window(value):
    dpg.set_value("smoothing_window", math.log10(value))


def finding_settings() -> FindingSettings:
    """Copy the widgets of the Peak Finding tab into the session settings."""
    settings = get_session().finding
    settings.clip_left = dpg.get_value("L_data_clipping")
    settings.clip_right = dpg.get_value("R_data_clipping")
    settings.smoothing_window = get_smoothing_window()
    settings.baseline_correction = dpg.get_value("baseline_correction_checkbox")
    settings.baseline_window = dpg.get_value("baseline_window")
    settings.detection_threshold = dpg.get_value("peak_detection_threshold")
    settings.detection_threshold_x100 = dpg.get_value("threshold_x100")
    settings.detection_width = dpg.get_value("peak_detection_width")
    settings.detection_distance = dpg.get_value("peak_detection_distance")
    settings.use_2nd_derivative = dpg.get_value("use_2nd_derivative_checkbox")
    return settings
