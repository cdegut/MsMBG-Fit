"""
Matching tab: the computation is in msmbg_core.matching; this module copies the
widgets into the session settings and draws the result.
"""

from typing import List

import dearpygui.dearpygui as dpg
import numpy as np

from modules.data_structures import get_global_msdata_ref, get_session
from modules.dpg_style import peak_label_color
from modules.math import bi_gaussian, bi_Lorentzian
from modules.rendercallback import RenderCallback, get_global_render_callback_ref
from modules.var import colors_list
from msmbg_core import matching as core_matching
from msmbg_core.matching import (  # noqa: F401  (re-exported)
    MatchQualityMetrics,
    MatchingResult,
    closed_geometric_mean_shares,
)
from msmbg_core.settings import MAX_MATCHING_SERIES, MatchingSettings


def matching_settings() -> MatchingSettings:
    """Copy the Matching tab widgets into the session settings."""
    settings = get_session().matching
    settings.nb_series = dpg.get_value("nb_peak_series")
    settings.block_width = dpg.get_value("block_width")
    settings.refinement_width = dpg.get_value("refinement_width")
    settings.hide_bad_peaks = bool(dpg.get_value("hide_bad_peaks"))
    for k in range(MAX_MATCHING_SERIES):
        series = settings.series[k]
        series.molecular_weight = dpg.get_value(f"molecular_weight_{k}")
        series.charges = dpg.get_value(f"charges_{k}")
        series.nb_peaks = dpg.get_value(f"nb_peak_show_{k}")
        series.compare = bool(dpg.get_value(f"compare_checkbox_{k}"))
        series.compare_set = int(dpg.get_value(f"compare_set_{k}"))
    return settings


def draw_mz_lines(sender, app_data, user_data: int):
    k = int(user_data)
    matching_settings()
    lines = core_matching.update_series_lines(get_session(), k)
    update_theorical_peak_table(k, [mz for _, mz in lines], [z for z, _ in lines])
    redraw_blocks()


def update_theorical_peak_table(k: int, mz_list: List[float], z_list):
    dpg.delete_item(f"theorical_peak_table_{k}", children_only=True)

    dpg.add_table_column(parent=f"theorical_peak_table_{k}")
    dpg.add_table_column(parent=f"theorical_peak_table_{k}")
    dpg.add_table_column(parent=f"theorical_peak_table_{k}")

    row = len(mz_list) // 3 + (len(mz_list) % 3 > 0)
    for r in range(0, row):
        with dpg.table_row(
            parent=f"theorical_peak_table_{k}", tag=f"theorical_peak_table_{k}_{r}"
        ):
            dpg.bind_item_theme(f"theorical_peak_table_{k}_{r}", "table_row_bg_grey")
            for n in range(0, 3):
                try:
                    dpg.add_text(f"{z_list[r*3+n]}+")
                except IndexError:
                    pass

        with dpg.table_row(parent=f"theorical_peak_table_{k}"):
            for n in range(0, 3):
                try:
                    dpg.add_text(f"{int(mz_list[r*3+n])}")
                except IndexError:
                    pass


def show_texts(texts: dict):
    """Write the texts of a matching result, {(name, series): text}, in the tab."""
    for (name, k), text in texts.items():
        dpg.set_value(f"{name}_{k}", text)


def redraw_blocks():
    """Recompute the matching and draw it."""
    render_callback = get_global_render_callback_ref()
    show_matched_peaks(render_callback, clear=True)
    session = get_session()
    spectrum = session.spectrum
    if len(spectrum.baseline_corrected) == 0:
        return
    try:
        block_height = max(spectrum.baseline_corrected[:, 1]) / 20
    except TypeError:
        return
    settings = matching_settings()
    block_width = settings.block_width

    # Delete previous peaks and annotation
    for alias in dpg.get_aliases():
        if (
            alias.startswith("fitted_peak_matching")
            or alias.startswith("peak_annotation_matching")
            or alias.startswith(f"mz_lines_")
        ):
            dpg.delete_item(alias)

    result = core_matching.compute_matching(session)
    if result is None:
        return

    for block in result.blocks:
        if block.matches:  # the block takes the colour of the last matched series
            block_color = tuple(list(colors_list[block.matches[-1].set]) + [100])
        else:
            block_color = (246, 32, 24, 128)
        dpg.draw_line(
            (block.position, block_height),
            (block.position, -25),
            parent="peak_matching_plot",
            color=block_color,
            thickness=block_width,
            tag=f"fitted_peak_matching_{block.peak}",
        )
        dpg.add_plot_annotation(
            label=f"Peak {block.peak}",
            default_value=(block.position, 0),
            offset=(15, 15),
            color=peak_label_color(block.is_bad),
            clamped=False,
            parent="peak_matching_plot",
            tag=f"peak_annotation_matching_{block.peak}_gray",
        )
        for label in block.labels:
            dpg.add_plot_annotation(
                label=f"{label.series}:{label.charge}+",
                default_value=(label.x, label.y),
                offset=(15, -15 - label.stack * 18),
                color=colors_list[label.series],
                clamped=False,
                parent="peak_matching_plot",
                tag=f"peak_annotation_matching_{label.series}_{label.charge}",
            )

    for line in result.lines:
        k = line.series
        if dpg.does_alias_exist(f"mz_lines_{k}_{line.charge}"):
            dpg.delete_item(f"mz_lines_{k}_{line.charge}")
        dpg.draw_line(
            (line.mz, -50),
            (line.mz, line.height),
            parent="peak_matching_plot",
            tag=f"mz_lines_{k}_{line.charge}",
            color=colors_list[k],
            thickness=1,
        )
        if not dpg.does_alias_exist(f"peak_annotation_matching_{k}_{line.charge}"):
            dpg.add_plot_annotation(
                label=f"{k}:{line.charge}+",
                default_value=(line.mz, 0),
                offset=(-15, -15 - k * 15),
                color=colors_list[k],
                clamped=False,
                parent="peak_matching_plot",
                tag=f"peak_annotation_matching_not_{k}_{line.mz}",
            )

    show_texts(result.texts)


