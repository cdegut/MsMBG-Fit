import time
import dearpygui.dearpygui as dpg
from modules import rendercallback
from modules.data_structures import MSData, get_global_msdata_ref, peak_params
from typing import Tuple
from scipy.signal import find_peaks
import numpy as np
from modules.utils import log
from modules.rendercallback import RenderCallback, get_global_render_callback_ref
from modules.finding_callback import finding_settings
from msmbg_core import finding as core_finding


peak_width_color = (99, 143, 169, 64)


def add_peak():
    spectrum = get_global_msdata_ref()
    settings = finding_settings()
    # New peaks appear at the centre of the view
    limits = dpg.get_axis_limits("x_axis_plot1")
    position = (limits[0] + limits[1]) / 2
    new_peak_index = core_finding.add_user_peak(spectrum, settings, position)
    max_y = spectrum.peaks[new_peak_index].A_init
    width = spectrum.peaks[new_peak_index].width

    dpg.add_drag_line(
        label=f"{new_peak_index}",
        tag=f"drag_line_{new_peak_index}",
        parent="data_plot",
        color=[255, 0, 255, 255],
        default_value=position,
        callback=drag_peak_callback,
        user_data=(spectrum, new_peak_index),
    )
    update_user_peaks_table()
    dpg.draw_line(
        (position, 0),
        (position, max_y),
        parent="data_plot",
        tag=f"peak_width_{new_peak_index}",
        color=peak_width_color,
        thickness=width,
    )


def redraw_user_peaks(render_callback: RenderCallback):
    spectrum = render_callback.spectrum
    for alias in dpg.get_aliases():
        if alias.startswith(f"peak_width_") or alias.startswith(f"drag_line_"):
            dpg.delete_item(alias)

    for peak in spectrum.peaks:
        if spectrum.peaks[peak].user_added:
            x0 = spectrum.peaks[peak].x0_init
            center_slice = spectrum.working_data[:, 1][
                (spectrum.working_data[:, 0] > x0 - 0.5)
                & (spectrum.working_data[:, 0] < x0 + 0.5)
            ]
            max_y = max(center_slice) if len(center_slice) > 0 else 0
            width = spectrum.peaks[peak].width

            dpg.add_drag_line(
                label=f"{peak}",
                tag=f"drag_line_{peak}",
                parent="data_plot",
                color=[255, 0, 255, 255],
                default_value=x0,
                callback=drag_peak_callback,
                user_data=(spectrum, peak),
            )
            update_user_peaks_table()
            dpg.draw_line(
                (x0, 0),
                (x0, max_y),
                parent="data_plot",
                tag=f"peak_width_{peak}",
                color=peak_width_color,
                thickness=width,
            )


drag_peak_last_call = (
    time.time()
)  # there is perf issue and crash with this callback if too many calls


def drag_peak_callback(sender, app_data, user_data: Tuple[MSData, int]):
    global drag_peak_last_call
    if time.time() - drag_peak_last_call < 0.1:
        return
    drag_peak_last_call = time.time()

    spectrum = get_global_msdata_ref()
    peak = user_data[1]
    x0_init = dpg.get_value(sender)

    line_height = core_finding.move_peak(spectrum, finding_settings(), peak, x0_init)
    width = spectrum.peaks[peak].width

    dpg.delete_item(f"peak_width_{peak}")
    dpg.draw_line(
        (x0_init, 0),
        (x0_init, line_height),
        parent="data_plot",
        tag=f"peak_width_{peak}",
        color=peak_width_color,
        thickness=width,
    )
    update_user_peaks_table()


def get_peak_A_init(spectrum: MSData, x0_init, baseline=True):
    return core_finding.peak_height(
        spectrum, x0_init, finding_settings().smoothing_window, baseline=baseline
    )


def update_user_peaks_table():
    spectrum = get_global_msdata_ref()
    dpg.delete_item("user_peak_table", children_only=True)

    dpg.add_table_column(label="Peak", parent="user_peak_table", width=100)
    dpg.add_table_column(label="x0", parent="user_peak_table")
    dpg.add_table_column(label="Width", parent="user_peak_table")
    dpg.add_table_column(label="Del", parent="user_peak_table")

    for peaks in spectrum.peaks:
        if spectrum.peaks[peaks].user_added:
            with dpg.table_row(parent="user_peak_table"):
                dpg.add_text(f"{peaks}")
                dpg.add_text(f"{spectrum.peaks[peaks].x0_init:.1f}")
                # dpg.add_text(f"{spectrum.peaks[peaks].width:.2f}")
                dpg.add_input_int(
                    label="",
                    default_value=int(spectrum.peaks[peaks].width),
                    width=80,
                    tag=f"width_{peaks}",
                    callback=update_peak_width_callback,
                    user_data=(spectrum, peaks),
                )
                dpg.add_button(
                    label="Del",
                    callback=delete_user_peak_callback,
                    user_data=(spectrum, peaks),
                )


