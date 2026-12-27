"""Remplace le Supervisor pendant l'essai : API de Home Assistant et relais Ingress."""

import http.server
import json
import urllib.request

RECUES = []


class S(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/core/api/config":
            RECUES.append(self.path)
            ok = self.headers.get("Authorization") == "Bearer jeton-essai"
            self.repondre(200 if ok else 401, json.dumps({"version": "2026.12.2"}).encode())
        elif self.path == "/requetes":
            self.repondre(200, json.dumps(RECUES).encode())
        elif self.path.startswith("/api/hassio_ingress/essai/"):
            with urllib.request.urlopen("http://recharge-vl:8099/") as r:
                self.repondre(200, r.read())
        else:
            RECUES.append("INATTENDU " + self.path)
            self.repondre(404, b"")

    def do_POST(self):
        RECUES.append("ORDRE " + self.path)
        self.repondre(403, b"")

    def repondre(self, code, corps):
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *_):
        pass


http.server.ThreadingHTTPServer(("0.0.0.0", 80), S).serve_forever()
