"""Contrôles sur tout le dépôt : confidentialité, versions, absence d'ordre."""

import re
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
TEXTES = {p: p.read_text(encoding="utf-8") for p in RACINE.rglob("*")
          if p.is_file() and ".git" not in p.parts and p.suffix in {".py", ".yaml", ".md", ".sh", ""}}


class Depot(unittest.TestCase):
    def test_aucune_donnee_privee(self):
        interdits = {
            "immatriculation": r"(?i)\b[a-z]{2}[-_ ]?\d{3}[-_ ]?(?!(?-i:km))[a-z]{2}(?![a-z0-9])",
            "immatriculation dans un nom d'entité": r"(?i)_[a-z]{2}\d{3}[a-z]{2}_",
            "numéro de série": r"(?i)\bsn[-_ ]?\d{4,}|_sn_\d+",
            "adresse électronique": r"[\w.+-]+@[\w-]+\.\w+",
        }
        for chemin, texte in TEXTES.items():
            for nom, motif in interdits.items():
                self.assertIsNone(re.search(motif, texte), f"{nom} dans {chemin.name}")

    def test_versions_identiques(self):
        config = re.search(r'version: "(.+)"', TEXTES[RACINE / "recharge_vl/config.yaml"])[1]
        code = re.search(r'VERSION = "(.+)"', TEXTES[RACINE / "recharge_vl/app/serveur.py"])[1]
        self.assertEqual(config, code)
        self.assertIn(f"## {config}", TEXTES[RACINE / "recharge_vl/CHANGELOG.md"])

    def test_ordres_en_liste_fermee(self):
        """Seul ha.py parle à Home Assistant, et ne connaît que les services écrits ici.

        distance.py ne lit que deux sites publics, sans jeton ni corps de demande.
        """
        for f in (RACINE / "recharge_vl/app").glob("*.py"):
            for mot in ("call_service", "websocket", "/services", "urllib.request", "http.client", "socket", "subprocess"):
                if f.name != "ha.py" and (f.name, mot) != ("distance.py", "urllib.request"):
                    self.assertNotIn(mot, TEXTES[f], f.name)
        ha = TEXTES[RACINE / "recharge_vl/app/ha.py"]
        self.assertEqual(re.findall(r"/services/[\w/]*", ha), ["/services/notify/mobile_app_", "/services/"])
        self.assertEqual(sorted(set(re.findall(r'"((?:select|switch|button|number|lock)/\w+)"', ha))),
                         ["button/press", "number/set_value", "select/select_option", "switch/turn_on"])
        self.assertEqual(sorted(set(re.findall(r"/(?:core|addons)/[\w/]+", ha))),
                         ["/addons/self/info", "/core/api/history/period/", "/core/api/services/", "/core/api/services/notify/mobile_app_", "/core/api/template"])
        distance = TEXTES[RACINE / "recharge_vl/app/distance.py"]
        self.assertEqual(re.findall(r"https?://([\w.]+)", distance), ["nominatim.openstreetmap.org", "routing.openstreetmap.de"])
        for mot in ("supervisor", "jeton", "Authorization", "data=", "method"):
            self.assertNotIn(mot, distance)
        serveur = TEXTES[RACINE / "recharge_vl/app/serveur.py"]
        self.assertNotIn("actif=", serveur + TEXTES[RACINE / "recharge_vl/app/web.py"])

    def test_reglages_proposes(self):
        """Chaque réglage de l'extension existe dans le code, et inversement."""
        config = TEXTES[RACINE / "recharge_vl/config.yaml"].split("schema:")[1]
        entites, reglages = config.split("  reglages:")
        lus = lambda x: set(re.findall(r"^    (\w+):", x, re.M))
        code = TEXTES[RACINE / "recharge_vl/app/parametres.py"].split("def __post_init__")[0]
        champs = set(re.findall(r"^    (\w+): (?!tuple)", code, re.M)) | {"trajet_habituel_jours"}
        self.assertEqual(lus(reglages), champs)
        self.assertEqual(lus(entites), set(re.findall(r'^    "(\w+)": \("(?:wallbox|renault)', TEXTES[RACINE / "recharge_vl/app/ha.py"], re.M)))

    def test_la_simulation_ne_touche_pas_au_reseau(self):
        for f in (RACINE / "simulation").glob("*.py"):
            for mot in ("urllib", "http", "socket", "requests", "subprocess", "SUPERVISOR"):
                self.assertNotIn(mot, TEXTES[f], f.name)


if __name__ == "__main__":
    unittest.main()
