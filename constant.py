"""Constants for the Microsoft Intune connector (v2, application permissions only)."""

# Tests point these at a loopback fake; production values are fixed.
GRAPH_BASE = "https://graph.microsoft.com"
LOGIN_BASE = "https://login.microsoftonline.com"
API_VERSION = "v1.0"
BETA_VERSION = "beta"
SCOPE = "https://graph.microsoft.com/.default"

REQUEST_TIMEOUT = 60
MAX_429_RETRIES = 3
# 403 retries (post-grant propagation window): fresh token after a short wait.
MAX_403_RETRIES = 3
FORBIDDEN_RETRY_SECONDS = 5

# Only this path prefix is reachable through execute_api_request.
ALLOWED_PREFIX = "/deviceManagement/"

# Device-changing operations kept out of the recurring live suite: they consume or
# disturb the lab client. Each was live-tested once on a disposable lab client
# (see the release notes); the offline synthetic mocks remain the automated
# coverage, and live.yaml's not_live_testable records the exclusions.
DESTRUCTIVE = {
    "retire_device", "wipe_device", "clean_windows_device",
    "delete_user_from_shared_apple_device", "remote_lock_of_device",
    "bypass_activation_lock_of_device", "update_windows_device_account",
}

# operation -> (Graph action segment, body fields the operation sends, or None)
ACTIONS = {
    "retire_device": ("retire", None),
    "wipe_device": ("wipe", None),
    "reset_passcode_of_device": ("resetPasscode", None),
    "remote_lock_of_device": ("remoteLock", None),
    "request_remote_assistance_of_device": ("requestRemoteAssistance", None),
    "disable_lost_mode_of_device": ("disableLostMode", None),
    "locate_device": ("locateDevice", None),
    "bypass_activation_lock_of_device": ("bypassActivationLock", None),
    "reboot_device": ("rebootNow", None),
    "shutdown_device": ("shutDown", None),
    "recover_passcode_of_device": ("recoverPasscode", None),
    "clean_windows_device": ("cleanWindowsDevice", "keepUserData"),
    "logout_shared_apple_device_active_user": ("logoutSharedAppleDeviceActiveUser", None),
    "delete_user_from_shared_apple_device": ("deleteUserFromSharedAppleDevice", "userPrincipalName"),
    "sync_device": ("syncDevice", None),
    "windows_defender_scan": ("windowsDefenderScan", "quickScan"),
    "windows_defender_update_signature": ("windowsDefenderUpdateSignatures", None),
    "update_windows_device_account": ("updateWindowsDeviceAccount", "updateWindowsDeviceAccountActionParameter"),
}
