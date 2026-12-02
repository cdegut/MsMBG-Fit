import os
import zipfile
from typing import Optional
import dearpygui.dearpygui as dpg
from modules.data_structures import MSData, get_session
from modules.finding_callback import finding_settings, set_smoothing_window
from modules.finding_dpg import data_clipper
from modules.matching import draw_mz_lines, matching_settings
import pandas as pd
from modules.finding import (
    draw_found_peaks,
    update_found_peaks_table,
    update_user_peaks_table,
    redraw_user_peaks,
)
from modules.fitting.MBGfit import fit_settings, update_peak_starting_points
from modules.fitting.dpg_callbacks import draw_fitted_peaks, show_stop_reason
from modules.fitting.fitting_quality import laplace_covariance_analysis
from modules.matching_dpg import peak_series_callback
from modules.utils import log
from msmbg_core.session_file import SessionFileError, read_session, save_session


def initialise_windows(render_callback):
    spectrum: MSData = render_callback.spectrum
    min_value = min(spectrum.original_data[:, 0])
    max_value = max(spectrum.original_data[:, 0])
    default_L = min(spectrum.working_data[:, 0])
    default_R = max(spectrum.working_data[:, 0])
    dpg.configure_item(
        "L_data_clipping",
        default_value=default_L,
        min_value=min_value,
        max_value=max_value,
    )
    dpg.configure_item(
        "R_data_clipping",
        default_value=default_R,
        min_value=min_value,
        max_value=max_value,
    )

    w_x = spectrum.working_data[:, 0].tolist()
    dpg.set_value("original_series", [w_x, spectrum.working_data[:, 1].tolist()])
    set_smoothing_window(spectrum.smoothing_window)

    dpg.set_value(
        "baseline", [spectrum.baseline[:, 0].tolist(), spectrum.baseline[:, 1].tolist()]
    )
    dpg.set_value("baseline_correction_checkbox", spectrum.baseline_toggle)
    dpg.set_value("baseline_window", spectrum.baseline_window)

    if dpg.get_value("show_smoothed_data_checkbox"):
        filtered = spectrum.get_filtered_data(spectrum.smoothing_window)
        dpg.set_value("filtered_series", [w_x, filtered])

    dpg.set_value(
        "corrected_series_plot2",
        [
            spectrum.baseline_corrected[:, 0].tolist(),
            spectrum.baseline_corrected[:, 1].tolist(),
        ],
    )
    dpg.set_value(
        "corrected_series_plot3",
        [
            spectrum.baseline_corrected[:, 0].tolist(),
            spectrum.baseline_corrected[:, 1].tolist(),
        ],
    )

    dpg.set_value("block_width", spectrum.block_width)
    dpg.set_value("nb_peak_series", spectrum.matching_series)
    peak_series_callback(
        sender="nb_peak_series", app_data=None, user_data=render_callback
    )
    for i in range(len(spectrum.matching_data)):
        if spectrum.matching_data[i] != []:
            dpg.configure_item(
                f"molecular_weight_{i}", default_value=spectrum.matching_data[i][0]
            )
            dpg.configure_item(
                f"charges_{i}", default_value=spectrum.matching_data[i][1]
            )
            dpg.configure_item(
                f"nb_peak_show_{i}", default_value=spectrum.matching_data[i][2]
            )
            draw_mz_lines(None, None, user_data=i)
    update_found_peaks_table(render_callback)
    draw_found_peaks(spectrum)
    update_user_peaks_table()
    spectrum.baseline_need_update = True
    dpg.set_value(
        "peak_detection_threshold", spectrum.peak_detection_parameters["threshold"]
    )
    dpg.set_value("peak_detection_width", spectrum.peak_detection_parameters["width"])
    dpg.set_value(
        "peak_detection_distance", spectrum.peak_detection_parameters["distance"]
    )
    dpg.set_value(
        "use_2nd_derivative_checkbox",
        spectrum.peak_detection_parameters["use_2nd_derivative"],
    )
    dpg.set_value("use_lorentzian_checkbox", spectrum.peak_model == "lorentzian")
    redraw_user_peaks(render_callback)
    data_clipper()
    update_peak_starting_points(spectrum)
    # Show the saved fit (peaks and statistics table) in the fitting tab
    show_stop_reason(render_callback.fit_summary)
    laplace_covariance_analysis()
    draw_fitted_peaks()


def file_dialog(render_callback):
    with dpg.file_dialog(
        directory_selector=False,
        show=False,
        user_data=render_callback,
        callback=open_file_callback,
        id="file_dialog_id",
        width=700,
        height=400,
    ):
        dpg.add_file_extension(".csv", color=(110, 79, 46, 255), custom_text="[csv]")
        dpg.add_file_extension(".xlsx", color=(16, 124, 65, 255), custom_text="[xlsx]")
        dpg.add_file_extension(".xls", color=(16, 124, 65, 255), custom_text="[xls]")


def file_dialog_load_saved_data(render_callback):
    with dpg.file_dialog(
        directory_selector=False,
        show=False,
        user_data=render_callback,
        callback=open_pkl_callback,
        id="file_dialog_id_saved_data",
        width=700,
        height=400,
    ):
        dpg.add_file_extension(".msmbg", color=(54, 92, 45, 255), custom_text="[msmbg]")
        dpg.add_file_extension(".pkl", color=(54, 92, 45, 255), custom_text="[pkl]")


