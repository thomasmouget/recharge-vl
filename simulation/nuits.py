"""Nuits simulées : le plan annoncé au branchement, comparé à ce qui se passe vraiment.

`jouer` montre ce qui est en jeu : pendant une panne, personne ne réagit, et les ordres des nuits
normales sont écrits à l'avance. `piloter` rejoue la même nuit avec les vraies décisions.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from maison import Maison, Panne
from lecture import Lecteur, Vue
from parametres import Parametres
from pilote import Decision, Pilote
from plan import Main, Plan, Trajet, Verdict, calculer
from trajets import Agenda, Type

# Trajet inventé. Départ à la fin des heures creuses : la limite la plus utile à contrôler.
P = Parametres(trajet_habituel_depart=Parametres.hc_fin)
HAB = P.conso_habituelle_min
CALCUL = timedelta(minutes=5)
PERDUS = {Verdict.IMPOSSIBLE, Verdict.NON_BRANCHEE, Verdict.PLAFOND}


def h(jour: int, heure: int, minute: int = 0) -> datetime:
    """Dates de septembre 2026 ; le 14 est un lundi."""
    return datetime(2026, 9, jour, heure, minute, tzinfo=P.tz)


SOIR, MATIN = h(14, 19), h(15, 7)


@dataclass
class Scene:
    maison: Maison
    main: Main = Main.AUCUNE
    plan: Plan | None = None  # le premier plan calculé voiture branchée


@dataclass
class Geste:
    """Une action, à une heure fixe ou dès qu'une condition est vraie."""

    quand: datetime | Callable[[Scene], bool]
    texte: str
    action: Callable[[Scene], None]
    application: bool = False  # ordre de l'application : sauté quand le pilote décide


@dataclass
class Nuit:
    cle: str
    titre: str
    niveau: float
    trajet: Trajet | None = Trajet(MATIN, P.trajet_habituel_km, habituel=True)
    conso: float = HAB
    debut: datetime = SOIR
    fin: datetime = MATIN
    maison: dict = field(default_factory=dict)
    pannes: list[tuple[Panne, datetime, datetime]] = field(default_factory=list)
    gestes: list[Geste] = field(default_factory=list)
    phrase: str = ""
    programmation: bool = True
    annonce_apres: timedelta = timedelta(0)  # laisser passer un changement de plafond


@dataclass
class Point:
    t: datetime
    reel: float
    vue: Vue
    plan: Plan
    etat_borne: str
    decision: Decision | None = None


@dataclass
class Alerte:
    t: datetime
    titre: str
    texte: str


@dataclass
class Resultat:
    nuit: Nuit
    points: list[Point]
    plan: Plan  # annoncé au branchement
    maison: Maison
    journal: list[tuple[datetime, str]]
    alertes: list[Alerte] = field(default_factory=list)

    @property
    def final(self) -> float:
        return self.maison.niveau

    def vu_a(self) -> Point | None:
        """Premier moment où l'application sait que ce qu'elle a annoncé ne tient plus."""
        return next((q for q in self.points
                     if q.vue.motif or q.t < self.nuit.fin and q.plan.verdict in PERDUS), None)


