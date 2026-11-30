"""Windows service VelcoreAttendanceAgent. Installing it does not enable device polling."""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil
except ImportError:
    servicemanager = None
    win32event = None
    win32service = None
    win32serviceutil = None


if win32serviceutil is not None:
    class AttendanceAgentService(win32serviceutil.ServiceFramework):
        _svc_name_ = "VelcoreAttendanceAgent"
        _svc_display_name_ = "Velcore Attendance Agent"
        _svc_description_ = "Reads Hikvision attendance only when HIKVISION_SYNC_ENABLED is true."

        def __init__(self, args):
            win32serviceutil.ServiceFramework.__init__(self, args)
            self.stop_event = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self.stop_event)

        def SvcDoRun(self):
            import agent

            servicemanager.LogInfoMsg("Velcore attendance agent starting")

            def wait_stop(milliseconds: int) -> bool:
                return win32event.WaitForSingleObject(self.stop_event, milliseconds) == win32event.WAIT_OBJECT_0

            agent.serve(wait_stop)


def main() -> None:
    if win32serviceutil is None:
        print("pywin32 is not installed. Run: python -m pip install pywin32")
        return
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command in {"install", "update", "remove", "start", "stop", "restart", "debug"} or command.startswith("--"):
        win32serviceutil.HandleCommandLine(AttendanceAgentService)
        return
    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(AttendanceAgentService)
    servicemanager.StartServiceCtrlDispatcher()


if __name__ == "__main__":
    main()