def show_projection(user_data: RenderCallback):
    redraw_blocks()


def refine_matching(sender, app_data, user_data: int):
    k = user_data
    matching_settings()
    new_mw = core_matching.refine_series(get_session(), k)
    dpg.set_value(f"molecular_weight_{k}", new_mw)
    draw_mz_lines(None, None, user_data=k)


def check_integral_ratio():
    matching_settings()
    texts = core_matching.integral_ratio_texts(get_session())
    show_texts({("Integral_ratio", k): text for k, text in texts.items()})


def print_to_terminal():
    spectrum = get_global_msdata_ref()
    print("Matched Peaks:")
    if not spectrum.peaks:
        print("No peaks found.")
        return
    for group, (mw, rows) in core_matching.matched_peaks_report(spectrum).items():
        print(f"Mass group {group}: M: {mw:.2f}")
        print("Peak:\t\tz:\t\tM/Z:\t\tx0:\t\tBase:\t\tIntegral:\t\tIntegralError")
        for r in rows:
            print(
                f"{r.peak}\t\t{r.charge}\t\t{r.mz:.2f}\t\t{r.x0:.2f}\t\t{r.base:.2f}\t\t{r.integral:.2f}\t\t{r.se_integral:.2f}"
            )


def show_matched_peaks(user_data: RenderCallback, clear=False):
    draw = True if not clear else False
    for alias in dpg.get_aliases():
        if alias.startswith("Matched_biG_plot3"):
            dpg.delete_item(alias)
            draw = False
    if draw:
        dpg.set_item_label("show_matched_peaks_button", "Hide matched peaks")
        draw_biG_matched_peaks(user_data)
    else:
        dpg.set_item_label("show_matched_peaks_button", "Show matched peaks")
        return


def draw_biG_matched_peaks(user_data: RenderCallback):
    spectrum = get_global_msdata_ref()

    for alias in dpg.get_aliases():
        if alias.startswith("Matched_biG_"):
            dpg.delete_item(alias)

    for k in user_data.mz_lines.keys():
        if int(k) >= dpg.get_value("nb_peak_series"):
            continue

        shade_color = list(colors_list[k])
        shade_color.append(100)

        with dpg.theme(tag=f"Matched_biG_theme_{k}"):
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_style(
                    dpg.mvPlotStyleVar_LineWeight, 3, category=dpg.mvThemeCat_Plots
                )
                dpg.add_theme_color(
                    dpg.mvPlotCol_Line, colors_list[k], category=dpg.mvThemeCat_Plots
                )
                dpg.add_theme_color(
                    dpg.mvPlotCol_Fill, shade_color, category=dpg.mvThemeCat_Plots
                )

    for peak in spectrum.peaks:
        if not spectrum.peaks[peak].fitted:
            continue
        matched = spectrum.peaks[peak].matched_with
        if matched == []:
            continue

        x0 = spectrum.peaks[peak].x0_refined
        A = spectrum.peaks[peak].A_refined
        sigma_L = spectrum.peaks[peak].sigma_L
        sigma_R = spectrum.peaks[peak].sigma_R
        set = matched[0].set

        x_data = np.linspace(
            x0 - 5 * sigma_L,
            x0 + 5 * sigma_R,
            100,
        )
        if spectrum.peak_model == "lorentzian":
            y_data = bi_Lorentzian(x_data, A, x0, sigma_L, sigma_R)
        else:
            y_data = bi_gaussian(x_data, A, x0, sigma_L, sigma_R)

        dpg.add_shade_series(
            x_data.tolist(),
            y_data.tolist(),
            label=f"Peak {peak} area",
            parent="y_axis_plot3",
            tag=f"Matched_biG_plot3_shade3_{peak}",
            show=True,
        )
        dpg.bind_item_theme(
            f"Matched_biG_plot3_shade3_{peak}", f"Matched_biG_theme_{set}"
        )
        dpg.add_line_series(
            x_data.tolist(),
            y_data.tolist(),
            label=f"Peak {peak} matched",
            parent="y_axis_plot3",
            tag=f"Matched_biG_plot3_{peak}",
            show=True,
        )
        dpg.bind_item_theme(f"Matched_biG_plot3_{peak}", f"Matched_biG_theme_{set}")

        if len(matched) > 1:
            for extra_match in matched[1:]:
                dpg.add_shade_series(
                    x_data.tolist(),
                    y_data.tolist(),
                    label=f"Peak {peak} area",
                    parent="y_axis_plot3",
                    tag=f"Matched_biG_plot3_shade3_{peak}_extra{extra_match.set}",
                    show=True,
                )
                dpg.bind_item_theme(
                    f"Matched_biG_plot3_shade3_{peak}_extra{extra_match.set}",
                    f"Matched_biG_theme_{extra_match.set}",
                )
