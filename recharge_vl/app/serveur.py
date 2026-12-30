"""Recharge VL : lit la borne et la voiture dans Home Assistant, calcule, montre, et pilote.

Livrée en observation. Les ordres ne partent que si le pilotage a été activé à l'écran ; ce choix est
enregistré et survit à un redémarrage. `ha.py` n'accepte que les ordres de sa liste.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from application import Application
from distance import Distances
from ha import HomeAssistant
from parametres import Parametres
from web import serveur_web

VERSION = "0.1.0"
PORT = 8099
DONNEES = Path("/data")
CADENCE_S = 30
HISTORIQUE = timedelta(days=10)


def reglages(fichier: Path) -> tuple[Parametres, dict[str, str], str, bool]:
    """Réglages de l'extension. Un réglage invalide est signalé, et les valeurs de départ servent.

    Le dernier résultat dit si le trajet habituel y figure ; sinon, il se règle à l'écran.
    """
    try:
        options = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        options = {}
    entites = options.get("entites") or {}
    try:
        choisis = options.get("reglages") or {}
        return Parametres.depuis_dict(choisis), entites, "", {"trajet_habituel_km", "trajet_habituel_depart"} <= set(choisis)
    except (ValueError, TypeError) as erreur:
        return Parametres(), entites, f"réglages ignorés : {erreur}", False


def preparer(ha: HomeAssistant, dossier: Path) -> Application:
    p, ha.choisies, souci, habituel = reglages(dossier / "options.json")
    adresse = ha.adresse()
    ha.plafonds = (p.plafond_normal_pct, p.plafond_long_trajet_pct)
    app = Application(p, ha.lire, ha.ordonner, dossier / "donnees.json", manquantes=ha.manquantes_pour_ordonner,
                      prevenir=lambda tel, titre, texte: ha.prevenir(tel, titre, texte, adresse),
                      telephones=lambda: ha.telephones, erreur=lambda: ha.erreur,
                      horloge=lambda: datetime.now(timezone.utc), habituel_regle=habituel,
                      distance=Distances(ha.maison, VERSION).estimer)
    app.journal.append((datetime.now(timezone.utc), f"démarrage de la version {VERSION}, {etat(app)}"))
    if souci:
        app.journal.append((datetime.now(timezone.utc), souci))
        print(souci)
    return app


def etat(app: Application) -> str:
    return "pilotage actif" if app.pilote.actif else "en observation"


def tourner(app: Application, ha: HomeAssistant, arret: threading.Event, cadence: float = CADENCE_S) -> None:
    """Un passage toutes les 30 s. Une erreur est notée et n'arrête rien."""
    remonte = bool(app.releves)
    while not arret.is_set():
        try:
            app.passer(datetime.now(timezone.utc))
            if not remonte and ha.trouvees.keys() >= {"kilometrage", "batterie", "branchement"}:
                remonte = True  # une seule tentative : l'apprentissage continue sans
                app.reprendre_historique(ha.historique(datetime.now(timezone.utc) - HISTORIQUE))
        except Exception as erreur:  # noqa: BLE001
            print(f"Passage interrompu : {type(erreur).__name__} {erreur}")
        arret.wait(cadence)


def main() -> None:
    ha = HomeAssistant(os.environ.get("SUPERVISOR_TOKEN", ""))
    app = preparer(ha, DONNEES)
    threading.Thread(target=tourner, args=(app, ha, threading.Event()), daemon=True).start()
    print(f"Recharge VL {VERSION} démarrée, {etat(app)}.")
    time.sleep(1)
    serveur_web(app, PORT).serve_forever()


if __name__ == "__main__":
    main()
