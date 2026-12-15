/** Which failed tool calls the client tries again, and how long it waits first (ADR 0180). */

import { READ_TOOLS } from "./formats.js";

export const DEFAULT_RETRIES = 2;

const FIRST_WAIT_MS = 1_000;
const LONGEST_WAIT_MS = 10_000;
const JITTER = 0.25;
const GATEWAY_STATUSES = new Set([502, 503, 504]);

/** A non-2xx answer: its status, the `error` of its JSON body and its `Retry-After` in seconds. */
export interface HttpFailure {
  status: number;
  error?: string;
  retryAfter?: number;
}

export function checkedRetries(retries: number): number {
  if (!Number.isInteger(retries) || retries < 0) {
    throw new RangeError(`retries must be a whole number, 0 or more, not ${retries}`);
  }
  return retries;
}

/**
 * Whether a call that refused with `code`, or failed with `http`, may run again. A write runs
 * again only when the server says it stored nothing: `fleet_busy` rolled the write back, and a
 * 503 `store_unavailable` came from the key check, before any tool ran.
 */
export function worthRetrying(tool: string, failed: { code?: string; http?: HttpFailure }): boolean {
  const { code, http } = failed;
  if (code === "fleet_busy") return true;
  if (http?.status === 503 && http.error === "store_unavailable") return true;
  if (!(READ_TOOLS as readonly string[]).includes(tool)) return false;
  return code === "store_unavailable" || (http !== undefined && GATEWAY_STATUSES.has(http.status));
}

/** Milliseconds before retry number `retry` (from 1): the server's hint, else 1 s doubling. */
export function waitBefore(retry: number, http?: HttpFailure): number {
  const wait =
    http?.retryAfter !== undefined
      ? http.retryAfter * 1_000 * (1 + Math.random() * JITTER)
      : FIRST_WAIT_MS * 2 ** (retry - 1) * (1 - JITTER + Math.random() * 2 * JITTER);
  return Math.min(wait, LONGEST_WAIT_MS);
}

export const timing = {
  /** Resolves after `ms`, or as soon as `abandoned` aborts, so a stopped retry holds nothing open. */
  sleep: (ms: number, abandoned?: AbortSignal): Promise<void> =>
    new Promise((resolve) => {
      const done = () => {
        clearTimeout(timer);
        abandoned?.removeEventListener("abort", done);
        resolve();
      };
      const timer = setTimeout(done, ms);
      abandoned?.addEventListener("abort", done, { once: true });
    }),
};