def file_dialog_save_data(render_callback):
    with dpg.file_dialog(
        directory_selector=False,
        show=False,
        user_data=render_callback,
        callback=save_pkl_callback,
        id="file_dialog_id_save_data",
        width=700,
        height=400,
    ):
        dpg.add_file_extension(".msmbg", color=(54, 92, 45, 255), custom_text="[msmbg]")
        dpg.add_file_extension(".pkl", color=(54, 92, 45, 255), custom_text="[pkl]")


APP_TITLE = "Multi Bi Gaussian Fit"


def show_dataset_name(path: str, sheet: Optional[str] = None):
    """Window title: application name and the current dataset file."""
    name = os.path.basename(path) + (f" [{sheet}]" if sheet else "")
    dpg.set_viewport_title(f"{APP_TITLE} - {name}")


def open_file_callback(sender, app_data, user_data):
    render_callback = user_data
    spectrum: MSData = user_data.spectrum
    log(f"Path: {app_data['file_path_name']}")
    extension = app_data["file_name"].split(".")[-1]

    if extension == "csv":
        dpg.show_item("file_loading_indicator")
        data = pd.read_csv(app_data["file_path_name"])
        finalise_loading(data, render_callback)
        show_dataset_name(app_data["file_path_name"])

    elif extension == "xlsx" or extension == "xls":
        load_excel(app_data["file_path_name"], render_callback)


def show_saved_settings():
    """Set the widgets that initialise_windows does not set from a loaded session."""
    session = get_session()
    fit, matching = session.fit, session.matching
    dpg.set_value("threshold_x100", session.finding.detection_threshold_x100)
    dpg.set_value("fitting_iterations", fit.max_iterations)
    dpg.set_value("theta_threshold_selector", fit.theta_threshold)
    dpg.set_value("fitting_r2", fit.r2_threshold)
    dpg.set_value("fitting_r2_flat", fit.r2_flat_percent)
    dpg.set_value("use_filtered", fit.use_filtered)
    dpg.set_value("use_gaussian", fit.use_gaussian)
    dpg.set_value("use_reduced", fit.use_reduced)
    dpg.set_value("accept_only_improving", fit.accept_only_improving)
    dpg.set_value("refinement_width", matching.refinement_width)
    dpg.set_value("hide_bad_peaks", matching.hide_bad_peaks)
    for k, series in enumerate(matching.series):
        dpg.set_value(f"compare_checkbox_{k}", series.compare)
        dpg.set_value(f"compare_set_{k}", series.compare_set)


def open_pkl_callback(sender, app_data, user_data):
    """Open a saved session: a .msmbg file, or a .pkl file of an earlier version."""
    render_callback = user_data
    spectrum: MSData = user_data.spectrum
    path = app_data["file_path_name"]
    log(f"Path: {path}")
    try:
        read_session(path, into=get_session())
    except (SessionFileError, OSError) as error:
        log(f"Could not open the session: {error}")
        return
    if len(spectrum.original_data) == 0:
        log("This file contains no spectrum data (empty session saved?)")
        return
    if zipfile.is_zipfile(path):  # a .pkl file holds none of these settings
        show_saved_settings()
    initialise_windows(render_callback)
    show_dataset_name(path)


def save_pkl_callback(sender, app_data, user_data):
    """Save the session as .msmbg, or as a pickle when the name ends in .pkl."""
    render_callback = user_data
    spectrum: MSData = user_data.spectrum
    path = app_data["file_path_name"]
    log(f"Path: {path}")
    if path.lower().endswith(".pkl"):
        spectrum.save_to_file(path)
    else:
        finding_settings()
        fit_settings()
        matching_settings()
        save_session(get_session(), path)
    show_dataset_name(path)


def load_excel(file_path, render_callback):
    spectrum: MSData = render_callback.spectrum
    xls = pd.ExcelFile(file_path)

    if len(xls.sheet_names) == 1:
        data = pd.read_excel(file_path)
        dpg.show_item("file_loading_indicator")
        finalise_loading(data, render_callback)
        show_dataset_name(file_path)
    else:
        sheet_names = xls.sheet_names
        show_sheet_selector(file_path, sheet_names, render_callback)


def show_sheet_selector(file_path, sheet_names, render_callback):
    with dpg.window(
        label="Excel Sheet Selector", tag="sheet_selector_popup", width=300, height=200
    ):
        dpg.add_text("Select a sheet:")
        dpg.add_combo(sheet_names, tag="sheet_selector")
        dpg.add_button(
            label="Load Sheet", callback=lambda: load_sheet(file_path, render_callback)
        )


def load_sheet(file_path, render_callback):
    spectrum: MSData = render_callback.spectrum
    selected_sheet = dpg.get_value("sheet_selector")
    dpg.delete_item("sheet_selector_popup")
    dpg.show_item("file_loading_indicator")
    data = pd.read_excel(file_path, sheet_name=selected_sheet)
    finalise_loading(data, render_callback)
    show_dataset_name(file_path, selected_sheet)


def finalise_loading(df: pd.DataFrame, render_callback):
    spectrum: MSData = render_callback.spectrum
    spectrum.initialise_dataframe(df)
    initialise_windows(render_callback)
    dpg.hide_item("file_loading_indicator")
