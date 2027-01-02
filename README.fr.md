<h1><picture><source media="(prefers-color-scheme: dark)" srcset="docs/logo/kstore-vcenter-logo-sombre.svg"><img src="docs/logo/kstore-vcenter-logo-clair.svg" alt="kstore vCenter Plugin" height="64"></picture></h1>

**by [Komavil](https://komavil.eu)** · [GitHub](https://github.com/komavil) · [YouTube](https://www.youtube.com/@komavil)

**Gérer le stockage [kstore](https://github.com/komavil/kstore) depuis le vSphere Client.** Version alpha.

[English version](https://github.com/komavil/kstore-vcenter#readme)

| Systèmes kstore | Datastores |
|---|---|
| ![Systèmes kstore](docs/screenshots/systems-fr-dark.png) | ![Datastores](docs/screenshots/datastores-fr-dark.png) |

## Télécharger

[Dernière version](https://github.com/komavil/kstore-vcenter/releases/latest)

| Machine | Fichier |
|---|---|
| VMware | `kstore-vcenter-<version>.ova` |
| Autre hyperviseur, serveur physique | `kstore-vcenter-<version>-amd64.iso` |
| Réglages préparés à l'avance (facultatif) | `kstore-vcenter-setup.html` |

Il faut vCenter 8.0 U3. Après l'installation, l'écran affiche l'adresse à ouvrir et un code pour créer l'administrateur ; ajoutez ensuite
votre vCenter.

## Fonctions

- **Vue d'ensemble** : systèmes kstore, capacité, historique, alertes
- **Datastores** : NFS et VMFS (iSCSI), créer, agrandir, supprimer
- **Snapshots** : à la main ou planifiés, restauration
- **Récupération d'espace** sur VMFS
- **Hôtes ESXi** : réglages conseillés vérifiés, puis appliqués
- **Déploiement** de kstore, seul ou en cluster, sur vSphere, Dell (iDRAC 9) et HPE (iLO 5 / 6)
- **Connexion** : comptes locaux, Active Directory, Keycloak, Entra ID, double authentification
- **Sauvegarde** de l'application, chiffrée, à la main ou planifiée
- **Mises à jour** avec retour automatique à l'ancienne version
- **Thème** : clair ou sombre
- **Langues** : français, anglais

## Documentation

[Ports réseau](docs/ports.md) · [Construire](docs/building.md) (en anglais) · [Journal des versions](CHANGELOG.md) (en anglais)

## Licence

[AGPL-3.0-or-later](LICENSE) — Gregory Roche et Claude Code.

> **L'intelligence artificielle est formidable, ne lui faites pas confiance.** Écrit avec l'aide d'une IA : vérifiez vos sauvegardes 😊
