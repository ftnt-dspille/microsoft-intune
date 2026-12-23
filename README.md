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
   - The OS is patched to the supported level. Windows Server 2022 needs KB5025230 (April 2023) or any later cumulative update. An unpatched image (RTM build 20348.587) never starts enrolment. Install the latest cumulative update and reboot.
   - "Manage Security settings using Configuration Manager" is off in the same Enforcement scope page.
   - In the Defender portal, Settings > Endpoints > Advanced features, the Microsoft Intune connection is on.
   - The device can reach `*.dm.microsoft.com` (enrolment, check-in and reporting), and its clock is synced.
   - Check progress with `HKLM\SOFTWARE\Microsoft\SenseCM` `EnrollmentStatus`. `2` means never enrolled. Other values are error codes listed in Microsoft's "Troubleshoot security settings management" page (for example 8 or 44 for Intune configuration, 13 or 14 for connectivity, 40 for clock). The MDE Client Analyzer (aka.ms/MDEClientAnalyzerPreview) reports whether the OS is in scope.
   - Wait for enrolment. Most devices enrol within minutes of meeting the prerequisites, but some take up to 24 hours. When it succeeds, the device shows "MDE Enrollment: Success" and "Managed by: MDE" in the Defender portal, and appears in Entra ID and Intune. Policy sync in the Defender portal forces a check-in. Devices otherwise check in every 90 minutes.
5. **Policy targeting.** Assign the endpoint security policies to a device group that contains the device. For devices managed by Defender, use a dynamic group on `managementType` = `MicrosoftSense`, or on `deviceOSType`. The `MDEManaged`/`MDEJoined` labels are deprecated. Since May 2023, rules that use `equals Windows` exclude Windows Server. Assignment filters and user targeting are ignored for these devices. The policy types that apply are antivirus, antivirus exclusions, Defender update controls, Windows Security experience, attack surface reduction rules, EDR, firewall and firewall rules. Intune remote actions such as wipe, restart and sync need a device enrolled in Intune (MDM) and are not available on a Defender-managed server.

## Setting up a test environment

1. Tenant and licences. Intune is included in Microsoft 365 Business Premium and E3/E5. The lab used a
   Microsoft 365 E5 trial tenant.
2. Get a device to manage. Enrol a Windows 10 or 11 device, joined to Entra ID and enrolled in Intune, or a supported mobile
   device. A Windows Server guest cannot enrol in Intune directly. It only gets endpoint security policies
   through Defender for Endpoint security settings management (Prerequisites, item 4). The lab tenant has
   both: a Windows 11 client enrolled in Intune through MDM (account added in Settings, then "Enroll only
   in device management"), and a Windows Server 2022 managed by Defender for Endpoint. The client carries
   the device-present live runs (details, sync); the Server covers the Defender-managed paths.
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
7. Live runs: see "Make targets" below. `tools/build_mocks.py` and `tools/build_policy_mocks.py` turn captured
   responses into the mocks. Sanitise captures before they are committed.
8. Known limits. The lab's Windows Server is Defender-managed (no MDM), so it refuses Intune device
   actions; the device-present runs use the MDM-enrolled Windows client instead (details read, sync
   requested). The empty-inventory branch and the not-found paths ran live before the client enrolled
   and remain covered by those runs. Every destructive operation was live-tested once on the lab's
   disposable MDM-enrolled client (2.1.5, see the release notes): retire, wipe, clean Windows device
   and activation-lock bypass were accepted (204), with retire and wipe removing the tenant record
   and the wipe's in-guest reset observed processing; remote lock, delete user from a shared Apple
   device and update Windows device account were refused by Graph's device service (expected platform
   refusals on a BYOD-enrolled Windows client); the two parameter-requiring operations also proved
   their input validation, failing before any request when called bare. They stay out of the
   recurring live suite because retire and wipe consume the enrollment and a wipe resets the OS;
   the offline synthetic-mock coverage remains.

## Data Ingestion

Intune managed devices become FortiSOAR alerts, through the standard Data Ingestion Wizard collection
(`Init Macros`, `Fetch`, `Ingest` -- see `playbooks/ingestion_spec.py`, whose generated output
`playbooks/ingestion.yaml` is what ships):

- The Fetch playbook reads devices whose MDM sync re-entered the window (`lastSyncDateTime` since the
  watermark) with the connector's read-only `execute_api_request`, so it needs no extra Graph role beyond
  the read permission.
- Create Record upserts on `intune-` plus the device id, so a device that syncs again refreshes the same
  alert in place: the record id, the analyst's own alert status and the workflow state are preserved.
- Severity maps the device compliance state (compliant Low, noncompliant High, unknown/error/conflict
  Medium, notApplicable Low).

The wizard is installed with its schedule disabled; `make ingestion` never enables it.

## Make targets

- `make test`: offline suite with the coverage gate (`COV_MIN`, default 80). No tenant call.
- `make seed INSTANCE=<alias> INTUNE_PARAMS=<local json>` (with `LIVE_ENV=<envrun file>` for the app
  credentials): creates or finds one scratch group and one scratch firewall policy and writes
  `scratch/seed.json` (gitignored). The parameter file holds the lab values (template id, test IP, placeholder
  device id and name, name prefix, and the real managed-device ids for the device-present rows) and never
  goes into the repo.
- `make live INSTANCE=<alias> LIVE_ENV=<envrun file>`: runs `live.yaml` through the shared harness
  (`python -m pyfsr.connector_live`): the read operations, the seeded group and policy operations, the expected
  not-found refusal, the device-present rows on the MDM-enrolled client, and the playbook branches that need
  no removable state. Writes `docs/live-record.json`.
- `make live-lifecycle INSTANCE=<alias> INTUNE_PARAMS=<local json> LIVE_ENV=<envrun file>`: create, assign,
  unassign, read and delete of a per-run scratch policy (`tools/live_lifecycle.py`). The harness cannot chain
  those IDs, so `live.yaml` lists them as not live-testable.
- `make ingestion-spec FSR_FW_SRC=<fsr-playbook-framework checkout> PYFSR_SRC=<pyfsr src>`: regenerates
  `playbooks/ingestion.yaml` from `playbooks/ingestion_spec.py` (never edit the generated file by hand).
- `make ingestion-setup INSTANCE=<alias>`: installs the Data Ingestion wizard collection on the box,
  idempotent, schedule disabled (`tools/ingestion_setup.py`).
- `make ingestion INSTANCE=<alias>`: the live ingestion proof, C1 to C4 (`tools/live_ingestion.py`):
  first pull creates one alert per managed device in the window; a re-pull with nothing new creates no
  record and no duplicate; a sync action on an MDM-enrolled device moves its lastSyncDateTime, the
  re-pull refreshes the SAME alert (record id, analyst status and state kept) and the description's sync
  stamp advances; the data-mapping preview returns a sample, writes no alert and does not move the
  watermark. Needs an MDM-enrolled device that accepts the sync action (the Server refuses it). C1 to C4
  must all pass; the evidence JSON is written under `scratch/` (gitignored).


The exact permission each operation needs, with the requests it makes: [docs/permissions.md](docs/permissions.md).
