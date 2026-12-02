### A. Ideal scaling from single-worker times (every worker as fast as one worker alone on a P core)

| platform | bootstrap refit s | restart s / iteration | CPU s for 512 + 16 | 4 workers | 8 workers | 16 workers |
| --- | --- | --- | --- | --- | --- | --- |
| native | 2.06 | 50 ms | 1308 | 5.5 min | 2.8 min | 1.4 min |
| node | 4.14 | 99 ms | 2622 | 11.1 min | 5.7 min | 2.9 min |
| chromium | 4.20 | 101 ms | 2660 | 11.3 min | 5.8 min | 2.9 min |
| firefox | 4.57 | 112 ms | 2909 | 12.3 min | 6.3 min | 3.2 min |

### B. Pools actually run on this machine (18 logical CPUs: 4 P cores with 2 threads, 8 E, 2 LP-E)

| platform | workers | refits run | wall s | bootstrap refit s (median, under load) | slowdown of a refit vs alone | restart refits s (min - max) | extrapolated to 512 + 16 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| native (multiprocessing) | 4 | 64 + 16 | 138 | 2.65 | 1.29x | 10 - 27 | 7.5 min |
| native (multiprocessing) | 8 | 64 + 16 | 117 | 3.51 | 1.70x | 24 - 70 | 6.7 min |
| native (multiprocessing) | 16 | 64 + 16 | 117 | 7.91 | 3.84x | 22 - 84 | 6.6 min |
| Pyodide, Node worker_threads | 8 | **512 + 16 (the full analysis, measured)** | **734** | 7.65 | 1.85x | 37 - 119 | **12.2 min measured** (+ 8 s to start the 8 workers) |

### Memory of the pools

| platform | workers | measure | total MB | per worker MB |
| --- | --- | --- | --- | --- |
| Node | 8 (full analysis) | process RSS after boot / at the end | 3245 / 3463 | 400 / 427 |
| Node | 8 (full analysis) | WebAssembly heap of each worker at the end | 1511 | 188 - 189 |
