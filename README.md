# Microsoft Intune v2 - FortiSOAR connector

Microsoft Intune managed devices over Microsoft Graph (application permissions). Lists and reads managed
devices, runs device actions (sync, scan, reboot, retire, wipe and others), and provides a read-only
`execute_api_request` limited to `/deviceManagement`.

## Prerequisites

Check these before you install the connector. Most "empty list" and 404 results come from a missing item here, not from the connector.

1. **Licence.** The tenant needs an Intune licence (Microsoft 365 Business Premium, E3 or E5, or Intune Plan 1). The endpoint security and device-action operations do nothing without one.
2. **App permissions with admin consent.** These are the Graph application roles listed in step 4 of the setup below. The privileged device actions (wipe, remote lock and the others) need `DeviceManagementManagedDevices.PrivilegedOperations.All` in addition to `ReadWrite.All`.
3. **A managed device.** Every device operation and device-present playbook branch needs at least one device that Intune manages. There are two routes:
   - **Windows 10/11, iOS, Android or macOS:** join the device to Entra ID (or register it) and enrol it in Intune. Automatic enrolment needs the MDM user scope set in Entra ID > Mobility (MDM and WIP), and an Intune licence assigned to the user who signs in.
   - **Windows Server:** Server cannot enrol in Intune directly. It is managed through Microsoft Defender for Endpoint security settings management, which delivers endpoint security policies (antivirus, firewall, attack surface reduction). It does not support the full set of device actions.
4. **Security settings management, for servers or devices managed only by Defender.** All of these must be true:
   - The device is onboarded to Defender for Endpoint.
   - In the Defender portal, Settings > Endpoints > Configuration management > Enforcement scope, "Use MDE to enforce security configuration settings from Intune" is on, and the device's platform (for example Windows Server) is ticked. In pilot mode, the device also needs the `MDE-Management` tag.
   - In the Intune admin center, Endpoint security > Microsoft Defender for Endpoint, "Allow Microsoft Defender for Endpoint to enforce Endpoint Security Configurations" is on, and the connection status is Enabled.
   - On the device, the `dmwappushservice` service (Device Management Wireless Application Protocol push routing) is running and not disabled. Hardened images often disable it. While it is disabled, enrolment never completes, and `HKLM\SOFTWARE\Microsoft\SenseCM` `EnrollmentStatus` stays at `2`. Fix it with `Set-Service dmwappushservice -StartupType Automatic; Start-Service dmwappushservice`, then restart the device.
   - Wait for enrolment. When it succeeds, `EnrollmentStatus` changes, the device appears in Entra ID with "Managed by: MDE", and it appears in Intune > Devices. This can take an hour or more.
5. **Policy targeting.** The endpoint security policies in the playbooks must be assigned to a group that contains the device, or to the device's Entra ID object. A device managed by Defender is targeted through its Entra ID device object.

## Setting up a test environment

1. Tenant and licences. Intune is included in Microsoft 365 Business Premium and E3/E5. The lab used a
   Microsoft 365 E5 trial tenant.
2. Get a device to manage. The lab did not do this, so device-present coverage is incomplete (see
   step 8). Enrol a Windows 10 or 11 device, joined to Entra ID and enrolled in Intune, or a supported mobile
   device. A Windows Server guest cannot enrol in Intune directly. It only gets endpoint security policies through Defender for Endpoint security settings management (Prerequisites, item 4).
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
