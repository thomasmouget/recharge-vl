"""La page et ses adresses, toutes relatives : Home Assistant l'affiche derrière une adresse changeante."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from application import Application

# Seul le Supervisor (Ingress) et la machine elle-même peuvent ouvrir la page.
ADRESSES_ADMISES = {"172.30.32.2", "127.0.0.1"}
STATIQUE = Path(__file__).resolve().parent / "statique"
FICHIERS = {"/": ("index.html", "text/html; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/inter.woff2": ("inter.woff2", "font/woff2"),
            "/space-grotesk.woff2": ("space-grotesk.woff2", "font/woff2")}
VUES = {"accueil", "habituel", "semaine", "diagnostic", "pilotage"}
ACTIONS = {"trajet", "confirmer", "confirmer_semaine", "niveau", "relancer", "apercu", "telephone", "essai", "habituel", "distance", "piloter"}
TAILLE_MAX = 4096
SECURITE = {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


def serveur_web(application: Application, port: int, adresse: str = "0.0.0.0") -> ThreadingHTTPServer:
    class Page(BaseHTTPRequestHandler):
        def _repondre(self, code: int, corps: bytes, genre: str, cache: str = "no-store") -> None:
            self.send_response(code)
            for nom, valeur in {"Content-Type": genre, "Content-Length": str(len(corps)), "Cache-Control": cache,
                                **SECURITE}.items():
                self.send_header(nom, valeur)
            self.end_headers()
            self.wfile.write(corps)

        def _json(self, code: int, valeur: dict) -> None:
            self._repondre(code, json.dumps(valeur, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _calculer(self, fonction, nom: str, valeurs: dict) -> None:
            try:
                self._json(200, fonction(nom, valeurs))
            except ValueError as erreur:
                self._json(400, {"erreur": str(erreur)})
            except Exception as erreur:  # noqa: BLE001 : la page doit recevoir une réponse
                print(f"Page « {nom} » : {type(erreur).__name__} {erreur}")
                self._json(500, {"erreur": "erreur interne, voir le journal de l'extension"})

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            nom = url.path.removeprefix("/api/")
            if self.client_address[0] not in ADRESSES_ADMISES:
                self._json(403, {"erreur": "accès refusé"})
            elif url.path in FICHIERS:
                fichier, genre = FICHIERS[url.path]
                cache = "max-age=604800" if fichier.endswith("woff2") else "no-cache"
                self._repondre(200, (STATIQUE / fichier).read_bytes(), genre, cache)
            elif url.path.startswith("/api/") and nom in VUES:
                self._calculer(application.voir, nom, dict(parse_qsl(url.query)))
            else:
                self._json(404, {"erreur": "adresse inconnue"})

        def do_POST(self) -> None:
            nom = urlsplit(self.path).path.removeprefix("/api/")
            taille = self.headers.get("Content-Length", "")
            # L'en-tête empêche un autre site d'agir à travers le navigateur.
            if self.client_address[0] not in ADRESSES_ADMISES or self.headers.get("X-Recharge") != "1":
                self.close_connection = True
                return self._json(403, {"erreur": "accès refusé"})
            if nom not in ACTIONS:
                return self._json(404, {"erreur": "adresse inconnue"})
            if not taille.isdigit() or int(taille) > TAILLE_MAX:
                return self._json(413, {"erreur": "demande trop longue"})
            try:
                corps = json.loads(self.rfile.read(int(taille)))
            except ValueError:
                corps = None
            if not isinstance(corps, dict):
                return self._json(400, {"erreur": "demande illisible"})
            self._calculer(application.faire, nom, corps)

        def log_message(self, *_args) -> None:
            """Pas de ligne de journal à chaque rafraîchissement."""

    return ThreadingHTTPServer((adresse, port), Page)
