export function describeFetchAbort({ error, timedOut = false, callerAborted = false, classifyTimeout = false } = {}) {
  if (classifyTimeout && timedOut && !callerAborted) {
    const timeoutError = new Error("API response timed out");
    timeoutError.code = "request_timeout";
    timeoutError.cause = error;
    return timeoutError;
  }
  const cancelled = callerAborted || timedOut || error?.name === "AbortError";
  const result = new Error(cancelled ? "Request cancelled" : "Network request failed");
  result.code = cancelled ? "request_cancelled" : "network_error";
  result.cause = error;
  return result;
}

export function combineAbortSignals(signals) {
  const active = (signals || []).filter(Boolean);
  if (active.length <= 1) {
    return { signal: active[0], dispose() {} };
  }
  if (typeof AbortSignal !== "undefined" && typeof AbortSignal.any === "function") {
    return { signal: AbortSignal.any(active), dispose() {} };
  }
  const controller = new AbortController();
  const onAbort = () => controller.abort();
  for (const signal of active) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", onAbort, { once: true });
  }
  return {
    signal: controller.signal,
    dispose() {
      for (const signal of active) signal.removeEventListener("abort", onAbort);
    },
  };
}
