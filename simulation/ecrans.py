"""Situations de démonstration : l'application complète, branchée sur la maison simulée."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path

from maison import Maison, Panne
from nuits import MATIN, P, SOIR, h, soleil
from application import Application  # noqa: E402 : chemin ajouté par maison.py
from trajets import Type


@dataclass
class Situation:
    nom: str
    niveau: float
    t: datetime  # l'instant montré
    debut: datetime = SOIR
    branchee: bool = True
    actif: bool = True
    telephone: bool = True
    maison: dict = field(default_factory=dict)
    pannes: list = field(default_factory=list)
    preparer: Callable[[Application], None] = lambda _a: None
    gestes: list[tuple[datetime, Callable[[Maison], None]]] = field(default_factory=list)


def distance_inventee(destination: str) -> tuple[str, int]:
    if destination.strip().casefold() != "lyon":
        raise ValueError("destination introuvable, précisez la ville ou réglez les kilomètres à la main")
    return "Lyon, Métropole de Lyon, France", 223


class Demo:
    """La maison et l'application avancent ensemble, minute par minute."""

    def __init__(self, s: Situation, fichier: Path | None = None):
        self.maison = Maison(s.debut, s.niveau, branchee=s.branchee, p=P, pannes=list(s.pannes), **s.maison)
        if s.branchee:
            self.maison.debrancher()
            self.maison.brancher()
            self.maison.relever_borne()
        self.notifications: list = []
        self.chez_moi: bool | None = None
        self.app = Application(P, self.maison.lire, self.maison.ordonner, fichier, s.actif,
                               lambda *n: self.notifications.append(n), lambda: {"tel": ("Mon téléphone", self.chez_moi)},
                               distance=distance_inventee)
        self.app.telephone = "tel" if s.telephone else None
        s.preparer(self.app)
        self.t, self.gestes = s.debut, list(s.gestes)
        self.app.passer(self.t)
        self.jusqu_a(s.t)

    def jusqu_a(self, t: datetime) -> None:
        while self.t < t:
            while self.gestes and self.t >= self.gestes[0][0]:
                self.gestes.pop(0)[1](self.maison)
            self.t += timedelta(minutes=1)
            self.maison.avancer(self.t)
            self.app.passer(self.t)


def demain(type_: Type, km: float = 0, depart: time | None = None, nom: str = "") -> Callable[[Application], None]:
    return lambda a: a.agenda.planifier(MATIN.date(), type_, km, depart, nom)


def semaine(a: Application) -> None:
    a.agenda.planifier(h(16, 0).date(), Type.AUTRE, 260, time(6, 30), "Déplacement")
    a.agenda.planifier(h(18, 0).date(), Type.AUTRE, 460, time(8), "Lyon", h(20, 0).date())


A19H30 = h(14, 19, 30)
SITUATIONS = {
    "soir": Situation("Ce soir", 45, A19H30),
    "non": Situation("Non branchée", 45, A19H30, branchee=False),
    "tard": Situation("Branchée tard", 45, h(15, 1, 45), h(15, 1, 36)),
    "jour": Situation("En journée", 22, h(14, 13, 10), h(14, 13), maison={"soleil_kw": soleil}),
    "long": Situation("Trajet long", 25, h(14, 19, 10), preparer=demain(Type.AUTRE, 260, time(7))),
    "route": Situation("Recharge en route", 45, A19H30, preparer=demain(Type.AUTRE, 460, time(8), "Lyon")),
    "impossible": Situation("Pas le temps", 10, h(15, 2, 10), h(15, 2)),
    "aucun": Situation("Pas de trajet", 45, A19H30, preparer=demain(Type.AUCUN)),
    "alerte": Situation("Alerte", 45, h(14, 23, 20), pannes=[(Panne.ORDRES_PERDUS, SOIR, MATIN)],
                        gestes=[(h(14, 23, 8), lambda m: m.pause_dans_l_app_wallbox())]),
    "illisible": Situation("Borne illisible", 45, h(15, 0, 40), pannes=[(Panne.COUPURE_BORNE, h(15, 0), MATIN)]),
    "muette": Situation("Niveau inconnu", 40, A19H30, pannes=[(Panne.COUPURE_VOITURE, h(14, 18), MATIN)]),
    "obs": Situation("Observation", 10, A19H30, h(14, 19, 25), actif=False),
    "obs_ok": Situation("Observation, tout va bien", 45, A19H30, actif=False),
    "obs_off": Situation("Observation, borne sur « off »", 45, A19H30, actif=False, telephone=False,
                         maison={"solaire": "off", "off_attend_heures_creuses": True}),
    "semaine": Situation("Semaine planifiée", 45, A19H30, preparer=semaine),
    "voyage": Situation("En voyage", 45, h(18, 20), h(17, 20), branchee=False, preparer=semaine),
    "pause": Situation("Pause posée dans l'app", 25, h(14, 20, 30), preparer=demain(Type.AUTRE, 260, time(7)),
                       gestes=[(h(14, 20, 1), lambda m: m.pause_dans_l_app_wallbox())]),
    "prise": Situation("Prise de main en cours", 25, h(14, 22, 52), preparer=demain(Type.AUTRE, 260, time(7))),
    "atteinte": Situation("Trajet assuré", 25, h(15, 6, 40), preparer=demain(Type.AUTRE, 260, time(7))),
    "plafond": Situation("Voiture réglée à 80 %", 45, h(14, 20), maison={"plafond": 80.0},
                         pannes=[(Panne.ORDRES_PERDUS, SOIR, MATIN)]),
    "refus": Situation("La voiture refuse", 45, h(14, 23, 30), pannes=[(Panne.VOITURE_REFUSE, SOIR, MATIN)]),
    "erreur": Situation("Borne en erreur", 45, h(15, 2, 20), pannes=[(Panne.BORNE_ERREUR, h(15, 2), MATIN)]),
    "matin": Situation("Au réveil", 45, h(15, 6, 45)),
}
