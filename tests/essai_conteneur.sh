#!/bin/sh
# Construit l'extension comme le fait le Supervisor, puis l'essaie face à un faux Supervisor.
set -eu
cd "$(dirname "$0")/.."
RESEAU=rvl-essai; DONNEES=$(mktemp -d)
nettoyer() { docker rm -f rvl-app rvl-sup >/dev/null 2>&1 || true; docker network rm $RESEAU >/dev/null 2>&1 || true; }
nettoyer; [ "${GARDER:-}" ] || trap nettoyer EXIT
(cd recharge_vl && docker buildx build . --tag rvl:essai --file Dockerfile --platform linux/amd64 --pull --load \
  --label io.hass.type=app --build-arg BUILD_VERSION=0.0.9 --build-arg BUILD_ARCH=amd64)
docker network create --subnet 172.30.32.0/23 $RESEAU >/dev/null
docker run -d --name rvl-sup --network $RESEAU --ip 172.30.32.2 --network-alias supervisor -p 127.0.0.1:18080:80 \
  -v "$PWD/tests/faux_superviseur.py:/s.py:ro" --entrypoint python3 rvl:essai /s.py >/dev/null
docker run -d --init --name rvl-app --network $RESEAU --network-alias recharge-vl -e SUPERVISOR_TOKEN=jeton-essai \
  -v "$DONNEES:/data" rvl:essai >/dev/null
sleep 5
voir() { curl -fsS http://127.0.0.1:18080/api/hassio_ingress/essai/; }
voir | grep -q "Installation réussie" && echo "OK  page affichée par Ingress, Home Assistant lu"
docker restart rvl-app >/dev/null; sleep 5
voir | grep -q "2 démarrages retrouvés" && echo "OK  données conservées après redémarrage"
CODE=$(docker run --rm --network $RESEAU --entrypoint python3 rvl:essai -c '
import urllib.request, urllib.error
try: print(urllib.request.urlopen("http://recharge-vl:8099/").status)
except urllib.error.HTTPError as e: print(e.code)')
[ "$CODE" = 403 ] && echo "OK  accès refusé hors Ingress"
curl -fsS http://127.0.0.1:18080/requetes | grep -Eq '^\["/core/api/config"(, "/core/api/config")*\]$' && echo "OK  seules des lectures reçues"
docker logs rvl-app 2>&1 | tail -4
