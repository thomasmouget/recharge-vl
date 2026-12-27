"""Recharge VL 0.0.9 : test d'installation.

Le seul appel vers Home Assistant est une lecture (GET /api/config).
Ce fichier ne contient aucun moyen d'envoyer un ordre.
"""

import html
import json
import os
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "0.0.9"
PORT = 8099
URL_CONFIG = "http://supervisor/core/api/config"
# Seul le Supervisor (Ingress) et la machine elle-même peuvent ouvrir la page.
ADRESSES_ADMISES = {"172.30.32.2", "127.0.0.1"}
FICHIER_DEMARRAGES = Path("/data/demarrages.json")


def noter_demarrage(fichier: Path) -> dict:
    """Ajoute un démarrage au fichier persistant et renvoie son contenu."""
    maintenant = datetime.now().isoformat(timespec="seconds")
    try:
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
        nombre, premier = int(donnees["nombre"]), str(donnees["premier"])
    except (OSError, ValueError, KeyError, TypeError):
        nombre, premier = 0, maintenant
    donnees = {"nombre": nombre + 1, "premier": premier, "dernier": maintenant}
    provisoire = fichier.with_suffix(".tmp")
    provisoire.write_text(json.dumps(donnees), encoding="utf-8")
    provisoire.replace(fichier)
    return donnees


def lire_version_ha(url: str, jeton: str) -> str:
    """Lit la version de Home Assistant. Lève une exception en cas d'échec."""
    requete = urllib.request.Request(url, headers={"Authorization": f"Bearer {jeton}"})
    with urllib.request.urlopen(requete, timeout=5) as reponse:
        return str(json.load(reponse)["version"])


def controles(demarrages: dict | None, url: str, jeton: str) -> list[tuple[str, bool, str]]:
    resultat = [("Page affichée", True, f"Recharge VL {VERSION}")]
    try:
        resultat.append(("Home Assistant joignable", True, f"Version {lire_version_ha(url, jeton)}"))
    except Exception as erreur:  # la page doit s'afficher même si la lecture échoue
        print(f"Lecture de Home Assistant impossible : {type(erreur).__name__}")
        resultat.append(("Home Assistant joignable", False, "Lecture impossible, voir le journal"))
    if demarrages is None:
        resultat.append(("Données conservées", False, "Écriture impossible, voir le journal"))
    elif demarrages["nombre"] == 1:
        resultat.append(("Données conservées", True, "Écriture réussie, à confirmer après un redémarrage"))
    else:
        resultat.append(("Données conservées", True, f"{demarrages['nombre']} démarrages retrouvés"))
    return resultat


STYLE = """
:root{color-scheme:light}*{box-sizing:border-box}
body{margin:0;background:#F4F6F8;color:#0F172A;font:16px/1.45 Inter,system-ui,sans-serif}
main{max-width:460px;margin:0 auto;padding:28px 18px}
h1{font-size:30px;line-height:1.15;letter-spacing:-.02em;margin:6px 0 20px}
.sur{color:#5B6474;font-weight:600;font-size:14px}
ul{list-style:none;margin:0;padding:4px 18px;background:#fff;border-radius:20px}
li{display:flex;gap:14px;align-items:center;padding:16px 0}li+li{border-top:1px solid #E8ECF0}
.p{flex:none;width:30px;height:30px;border-radius:50%;display:grid;place-items:center;font-weight:700}
.ok .p{background:#BFEBD2;color:#0B5D36}.ko .p{background:#FBD5D5;color:#9B1C1C}
b{display:block}small{color:#5B6474;font-size:14px}
p{color:#5B6474;font-size:14px;margin:18px 4px}
"""


def page(liste: list[tuple[str, bool, str]]) -> str:
    titre = "Installation réussie" if all(ok for _, ok, _ in liste) else "Installation incomplète"
    lignes = "".join(
        f'<li class="{"ok" if ok else "ko"}"><span class="p">{"✓" if ok else "!"}</span>'
        f"<span><b>{html.escape(nom)}</b><small>{html.escape(detail)}</small></span></li>"
        for nom, ok, detail in liste
    )
    return (
        '<!doctype html><html lang="fr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Recharge VL</title><style>{STYLE}</style></head><body><main>"
        f'<div class="sur">Test d\'installation</div><h1>{titre}</h1><ul>{lignes}</ul>'
        "<p>Cette version n'envoie aucun ordre, ni à la borne ni à la voiture.</p>"
        "</main></body></html>"
    )


class Gestionnaire(BaseHTTPRequestHandler):
    demarrages: dict | None = None
    url = URL_CONFIG
    jeton = ""

    def do_GET(self) -> None:
        if self.client_address[0] not in ADRESSES_ADMISES:
            self.send_error(403)
            return
        if self.path.split("?")[0] != "/":
            self.send_error(404)
            return
        corps = page(controles(self.demarrages, self.url, self.jeton)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *_args) -> None:
        """Pas de ligne de journal à chaque affichage."""


def main() -> None:
    Gestionnaire.jeton = os.environ.get("SUPERVISOR_TOKEN", "")
    try:
        Gestionnaire.demarrages = noter_demarrage(FICHIER_DEMARRAGES)
    except OSError as erreur:
        print(f"Écriture des données impossible : {erreur}")
    print(f"Recharge VL {VERSION} démarrée, lecture seule, aucun ordre envoyé.")
    ThreadingHTTPServer(("0.0.0.0", PORT), Gestionnaire).serve_forever()


if __name__ == "__main__":
    main()
