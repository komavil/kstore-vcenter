#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Réglages de l'image de l'appli kstore-vcenter, exécutés dans la racine de construction (chroot, socle dessous) par
# build-appli.sh. Usage : configurer-systeme.sh <version>
# Tout ce qui est écrit ici part dans l'image de l'appli : seulement des fichiers à elle. Les fichiers du socle qu'elle
# remplace sont ceux de socle/repris ; nom, fuseau, réseau et /etc/hosts viennent de la configuration signée, appliquée
# à chaque démarrage (kstore-vcenter-socle-config). Comptes : sysusers.d/kstore-vcenter.conf (service kstore-vcenter, uid/gid 950, sans shell ni
# mot de passe).
set -e
V="$1"
chown -R root:root /usr/lib/kstore-vcenter /usr/lib/kstore-vcenter-socle /etc/nftables.conf
chmod -R u=rwX,go=rX /usr/lib/kstore-vcenter /usr/lib/kstore-vcenter-socle
chmod 644 /etc/nftables.conf
systemd-sysusers /usr/lib/sysusers.d/kstore-vcenter.conf
# état de l'appli (persistant : disque de données, SOCLE_PERSISTE) ; droits remis à chaque démarrage par kstore-vcenter-premier
mkdir -p /etc/kstore-vcenter /var/lib/kstore-vcenter /var/lib/kstore-vcenter-coupure
chmod 700 /etc/kstore-vcenter /var/lib/kstore-vcenter-coupure
chmod 755 /var/lib/kstore-vcenter
# unités communes (service, moteur root, configuration, coupure sur faille) fabriquées par ksocle : la commande rend celles à activer
UNITES="$(kstore-vcenter-ctl unites /etc/systemd/system)"
systemctl enable $UNITES nftables.service
chown root:root /etc/systemd/system/kstore-vcenter*
chmod 644 /etc/systemd/system/kstore-vcenter*.service /etc/systemd/system/kstore-vcenter*.path /etc/systemd/system/kstore-vcenter*.timer
# bannière : /etc/issue minimal, le détail (adresse, empreinte, compte, code de premier accès, secours) est écrit par
# kstore-vcenter-premier dans /etc/issue.d/kstore-vcenter.issue
# sans numéro de version : /etc n'est pas remplacé par la voie « services », un fichier changé ici l'écarterait à chaque version
printf '\nkstore vCenter Plugin \\l\n' > /etc/issue
mkdir -p /etc/issue.d
printf '\nInterface : https://\\4/\n\n' > /etc/issue.d/kstore-vcenter.issue
# aucun exécutable setuid ajouté au socle
chmod u-s,g-s /usr/lib/openssh/ssh-keysign
