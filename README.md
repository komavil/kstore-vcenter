<h1><picture><source media="(prefers-color-scheme: dark)" srcset="docs/logo/kstore-vcenter-logo-sombre.svg"><img src="docs/logo/kstore-vcenter-logo-clair.svg" alt="kstore vCenter Plugin" height="64"></picture></h1>

**by [Komavil](https://komavil.eu)** · [GitHub](https://github.com/komavil) · [YouTube](https://www.youtube.com/@komavil)

**Manage [kstore](https://github.com/komavil/kstore) storage from the vSphere Client.** Alpha version.

[Version française](README.fr.md)

| kstore systems | Datastores |
|---|---|
| ![kstore systems](docs/screenshots/systems-en-dark.png) | ![Datastores](docs/screenshots/datastores-en-dark.png) |

## Download

[Latest release](https://github.com/komavil/kstore-vcenter/releases/latest)

| Machine | File |
|---|---|
| VMware | `kstore-vcenter-<version>.ova` |
| Other hypervisor, physical server | `kstore-vcenter-<version>-amd64.iso` |
| Settings prepared in advance (optional) | `kstore-vcenter-setup.html` |

Requires vCenter 8.0 U3. After installation, the screen shows the address to open and a code to create the administrator; then add your
vCenter.

## Features

- **Overview**: kstore systems, capacity, history, alerts
- **Datastores**: NFS and VMFS (iSCSI), create, grow, delete
- **Snapshots**: by hand or scheduled, restore
- **Space reclamation** on VMFS
- **ESXi hosts**: recommended settings checked, then applied
- **Deployment** of kstore, alone or as a cluster, on vSphere, Dell (iDRAC 9) and HPE (iLO 5 / 6)
- **Sign-in**: local accounts, Active Directory, Keycloak, Entra ID, two-factor authentication
- **Backup** of the application, encrypted, by hand or scheduled
- **Updates** with automatic return to the previous version
- **Theme**: light or dark
- **Languages**: English, French

## Documentation

[Network ports](docs/ports.en.md) · [Build](docs/building.md) · [Changelog](CHANGELOG.md)

## License

[AGPL-3.0-or-later](LICENSE) — Gregory Roche and Claude Code.

> **Artificial intelligence is amazing — don't trust it.** Written with the help of an AI: check your backups 😊
