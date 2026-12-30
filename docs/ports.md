# kstore vCenter Plugin — Ports et flux réseau

L'appliance n'écoute que sur 443/TCP, plus 22/TCP pendant un accès système ouvert avec SSH. Le navigateur du vSphere Client ne la joint pas : il passe par le proxy de vCenter. Les flux ESXi → kstore et ceux du cluster HA sont ouverts par kstore.

### Plugin et un kstore

![Plugin et un kstore](images/ports-seul-fr.svg)

### Plugin et un cluster HA kstore

NFS et iSCSI vers l'adresse du cluster, portée par le nœud actif. vCenter et vSphere Client : comme pour un seul kstore.

![Plugin et un cluster HA kstore](images/ports-ha-fr.svg)

### Déploiement d'un kstore

Par le plugin : en VM (OVA) ou sur un serveur physique par sa BMC.

![Déploiement d'un kstore](images/ports-deploiement-fr.svg)

### Connexions et alertes de l'administration

Facultatif, selon les réglages (Accès et sécurité, Alertes, Journaux). Le plugin du vSphere Client n'en dépend pas.

![Connexions et alertes de l'administration](images/ports-administration-fr.svg)

_TCP ━━ · UDP ╍╍ · Autre (série, Bluetooth, local…) ┈┈ — la flèche part de qui ouvre la connexion ; pastille en tirets : optionnel._

## Flux

| Source → Destination | Port | Protocole |
|---|---|---|
| Navigateur (page d'administration) → Appliance du plugin | 443 | TCP |
| Navigateur (page d'administration) → Appliance du plugin _(optionnel)_ — SSH de root, seulement pendant un accès système ouvert avec SSH | 22 | TCP |
| Navigateur (vSphere Client) → vCenter Server | 443 | TCP |
| vCenter Server → Appliance du plugin — manifeste, vues et API du plugin relayées | 443 | TCP |
| Appliance du plugin → vCenter Server — SDK vSphere, esxcli relayé, import OVA, enregistrement | 443 | TCP |
| Appliance du plugin → kstore (management de chaque nœud) — API kstore, jeton de rôle vsphere | 443 | TCP |
| Hôtes ESXi (VMkernel de stockage) → kstore (adresse de stockage ou du cluster) _(optionnel)_ — datastores NFS | 111, 2049, 20048 | TCP |
| Hôtes ESXi (VMkernel de stockage) → kstore (adresse de stockage ou du cluster) _(optionnel)_ — datastores NFS | 111, 2049, 20048 | UDP |
| Hôtes ESXi (VMkernel de stockage) → kstore (adresse de stockage ou du cluster) _(optionnel)_ — datastores VMFS (iSCSI) | 3260 | TCP |
| Hôtes ESXi → kstore _(optionnel)_ — NVMe/TCP de kstore, non utilisé par le plugin | 4420 | TCP |
| Appliance du plugin → Hôte ESXi cible _(optionnel)_ — déploiement en VM : disques de l'OVA (bail NFC) | 443 | TCP |
| Appliance du plugin → BMC (iDRAC / iLO) _(optionnel)_ — serveurs physiques : Redfish (port réglable) | 443 | TCP |
| BMC (iDRAC / iLO) → Appliance du plugin _(optionnel)_ — serveurs physiques : ISO en média virtuel | 443 | TCP |
| Appliance du plugin → api.github.com, github.com, release-assets.githubusercontent.com _(optionnel)_ — images du socle et du plugin, OVA kstore, attestation (ou miroir) | 443 | TCP |
| Appliance du plugin → Bases de failles (Debian, OSV) _(optionnel)_ — security-tracker.debian.org, api.osv.dev ; après accord, ou import par fichier | 443 | TCP |
| Appliance du plugin → Serveur syslog _(optionnel)_ — journaux du système (kstore-vcenter.syslog) et journal d'audit (page Journaux) | 514 | UDP |
| Appliance du plugin → Serveur syslog _(optionnel)_ — journal d'audit (page Journaux) | 514 | TCP |
| Appliance du plugin → Serveur syslog _(optionnel)_ — journal d'audit, syslog sur TLS | 6514 | TCP |
| Appliance du plugin → Fournisseur d'identité OIDC _(optionnel)_ — administration ; ou port écrit dans l'URL | 443 | TCP |
| Appliance du plugin → Contrôleurs de domaine Active Directory _(optionnel)_ — administration : LDAPS | 636 | TCP |
| Appliance du plugin → Contrôleurs de domaine Active Directory _(optionnel)_ — administration : StartTLS | 389 | TCP |
| Appliance du plugin → Serveur SMTP _(optionnel)_ — alertes par e-mail | 587, 465, 25 | TCP |
| Appliance du plugin → Serveur HTTPS indiqué dans l'assistant _(optionnel)_ — OVA kstore par URL ; ou port écrit dans l'URL | 443 | TCP |
| Appliance du plugin → Serveurs DNS _(optionnel)_ — si des noms sont utilisés | 53 | UDP |
| Appliance du plugin → Serveurs DNS _(optionnel)_ — si des noms sont utilisés | 53 | TCP |
| Appliance du plugin → Serveurs NTP _(optionnel)_ — recommandé | 123 | UDP |
| Serveur DHCP → Appliance du plugin _(optionnel)_ — propriété OVF kstore-vcenter.ip vide | 67 → 68 | UDP |
| Appliance du plugin → Destination des sauvegardes (NAS) _(optionnel)_ — sauvegarde de l'application vers SMB | 445 | TCP |
| Appliance du plugin → Destination des sauvegardes (NAS) _(optionnel)_ — sauvegarde vers NFS v3 (mountd selon le serveur) | 111, 2049, 20048 | TCP |
| Appliance du plugin → Destination des sauvegardes (NAS) _(optionnel)_ — sauvegarde vers SFTP (port réglable) | 22 | TCP |
| Nœud kstore → Nœud pair _(optionnel)_ — cluster HA : réplication DRBD | 7789 | TCP |
| Nœud kstore → Nœud pair _(optionnel)_ — cluster HA : surveillance mutuelle | 7795 | UDP |
| Nœud kstore → Témoin _(optionnel)_ — mode actif / actif de kstore | 7796 | UDP |

**À savoir**

- Pare-feu de l'appliance : entrée refusée sauf 443/TCP et réponses DHCP ; aucun serveur SSH (système immuable : accès de maintenance à la console de la VM seulement).
- Ports HA réglables dans kstore (port_drbd, port_ha, port_temoin) ; le plugin crée des clusters actif / passif.

_Logos : Simple Icons (CC0). Les noms et logos cités sont des marques de leurs propriétaires respectifs, utilisés pour désigner les produits._

_Généré par tools/docs/schema-ports.py à partir de tools/docs/ports_data.py._
