// The pool of workers that run the refits of the error analysis. Workers are
// started on first use; stopping an analysis terminates them.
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

export class WorkerPool {
  private links: WorkerLink[] = [];
  private idle: WorkerLink[] = [];
  private waiting: ((link: WorkerLink) => void)[] = [];
  private stopped: ((error: Error) => void)[] = [];

  constructor(private readonly baseUrl: string) {}

  get size(): number {
    return this.links.length;
  }

  /** Make the pool `size` workers large and wait until all are started. */
  async resize(size: number): Promise<void> {
    while (this.links.length > size) {
      const link = this.links.pop()!;
      this.idle = this.idle.filter((other) => other !== link);
      link.terminate();
    }
    while (this.links.length < size) {
      const worker = new Worker(new URL("./pool.worker.ts", import.meta.url), { type: "module", name: "msmbg-pool" });
      const link = new WorkerLink(worker, this.baseUrl);
      this.links.push(link);
      this.idle.push(link);
    }
    await Promise.all(this.links.map((link) => link.ready));
  }

  /** Call a method on every worker (each receives its own copy of the arguments). */
  async broadcast(method: string, args: unknown[]): Promise<void> {
    await Promise.all(this.links.map((link) => link.call(method, args)));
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
    const error = new Stopped("The analysis was stopped");
    for (const link of this.links) link.terminate(error.message);
    for (const reject of this.stopped) reject(error);
    this.links = [];
    this.idle = [];
    this.waiting = [];
    this.stopped = [];
  }

  private acquire(): Promise<WorkerLink> {
    const free = this.idle.pop();
    if (free) return Promise.resolve(free);
    return new Promise<WorkerLink>((resolve, reject) => {
      this.waiting.push(resolve);
      this.stopped.push(reject);
    });
  }

  private release(link: WorkerLink) {
    if (!this.links.includes(link)) return;
    const next = this.waiting.shift();
    if (next) {
      this.stopped.shift();
      next(link);
    } else this.idle.push(link);
  }
}
