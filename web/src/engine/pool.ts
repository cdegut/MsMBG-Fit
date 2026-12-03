// The pool of workers that run the refits of the error analysis. Workers are
// started on first use, one after the other (see boot.ts); an analysis begins as
// soon as one is ready and the others join it. Stopping an analysis terminates them.
import { WorkerLink } from "./link";

/** WebAssembly memory of a pool worker during an analysis (measured, Phase 0b). */
export const POOL_WORKER_MEMORY_MB = 200;
export const MAX_POOL_WORKERS = 8;

/** Default pool size: the logical cores but one, within the memory cap. */
export function defaultPoolSize(): number {
  const cores = navigator.hardwareConcurrency || 2;
  return Math.max(1, Math.min(cores - 1, MAX_POOL_WORKERS));
}

export class Stopped extends Error {
  override name = "Stopped";
}

interface Waiter {
  resolve: (link: WorkerLink) => void;
  reject: (error: Error) => void;
}

export class WorkerPool {
  /** Workers started or starting */
  private links: WorkerLink[] = [];
  /** Workers that hold the context and run no task */
  private idle: WorkerLink[] = [];
  private waiting: Waiter[] = [];
  /** Told when the pool is stopped or left without a worker */
  private watchers = new Set<(error: Error) => void>();
  /** Changes at each prepare and stop: what an earlier one started is ignored */
  private generation = 0;

  constructor(private readonly baseUrl: string) {}

  /** Workers started or starting. */
  get size(): number {
    return this.links.length;
  }

  /**
   * Have `size` workers hold `context` (msmbg_web.pool.set_context). Resolves when
   * the first one is ready: the others take tasks as they become ready. A worker
   * that cannot start (a browser short of memory) is dropped and reported to
   * `onLost` with the number of workers left; rejects when none is left.
   */
  prepare(size: number, context: Uint8Array, onLost: (left: number, reason: string) => void = () => {}): Promise<void> {
    const generation = ++this.generation;
    while (this.links.length > size) this.links.pop()!.terminate();
    this.idle = [];
    while (this.links.length < size) {
      const worker = new Worker(new URL("./pool.worker.ts", import.meta.url), { type: "module", name: "msmbg-pool" });
      this.links.push(new WorkerLink(worker, this.baseUrl));
    }
    return new Promise<void>((resolve, reject) => {
      const watcher = (error: Error) => reject(error);
      this.watchers.add(watcher);
      for (const link of [...this.links]) {
        link.ready
          .then(() => link.call("set_context", [context]))
          .then(
            () => {
              if (generation !== this.generation || !this.links.includes(link)) return;
              this.watchers.delete(watcher);
              resolve();
              this.release(link);
            },
            (error: unknown) => {
              if (generation !== this.generation || !this.links.includes(link)) return;
              this.links = this.links.filter((other) => other !== link);
              link.terminate();
              const failure = error instanceof Error ? error : new Error(String(error));
              if (this.links.length > 0) return onLost(this.links.length, failure.message);
              this.fail(failure);
            },
          );
      }
    });
  }

  /** Run one task on the next free worker. */
  async run(task: Uint8Array): Promise<Uint8Array> {
    const link = await this.acquire();
    try {
      return await link.call<Uint8Array>("run", [task], [task.buffer as ArrayBuffer]);
    } finally {
      this.release(link);
    }
  }

  /** Terminate every worker; tasks running or waiting fail with Stopped. */
  stop(): void {
    for (const link of this.links) link.terminate("The analysis was stopped");
    this.links = [];
    this.fail(new Stopped("The analysis was stopped"));
  }

  private fail(error: Error) {
    this.generation += 1;
    this.idle = [];
    for (const waiter of this.waiting) waiter.reject(error);
    this.waiting = [];
    for (const watcher of this.watchers) watcher(error);
    this.watchers.clear();
  }

  private acquire(): Promise<WorkerLink> {
    const free = this.idle.pop();
    if (free) return Promise.resolve(free);
    if (this.links.length === 0) return Promise.reject(new Error("The pool has no worker"));
    return new Promise<WorkerLink>((resolve, reject) => this.waiting.push({ resolve, reject }));
  }

  private release(link: WorkerLink) {
    if (!this.links.includes(link)) return;
    const next = this.waiting.shift();
    if (next) next.resolve(link);
    else this.idle.push(link);
  }
}
