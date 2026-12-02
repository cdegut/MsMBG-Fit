"""
Desktop side of the fit quality and error analysis: the numerical code is in
msmbg_core.fitting.quality and msmbg_core.fitting.error_analysis; this module runs
the refits on a process pool and shows their progress in the Fitting tab.
"""

import multiprocessing
import os
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from typing import Literal, Optional

import dearpygui.dearpygui as dpg
import numpy as np

from modules.data_structures import get_global_msdata_ref
from modules.rendercallback import RenderCallback
from modules.utils import log
from msmbg_core.fitting import quality as core_quality
from msmbg_core.fitting.error_analysis import (  # noqa: F401  (re-exported)
    PerturbationFitErrorMetrics,
    RefitAnalysis,
    RefitContext,
    RefitTask,
    pack_parameters,
    quick_fit_model,
    run_task,
)
from msmbg_core.fitting.quality import (  # noqa: F401  (re-exported)
    BOOTSTRAP_CONVERGENCE_WINDOW,
    CONVERGENCE_WINDOW,
    R2_EXTRA_FRACTION,
    R2_FLAT_WINDOW,
    RESTART_R2_EXTRA_FRACTION,
    ConvergenceMonitor,
    FitQualityMetrics,
    FitQualityMetricsReduced,
    R2FlatnessMonitor,
    calculate_fit_quality_metrics,
    parameter_sd,
    parameter_state,
)


def laplace_covariance_analysis(step=1e-4, rcond=1e-10) -> dict[int, dict]:
    """Laplace analysis of the session's spectrum (see msmbg_core.fitting.quality)."""
    return core_quality.laplace_covariance_analysis(get_global_msdata_ref(), step, rcond)


# Set in the worker processes: what the refits share, and the event that lets
# running refits stop as soon as the user asks
_worker_context: Optional[RefitContext] = None
_worker_stop_event = None


def _init_worker(context: RefitContext, stop_event):
    global _worker_context, _worker_stop_event
    _worker_context = context
    _worker_stop_event = stop_event
    try:  # one BLAS thread per worker: the refits already run in parallel
        from threadpoolctl import threadpool_limits

        threadpool_limits(1)
    except ImportError:
        pass


def _execute_task(task: RefitTask):
    """Run one refit in a worker process."""
    return run_task(task, _worker_context, _worker_stop_event.is_set)


def default_workers() -> int:
    return os.cpu_count() or 2


def _stop_requested(render_callback) -> bool:
    if render_callback:
        render_callback.execute()
    return bool(dpg.get_value("stop_fitting_button"))


def advanced_statistical_analysis(
    analysis: RefitAnalysis,
    render_callback: RenderCallback,
    workers: Optional[int] = None,
) -> dict | Literal[False]:
    """
    Run the refits of `analysis` on a process pool, `workers` at a time, showing
    progress in the Fitting tab. Returns the standard errors per peak, or False
    when the user stopped the analysis.
    """
    spectrum = analysis.spectrum
    macro_iteration = analysis.n_refits
    cpu_count = workers or default_workers()
    BATCH_SIZE = min(cpu_count * 2, 50)  # tasks are created one batch at a time
    started = time.time()

    # Refits run cpu_count at a time: the analysis takes `rounds_total` rounds of
    # about one refit duration each (measured on the first round of each batch)
    rounds_total = sum(
        -(-min(BATCH_SIZE, macro_iteration - b * BATCH_SIZE) // cpu_count)
        for b in range((macro_iteration + BATCH_SIZE - 1) // BATCH_SIZE)
    )
    first_round_durations: list[float] = []

    def show_progress(unfinished_in_batch: int):
        elapsed = time.time() - started
        running = min(unfinished_in_batch, cpu_count)
        text = (
            f"{analysis.label}: {analysis.count}/{macro_iteration} done, {running} running, "
            f"{int(elapsed // 60)} min {int(elapsed % 60):02d} s"
        )
        if first_round_durations:
            total = rounds_total * float(np.median(first_round_durations))
            remaining = max(total - elapsed, 0.0)
            text += f", about {int(remaining // 60)} min {int(remaining % 60):02d} s left"
        dpg.set_value("Fitting_indicator_sub_text", text)

    num_batches = (macro_iteration + BATCH_SIZE - 1) // BATCH_SIZE
    avg_iterations = None
    iterations_seen = 0

    stop_event = multiprocessing.Event()
    with ProcessPoolExecutor(
        max_workers=cpu_count,
        initializer=_init_worker,
        initargs=(analysis.context, stop_event),
    ) as executor:
        for batch_idx in range(num_batches):
            start_idx = batch_idx * BATCH_SIZE
            end_idx = min(start_idx + BATCH_SIZE, macro_iteration)

            batch_iterations = analysis.iterations[iterations_seen:]
            iterations_seen = len(analysis.iterations)
            if batch_iterations != []:
                avg_iterations = int(np.mean(batch_iterations))

            if render_callback:
                dpg.set_value(
                    "Fitting_indicator_sub_text",
                    (
                        f"Running {start_idx} to {end_idx}"
                        + f" average iterations last batch: {avg_iterations}"
                        if avg_iterations
                        else ""
                    ),
                )

                # An example of the data the bootstrap refits work on
                noise = analysis.preview_noise()
                if noise is not None:
                    if dpg.does_alias_exist("noise"):
                        dpg.delete_item("noise")
                    dpg.add_line_series(
                        spectrum.working_data[:, 0].tolist(),
                        noise.tolist(),
                        parent="y_axis_plot2",
                        tag="noise",
                    )

            task_pool = analysis.make_tasks(start_idx, end_idx)
            batch_started = time.time()
            finished_in_batch = 0
            futures = {
                executor.submit(_execute_task, task): index
                for index, task in enumerate(task_pool)
            }

            def finished_futures():
                # Poll so that Stop is noticed even while long refits are running,
                # and show progress: a refit can take minutes before it finishes
                pending = set(futures)
                last_progress = 0.0
                while pending:
                    done, pending = wait(pending, timeout=0.25, return_when=FIRST_COMPLETED)
                    if _stop_requested(render_callback):
                        return
                    if render_callback and time.time() - last_progress > 1.0:
                        last_progress = time.time()
                        show_progress(len(pending) + len(done))
                    # Refits that finished together are read in the order they were
                    # submitted, so that the result does not depend on set ordering
                    yield from sorted(done, key=futures.get)

            for future in finished_futures():
                analysis.add_result(future.result())
                finished_in_batch += 1
                if finished_in_batch <= min(cpu_count, len(task_pool)):
                    first_round_durations.append(time.time() - batch_started)
                if render_callback:
                    dpg.set_value("Fitting_indicator_text", analysis.progress_text())

            if _stop_requested(None):
                log("Error analysis stopped by user.")
                dpg.set_value("Fitting_indicator_text", "Stopping ...")
                dpg.set_item_label("stop_fitting_button", "Stopping...")
                stop_event.set()  # running refits exit at their next iteration
                for f in futures:
                    f.cancel()
                return False

    final_result = analysis.collect()
    if dpg.does_alias_exist("noise"):
        dpg.delete_item("noise")
    return final_result
