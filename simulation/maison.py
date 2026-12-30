"""Une borne et une voiture simulées, vues comme Home Assistant les montre.

Tout se passe en mémoire : ce module ne connaît ni réseau ni vraie borne. Chaque comportement
porte son origine :
- [mesuré] : relevé dans l'historique de Home Assistant ;
- [doc] : documentation de Wallbox ou code de l'intégration Home Assistant ;
- [supposé] : jamais observé, à confirmer avec les premiers ordres réels.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "recharge_vl" / "app"))
from lecture import Lecture  # noqa: E402
from parametres import Parametres  # noqa: E402
from plan import heures_creuses  # noqa: E402

PAS = timedelta(seconds=15)
RELEVE_BORNE = timedelta(seconds=90)  # [mesuré] et [doc]
RELEVE_VOITURE = timedelta(seconds=305)  # [mesuré]
RELECTURE_APRES_ORDRE = timedelta(seconds=10)  # l'intégration relit après un ordre [doc] ; délai supposé
ATTENTE_SOLEIL = timedelta(minutes=2)  # [doc]
SURPLUS_MIN_ECO = 0.46  # kW, 2 A [doc]
PUISSANCE_MIN = 1.38  # kW, 6 A [doc]


class Panne(StrEnum):
    COUPURE_BORNE = "coupure_borne"  # plus de lecture ni d'ordre ; la borne continue seule
    COUPURE_VOITURE = "coupure_voiture"
    NIVEAU_FIGE = "niveau_fige"  # la voiture répond, mais répète un vieux niveau
    BORNE_MUETTE = "borne_muette"  # la charge ne démarre pas
    BORNE_ERREUR = "borne_erreur"
    VOITURE_REFUSE = "voiture_refuse"  # par exemple, une programmation réglée dans la voiture
    ORDRES_PERDUS = "ordres_perdus"  # acceptés, sans effet
    ORDRES_REFUSES = "ordres_refuses"  # erreur renvoyée, comme « trop de demandes » [doc]
    REPRISE_PERDUE = "reprise_perdue"  # la pause passe, la reprise se perd
    COURANT_COUPE = "courant_coupe"
    HA_ARRETE = "ha_arrete"  # mini PC ou Home Assistant à l'arrêt


class OrdreInterdit(Exception):
    """Ordre que l'application n'a pas le droit d'envoyer."""


class OrdreRefuse(Exception):
    """Home Assistant ou le nuage a répondu par une erreur."""


