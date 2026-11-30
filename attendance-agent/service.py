"""Windows service wrapper. Installing it does not enable device polling."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent  # noqa: E402


def _service_class():
    import win32serviceutil
    import servicemanager
    import win32event
    import win32service

    class AttendanceAgentService(win32serviceutil.ServiceFramework):
        _svc_name_ = "VelcoreAttendanceAgent"
        _svc_display_name_ = "Velcore Attendance Agent"
        _svc_description_ = "Reads Hikvision attendance when HIKVISION_SYNC_ENABLED is true."

        def __init__(self, args):
            win32serviceutil.ServiceFramework.__init__(self, args)
            self.stop_event = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self.stop_event)

        def SvcDoRun(self):
            servicemanager.LogInfoMsg("Velcore attendance agent starting")
            agent.main()

    return win32serviceutil, AttendanceAgentService


def main() -> None:
    try:
        win32serviceutil, service = _service_class()
    except ImportError:
        print("pywin32 is not installed. Run: python agent.py")
        return
    if len(sys.argv) == 1:
        print("Usage: python service.py install|start|stop|remove")
        return
    win32serviceutil.HandleCommandLine(service)


if __name__ == "__main__":
    main()
