"""Pydantic models: one input and one output model per operation.

ACTION_INPUTS maps each device action to its input model. OPERATION_MODELS maps
every operation to (input, output). Output models allow extra keys so a Graph
field added later does not break playbooks.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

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


class ExecuteApiRequestOut(_Out):
    status_code: int
    body: Any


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
}
for _op, _in in ACTION_INPUTS.items():
    OPERATION_MODELS[_op] = (_in, ActionResult)

# Endpoint-security policies, scratch groups and membership (policy_models.py).
from .policy_models import OPERATION_MODELS as _POLICY_OPERATION_MODELS  # noqa: E402

OPERATION_MODELS.update(_POLICY_OPERATION_MODELS)
