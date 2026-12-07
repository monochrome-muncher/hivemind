/** What the `onCall` hook hears about each tool call (ADR 0181). */

/**
 * One tool call, all its retries included. `outcome` is `ok` for a reply, `refused` for an error
 * envelope (`code` is its code) and `error` for a thrown error (`code` is its `HivemindError` code).
 */
export interface ToolCall {
  name: string;
  durationMs: number;
  outcome: "ok" | "refused" | "error";
  code: string | undefined;
  attempts: number;
}

export type OnCall = (call: ToolCall) => void;

/** Tells the hook; a failing hook never fails the call, it only warns. */
export function report(onCall: OnCall | undefined, call: ToolCall): void {
  if (!onCall) return;
  const warn = (error: unknown) => process.emitWarning(`the onCall hook failed: ${String(error)}`);
  try {
    const result: unknown = onCall(call);
    if (result instanceof Promise) result.catch(warn);
  } catch (error) {
    warn(error);
  }
}