@dataclass
class Maison:
    maintenant: datetime
    niveau: float  # vrai niveau de la batterie, en %
    branchee: bool = False
    solaire: str = "eco_mode"
    plafond: float = 85.0
    programmation: bool = True
    # Sur « off », une voiture qu'on vient de brancher attend les heures creuses.
    off_attend_heures_creuses: bool = True  # [mesuré] ; False : charge dès le branchement
    # Passer sur « off » lance-t-il la charge à lui seul ? Vu une fois, juste après une reprise manuelle :
    # rien ne dit lequel des deux ordres a agi. [supposé]
    off_lance_la_charge: bool = True
    puissance_kw: Callable[[datetime], float] = lambda _: 7.5  # moyenne d'une charge complète [mesuré]
    soleil_kw: Callable[[datetime], float] = lambda _: 0.0
    capacite_kwh: float = 87.0
    rendement: float = 0.92  # [mesuré] sur la même charge, avec 87 kWh
    kilometrage: float = 10000.0
    p: Parametres = field(default_factory=Parametres)
    pannes: list[tuple[Panne, datetime, datetime]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.maintenant = self.maintenant.astimezone(timezone.utc)
        self.manuel: str | None = None  # « charge » ou « pause », après un geste ou un ordre
        self.libre = False  # passée sur « off » voiture branchée : charge sans attendre [mesuré]
        self.energie = 0.0
        self.kwh = self.cout = 0.0
        self.puissance = 0.0
        self.etat = "Ready"
        self.ordres: list[tuple[datetime, str, str, str]] = []
        self._soleil_depuis: datetime | None = None
        self._ombre_depuis: datetime | None = None
        self._creuses: tuple[datetime, datetime] | None = None
        self._lu: dict[str, Lecture] = {}
        self._niveau_fige: float | None = None
        self._etat_suivant()
        self.relever_borne()
        self._relever_voiture()

    # --- Gestes à la maison -------------------------------------------------

    def brancher(self) -> None:
        self.branchee, self.energie, self.manuel, self.libre = True, 0.0, None, False
        self._etat_suivant()

    def debrancher(self) -> None:
        self.branchee, self.manuel, self.libre = False, None, False
        self._etat_suivant()

    def rouler(self, km: float, pct: float) -> None:
        if self.branchee:
            raise ValueError("la voiture est branchée")
        self.kilometrage += km
        self.niveau = max(0.0, self.niveau - pct)

    def pause_dans_l_app_wallbox(self) -> None:
        self.manuel = "pause"

    def panne(self, laquelle: Panne, debut: datetime, fin: datetime) -> None:
        self.pannes.append((laquelle, debut, fin))

    def en_panne(self, *lesquelles: Panne) -> bool:
        return any(q in lesquelles and d <= self.maintenant < f for q, d, f in self.pannes)

    # --- Ce que voit et peut l'application ----------------------------------

    def lire(self) -> dict[str, Lecture]:
        if self.en_panne(Panne.HA_ARRETE):
            return {}
        return dict(self._lu)

    def ordonner(self, reglage: str, valeur: str | float | None = None) -> None:
        """Envoie un ordre à la borne ou à la voiture simulée."""
        permis = {"charge_solaire": ("off", "eco_mode", "full_solar"), "pause_reprise": ("on", "off"),
                  "reprendre_programmation": (None,),
                  "plafond": (self.p.plafond_normal_pct, self.p.plafond_long_trajet_pct)}
        if reglage not in permis or valeur not in permis[reglage]:
            self._noter(reglage, valeur, "interdit")
            raise OrdreInterdit(f"{reglage} = {valeur}")
        voiture = reglage == "plafond"
        coupures = (Panne.COUPURE_VOITURE,) if voiture else (Panne.COUPURE_BORNE, Panne.COURANT_COUPE)
        indisponible = reglage == "pause_reprise" and self._lu["pause_reprise"].valeur is None  # [doc]
        if indisponible or self.en_panne(Panne.ORDRES_REFUSES, Panne.HA_ARRETE, *coupures):
            self._noter(reglage, valeur, "refusé")
            raise OrdreRefuse(f"{reglage} = {valeur}")
        reprise = reglage == "reprendre_programmation" or (reglage, valeur) == ("pause_reprise", "on")
        if self.en_panne(Panne.ORDRES_PERDUS) or (reprise and self.en_panne(Panne.REPRISE_PERDUE)):
            self._noter(reglage, valeur, "perdu")
            return
        self._noter(reglage, valeur, "exécuté")
        if voiture:
            self.plafond = float(valeur)
            return
        if reglage == "charge_solaire":
            self.libre = self.off_lance_la_charge and valeur == "off" and self.branchee and (self.libre or self.solaire != "off")
            self.solaire = valeur
        elif reglage == "pause_reprise":
            # Une action manuelle passe avant la programmation et le solaire [doc].
            self.manuel = "charge" if valeur == "on" else "pause"
        else:
            self.manuel = None  # retour à la programmation et au mode éco [doc]
        self._relire_a = self.maintenant + RELECTURE_APRES_ORDRE

    # --- Le temps qui passe -------------------------------------------------

    def avancer(self, jusqu_a: datetime) -> None:
        while self.maintenant < jusqu_a:
            self._etat_suivant()
            self._charger()
            self.maintenant += PAS
            if self.maintenant >= self._relire_a:
                self.relever_borne()
            if self.maintenant >= self._voiture_a:
                self._relever_voiture()

    def _en_heures_creuses(self) -> bool:
        if self._creuses is None or self.maintenant >= self._creuses[1]:
            self._creuses = heures_creuses(self.maintenant, self.maintenant + timedelta(days=2), self.p)[0]
        # Départ relevé vers 23 h 01 [mesuré] : une minute de retard.
        return self._creuses[0] + timedelta(minutes=1) <= self.maintenant < self._creuses[1]

    def _soleil_suffit(self) -> bool:
        """Démarre après 2 min de surplus, s'arrête après 30 s sans [doc]."""
        seuil = SURPLUS_MIN_ECO if self.solaire == "eco_mode" else PUISSANCE_MIN
        if self.solaire != "off" and self.soleil_kw(self.maintenant) >= seuil:
            self._soleil_depuis = self._soleil_depuis or self.maintenant
            self._ombre_depuis = None
        else:
            self._ombre_depuis = self._ombre_depuis or self.maintenant
            if self.maintenant - self._ombre_depuis >= timedelta(seconds=30):
                self._soleil_depuis = None
        return self._soleil_depuis is not None and self.maintenant - self._soleil_depuis >= ATTENTE_SOLEIL

    def _etat_suivant(self) -> None:
        soleil = self._soleil_suffit()
        creuses = self.programmation and self._en_heures_creuses()
        pleine = self.niveau >= self.plafond - 1e-9 or self.en_panne(Panne.VOITURE_REFUSE)
        attente = "Waiting in queue by Eco-Smart" if self.solaire != "off" else "Scheduled"
        self._au_soleil = False
        if self.en_panne(Panne.COURANT_COUPE):
            # Au retour du courant, la borne repart sur sa programmation. [supposé]
            self.etat, self.manuel, self.libre = "Disconnected", None, False
        elif not self.branchee:
            self.etat = "Ready"
        elif self.en_panne(Panne.BORNE_ERREUR):
            self.etat = "Error"
        elif self.manuel == "pause":
            self.etat = "Paused"  # tient aussi pendant les heures creuses [supposé]
        else:
            libre = self.libre or (self.solaire == "off" and not self.off_attend_heures_creuses)
            pleine_puissance = self.manuel == "charge" or creuses or libre
            if pleine_puissance or soleil:
                self.etat = "Waiting for car demand" if pleine else "Charging"
                self._au_soleil = not pleine_puissance
                if self.en_panne(Panne.BORNE_MUETTE):
                    self.etat = attente
            elif self.etat != "Waiting for car demand" or not pleine:
                self.etat = attente

    def _charger(self) -> None:
        self.puissance = 0.0
        if self.etat != "Charging":
            return
        soleil = max(0.0, self.soleil_kw(self.maintenant)) if self.solaire != "off" else 0.0
        maximum = self.puissance_kw(self.maintenant)
        self.puissance = min(maximum, max(PUISSANCE_MIN, soleil)) if self._au_soleil else maximum
        heures = PAS / timedelta(hours=1)
        kwh = self.puissance * heures
        gain = kwh * self.rendement / self.capacite_kwh * 100
        part = min(1.0, (self.plafond - self.niveau) / gain)
        reseau = max(0.0, self.puissance - soleil) * heures * part
        creuses = any(d <= self.maintenant < f for d, f in
                      heures_creuses(self.maintenant, self.maintenant + PAS, self.p))
        self.niveau += gain * part
        self.energie += kwh * part
        self.kwh += kwh * part
        self.cout += reseau * (self.p.prix_hc if creuses else self.p.prix_hp)

    # --- Relevés de Home Assistant ------------------------------------------

    def _publier(self, **valeurs: str | float | None) -> None:
        for nom, valeur in valeurs.items():
            self._lu[nom] = Lecture(valeur, self.maintenant)

    def relever_borne(self) -> None:
        self._relire_a = self.maintenant + RELEVE_BORNE
        coupee = self.en_panne(Panne.COUPURE_BORNE)
        etat = "Disconnected" if self.en_panne(Panne.COURANT_COUPE) else self.etat
        actifs = {"Charging", "Waiting for car demand"}
        interrupteur = None if etat in {"Ready", "Disconnected", "Error"} else (
            "on" if etat in actifs else "off")  # [doc] et [mesuré]
        valeurs = {"etat_borne": etat, "charge_solaire": self.solaire, "pause_reprise": interrupteur,
                   "puissance": round(self.puissance, 2), "energie": round(self.energie, 2),
                   "courant_max": 32.0, "verrou": "unlocked"}
        self._publier(**(dict.fromkeys(valeurs) if coupee else valeurs))

    def _relever_voiture(self) -> None:
        self._voiture_a = self.maintenant + RELEVE_VOITURE
        affiche = float(int(self.niveau + 1e-9))  # nombre entier [mesuré] ; arrondi inférieur [supposé]
        if self.en_panne(Panne.NIVEAU_FIGE):
            affiche = self._niveau_fige if self._niveau_fige is not None else affiche
        self._niveau_fige = affiche
        charge = ("not_in_charge" if not self.branchee else "charge_in_progress" if self.puissance
                  else "charge_ended" if self.niveau >= self.plafond - 1e-9 else "waiting_for_current_charge")
        valeurs = {"batterie": affiche, "kilometrage": self.kilometrage, "plafond": self.plafond,
                   "branchement": "plugged" if self.branchee else "unplugged", "etat_charge": charge}
        self._publier(**(dict.fromkeys(valeurs) if self.en_panne(Panne.COUPURE_VOITURE) else valeurs))

    def _noter(self, reglage: str, valeur: str | float | None, sort: str) -> None:
        self.ordres.append((self.maintenant, reglage, "" if valeur is None else str(valeur), sort))
