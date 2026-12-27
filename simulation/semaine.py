"""Une semaine complète : trajets planifiés le dimanche, un voyage, un soir d'oubli.

Le conducteur suit l'agenda, rentre à 19 h et branche en arrivant, sauf le jeudi : il oublie,
et ne branche qu'après le rappel.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from maison import Maison
from nuits import HAB, P, h
from pilote import Decision, Pilote
from trajets import Agenda, Type

DEBUT, FIN = h(13, 18), h(21, 8)
OUBLI = h(17, 19).date()
ARRIVEE = time(19, 0)
REEL_HABITUEL, REEL_AUTRE = 0.225, 0.25  # kWh/km vraiment consommés, un peu sous l'hypothèse du plan


@dataclass
class Depart:
    t: datetime
    nom: str
    km: float
    visee: float  # charge visée, en %
    niveau: float
    arrivee: float  # niveau au retour, ou à destination


def agenda() -> Agenda:
    a = Agenda(P)
    a.confirmer_semaine(h(14, 0).date())
    a.planifier(h(16, 0).date(), Type.AUTRE, 260, time(6, 30), "Déplacement")
    a.planifier(h(18, 0).date(), Type.AUTRE, 460, time(8, 0), "Lyon", h(20, 0).date())
    return a


@dataclass
class Semaine:
    maison: Maison
    agenda: Agenda
    departs: list[Depart]
    journal: list[tuple[datetime, str]]
    rappels: list[tuple[datetime, str, str]]
    points: list[tuple[datetime, float, bool, Decision]]


def jouer_semaine() -> Semaine:
    maison = Maison(DEBUT, 35, branchee=True, solaire="off", plafond=100.0, p=P)
    a = agenda()
    s = Semaine(maison, a, [], [], [], [])
    pilote = Pilote(P, a, maison.ordonner, True, journal=lambda t, x: s.journal.append((t, x)))
    t, chez_moi, brancher_a, retour, vise = DEBUT, True, None, None, None
    trajet = None
    while t < FIN:
        maison.avancer(t)
        d = pilote.passer(t, maison.lire(), lambda habituel: HAB if habituel else P.conso_depart, chez_moi)
        if d.rappel:
            s.rappels.append((t, d.rappel.titre, d.rappel.texte))
            brancher_a = brancher_a or t + timedelta(minutes=5)
        if t.minute % 10 == 0:
            s.points.append((t, maison.niveau, maison.branchee, d))
        if chez_moi and trajet and t == trajet.depart:
            jour = t.date()
            e = a.pour(jour)
            conso = REEL_HABITUEL if trajet.habituel else REEL_AUTRE
            utilise = trajet.km * conso / P.capacite_kwh * 100
            avant = maison.niveau
            maison.debrancher()
            chez_moi, brancher_a = False, None
            if utilise > avant - 10:  # recharge en route
                maison.rouler(trajet.km, avant - 15)
            else:
                maison.rouler(trajet.km, utilise)
            s.departs.append(Depart(t, e.nom or "Trajet habituel", trajet.km, vise, avant, maison.niveau))
            retour = datetime.combine(e.retour or jour, ARRIVEE, P.tz)
        if d.trajet and d.trajet.depart > t:
            trajet, vise = d.trajet, d.plan.cible_pct
        if retour and t == retour:
            chez_moi, retour = True, None
            brancher_a = None if t.date() == OUBLI else t
        if chez_moi and brancher_a and t >= brancher_a and not maison.branchee:
            maison.brancher()
            brancher_a = None
        t += timedelta(minutes=1)
    return s


if __name__ == "__main__":
    s = jouer_semaine()
    for d in s.departs:
        print(f"{d.t:%a %d %H:%M} {d.nom:16} {d.km:4.0f} km  visé {d.visee:5.1f}  au départ {d.niveau:5.1f}  retour {d.arrivee:5.1f}")
    for r in s.rappels:
        print("RAPPEL", f"{r[0]:%a %d %H:%M}", *r[1:], sep="  ")
    print(len(s.maison.ordres), "ordres,", f"{s.maison.cout:.2f} €, {s.maison.kwh:.0f} kWh")
    for t, x in s.journal:
        print(f"   {t:%a %d %H:%M} {x}")
    for j in s.agenda.planning(h(14, 0).date(), 8, HAB, P.conso_depart):
        print(j)
