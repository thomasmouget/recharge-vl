"""Ouvre les vrais écrans sur la maison simulée : python3 outils/demo.py soir 8099"""

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "simulation"), str(RACINE / "recharge_vl" / "app")]
from ecrans import SITUATIONS, Demo  # noqa: E402
from web import serveur_web  # noqa: E402

if __name__ == "__main__":
    cle = sys.argv[1] if len(sys.argv) > 1 else "soir"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8099
    print(f"{SITUATIONS[cle].nom} : http://127.0.0.1:{port}/ (simulation, l'heure est figée)")
    serveur_web(Demo(SITUATIONS[cle]).app, port, "127.0.0.1").serve_forever()
