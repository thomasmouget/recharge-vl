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

    def test_aucun_ordre_possible(self):
        code = TEXTES[RACINE / "recharge_vl/app/serveur.py"]
        code += "".join(TEXTES[RACINE / f"recharge_vl/app/{m}.py"] for m in ("parametres", "consommation", "plan", "lecture", "trajets", "pilote", "ecran", "application"))
        for mot in ("POST", "/services", "call_service", "websocket", "data="):
            self.assertNotIn(mot, code)

    def test_la_simulation_ne_touche_pas_au_reseau(self):
        for f in (RACINE / "simulation").glob("*.py"):
            for mot in ("urllib", "http", "socket", "requests", "subprocess", "SUPERVISOR"):
                self.assertNotIn(mot, TEXTES[f], f.name)


if __name__ == "__main__":
    unittest.main()
