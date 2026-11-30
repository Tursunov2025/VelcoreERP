"""Read-only Hikvision attendance integration.

Device writes, biometric templates, and production photo storage stay off
until a later explicit decision enables them.
"""

from attendance.settings import AttendanceSettings

__all__ = ["AttendanceSettings"]
