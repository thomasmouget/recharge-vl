"""Distance par la route jusqu'à une destination, demandée d'une touche à l'écran.

Seul endroit qui parle à internet : deux lectures auprès de services publics d'OpenStreetMap, sans clé.
- nominatim.openstreetmap.org trouve la destination ; il ne reçoit que le texte saisi ;
- routing.openstreetmap.de donne la route ; il reçoit la destination et la position de la maison, arrondie.
Leurs règles : une demande par seconde au plus, un nom d'application, les réponses gardées, la source affichée.
"""

from __future__ import annotations

import json
import math
import time
import urllib.request
from threading import Lock
from typing import Callable
from urllib.parse import urlencode

LIEUX = "https://nominatim.openstreetmap.org/search"
ROUTES = "https://routing.openstreetmap.de/routed-car/route/v1/driving"
DELAI_S = 8
ENTRE_DEUX_S = 1.1
ARRONDI = 2  # décimales de degré : la maison est située à 1 km près environ
GARDEES = 50


class Distances:
    def __init__(self, maison: Callable[[], tuple[float, float]], version: str, lieux: str = LIEUX, routes: str = ROUTES):
        self.maison, self.lieux, self.routes = maison, lieux, routes
        self.nom_application = f"recharge-vl/{version}"
        self.connues: dict[str, tuple[str, int]] = {}
        self.verrou, self.derniere = Lock(), -math.inf

    def estimer(self, destination: str) -> tuple[str, int]:
        """Lieu trouvé et kilomètres de l'aller. ValueError, avec un message lisible, sinon."""
        cle = " ".join(destination.split()).casefold()
        if len(cle) < 2:
            raise ValueError("indiquez d'abord une destination")
        with self.verrou:
            if cle not in self.connues:
                if len(self.connues) >= GARDEES:
                    self.connues.pop(next(iter(self.connues)))
                self.connues[cle] = self._chercher(cle)
            return self.connues[cle]

    def _chercher(self, destination: str) -> tuple[str, int]:
        try:
            latitude, longitude = (round(float(x), ARRONDI) for x in self.maison())
        except Exception:  # noqa: BLE001
            raise ValueError("position de la maison introuvable dans Home Assistant, réglez les kilomètres à la main") from None
        try:
            lieux = self._lire(f"{self.lieux}?" + urlencode({"q": destination, "format": "jsonv2", "limit": 1, "accept-language": "fr"}))
            if not lieux:
                raise ValueError("destination introuvable, précisez la ville ou réglez les kilomètres à la main")
            nom, lat, lon = str(lieux[0]["display_name"]), float(lieux[0]["lat"]), float(lieux[0]["lon"])
            route = self._lire(f"{self.routes}/{longitude},{latitude};{lon:.5f},{lat:.5f}?overview=false")
            if route.get("code") != "Ok":
                raise ValueError("pas de route trouvée jusque-là, réglez les kilomètres à la main")
            return _court(nom), math.ceil(route["routes"][0]["distance"] / 1000)
        except ValueError as erreur:
            if type(erreur) is ValueError:
                raise
            raise ValueError("réponse illisible, réglez les kilomètres à la main") from None
        except (OSError, KeyError, IndexError, TypeError, AttributeError):
            raise ValueError("le service de distance ne répond pas, réglez les kilomètres à la main") from None

    def _lire(self, adresse: str):
        time.sleep(max(0.0, self.derniere + ENTRE_DEUX_S - time.monotonic()))
        self.derniere = time.monotonic()
        requete = urllib.request.Request(adresse, headers={"User-Agent": self.nom_application, "Accept": "application/json"})
        with urllib.request.urlopen(requete, timeout=DELAI_S) as reponse:
            return json.load(reponse)


def _court(nom: str) -> str:
    """« Lyon, Métropole de Lyon, Rhône, …, France » devient « Lyon, Métropole de Lyon, France »."""
    morceaux = [m.strip() for m in nom.split(",") if m.strip()]
    return ", ".join(morceaux if len(morceaux) <= 3 else [*morceaux[:2], morceaux[-1]])
