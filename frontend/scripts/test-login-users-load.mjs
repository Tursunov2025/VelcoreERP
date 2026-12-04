import assert from "node:assert/strict";

import { combineAbortSignals, describeFetchAbort } from "../src/api/requestAbort.js";
import { createUsersRequest, shouldReportUsersError } from "../src/hooks/usersRequest.js";

const timeoutError = describeFetchAbort({
  error: Object.assign(new Error("aborted"), { name: "AbortError" }),
  timedOut: true,
  classifyTimeout: true,
});
assert.equal(timeoutError.code, "request_timeout");
assert.equal(timeoutError.message, "API response timed out");

const navigationError = describeFetchAbort({
  error: Object.assign(new Error("aborted"), { name: "AbortError" }),
  callerAborted: true,
  timedOut: true,
  classifyTimeout: true,
});
assert.equal(navigationError.code, "request_cancelled");
assert.equal(navigationError.message, "Request cancelled");

const otherGet = describeFetchAbort({
  error: Object.assign(new Error("aborted"), { name: "AbortError" }),
  timedOut: true,
});
assert.equal(otherGet.code, "request_cancelled");

const networkError = describeFetchAbort({ error: new Error("offline") });
assert.equal(networkError.code, "network_error");

const caller = new AbortController();
const timer = new AbortController();
const linked = combineAbortSignals([timer.signal, caller.signal]);
timer.abort();
assert.equal(linked.signal.aborted, true);
linked.dispose();

const gate = createUsersRequest();
const first = gate.start();
const second = gate.start();
assert.equal(first.signal.aborted, true);
assert.equal(second.signal.aborted, false);
assert.equal(gate.isCurrent(first.id), false);
assert.equal(gate.isCurrent(second.id), true);
assert.equal(shouldReportUsersError({ code: "request_cancelled" }, gate.isCurrent(first.id)), false);
assert.equal(shouldReportUsersError({ code: "request_timeout" }, gate.isCurrent(second.id)), true);
gate.cancel();
assert.equal(second.signal.aborted, true);
assert.equal(shouldReportUsersError({ code: "request_timeout" }, gate.isCurrent(second.id)), false);

console.log("login users load tests passed");
