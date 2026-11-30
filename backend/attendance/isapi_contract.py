"""Documented read contract for DS-K1T341AMF firmware V3.2.30.

These paths are the ISAPI operations this integration is allowed to call.
They were taken from the Hikvision Access Control ISAPI used by this terminal
family. This session did not open a live session to 192.168.1.202, because
automatic reading beside 1C is still not confirmed.
"""

from __future__ import annotations

DEVICE_MODEL = "DS-K1T341AMF"
FIRMWARE = "V3.2.30"

# Profile portrait. Face-library search returns a JPEG URL plus, on this
# firmware, a modelData field. modelData is a biometric template and is discarded.
PROFILE_PHOTO_SEARCH = ("POST", "/ISAPI/Intelligent/FDLib/FDSearch")
PROFILE_PHOTO_DOWNLOAD_PREFIX = "/ISAPI/Intelligent/FDLib/FDSearch/picture"
PROFILE_PHOTO_FORMAT = "image/jpeg"
PROFILE_PHOTO_TYPICAL_BYTES = (10_240, 204_800)

# Attendance snapshot referenced by AcsEvent.pictureURL. The URL is only a
# pointer; the JPEG itself is downloaded and hashed.
EVENT_SEARCH = ("POST", "/ISAPI/AccessControl/AcsEvent")
EVENT_PHOTO_FORMAT = "image/jpeg"

USER_SEARCH = ("POST", "/ISAPI/AccessControl/UserInfo/Search")
CARD_SEARCH = ("POST", "/ISAPI/AccessControl/CardInfo/Search")

READ_POST_PATHS = {
    USER_SEARCH[1],
    CARD_SEARCH[1],
    PROFILE_PHOTO_SEARCH[1],
    EVENT_SEARCH[1],
}

# 192.168.1.201 has not been authenticated yet. The first live check, when it is
# allowed, is this GET only. This module does not call it.
ENTRY_PROBE_GET = "/ISAPI/System/deviceInfo"

READ_GET_PREFIXES = (
    PROFILE_PHOTO_DOWNLOAD_PREFIX,
    "/LOCALS/pic/",
    "/picture/",
    ENTRY_PROBE_GET,
)

# Any of these mean the request would change the device or pull a biometric template.
WRITE_OR_BIOMETRIC_MARKERS = (
    "delete",
    "modify",
    "setup",
    "record",
    "capture",
    "modeldata",
    "fingerprint",
    "userdata/update",
    "userinfodetail",
    "fdsetup",
    "pictureupload",
)

BIOMETRIC_FIELDS = {
    "modelData",
    "faceModel",
    "faceContrast",
    "FPTemplate",
    "fingerPrint",
    "fingerData",
    "fingerPrintID",
    "targetModelData",
}

SECRET_FIELDS = {
    "password",
    "localPassword",
    "PersonalPassword",
    "userPasswd",
}

PAGE_SIZE = 30
