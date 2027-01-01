#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Démarrage de kstore-vcenter dans l'image Docker : dossiers de données, certificat HTTPS au premier démarrage
# (autosigné, SAN = KVCP_ADRESSE et KVCP_NOMS, empreinte affichée dans le journal), port publié vers vCenter
# (KVCP_PORT_PUBLIE, celui de l'hôte Docker) écrit dans les réglages, puis le service sur 8443.
# Compte administrateur : code de premier accès dans le journal du conteneur (ou KVCP_ADMIN_PASSWORD_FILE) ; accès perdu :
# docker compose exec kstore-vcenter kstore-vcenter-ctl reset-admin
set -eu
umask 077
mkdir -p "$KVCP_ETC" "$KVCP_VAR"
if [ ! -s "$KVCP_ETC/tls/serveur.crt" ] || [ ! -s "$KVCP_ETC/tls/serveur.key" ]; then
  : "${KVCP_ADRESSE:?KVCP_ADRESSE (adresse IP ou nom DNS du plugin vu par vCenter) requise}"
  # shellcheck disable=SC2086
  python3 -P -s -m kvcp.cli tls "$KVCP_ADRESSE" ${KVCP_NOMS:-}
fi
if [ -n "${KVCP_PORT_PUBLIE:-}" ]; then
  python3 -P -s -c 'import sys
from kvcp import config
p = int(sys.argv[1])
if not 1 <= p <= 65535:
    sys.exit("KVCP_PORT_PUBLIE hors limites")
r = config.reglages()
if r.get("port") != p:
    r["port"] = p
    config.ecrire_reglages(r)' "$KVCP_PORT_PUBLIE"
fi
if [ "$#" -gt 0 ]; then
  exec python3 -P -s -m kvcp.cli "$@"
fi
exec python3 -P -s -m kvcp.cli serve --host 0.0.0.0 --port 8443