def update_peak_width_callback(sender, app_data, user_data: Tuple[RenderCallback, int]):
    spectrum = get_global_msdata_ref()
    peak = user_data[1]
    core_finding.set_peak_width(spectrum, peak, app_data)

    if spectrum.peaks[peak].user_added:
        name = f"peak_width_{peak}"
    else:
        name = f"found_peak_line_{peak}_width"

    dpg.delete_item(name)

    x0_init = spectrum.peaks[peak].x0_init
    y = spectrum.peaks[peak].A_init
    dpg.draw_line(
        (x0_init, 0),
        (x0_init, y),
        parent="data_plot",
        tag=name,
        color=(99, 143, 169, 64),
        thickness=app_data,
    )
    update_user_peaks_table()


def delete_user_peak_callback(sender, app_data, user_data: Tuple[MSData, int]):
    spectrum = get_global_msdata_ref()
    peak = user_data[1]
    core_finding.delete_peak(spectrum, peak)
    update_user_peaks_table()
    dpg.delete_item(f"drag_line_{peak}")
    dpg.delete_item(f"peak_width_{peak}")


def peaks_finder_callback(sender, app_data, user_data: RenderCallback):
    spectrum = get_global_msdata_ref()
    peaks_centers = core_finding.detect_peaks(spectrum, finding_settings())
    log(f"Detected {len(peaks_centers)} peaks at x = {peaks_centers}")
    draw_found_peaks(spectrum)
    update_found_peaks_table(user_data)


def peaks_clear_callback(sender, app_data, user_data: RenderCallback):
    spectrum = get_global_msdata_ref()
    core_finding.clear_detected_peaks(spectrum)
    update_found_peaks_table(user_data=get_global_render_callback_ref())
    draw_found_peaks(spectrum)


def update_found_peaks_table(user_data: RenderCallback):
    spectrum = get_global_msdata_ref()
    dpg.delete_item("found_peak_table", children_only=True)

    dpg.add_table_column(label="#", parent="found_peak_table")
    dpg.add_table_column(label="x0", parent="found_peak_table")
    dpg.add_table_column(label="Width", parent="found_peak_table")
    dpg.add_table_column(label="Use", parent="found_peak_table")

    for peaks in spectrum.peaks:
        if spectrum.peaks[peaks].user_added:
            continue
        with dpg.table_row(parent="found_peak_table"):
            dpg.add_text(f"{peaks}")
            dpg.add_text(f"{spectrum.peaks[peaks].x0_init:.1f}")
            # dpg.add_text(f"{spectrum.peaks[peaks].width:.2f}")
            dpg.add_input_int(
                label="",
                default_value=int(spectrum.peaks[peaks].width),
                tag=f"width_{peaks}",
                callback=update_peak_width_callback,
                user_data=(user_data, peaks),
            )
            checked = not spectrum.peaks[peaks].do_not_fit
            dpg.add_checkbox(
                label="",
                default_value=checked,
                callback=tick_peak_callback,
                user_data=(user_data, peaks),
            )


def tick_peak_callback(sender, app_data, user_data: Tuple[RenderCallback, int]):
    spectrum = get_global_msdata_ref()
    peak = user_data[1]
    core_finding.toggle_peak_use(spectrum, peak)
    draw_found_peaks(spectrum)


def draw_found_peaks(spectrum: MSData):
    for alias in dpg.get_aliases():
        if alias.startswith(f"found_peak_line") or alias.startswith(
            f"found_peak_annotation"
        ):
            dpg.delete_item(alias)

    for peak in spectrum.peaks:
        if spectrum.peaks[peak].user_added:
            continue
        x0 = spectrum.peaks[peak].x0_init
        if spectrum.peaks[peak].do_not_fit:
            color = (64, 64, 90)
        else:
            color = (264, 24, 24)
        center_slice = spectrum.working_data[:, 1][
            (spectrum.working_data[:, 0] > x0 - 0.5)
            & (spectrum.working_data[:, 0] < x0 + 0.5)
        ]
        max_y = max(center_slice) if len(center_slice) > 0 else 0

        width = int(spectrum.peaks[peak].width)

        line_thickness = int(1.5 if width > 4 else width / 8)
        dpg.draw_line(
            (x0, 0),
            (x0, max_y),
            parent="data_plot",
            tag=f"found_peak_line_{peak}",
            color=color,
            thickness=line_thickness,
        )
        dpg.draw_line(
            (x0, 0),
            (x0, max_y),
            parent="data_plot",
            tag=f"found_peak_line_{peak}_width",
            color=peak_width_color,
            thickness=width,
        )
        dpg.add_plot_annotation(
            label=f"{peak}",
            default_value=(x0, max_y),
            parent="data_plot",
            tag=f"found_peak_annotation_{peak}",
            color=color,
        )