def jouer(nuit: Nuit) -> Resultat:
    maison = Maison(nuit.debut, nuit.niveau, branchee=True, programmation=nuit.programmation, p=P,
                    pannes=list(nuit.pannes), **nuit.maison)
    maison.debrancher()  # rejouer un vrai branchement : la session repart à zéro
    maison.brancher()
    maison.relever_borne()
    scene, lecteur = Scene(maison), Lecteur(P)
    points, journal, reste, alerte = [], [], list(nuit.gestes), ""
    t, prochain = nuit.debut, nuit.debut
    while True:
        if maison.en_panne(Panne.HA_ARRETE):  # l'application s'arrête aussi, et perd sa mémoire
            lecteur = None
            t += timedelta(minutes=1)
            maison.avancer(t)
            prochain = t
            continue
        if lecteur is None:
            lecteur = Lecteur(P)
            journal.append((t, "l'application redémarre et relit la borne"))
        vue = lecteur.lire(t, maison.lire(), scene.main, nuit.programmation)
        if vue.motif != alerte:
            journal.append((t, vue.motif or "la borne va de nouveau bien"))
            alerte = vue.motif
        if t >= prochain:
            plan = calculer(vue.etat, nuit.trajet, nuit.conso, P)
            if scene.plan is None or t <= nuit.debut + nuit.annonce_apres:
                scene.plan = plan
            points.append(Point(t, maison.niveau, vue, plan, maison.etat))
            prochain += CALCUL
        if t >= nuit.fin:
            return Resultat(nuit, points, scene.plan, maison, journal)
        while reste and (reste[0].quand(scene) if callable(reste[0].quand) else t >= reste[0].quand):
            geste = reste.pop(0)
            geste.action(scene)
            journal.append((t, geste.texte))
        t += timedelta(minutes=1)
        maison.avancer(t)


def agenda_de(nuit: Nuit) -> Agenda:
    """L'agenda qui contient le seul trajet de la nuit, déjà confirmé."""
    agenda, jour = Agenda(P), nuit.fin.date()
    if nuit.trajet is None:
        agenda.planifier(jour, Type.AUCUN)
    elif nuit.trajet.habituel:
        agenda.planifier(jour, Type.HABITUEL)
    else:
        agenda.planifier(jour, Type.AUTRE, nuit.trajet.km, nuit.trajet.depart.time())
    return agenda


def piloter(nuit: Nuit, fin: datetime | None = None, actif: bool = True) -> Resultat:
    """La même nuit, avec les décisions. Un arrêt du mini PC efface tout sauf ce que le pilote enregistre."""
    maison = Maison(nuit.debut, nuit.niveau, branchee=True, programmation=nuit.programmation, p=P,
                    pannes=list(nuit.pannes), **nuit.maison)
    agenda, journal, points, alertes, plan, enregistre = agenda_de(nuit), [], [], [], None, {}
    noter = lambda t, x: journal.append((t, x))
    pilote = Pilote(P, agenda, maison.ordonner, actif, journal=noter)
    reste, t, fin = [g for g in nuit.gestes if not g.application], nuit.debut, fin or nuit.fin
    scene = Scene(maison)
    while True:
        if maison.en_panne(Panne.HA_ARRETE):
            pilote = None
        else:
            if pilote is None:
                pilote = Pilote(P, agenda, maison.ordonner, journal=noter)
                pilote.reprendre(enregistre)
                noter(t, "l'application redémarre et relit la borne")
            d = pilote.passer(t, maison.lire(), lambda habituel: HAB if habituel else P.conso_depart)
            enregistre = pilote.en_dict()
            if d.alerte:
                alertes.append(Alerte(t, d.alerte.titre, d.alerte.texte))
            plan = plan if plan and t > nuit.debut + nuit.annonce_apres else d.plan
            if (t - nuit.debut) % CALCUL == timedelta(0):
                points.append(Point(t, maison.niveau, d.vue, d.plan, maison.etat, d))
        if t >= fin:
            return Resultat(nuit, points, plan, maison, journal, alertes)
        while reste and (reste[0].quand(scene) if callable(reste[0].quand) else t >= reste[0].quand):
            geste = reste.pop(0)
            geste.action(scene)
            noter(t, geste.texte)
        t += timedelta(minutes=1)
        maison.avancer(t)


# --- Gestes écrits à l'avance -------------------------------------------------

def _prendre(main: Main) -> Callable[[Scene], None]:
    def action(s: Scene) -> None:
        s.maison.ordonner("charge_solaire", "off")
        s.main = main
    return action


def _rendre(s: Scene) -> None:
    s.maison.ordonner("charge_solaire", "eco_mode")
    s.maison.ordonner("reprendre_programmation")
    s.main = Main.AUCUNE


