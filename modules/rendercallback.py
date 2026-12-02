from typing import List
from modules.data_structures import MSData, get_session
from msmbg_core.session import Session
import time as time
import dearpygui.dearpygui as dpg
import importlib

from modules.finding_callback import finding_settings
from msmbg_core import finding as core_finding


class RenderCallback:
    """
    Desktop-side handle on the Session, plus the state that only the DearPyGUI
    application needs (render-loop debounce, stop request).
    """

    def __init__(self, session: Session):
        self.session = session
        self.last_baseline_corrected = time.time()
        self.baseline_correct_requested = False
        self.stop_fitting = False
        self.wd_len: List = []
        self.iterations_done: int = 0
        self.finishing_delta_theta: float = 0.0

    @property
    def spectrum(self) -> MSData:
        return self.session.spectrum

    @property
    def working_peak_list(self):
        return self.session.working_peak_list

    @working_peak_list.setter
    def working_peak_list(self, value):
        self.session.working_peak_list = value

    @property
    def mz_lines(self):
        return self.session.mz_lines

    @mz_lines.setter
    def mz_lines(self, value):
        self.session.mz_lines = value

    @property
    def fit_summary(self):
        """FitSummary of the last MBG fit, stored in the spectrum so it is saved with it."""
        return self.spectrum.fit_summary

    @fit_summary.setter
    def fit_summary(self, value):
        self.spectrum.fit_summary = value

    def execute(self):
        now = time.time()
        if self.spectrum.baseline_need_update == True:

            self.wd_len.append(len(self.spectrum.working_data))
            if len(self.wd_len) > 20:
                self.wd_len.pop(0)
                dpg.set_value(
                    "baseline",
                    [
                        self.spectrum.working_data[:, 0].tolist(),
                        [0] * len(self.spectrum.working_data[:, 0].tolist()),
                    ],
                )

            if all(x == self.wd_len[0] for x in self.wd_len):
                self.correct_baseline()
                finding_dpg = importlib.import_module("modules.finding_dpg")
                finding_dpg.move_threshold_callback()
                self.display_2nd_derivative()
                self.last_baseline_corrected = time.time()
                self.baseline_correct_requested = False
                self.spectrum.baseline_need_update = False

    def request_baseline_correction(self):
        self.baseline_correct_requested = True

    def correct_baseline(self):

        core_finding.correct_baseline(self.spectrum, finding_settings())

        dpg.set_value(
            "baseline",
            [
                self.spectrum.baseline[:, 0].tolist(),
                self.spectrum.baseline[:, 1].tolist(),
            ],
        )
        dpg.set_value(
            "corrected_series_plot2",
            [
                self.spectrum.baseline_corrected[:, 0].tolist(),
                self.spectrum.baseline_corrected[:, 1].tolist(),
            ],
        )
        dpg.set_value(
            "corrected_series_plot3",
            [
                self.spectrum.baseline_corrected[:, 0].tolist(),
                self.spectrum.baseline_corrected[:, 1].tolist(),
            ],
        )
        dpg.fit_axis_data("y_axis_plot2")

    def display_2nd_derivative(self):
        if not dpg.get_value("show_smoothed_data_checkbox"):
            return
        derivative2nd = core_finding.second_derivative(self.spectrum, finding_settings())
        if derivative2nd is None:
            print("2nd derivative unavailable.")
            return
        dpg.set_value(
            "derivative2nd", [self.spectrum.working_data[:, 0].tolist(), derivative2nd]
        )


render_callback_global_ref = RenderCallback(get_session())


def get_global_render_callback_ref() -> RenderCallback:
    return render_callback_global_ref
