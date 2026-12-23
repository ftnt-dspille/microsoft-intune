"""Pydantic models: one input and one output model per operation.

ACTION_INPUTS maps each device action to its input model. OPERATION_MODELS maps
every operation to (input, output). Output models allow extra keys so a Graph
field added later does not break playbooks.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator


class _In(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class EmptyIn(_In):
    pass


_PICKED = re.compile(r"\[([^\[\]]+)\]\s*$")


class ManagedDeviceIn(_In):
    managedDeviceId: str = Field(min_length=36, max_length=36)

    @field_validator("managedDeviceId", mode="before")
    @classmethod
    def _picked_id(cls, value: Any) -> Any:
        """A dropdown choice is "Name [id]"; the id is the bracketed part. A bare id passes unchanged."""
        if isinstance(value, str):
            match = _PICKED.search(value.strip())
            if match:
                return match.group(1).strip()
        return value


class PickerIn(_In):
    """Options for the device dropdown: how many devices to offer (one page, at most 200)."""

    top: Optional[int] = Field(100, ge=1, le=200)


class OptionList(RootModel[list[str]]):
    """Picker operation: "Name [id]" strings for a dropdown."""


class CleanWindowsIn(ManagedDeviceIn):
    keepUserData: bool = False


class WindowsDefenderScanIn(ManagedDeviceIn):
    quickScan: bool = True


class DeleteUserIn(ManagedDeviceIn):
    userPrincipalName: str = Field(min_length=3)


class UpdateWindowsAccountIn(ManagedDeviceIn):
    updateWindowsDeviceAccountActionParameter: Dict[str, Any]


class ExecuteApiRequestIn(_In):
    endpoint: str
    query: Optional[Dict[str, Any]] = None


class ManagedDevice(_Out):
    id: Optional[str] = None
    deviceName: Optional[str] = None
    userPrincipalName: Optional[str] = None
    operatingSystem: Optional[str] = None
    osVersion: Optional[str] = None
    complianceState: Optional[str] = None
    managedDeviceOwnerType: Optional[str] = None
    azureADDeviceId: Optional[str] = None
    serialNumber: Optional[str] = None
    enrolledDateTime: Optional[str] = None
    lastSyncDateTime: Optional[str] = None


class ManagedDeviceList(_Out):
    value: List[ManagedDevice]
    count: int


class ActionResult(_Out):
    managedDeviceId: str
    action: str
    http_status: int
    accepted: bool


def _action_out(name: str):
    """The output model of one device action: ActionResult with the action name fixed, so a result that names
    another action fails validation. Graph answers these POSTs with 204 and no body; the connector reports the
    status it saw."""
    return type(_camel(name) + "Out", (ActionResult,), {"__annotations__": {"action": Literal[name]}, "action": name})


def _camel(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


class ExecuteApiRequestOut(_Out):
    status_code: int
    body: Any


RetireDeviceOut = _action_out("retire_device")
WipeDeviceOut = _action_out("wipe_device")
ResetPasscodeOfDeviceOut = _action_out("reset_passcode_of_device")
RemoteLockOfDeviceOut = _action_out("remote_lock_of_device")
RequestRemoteAssistanceOfDeviceOut = _action_out("request_remote_assistance_of_device")
DisableLostModeOfDeviceOut = _action_out("disable_lost_mode_of_device")
LocateDeviceOut = _action_out("locate_device")
BypassActivationLockOfDeviceOut = _action_out("bypass_activation_lock_of_device")
RebootDeviceOut = _action_out("reboot_device")
ShutdownDeviceOut = _action_out("shutdown_device")
RecoverPasscodeOfDeviceOut = _action_out("recover_passcode_of_device")
CleanWindowsDeviceOut = _action_out("clean_windows_device")
LogoutSharedAppleDeviceActiveUserOut = _action_out("logout_shared_apple_device_active_user")
DeleteUserFromSharedAppleDeviceOut = _action_out("delete_user_from_shared_apple_device")
SyncDeviceOut = _action_out("sync_device")
WindowsDefenderScanOut = _action_out("windows_defender_scan")
WindowsDefenderUpdateSignatureOut = _action_out("windows_defender_update_signature")
UpdateWindowsDeviceAccountOut = _action_out("update_windows_device_account")

ACTION_INPUTS = {
    "retire_device": ManagedDeviceIn,
    "wipe_device": ManagedDeviceIn,
    "reset_passcode_of_device": ManagedDeviceIn,
    "remote_lock_of_device": ManagedDeviceIn,
    "request_remote_assistance_of_device": ManagedDeviceIn,
    "disable_lost_mode_of_device": ManagedDeviceIn,
    "locate_device": ManagedDeviceIn,
    "bypass_activation_lock_of_device": ManagedDeviceIn,
    "reboot_device": ManagedDeviceIn,
    "shutdown_device": ManagedDeviceIn,
    "recover_passcode_of_device": ManagedDeviceIn,
    "clean_windows_device": CleanWindowsIn,
    "logout_shared_apple_device_active_user": ManagedDeviceIn,
    "delete_user_from_shared_apple_device": DeleteUserIn,
    "sync_device": ManagedDeviceIn,
    "windows_defender_scan": WindowsDefenderScanIn,
    "windows_defender_update_signature": ManagedDeviceIn,
    "update_windows_device_account": UpdateWindowsAccountIn,
}

OPERATION_MODELS = {
    "get_managed_device_options": (PickerIn, OptionList),
    "list_managed_devices": (EmptyIn, ManagedDeviceList),
    "get_managed_device_details": (ManagedDeviceIn, ManagedDevice),
    "execute_api_request": (ExecuteApiRequestIn, ExecuteApiRequestOut),
    "retire_device": (ACTION_INPUTS["retire_device"], RetireDeviceOut),
    "wipe_device": (ACTION_INPUTS["wipe_device"], WipeDeviceOut),
    "reset_passcode_of_device": (ACTION_INPUTS["reset_passcode_of_device"], ResetPasscodeOfDeviceOut),
    "remote_lock_of_device": (ACTION_INPUTS["remote_lock_of_device"], RemoteLockOfDeviceOut),
    "request_remote_assistance_of_device": (ACTION_INPUTS["request_remote_assistance_of_device"], RequestRemoteAssistanceOfDeviceOut),
    "disable_lost_mode_of_device": (ACTION_INPUTS["disable_lost_mode_of_device"], DisableLostModeOfDeviceOut),
    "locate_device": (ACTION_INPUTS["locate_device"], LocateDeviceOut),
    "bypass_activation_lock_of_device": (ACTION_INPUTS["bypass_activation_lock_of_device"], BypassActivationLockOfDeviceOut),
    "reboot_device": (ACTION_INPUTS["reboot_device"], RebootDeviceOut),
    "shutdown_device": (ACTION_INPUTS["shutdown_device"], ShutdownDeviceOut),
    "recover_passcode_of_device": (ACTION_INPUTS["recover_passcode_of_device"], RecoverPasscodeOfDeviceOut),
    "clean_windows_device": (ACTION_INPUTS["clean_windows_device"], CleanWindowsDeviceOut),
    "logout_shared_apple_device_active_user": (ACTION_INPUTS["logout_shared_apple_device_active_user"], LogoutSharedAppleDeviceActiveUserOut),
    "delete_user_from_shared_apple_device": (ACTION_INPUTS["delete_user_from_shared_apple_device"], DeleteUserFromSharedAppleDeviceOut),
    "sync_device": (ACTION_INPUTS["sync_device"], SyncDeviceOut),
    "windows_defender_scan": (ACTION_INPUTS["windows_defender_scan"], WindowsDefenderScanOut),
    "windows_defender_update_signature": (ACTION_INPUTS["windows_defender_update_signature"], WindowsDefenderUpdateSignatureOut),
    "update_windows_device_account": (ACTION_INPUTS["update_windows_device_account"], UpdateWindowsDeviceAccountOut),
}

# Endpoint-security policies, scratch groups and membership (policy_models.py).
from .policy_models import OPERATION_MODELS as _POLICY_OPERATION_MODELS  # noqa: E402

OPERATION_MODELS.update(_POLICY_OPERATION_MODELS)
