# Microsoft Intune v2 release notes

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
