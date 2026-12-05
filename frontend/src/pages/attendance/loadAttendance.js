/** Load attendance sections so a slow timesheet cannot hide today's punches. */

export async function loadAttendanceSections(api, month) {
  const timesheetPromise = api.attendanceTimesheet(month).then(
    (timesheet) => ({ timesheet, timesheetError: "" }),
    (error) => {
      const message = error?.message || "Timesheet unavailable";
      console.warn("Timesheet unavailable; loading attendance anyway:", message);
      return { timesheet: null, timesheetError: message };
    },
  );
  const [status, employees, today, events, exceptions, agent, reviews, sheet] = await Promise.all([
    api.attendanceStatus(),
    api.attendanceEmployees(),
    api.attendanceToday(),
    api.attendanceEvents(),
    api.attendanceExceptions(),
    api.attendanceAgent(),
    api.attendanceReviews(),
    timesheetPromise,
  ]);
  return {
    data: { status, employees, today, events, exceptions, agent, reviews, timesheet: sheet.timesheet },
    timesheetError: sheet.timesheetError,
  };
}
