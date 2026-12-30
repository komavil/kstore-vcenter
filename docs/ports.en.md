# kstore vCenter Plugin — Ports and network flows

The appliance listens on 443/TCP only, plus 22/TCP while system access is open with SSH. The vSphere Client browser does not reach it: it goes through the vCenter proxy. ESXi → kstore and HA cluster flows are opened by kstore.

### Plugin and one kstore

![Plugin and one kstore](images/ports-seul-en.svg)

### Plugin and a kstore HA cluster

NFS and iSCSI to the cluster address, carried by the active node. vCenter and vSphere Client: same as for one kstore.

![Plugin and a kstore HA cluster](images/ports-ha-en.svg)

### kstore deployment

By the plugin: as a VM (OVA) or on a physical server through its BMC.

![kstore deployment](images/ports-deploiement-en.svg)

### Administration sign-in and alerts

Optional, depending on the settings (Access and security, Alerts, Logs). The vSphere Client plugin does not depend on them.

![Administration sign-in and alerts](images/ports-administration-en.svg)

_TCP ━━ · UDP ╍╍ · Other (serial, Bluetooth, local…) ┈┈ — the arrow starts from who opens the connection ; dashed badge: optional._

## Flows

| Source → Destination | Port | Protocol |
|---|---|---|
| Browser (administration page) → Plugin appliance | 443 | TCP |
| Browser (administration page) → Plugin appliance _(optional)_ — root SSH, only while system access is open with SSH | 22 | TCP |
| Browser (vSphere Client) → vCenter Server | 443 | TCP |
| vCenter Server → Plugin appliance — plugin manifest, relayed views and API | 443 | TCP |
| Plugin appliance → vCenter Server — vSphere SDK, relayed esxcli, OVA import, registration | 443 | TCP |
| Plugin appliance → kstore (management of each node) — kstore API, vsphere role token | 443 | TCP |
| ESXi hosts (storage VMkernel) → kstore (storage or cluster address) _(optional)_ — NFS datastores | 111, 2049, 20048 | TCP |
| ESXi hosts (storage VMkernel) → kstore (storage or cluster address) _(optional)_ — NFS datastores | 111, 2049, 20048 | UDP |
| ESXi hosts (storage VMkernel) → kstore (storage or cluster address) _(optional)_ — VMFS datastores (iSCSI) | 3260 | TCP |
| ESXi hosts → kstore _(optional)_ — kstore NVMe/TCP, not used by the plugin | 4420 | TCP |
| Plugin appliance → Target ESXi host _(optional)_ — VM deployment: OVA disks (NFC lease) | 443 | TCP |
| Plugin appliance → BMC (iDRAC / iLO) _(optional)_ — physical servers: Redfish (port can be set) | 443 | TCP |
| BMC (iDRAC / iLO) → Plugin appliance _(optional)_ — physical servers: ISO as virtual media | 443 | TCP |
| Plugin appliance → api.github.com, github.com, release-assets.githubusercontent.com _(optional)_ — base and plugin images, kstore OVAs, attestation (or a mirror) | 443 | TCP |
| Plugin appliance → Vulnerability databases (Debian, OSV) _(optional)_ — security-tracker.debian.org, api.osv.dev; once allowed, or file import | 443 | TCP |
| Plugin appliance → Syslog server _(optional)_ — system logs (kstore-vcenter.syslog) and audit log (Logs page) | 514 | UDP |
| Plugin appliance → Syslog server _(optional)_ — audit log (Logs page) | 514 | TCP |
| Plugin appliance → Syslog server _(optional)_ — audit log, syslog over TLS | 6514 | TCP |
| Plugin appliance → OIDC identity provider _(optional)_ — administration; or the port in the URL | 443 | TCP |
| Plugin appliance → Active Directory domain controllers _(optional)_ — administration: LDAPS | 636 | TCP |
| Plugin appliance → Active Directory domain controllers _(optional)_ — administration: StartTLS | 389 | TCP |
| Plugin appliance → SMTP server _(optional)_ — e-mail alerts | 587, 465, 25 | TCP |
| Plugin appliance → HTTPS server given in the wizard _(optional)_ — kstore OVA from a URL; or the port in the URL | 443 | TCP |
| Plugin appliance → DNS servers _(optional)_ — if names are used | 53 | UDP |
| Plugin appliance → DNS servers _(optional)_ — if names are used | 53 | TCP |
| Plugin appliance → NTP servers _(optional)_ — recommended | 123 | UDP |
| DHCP server → Plugin appliance _(optional)_ — OVF property kstore-vcenter.ip left empty | 67 → 68 | UDP |
| Plugin appliance → Backup destination (NAS) _(optional)_ — application backup to SMB | 445 | TCP |
| Plugin appliance → Backup destination (NAS) _(optional)_ — backup to NFS v3 (mountd depends on the server) | 111, 2049, 20048 | TCP |
| Plugin appliance → Backup destination (NAS) _(optional)_ — backup to SFTP (port can be set) | 22 | TCP |
| kstore node → Peer node _(optional)_ — HA cluster: DRBD replication | 7789 | TCP |
| kstore node → Peer node _(optional)_ — HA cluster: mutual monitoring | 7795 | UDP |
| kstore node → Witness _(optional)_ — kstore active / active mode | 7796 | UDP |

**Good to know**

- Appliance firewall: inbound denied except 443/TCP and DHCP replies; no SSH server (immutable system: maintenance access on the VM console only).
- HA ports can be changed in kstore (port_drbd, port_ha, port_temoin); the plugin creates active / passive clusters.

_Logos: Simple Icons (CC0). Names and logos shown are trademarks of their respective owners, used to identify the products._

_Generated by tools/docs/schema-ports.py from tools/docs/ports_data.py._
