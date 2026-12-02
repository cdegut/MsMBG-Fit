// One engine worker seen from the page: start it, call it, receive its events.
import { EngineError, type FromWorker, type ReadyMessage, type ToWorker } from "./protocol";

interface Pending {
  resolve: (value: unknown) => void;
  reject: (error: Error) => void;
}

export class WorkerLink {
  readonly ready: Promise<ReadyMessage>;
  private readonly worker: Worker;
  private readonly pending = new Map<number, Pending>();
  private nextId = 1;
  private dead: Error | null = null;

  constructor(
    worker: Worker,
    baseUrl: string,
    private readonly onEvent: (event: string, payload: unknown) => void = () => {},
  ) {
    this.worker = worker;
    this.ready = new Promise<ReadyMessage>((resolve, reject) => {
      worker.onmessage = (received: MessageEvent<FromWorker>) => {
        const message = received.data;
        if (message.type === "ready") return resolve(message);
        if (message.type === "event") {
          if (message.event === "fatal") {
            const error = new Error(`The engine could not start: ${String(message.payload)}`);
            reject(error);
            return this.fail(error);
          }
          return this.onEvent(message.event, message.payload);
        }
        const waiting = this.pending.get(message.id);
        if (!waiting) return;
        this.pending.delete(message.id);
        if (message.ok) waiting.resolve(message.value);
        else waiting.reject(message.kind === "user" ? new EngineError(message.message) : new Error(message.message));
      };
      worker.onerror = (error) => {
        const failure = new Error(`Engine worker error: ${error.message || "could not load"}`);
        reject(failure);
        this.fail(failure);
      };
    });
    this.ready.catch(() => {}); // reported to whoever awaits a call
    const init: ToWorker = { type: "init", baseUrl };
    worker.postMessage(init);
  }

  /** Call a method of the worker. Buffers in `transfer` are moved, not copied. */
  async call<T>(method: string, args: unknown[] = [], transfer: Transferable[] = []): Promise<T> {
    await this.ready;
    if (this.dead) throw this.dead;
    const id = this.nextId++;
    return new Promise<T>((resolve, reject) => {
      this.pending.set(id, { resolve: resolve as (value: unknown) => void, reject });
      const message: ToWorker = { type: "call", id, method, args };
      this.worker.postMessage(message, transfer);
    });
  }

  /** Stop the worker at once. Calls in progress are rejected. */
  terminate(reason = "The engine worker was stopped") {
    this.worker.terminate();
    this.fail(new Error(reason));
  }

  private fail(error: Error) {
    this.dead = error;
    for (const waiting of this.pending.values()) waiting.reject(error);
    this.pending.clear();
  }
}
