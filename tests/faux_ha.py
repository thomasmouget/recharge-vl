"""Un faux Home Assistant : répond comme le vrai, et garde la trace de tout ce qu'on lui demande."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

B, V = "exterieur_borne_test_", "exterieur_voiture_test_"
ETATS = {  # noms inventés, fins de noms réelles
    "wallbox": {f"sensor.{B}description_de_l_etat": "Waiting in queue by Eco-Smart", f"select.{B}charge_solaire": "eco_mode",
                f"switch.{B}pause_reprise": "off", f"sensor.{B}puissance_de_charge": "0", f"sensor.{B}energie_ajoutee": "0",
                f"sensor.{B}energie_verte_ajoutee": "3", f"sensor.{B}energie_reseau_ajoutee": "4",
                f"number.{B}courant_de_charge_maximal": "32", f"sensor.{B}courant_de_charge_maximal": "31",
                f"lock.{B}verrou": "unlocked", f"button.{B}reprendre_la_programmation": "unknown", f"sensor.{B}etat_de_charge": "unknown"},
    "renault": {f"sensor.{V}autonomie_de_la_batterie": "119", f"sensor.{V}temperature_de_la_batterie": "unknown",
                f"sensor.{V}batterie": "45", f"sensor.{V}kilometrage": "10000", f"sensor.{V}etat_du_branchement": "plugged",
                f"sensor.{V}etat_de_charge": "waiting_for_current_charge", f"number.{V}niveau_de_charge_cible": "85"},
    "mobile_app": {"device_tracker.telephone_un": "not_home", "device_tracker.telephone_deux": "unavailable"},
}


class FauxHA(BaseHTTPRequestHandler):
    etats = ETATS
    recues: list = []  # (méthode, chemin, corps)
    historique: list = []
    panne = False
    jeton = "jeton-essai"

    def do_GET(self):
        self.recues.append(("GET", urlsplit(self.path).path, parse_qs(urlsplit(self.path).query)))
        if self.panne or self.headers.get("Authorization") != f"Bearer {self.jeton}":
            return self.repondre(502 if self.panne else 401, {})
        if self.path == "/addons/self/info":
            return self.repondre(200, {"result": "ok", "data": {"slug": "abc123_recharge_vl"}})
        if self.path.startswith("/core/api/history/period/"):
            return self.repondre(200, self.historique)
        return self.repondre(404, {})

    def do_POST(self):
        corps = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.recues.append(("POST", self.path, corps))
        if self.panne or self.headers.get("Authorization") != f"Bearer {self.jeton}":
            return self.repondre(502 if self.panne else 401, {})
        if self.path == "/core/api/template" and "zone.home" in corps["template"]:
            return self.repondre(200, [48.123456, 2.654321])
        if self.path == "/core/api/template":
            return self.repondre(200, [[g, e, etat, time.time() - 20, f"Nom de {e}"] for g, x in self.etats.items() for e, etat in x.items()])
        if self.path.startswith("/core/api/services/") and "/notify/" not in self.path:
            self.obeir(self.path.removeprefix("/core/api/services/"), corps)
        return self.repondre(200, [])

    def obeir(self, service, corps):
        """Une borne docile, relue aussitôt."""
        borne, voiture = self.etats["wallbox"], self.etats["renault"]
        if service == "select/select_option":
            borne[corps["entity_id"]] = corps["option"]
        elif service == "switch/turn_on":
            borne[corps["entity_id"]], borne[f"sensor.{B}description_de_l_etat"] = "on", "Charging"
        elif service == "number/set_value":
            voiture[corps["entity_id"]] = str(corps["value"])

    def repondre(self, code, valeur):
        corps = json.dumps(valeur).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *_):
        pass


def ordres(recues: list) -> list:
    """Les ordres reçus : (service, entité, valeur)."""
    return [(r[1].removeprefix("/core/api/services/"), r[2]["entity_id"],
             r[2].get("option", r[2].get("value"))) for r in recues
            if r[1].startswith("/core/api/services/") and "/notify/" not in r[1]]


def interdites(recues: list) -> list:
    """Tout ce qui n'est ni une lecture ni une notification à un téléphone."""
    return [r for r in recues if not (
        r[0] == "GET" and (r[1] == "/addons/self/info" or r[1].startswith("/core/api/history/period/"))
        or r[1] == "/core/api/template" and list(r[2]) == ["template"]
        or r[1].startswith("/core/api/services/notify/mobile_app_"))]


if __name__ == "__main__":  # essai en conteneur : joue aussi le relais Ingress
    import urllib.request

    class Relais(FauxHA):
        def do_GET(self):
            debut = "/api/hassio_ingress/essai"
            if self.path == "/requetes":
                return self.repondre(200, {"interdites": interdites(self.recues), "nombre": len(self.recues)})
            if self.path.startswith(debut):
                with urllib.request.urlopen("http://recharge-vl:8099" + self.path.removeprefix(debut)) as r:
                    corps = r.read()
                self.send_response(200)
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                return self.wfile.write(corps)
            return super().do_GET()

    ThreadingHTTPServer(("0.0.0.0", 80), Relais).serve_forever()
