# Microsoft Intune v2 - FortiSOAR connector

Microsoft Intune managed devices over Microsoft Graph (application permissions). Lists and reads managed
devices, runs device actions (sync, scan, reboot, retire, wipe and others), and provides a read-only
`execute_api_request` limited to `/deviceManagement`.

## Setting up a test environment

1. Tenant and licences. Intune is included in Microsoft 365 Business Premium and E3/E5. The lab used a
   Microsoft 365 E5 trial tenant.
2. Get a device to manage. The lab did not do this, so device-present coverage is incomplete (see
   step 8). Enrol a Windows 10 or 11 device, joined to Entra ID and enrolled in Intune, or a supported mobile
   device. A Windows Server guest is not an Intune enrolment target, so do not use one.
3. Entra ID > App registrations > New registration (single tenant). Certificates & secrets > New client
   secret.
4. API permissions > Microsoft Graph > Application permissions, then Grant admin consent:
   - `DeviceManagementManagedDevices.Read.All` for listing and reading devices.
   - `DeviceManagementManagedDevices.ReadWrite.All` for device actions.
   - `DeviceManagementManagedDevices.PrivilegedOperations.All` for wipe, remote lock, activation-lock
     bypass and the other privileged actions.
   - `DeviceManagementConfiguration.Read.All` or `DeviceManagementConfiguration.ReadWrite.All` for the
     configuration-policy operations (`/deviceManagement/configurationPolicies`). These are the Microsoft
     Graph names. The lab app holds the ReadWrite role, but the read-only operations were not separately
     checked against a Read-only app.
   Graph names the missing role in a 403, so add roles from that message.
5. Configure the connector: Server URL `https://graph.microsoft.com`, Tenant ID, Client ID, Client Secret,
   Verify SSL on. Run Health Check.
6. Offline tests: `python3 -m venv .venv`, `uv pip install --python .venv/bin/python pytest pyyaml pydantic requests jinja2`,
   then `uv pip install --python .venv/bin/python <framework-checkout>/packaging/fsr_playbooks` (the playbook checks import it),
   then `.venv/bin/python -m pytest -q tests`. The suite uses a loopback Graph fake and runs the playbook and Jinja
   branch checks without a tenant.
7. Live runs: `tools/live_sweep.py` runs every operation; `tools/live_playbooks.py` runs the playbook
   branches on the box. `tools/build_mocks.py` and `tools/build_policy_mocks.py` turn captured responses
   into the mocks. Sanitise captures before they are committed.
8. Known limits. With no enrolled device, `list_managed_devices` returns an empty list. Device operations
   were run only against an id that does not exist, which returns 404 or ResourceNotFound. The device-present
   branches (for example the sync branch) therefore have no live run, and the destructive operations
   (retire, wipe, clean Windows device, remote lock, activation-lock bypass, update Windows device account,
   delete user from a shared Apple device) are tested offline with synthetic mocks only. Do not run them on
   a device you cannot afford to wipe.
