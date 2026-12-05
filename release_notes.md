# Microsoft Intune v2 release notes

## 2.1.4

- Data Ingestion: Intune managed devices become FortiSOAR alerts, one per device. The wizard collection (Init Macros, Fetch, Ingest) fetches devices whose MDM sync re-entered the window (lastSyncDateTime since the watermark) through the connector's read-only execute_api_request; Create Record upserts on intune- plus the device id with state and status create-only, and severity maps the device complianceState (compliant Low, noncompliant High, unknown/error/conflict Medium, notApplicable Low). The exact $select projection is live-verified against the tenant (enrollmentType is NOT a managedDevice property; one stale member 400s the fetch).

## 2.1.3

- Add Device To Group accepts a device that is already a member (Graph answers 400 "already exist"): the result is accepted, with alreadyMember true. A second Harden endpoint run on the same device failed before.
- Harden endpoint on incident ran live to Policy Clean on a Defender-managed Windows Server, and Intune - Inventory check to Devices Present.

## 2.1.2

- Block IP on endpoint firewall now creates a Block rule. The playbook never set the rule's Action setting (`action_type`), and Windows created the rule as Allow. Verified on a Defender-managed Windows Server: before the fix the rule arrived as Allow.
- Harden endpoint on incident and Block IP on endpoint firewall run live against a Defender-managed device: Device Found, Policy Clean and Rule Assigned branches.

## 2.1.1

- Endpoint security (Intune settings-catalog policies over Graph beta): list, get, create from a Windows 10 template, delete, assign and unassign to a group, and per-device policy status (non-compliance report). Writes are refused unless the policy or group name starts with "SOC Scratch".
- Scratch groups and Entra device membership: list and create SOC Scratch groups, list members, add and remove a device, and look up an Entra device by name (found false, not an error, when absent).
- Dropdowns (hidden operations): policy, template, scratch group and Entra device pickers as "name [id]".
- Graph helper: beta endpoints; retry on 403 for a few minutes after an app permission grant (fresh token, bounded).
- Two use-case playbooks: Harden endpoint on incident (add device to a scratch group, read policy status) and Block IP on endpoint firewall (firewall-rule policy with an outbound rule to one IP, assigned to a scratch group). Live on the lab: the device-not-found branch and the Block IP run to Rule Assigned.
- Per-device status shows only non-succeeded states. (The firewall rule action gap noted here at release is fixed in 2.1.2.)

## 2.0.1

- Managed Device ID is a dropdown on every device operation. The list comes from the hidden Get Managed Device Options operation: up to 200 devices as "name [id]", one page. A bare managed device ID still works, so existing playbooks are unchanged.
- Every parameter has a tooltip.

## 2.0.0

Rebuild of the 1.0.0 stock connector to the v2 quality bar. Application permissions only (client credentials); the delegated sign-in of 1.0.0 is removed.

- Pydantic input and output models for all 21 operations (`typed/models.py`, `ACTION_INPUTS`, `OPERATION_MODELS`). Inputs are validated before any network call; managedDeviceId must be a GUID.
- Every error status is an error. The 1.0.0 stock returned `{"message": "Not Found"}` as a success for a 404.
- Graph paging on the device list (`@odata.nextLink`); 429 retry honouring Retry-After; one token refresh on 401 so a rotated client secret is picked up after re-entry.
- Action request bodies follow the Graph action contract (clean_windows_device, windows_defender_scan, delete_user_from_shared_apple_device, update_windows_device_account).
- New `execute_api_request`: read-only GET under /deviceManagement/ only; error statuses are returned as data.
- Destructive actions (retire, wipe, clean_windows_device, delete_user_from_shared_apple_device, remote_lock, bypass_activation_lock, update_windows_device_account) are not run live by the lab suite; they are covered offline only.
- Offline suite against a loopback Graph (paging, 401 refresh, 403, 429, body shapes, validation, coverage gate). Mocks: live captures (empty tenant list, 404 and route-400 envelopes) and labelled synthetic mocks.
- Two use-case playbooks: inventory check, and device lookup with a sync request. Live on the lab: the empty-inventory branch and the device-not-found branch. The device-present and sync branches are offline only.
