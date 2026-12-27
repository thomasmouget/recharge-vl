import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "recharge_vl" / "app"))
import serveur  # noqa: E402


def demarrer(gestionnaire):
    s = ThreadingHTTPServer(("127.0.0.1", 0), gestionnaire)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_address[1]}/"


class FauxHA(BaseHTTPRequestHandler):
    def do_GET(self):
        bon = self.headers.get("Authorization") == "Bearer jeton-test"
        self.send_response(200 if bon else 401)
        self.end_headers()
        self.wfile.write(b'{"version": "2026.12.2"}' if bon else b"{}")

    def log_message(self, *_):
        pass


class Demarrages(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.addCleanup(self.dossier.cleanup)
        self.fichier = Path(self.dossier.name) / "demarrages.json"

    def test_compte_et_garde_le_premier(self):
        un = serveur.noter_demarrage(self.fichier)
        deux = serveur.noter_demarrage(self.fichier)
        self.assertEqual((un["nombre"], deux["nombre"]), (1, 2))
        self.assertEqual(un["premier"], deux["premier"])

    def test_fichier_abime_ne_bloque_pas(self):
        for contenu in ("{", "[]", '{"nombre": null, "premier": 1}'):
            self.fichier.write_text(contenu)
            self.assertEqual(serveur.noter_demarrage(self.fichier)["nombre"], 1)
            self.assertEqual(json.loads(self.fichier.read_text())["nombre"], 1)


class Page(unittest.TestCase):
    def setUp(self):
        ha, url_ha = demarrer(FauxHA)
        self.addCleanup(ha.server_close)
        self.addCleanup(ha.shutdown)
        self.classe = type("G", (serveur.Gestionnaire,), {
            "url": url_ha, "jeton": "jeton-test",
            "demarrages": {"nombre": 2, "premier": "x", "dernier": "y"}})
        app, self.url = demarrer(self.classe)
        self.addCleanup(app.server_close)
        self.addCleanup(app.shutdown)

    def lire(self, chemin=""):
        with urllib.request.urlopen(self.url + chemin) as r:
            return r.read().decode()

    def test_tout_va_bien(self):
        p = self.lire()
        self.assertIn("Installation réussie", p)
        self.assertIn("Version 2026.12.2", p)

    def test_ha_refuse(self):
        self.classe.jeton = "faux"
        p = self.lire()
        self.assertIn("Installation incomplète", p)
        self.assertNotIn("faux", p)

    def test_donnees_impossibles(self):
        self.classe.demarrages = None
        self.assertIn("Installation incomplète", self.lire())

    def test_adresse_inconnue_refusee(self):
        with mock.patch.object(serveur, "ADRESSES_ADMISES", {"172.30.32.2"}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.lire()
        self.assertEqual(e.exception.code, 403)

    def test_page_inconnue(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.lire("autre")
        self.assertEqual(e.exception.code, 404)

    def test_aucun_lien_absolu(self):
        """Sous Ingress, un lien commençant par / sortirait de l'extension."""
        self.assertIsNone(re.search(r'(?:href|src|action)=["\']/', self.lire()))


if __name__ == "__main__":
    unittest.main()
