---
title: "Microsoft Intune (v2): evidence"
weight: 1
---

The Intune connector ingests enrolled-device compliance alerts. The inventory
check playbook lists the devices. The playbook run on this page used a mock
Microsoft service, not a real tenant.

The connector's Configurations tab with the M365 Intune Lab v2 configuration
selected.

<!-- step: ev01-01-configuration -->
![intune-01-configuration](intune-01-configuration.png?height=600px)

The enrolled-device compliance alert in the Alerts module, with its mapped
type and status and its `intune-` source identifier.

The Intune - Inventory check run, FINISHED, against a mock Microsoft service.

<!-- step: ev01-04-usecase-run -->
![intune-04-usecase-run](intune-04-usecase-run.png?height=600px)

The OUTPUT pane of the List Devices step, the device inventory from the mock
service.

<!-- step: ev01-05-step-output -->
![intune-05-step-output](intune-05-step-output.png?height=600px)

The ingested alert, with its mapped type, status and source ID.

<!-- step: ev01-03-ingested-alert -->
![intune-03-ingested-alert](intune-03-ingested-alert.png?height=600px)