def _rendre_comme_avant(s: Scene) -> None:
    """Méthode de l'application d'origine : pause, puis reprise."""
    s.maison.ordonner("pause_reprise", "off")
    _rendre(s)


def seuil(rendre: Callable[[Scene], None] = _rendre) -> list[Geste]:
    return [Geste(SOIR, "l'application prend la main", _prendre(Main.RESERVE), True),
            Geste(lambda s: s.maison.niveau >= s.plan.reserve_pct, "seuil mini atteint : elle rend la main",
                  rendre, True)]


def _debrancher(s: Scene) -> None:
    s.maison.debrancher()


def _plafond_100(s: Scene) -> None:
    s.maison.ordonner("plafond", 100.0)


def soleil(t: datetime) -> float:
    """Surplus d'une belle journée, en kW : 3,5 au plus haut, de 10 h à 17 h. Valeurs inventées."""
    local = t.astimezone(P.tz)
    x = (local.hour + local.minute / 60 - 10) / 7
    return 3.5 * math.sin(math.pi * x) if 0 < x < 1 else 0.0


def soiree_faible(t: datetime) -> float:
    """Le soir, la maison consomme et la borne ralentit : ordre de grandeur mesuré."""
    return 6.4 if 18 <= t.astimezone(P.tz).hour < 23 else 7.5


LONG = Trajet(MATIN, 300)
NORMALES = [
    Nuit("habituelle", "Retour à 40 %, trajet habituel", 40, phrase="La borne fait tout, sans aucun ordre."),
    Nuit("seuil", "Retour à 10 %, trajet habituel", 10, gestes=seuil(), maison={"puissance_kw": soiree_faible},
         phrase="Seuil mini aussitôt, puis la borne seule. La charge est plus lente le soir, comme en vrai."),
    Nuit("long", "Retour à 25 %, 300 km demain", 25, LONG, P.conso_depart, annonce_apres=timedelta(minutes=10),
         gestes=[Geste(SOIR, "l'application passe le plafond à 100 %", _plafond_100, True),
                 *seuil(),
                 Geste(lambda s: s.maison.maintenant >= s.plan.prise_de_main, "l'application reprend la main",
                       _prendre(Main.PRINCIPALE), True)],
         phrase="Seuil mini, pause, puis reprise avant 23 h. Plafond passé à 100 %."),
    Nuit("sans_trajet", "Retour à 50 %, pas de trajet", 50, None, phrase="La borne remonte à 85 % toute seule."),
    Nuit("soleil", "Branchée le dimanche à 10 h, à 45 %", 45, Trajet(h(14, 7), P.trajet_habituel_km, True), debut=h(13, 10),
         fin=h(14, 7), maison={"soleil_kw": soleil},
         phrase="Le mode éco prend le soleil en journée, la nuit complète. Ensoleillement inventé."),
]


def _toute_la_nuit(panne: Panne) -> list[tuple[Panne, datetime, datetime]]:
    return [(panne, SOIR, h(15, 12))]


