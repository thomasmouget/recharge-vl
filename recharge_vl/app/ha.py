"""Tout ce que l'application demande à Home Assistant.

Tous les appels sont écrits ici :
- le rendu de deux modèles fixes : la position de la maison, et les états (l'API directe donne une heure de lecture périmée
  quand la valeur ne change pas, voir home-assistant/core#181392) ;
- l'historique, une fois, pour apprendre la consommation ;
- une notification vers un téléphone ;
- les ordres de la liste ORDRES, et aucun autre. Ni le courant maximal, ni le verrou, ni une mise en
  pause n'y figurent : ils ne peuvent pas être envoyés.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

from consommation import Releve
from lecture import Lecture

RACINE = "http://supervisor"
DELAI_S = 10
ORDRES_PAR_HEURE = 20  # dernier rempart contre un emballement ; une nuit normale en compte moins de 10
MODELE = """{%- set ns = namespace(l=[]) -%}
{%- for groupe in ['wallbox', 'renault', 'mobile_app'] -%}
{%- for e in integration_entities(groupe) if states[e] and (groupe != 'mobile_app' or e.startswith('device_tracker.')) -%}
{%- set ns.l = ns.l + [[groupe, e, states[e].state, as_timestamp(states[e].last_reported), states[e].name]] -%}
{%- endfor -%}{%- endfor -%}
{{ ns.l | to_json }}"""
MAISON = "{{ [state_attr('zone.home', 'latitude'), state_attr('zone.home', 'longitude')] | to_json }}"
# Fin du nom de chaque entité, telle que Home Assistant la crée en français.
ENTITES = {
    "etat_borne": ("wallbox", "sensor", "description_de_l_etat"),
    "charge_solaire": ("wallbox", "select", "charge_solaire"),
    "pause_reprise": ("wallbox", "switch", "pause_reprise"),
    "puissance": ("wallbox", "sensor", "puissance_de_charge"),
    "energie": ("wallbox", "sensor", "energie_ajoutee"),
    "courant_max": ("wallbox", "number", "courant_de_charge_maximal"),
    "verrou": ("wallbox", "lock", "verrou"),
    "reprendre_programmation": ("wallbox", "button", "reprendre_la_programmation"),
    "batterie": ("renault", "sensor", "batterie"),
    "kilometrage": ("renault", "sensor", "kilometrage"),
    "branchement": ("renault", "sensor", "etat_du_branchement"),
    "etat_charge": ("renault", "sensor", "etat_de_charge"),
    "plafond": ("renault", "number", "niveau_de_charge_cible"),
}
# (réglage, valeur) : (service, données). Le plafond est à part : ses deux valeurs viennent des réglages.
ORDRES = {
    ("charge_solaire", "off"): ("select/select_option", {"option": "off"}),
    ("charge_solaire", "eco_mode"): ("select/select_option", {"option": "eco_mode"}),
    ("pause_reprise", "on"): ("switch/turn_on", {}),
    ("reprendre_programmation", None): ("button/press", {}),
}
POUR_ORDONNER = ("charge_solaire", "pause_reprise", "reprendre_programmation", "plafond")
NECESSAIRES = ("etat_borne", "charge_solaire", "energie", "batterie", "plafond")
NOMBRES = {"puissance", "energie", "courant_max", "batterie", "kilometrage", "plafond"}
ABSENT = {"unavailable", "unknown", "", "None"}
BRANCHEE = {"plugged": True, "plugged_waiting_for_charge": True, "unplugged": False}


class HomeAssistant:
    def __init__(self, jeton: str, entites: dict[str, str] | None = None, racine: str = RACINE):
        self.jeton, self.racine = jeton, racine
        self.choisies = {k: v for k, v in (entites or {}).items() if k in ENTITES and v}
        self.erreur = "Home Assistant n'a pas encore répondu"
        self.trouvees: dict[str, str] = {}
        self.telephones: dict[str, tuple[str, bool | None]] = {}  # nom technique : (nom affiché, à la maison)
        self.plafonds: tuple[float, ...] = ()  # valeurs permises pour la voiture ; vide : aucune
        self._envoyes: list[float] = []

    def _appeler(self, chemin: str, corps: dict | None = None):
        requete = urllib.request.Request(
            self.racine + chemin, data=None if corps is None else json.dumps(corps).encode(),
            headers={"Authorization": f"Bearer {self.jeton}", "Content-Type": "application/json"})
        with urllib.request.urlopen(requete, timeout=DELAI_S) as reponse:
            return json.load(reponse)

    def lire(self) -> dict[str, Lecture]:
        """Les valeurs du moment. Vide si Home Assistant ne répond pas ; `erreur` dit pourquoi."""
        try:
            etats = self._appeler("/core/api/template", {"template": MODELE})
            lus = {e: (groupe, etat, float(lu), nom) for groupe, e, etat, lu, nom in etats}
        except Exception as erreur:  # noqa: BLE001 : une lecture ratée n'arrête pas l'application
            self.erreur = f"Home Assistant ne répond pas ({type(erreur).__name__})"
            return {}
        self.trouvees = {cle: e for cle in ENTITES if (e := self._trouver(cle, lus))}
        manquantes = [ENTITES[c][2] for c in NECESSAIRES if c not in self.trouvees]
        self.erreur = f"Introuvable dans Home Assistant : {', '.join(manquantes)}" if manquantes else ""
        self.telephones = {e.partition(".")[2]: (nom, None if etat in ABSENT else etat == "home")
                           for e, (groupe, etat, _, nom) in lus.items() if groupe == "mobile_app"}
        return {cle: Lecture(self._valeur(cle, lus[e][1]), datetime.fromtimestamp(lus[e][2], timezone.utc))
                for cle, e in self.trouvees.items()}

    def maison(self) -> tuple[float, float]:
        """Latitude et longitude de la maison. Lève une exception si Home Assistant ne les donne pas."""
        latitude, longitude = self._appeler("/core/api/template", {"template": MAISON})
        return float(latitude), float(longitude)

    def _trouver(self, cle: str, lus: dict) -> str | None:
        if cle in self.choisies:
            return self.choisies[cle] if self.choisies[cle] in lus else None
        groupe, domaine, fin = ENTITES[cle]
        possibles = [e for e, x in lus.items() if x[0] == groupe and e.startswith(domaine + ".") and e.endswith("_" + fin)]
        return min(possibles, key=lambda e: (len(e), e), default=None)  # « …_batterie » avant « …_de_la_batterie »

    @staticmethod
    def _valeur(cle: str, etat: str) -> str | float | None:
        if etat in ABSENT:
            return None
        if cle not in NOMBRES:
            return etat
        try:
            return float(etat)
        except ValueError:
            return None

    def historique(self, debut: datetime) -> list[Releve]:
        """Kilométrage, niveau et branchement passés, pour apprendre la consommation."""
        cles = {self.trouvees[c]: c for c in ("kilometrage", "batterie", "branchement")}
        question = urlencode({"filter_entity_id": ",".join(cles), "end_time": datetime.now(timezone.utc).isoformat()})
        series = self._appeler(f"/core/api/history/period/{quote(debut.isoformat())}?{question}&minimal_response&no_attributes")
        releves = []
        for serie in series:
            cle = cles.get(serie[0].get("entity_id")) if serie else None
            for point in serie if cle else ():
                r = releve(datetime.fromisoformat(point["last_changed"]), **{cle: self._valeur(cle, point["state"])})
                if r:
                    releves.append(r)
        return sorted(releves, key=lambda r: r.instant)

    def adresse(self) -> str:
        """Page de l'extension dans Home Assistant, pour l'ouvrir depuis une notification."""
        try:
            return "/" + self._appeler("/addons/self/info")["data"]["slug"]
        except Exception:  # noqa: BLE001 : la notification part sans lien
            return ""

    def prevenir(self, telephone: str, titre: str, texte: str, adresse: str) -> None:
        """Notification, affichée même téléphone en veille. Lève une exception en cas d'échec."""
        if not re.fullmatch(r"[a-z0-9_]+", telephone):
            raise ValueError("téléphone inconnu")
        donnees = {"tag": "recharge", "ttl": 0, "priority": "high"}
        if adresse:
            donnees |= {"clickAction": adresse, "url": adresse}
        self._appeler(f"/core/api/services/notify/mobile_app_{telephone}",
                      {"title": titre, "message": texte, "data": donnees})


    def manquantes_pour_ordonner(self) -> list[str]:
        return [ENTITES[c][2].replace("_", " ") for c in POUR_ORDONNER if c not in self.trouvees]

    def ordonner(self, reglage: str, valeur: str | float | None) -> None:
        """Envoie un ordre de la liste. Lève une exception sinon, ou si Home Assistant le refuse."""
        if reglage == "plafond" and valeur in self.plafonds:
            service, donnees = "number/set_value", {"value": valeur}
        elif (reglage, valeur) in ORDRES:
            service, donnees = ORDRES[reglage, valeur]
        else:
            raise PermissionError("ordre interdit")
        entite = self.trouvees[reglage]
        if entite.partition(".")[0] != service.partition("/")[0]:
            raise PermissionError("entité inattendue")
        maintenant = time.monotonic()
        self._envoyes = [x for x in self._envoyes if maintenant - x < 3600]
        if len(self._envoyes) >= ORDRES_PAR_HEURE:
            raise PermissionError("trop d'ordres en une heure")
        self._envoyes.append(maintenant)
        self._appeler(f"/core/api/services/{service}", {"entity_id": entite, **donnees})


def releve(instant: datetime, kilometrage=None, batterie=None, branchement=None) -> Releve | None:
    r = Releve(instant, kilometrage, batterie, BRANCHEE.get(branchement))
    return None if (r.km, r.niveau, r.branchee) == (None, None, None) else r
