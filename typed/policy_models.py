"""Pydantic models for the endpoint-security policy, group and device-membership ops (v2).

Inputs ignore unknown keys; outputs allow extra keys so a Graph field added later
does not break a playbook. Every write is limited to objects whose display name
starts with SCRATCH_PREFIX (see policies.py).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, RootModel


class _In(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class TopIn(_In):
    top: int = Field(default=50, ge=1, le=200)


class PolicyIn(_In):
    policyId: str = Field(min_length=1, max_length=300)


class CreatePolicyIn(_In):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    templateId: str = Field(min_length=3)
    platforms: str = "windows10"
    technologies: str = "mdm,microsoftSense"
    # FortiSOAR may hand a JSON-looking text value over already parsed, so both forms are accepted.
    settingsJson: Union[str, List[Any]] = Field(description="JSON array of Graph settingInstance objects")


class AssignIn(_In):
    policyId: str = Field(min_length=1, max_length=300)
    groupId: str = Field(min_length=1, max_length=300)


class GroupIn(_In):
    displayName: str = Field(min_length=1, max_length=200)


class GroupIdIn(_In):
    groupId: str = Field(min_length=1, max_length=300)


class GroupMemberIn(_In):
    groupId: str = Field(min_length=1, max_length=300)
    deviceId: str = Field(min_length=1, max_length=300)


class ResolveDeviceIn(_In):
    deviceName: str = Field(min_length=1, max_length=200)


class PolicyDeviceStatusIn(_In):
    policyId: str = Field(min_length=1, max_length=300)
    deviceName: Optional[str] = None


class PolicySummary(_Out):
    id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    platforms: Optional[str] = None
    technologies: Optional[str] = None
    settingCount: Optional[int] = None
    templateDisplayName: Optional[str] = None
    templateFamily: Optional[str] = None


class PolicyList(_Out):
    value: List[PolicySummary]
    count: int


class PolicyDetail(PolicySummary):
    settings: List[Dict[str, Any]] = Field(default_factory=list)
    assignedGroupIds: List[str] = Field(default_factory=list)


class TemplateSummary(_Out):
    id: Optional[str] = None
    displayName: Optional[str] = None
    templateFamily: Optional[str] = None
    platforms: Optional[str] = None
    technologies: Optional[str] = None


class TemplateList(_Out):
    value: List[TemplateSummary]
    count: int


class PolicyChange(_Out):
    policyId: str
    name: Optional[str] = None
    action: str
    accepted: bool
    assignedGroupIds: List[str] = Field(default_factory=list)


class GroupSummary(_Out):
    id: str
    displayName: Optional[str] = None
    securityEnabled: Optional[bool] = None


class GroupList(_Out):
    value: List[GroupSummary]
    count: int


class GroupMemberList(_Out):
    value: List[Dict[str, Any]]
    count: int


class GroupChange(_Out):
    groupId: str
    deviceId: str
    action: str
    accepted: bool
    alreadyMember: bool = False


class DeviceFound(_Out):
    found: bool
    deviceId: Optional[str] = None
    displayName: Optional[str] = None
    operatingSystem: Optional[str] = None


class PolicyDeviceStatusOut(_Out):
    policyId: str
    deviceName: Optional[str] = None
    count: int
    rows: List[Dict[str, Any]]
    reported: bool
    note: str


class ScratchGroupOut(_Out):
    id: str
    displayName: str




class PolicyOptionList(RootModel[List[str]]):
    """Dropdown operations: "Name [id]" strings."""


OPERATION_MODELS = {
    "list_endpoint_security_policies": (TopIn, PolicyList),
    "get_endpoint_security_policy": (PolicyIn, PolicyDetail),
    "list_endpoint_security_templates": (TopIn, TemplateList),
    "create_endpoint_security_policy": (CreatePolicyIn, PolicyChange),
    "delete_endpoint_security_policy": (PolicyIn, PolicyChange),
    "assign_endpoint_security_policy": (AssignIn, PolicyChange),
    "unassign_endpoint_security_policy": (AssignIn, PolicyChange),
    "get_endpoint_security_policy_status": (PolicyDeviceStatusIn, PolicyDeviceStatusOut),
    "list_scratch_groups": (TopIn, GroupList),
    "create_scratch_group": (GroupIn, ScratchGroupOut),
    "list_group_members": (GroupIdIn, GroupMemberList),
    "add_device_to_group": (GroupMemberIn, GroupChange),
    "remove_device_from_group": (GroupMemberIn, GroupChange),
    "resolve_entra_device": (ResolveDeviceIn, DeviceFound),
    "get_endpoint_security_policy_options": (TopIn, PolicyOptionList),
    "get_endpoint_security_template_options": (TopIn, PolicyOptionList),
    "get_scratch_group_options": (TopIn, PolicyOptionList),
    "get_entra_device_options": (TopIn, PolicyOptionList),
}