PANNES = [
    Nuit("reprise_perdue", "La reprise échoue en rendant la main", 10, gestes=seuil(_rendre_comme_avant),
         pannes=_toute_la_nuit(Panne.REPRISE_PERDUE),
         phrase="Pause puis reprise, comme l'ancienne application : la reprise se perd, la borne reste en pause."),
    Nuit("muette", "La borne ne démarre pas à 23 h", 40, pannes=_toute_la_nuit(Panne.BORNE_MUETTE)),
    Nuit("pause", "Pause oubliée dans l'app Wallbox", 40,
         gestes=[Geste(h(14, 21), "pause posée dans l'app Wallbox", lambda s: s.maison.pause_dans_l_app_wallbox())]),
    Nuit("sans_programmation", "La borne a perdu sa programmation", 40, maison={}, programmation=False,
         phrase="Le calcul sait qu'il faudra tout faire ; ici, personne ne le fait."),
    Nuit("ordre_perdu", "L'ordre de charger se perd", 10, gestes=seuil()[:1],
         pannes=[(Panne.ORDRES_PERDUS, SOIR, h(14, 22))],
         phrase="Le seuil mini n'est pas fait le soir. Les heures creuses ne rattrapent pas tout."),
    Nuit("plafond", "Voiture réglée à 80 %, il faut 85 %", 40, maison={"plafond": 80.0}),
    Nuit("refus", "La voiture refuse la charge", 40, pannes=_toute_la_nuit(Panne.VOITURE_REFUSE)),
    Nuit("erreur", "Borne en erreur à 2 h", 40, pannes=[(Panne.BORNE_ERREUR, h(15, 2), h(15, 12))]),
    Nuit("courant", "Coupure de courant de 1 h à 3 h", 40, pannes=[(Panne.COURANT_COUPE, h(15, 1), h(15, 3))]),
    Nuit("illisible", "Borne illisible de 0 h à 3 h", 40, pannes=[(Panne.COUPURE_BORNE, h(15, 0), h(15, 3))],
         phrase="Elle charge quand même. Rien n'est garanti tant qu'elle ne répond pas."),
    Nuit("arret_ha", "Mini PC arrêté de 0 h à 4 h", 40, pannes=[(Panne.HA_ARRETE, h(15, 0), h(15, 4))],
         phrase="La borne continue seule : le repli fonctionne."),
    Nuit("off", "Borne laissée sur « off »", 40, maison={"solaire": "off"},
         phrase="Supposé, à vérifier : elle chargerait dès le branchement, en heures pleines."),
    Nuit("voiture_muette", "La voiture ne répond pas", 40, pannes=_toute_la_nuit(Panne.COUPURE_VOITURE),
         phrase="Plan calculé comme si elle était vide. Par prudence, l'application ne garantit plus rien."),
    Nuit("niveau_fige", "La voiture répète un vieux niveau", 40, pannes=[(Panne.NIVEAU_FIGE, h(14, 22), h(15, 12))],
         phrase="Le niveau est suivi par l'énergie que livre la borne."),
    Nuit("coupures_courtes", "Coupures courtes, comme en décembre", 40,
         pannes=[(Panne.COUPURE_BORNE, h(14, 21), h(14, 21, 2)), (Panne.COUPURE_BORNE, h(15, 1), h(15, 1, 2)),
                 (Panne.COUPURE_VOITURE, h(14, 22), h(14, 22, 6)), (Panne.COUPURE_VOITURE, h(15, 2), h(15, 2, 6))],
         phrase="Aucune alerte : c'est voulu."),
    Nuit("debranchee", "Débranchée par erreur à 1 h", 40,
         gestes=[Geste(h(15, 1), "voiture débranchée", _debrancher)]),
]

if __name__ == "__main__":
    for n in NORMALES + PANNES:
        r = jouer(n)
        a = r.vu_a()
        ecart = max((abs(q.vue.etat.niveau - q.reel) for q in r.points if q.vue.etat.niveau is not None), default=0)
        print(f"{n.cle:19} annoncé {r.plan.prevu_pct:5.1f} obtenu {r.final:5.1f}  {r.plan.verdict:14} "
              f"fin:{r.points[-2].plan.verdict:14} coût {r.plan.cout:5.2f}/{r.maison.cout:5.2f} écart {ecart:3.1f} "
              f"prise {r.plan.prise_de_main}  {f'{a.t:%H:%M} {a.vue.motif or a.plan.verdict}' if a else ''}")
        for t, x in r.journal:
            print(f"      {t:%H:%M} {x}")
        q = piloter(n)
        print(f"   AVEC LE PILOTE : {q.final:.1f} %, {q.maison.cout:.2f} €, {len(q.maison.ordres)} ordres, "
              f"{'/'.join(sorted({x.decision.couleur for x in q.points}))}")
        for t, x in q.journal:
            print(f"      {t:%H:%M} {x}")
