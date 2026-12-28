"""Estimation des kilomètres, face à de faux services de carte."""

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "recharge_vl" / "app"), str(RACINE / "simulation")]
import distance  # noqa: E402
from ecrans import SITUATIONS, Demo  # noqa: E402

LYON = [{"lat": "45.7578137", "lon": "4.8320114", "display_name": "Lyon, Métropole de Lyon, Rhône, France métropolitaine, France"}]


class Carte(BaseHTTPRequestHandler):
    def do_GET(self):
        s = self.server
        s.recues.append((self.path, dict(self.headers)))
        lieu = self.path.startswith("/search")
        corps = (s.lieux if lieu else s.route)
        corps = corps if isinstance(corps, bytes) else json.dumps(corps).encode()
        self.send_response(s.code)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *_):
        pass


class Estimation(unittest.TestCase):
    def setUp(self):
        self.s = s = ThreadingHTTPServer(("127.0.0.1", 0), Carte)
        s.recues, s.code, s.lieux, s.route = [], 200, LYON, {"code": "Ok", "routes": [{"distance": 222377.8}]}
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        pause = mock.patch.object(distance, "ENTRE_DEUX_S", 0)
        pause.start()
        self.addCleanup(pause.stop)
        base = f"http://127.0.0.1:{s.server_port}"
        self.d = distance.Distances(lambda: (48.123456, 2.654321), "1.2.3", base + "/search", base + "/route")

    def test_distance_et_ce_qui_est_envoye(self):
        self.assertEqual(self.d.estimer("  Lyon "), ("Lyon, Métropole de Lyon, France", 223))
        (lieu, entetes), (route, _) = self.s.recues
        self.assertEqual(parse_qs(urlsplit(lieu).query)["q"], ["lyon"])
        self.assertNotIn("48.12", lieu)  # le premier service ignore où est la maison
        self.assertTrue(route.startswith("/route/2.65,48.12;4.83201,45.75781"), route)  # le second à 1 km près
        self.assertEqual(entetes["User-Agent"], "recharge-vl/1.2.3")
        self.d.estimer("LYON")
        self.assertEqual(len(self.s.recues), 2)  # déjà connue

    def test_une_demande_par_seconde(self):
        with mock.patch.object(distance, "ENTRE_DEUX_S", 1.1), mock.patch.object(distance.time, "sleep") as pause:
            self.d.estimer("Lyon")
        self.assertEqual(pause.call_args_list[0].args[0], 0.0)
        self.assertGreater(pause.call_args_list[1].args[0], 0.5)

    def test_refus_lisibles(self):
        for changement, message in (({"lieux": []}, "introuvable"), ({"route": {"code": "NoRoute"}}, "pas de route"),
                                    ({"code": 403}, "ne répond pas"), ({"lieux": b"<html>"}, "illisible"),
                                    ({"route": {"code": "Ok", "routes": []}}, "ne répond pas")):
            with self.subTest(message), mock.patch.multiple(self.s, **changement), self.assertRaisesRegex(ValueError, message):
                self.d.estimer("ailleurs")
        self.assertEqual(self.d.connues, {})  # un échec n'est pas retenu
        with self.assertRaisesRegex(ValueError, "destination"):
            self.d.estimer(" ")
        self.d.maison = lambda: (None, None)
        with self.assertRaisesRegex(ValueError, "position de la maison"):
            self.d.estimer("Lyon")

    def test_depuis_l_ecran(self):
        app = Demo(SITUATIONS["obs_ok"]).app
        self.assertEqual(app.faire("distance", {"nom": "Lyon"}), {"lieu": "Lyon, Métropole de Lyon, France", "aller": 230, "aller_retour": 450})
        with self.assertRaises(ValueError):
            app.faire("distance", {"nom": "nulle part"})


if __name__ == "__main__":
    unittest.main()
