import assert from "node:assert/strict";

import { loadAttendanceSections } from "../src/pages/attendance/loadAttendance.js";

const today = { people: [{ hikvision_employee_no: "1001", punches: [{ id: 1, time: "2026-12-04 09:00:00" }] }] };
const warnings = [];
const originalWarn = console.warn;
console.warn = (...args) => {
  warnings.push(args.map(String).join(" "));
};

const api = {
  attendanceStatus: async () => ({ devices: [] }),
  attendanceEmployees: async () => ({ employees: [] }),
  attendanceToday: async () => today,
  attendanceEvents: async () => ({ events: [{ id: 2, time: "2026-12-04 09:00:00" }] }),
  attendanceExceptions: async () => ({ late: [], absent: [] }),
  attendanceAgent: async () => ({ reports: [] }),
  attendanceReviews: async () => ({ reviews: [] }),
  attendanceTimesheet: async () => {
    const error = new Error("Request cancelled");
    error.code = "request_cancelled";
    throw error;
  },
};

const loaded = await loadAttendanceSections(api, "2026-12");
assert.deepEqual(loaded.data.today, today);
assert.equal(loaded.data.events.events.length, 1);
assert.equal(loaded.data.timesheet, null);
assert.equal(loaded.timesheetError, "Request cancelled");
assert.ok(warnings.some((line) => line.startsWith("Timesheet unavailable; loading attendance anyway:")));

let coreFailed = false;
try {
  await loadAttendanceSections(
    { ...api, attendanceToday: async () => { throw new Error("today down"); } },
    "2026-12",
  );
} catch (error) {
  coreFailed = error.message === "today down";
}
assert.equal(coreFailed, true);
console.warn = originalWarn;
console.log("attendance load tests passed");
