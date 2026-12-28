#!/bin/sh
# Construit l'extension comme le fait le Supervisor, puis l'essaie face à un faux Supervisor.
set -eu
cd "$(dirname "$0")/.."
RESEAU=rvl-essai; DONNEES=$(mktemp -d)
nettoyer() { docker rm -f rvl-app rvl-sup >/dev/null 2>&1 || true; docker network rm $RESEAU >/dev/null 2>&1 || true; }
nettoyer; [ "${GARDER:-}" ] || trap nettoyer EXIT
(cd recharge_vl && docker buildx build . --tag rvl:essai --file Dockerfile --platform linux/amd64 --pull --load \
  --label io.hass.type=app --build-arg BUILD_VERSION=0.0.11 --build-arg BUILD_ARCH=amd64)
docker network create --subnet 172.30.32.0/23 $RESEAU >/dev/null
docker run -d --name rvl-sup --network $RESEAU --ip 172.30.32.2 --network-alias supervisor -p 127.0.0.1:18080:80 \
  -v "$PWD/tests/faux_ha.py:/s.py:ro" --entrypoint python3 rvl:essai -u /s.py >/dev/null
docker run -d --init --name rvl-app --network $RESEAU --network-alias recharge-vl -e SUPERVISOR_TOKEN=jeton-essai \
  -v "$DONNEES:/data" rvl:essai >/dev/null
sleep 5
voir() { curl -fsS "http://127.0.0.1:18080/api/hassio_ingress/essai/$1"; }
voir "" | grep -q "app.js" && echo "OK  page affichée par Ingress"
voir api/accueil | grep -q '"pilotage": "observation"' && echo "OK  borne et voiture lues, mode observation"
voir inter.woff2 | wc -c | grep -q 49084 && echo "OK  polices servies par l'extension"
[ -s "$DONNEES/donnees.json" ] && docker restart rvl-app >/dev/null; sleep 5
voir api/diagnostic | grep -o "démarrage de la version" | wc -l | grep -q 2 && echo "OK  journal conservé après redémarrage"
CODE=$(docker run --rm --network $RESEAU --entrypoint python3 rvl:essai -c '
import urllib.request, urllib.error
try: print(urllib.request.urlopen("http://recharge-vl:8099/").status)
except urllib.error.HTTPError as e: print(e.code)')
[ "$CODE" = 403 ] && echo "OK  accès refusé hors Ingress"
docker exec rvl-app python3 -c "import ssl; assert ssl.create_default_context().cert_store_stats()['x509_ca']" && echo "OK  certificats présents pour les services de carte"
curl -fsS http://127.0.0.1:18080/requetes | grep -q '"interdites": \[\]' && echo "OK  seules des lectures reçues"
docker logs rvl-app 2>&1 | tail -4
