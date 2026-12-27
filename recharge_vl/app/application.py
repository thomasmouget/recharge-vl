"""Relie les morceaux : lire, décider, enregistrer, répondre à la page. Ne connaît pas Home Assistant.

`lire` et `envoyer` sont fournis de l'extérieur : la maison simulée aujourd'hui, Home Assistant à
l'étape 6.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from threading import RLock

import ecran
from consommation import Estimation, Journee, estimer
from lecture import Lecture
from parametres import Parametres
from pilote import Decision, Pilote, Rappel
from plan import Verdict, calculer
from trajets import Agenda, Type

JOURNAL_MAX = 3000


class Application:
    def __init__(self, p: Parametres, lire: Callable[[], dict[str, Lecture]],
                 envoyer: Callable[[str, str | float | None], None], fichier: Path | None = None,
                 actif: bool = False, notifier: Callable[[Rappel], None] = lambda _r: None,
                 secours: str = "/recharge-voiture"):
        self.p, self.lire, self.fichier, self.notifier = p, lire, fichier, notifier
        self.secours = secours  # tableau de bord de la borne, qui marche sans l'application
        self.verrou = RLock()
        self.journal: list[tuple[datetime, str]] = []
        self.journees: list[Journee] = []
        self.valeurs: dict[str, Lecture] = {}
        self.decision: Decision | None = None
        self.maintenant: datetime | None = None
        agenda, enregistre = Agenda(p), None
        if fichier and fichier.exists():
            try:
                donnees = json.loads(fichier.read_text(encoding="utf-8"))
                agenda, enregistre = Agenda.depuis_dict(donnees["agenda"], p), donnees["pilote"]
                self.journal = [(datetime.fromisoformat(t), x) for t, x in donnees["journal"]]
            except (ValueError, KeyError, TypeError) as erreur:
                agenda, enregistre = Agenda(p), None
                fichier.replace(fichier.with_suffix(".abime"))
                print(f"Données illisibles, mises de côté : {type(erreur).__name__}")
        self.pilote = Pilote(p, agenda, envoyer, journal=lambda t, x: self.journal.append((t, x)))
        if enregistre:
            self.pilote.reprendre(enregistre)
        self.pilote.actif = actif
        self._ecrit = ""

    @property
    def agenda(self) -> Agenda:
        return self.pilote.agenda

    def conso(self, habituel: bool) -> Estimation:
        jour = (self.maintenant or datetime.now(self.p.tz)).astimezone(self.p.tz).date()
        return estimer(self.journees, habituel, jour, self.p)

    def passer(self, t: datetime, telephone_maison: bool | None = None) -> Decision:
        with self.verrou:
            self.maintenant, self.valeurs = t, self.lire()
            self.agenda.oublier_avant(t.astimezone(self.p.tz).date() - timedelta(days=1))
            self.decision = self.pilote.passer(t, self.valeurs, lambda h: self.conso(h).kwh_par_km, telephone_maison)
            self.journal = self.journal[-JOURNAL_MAX:]
            self.enregistrer()
        for rappel in (self.decision.rappel, self.decision.alerte):
            if rappel:
                self.notifier(rappel)
        return self.decision

    def enregistrer(self) -> None:
        if not self.fichier:
            return
        texte = json.dumps({"agenda": self.agenda.en_dict(), "pilote": self.pilote.en_dict(),
                            "journal": [(t.isoformat(), x) for t, x in self.journal]}, ensure_ascii=False)
        if texte != self._ecrit:
            provisoire = self.fichier.with_suffix(".tmp")
            provisoire.write_text(texte, encoding="utf-8")
            provisoire.replace(self.fichier)
            self._ecrit = texte

    # --- Ce que demande la page -------------------------------------------------------

    def voir(self, quoi: str, demande: dict) -> dict:
        with self.verrou:
            if self.decision is None:
                return {"attente": True}
            if quoi == "accueil":
                return ecran.accueil(self.pilote, self.decision, self.maintenant, self.p) | {"secours": self.secours}
            if quoi == "semaine":
                aujourdhui = self.maintenant.astimezone(self.p.tz).date()
                debut = max(_jour(demande.get("debut")) or aujourdhui, aujourdhui)
                return ecran.semaine(self.agenda, debut, aujourdhui, self.conso(True).kwh_par_km,
                                     self.conso(False).kwh_par_km, self.p)
            if quoi == "diagnostic":
                return ecran.diagnostic(self.pilote, self.decision, self.maintenant, self.p, self.valeurs, self.journal,
                                        (self.conso(True), self.conso(False)), _jour(demande.get("nuit")))
            raise KeyError(quoi)

    def faire(self, action: str, corps: dict) -> dict:
        """Une action de la page. Lève ValueError avec un message lisible si elle est refusée."""
        with self.verrou:
            if self.maintenant is None:
                raise ValueError("l'application démarre, réessayez dans un instant")
            if action == "apercu":
                return self._apercu(corps)
            if action == "trajet":
                self._planifier(self.agenda, corps)
            elif action == "confirmer":
                self.agenda.confirmer(self._futur(corps))
            elif action == "confirmer_semaine":
                self.agenda.confirmer_semaine(_jour(corps.get("jour")) or self._aujourdhui())
            elif action == "niveau":
                niveau = _nombre(corps.get("niveau"), "le niveau")
                self.pilote.lecteur.saisir(niveau, self.maintenant)
                self.journal.append((self.maintenant, f"niveau saisi : {niveau:.0f} %"))
            elif action == "relancer":
                self.pilote.relancer()
                self.journal.append((self.maintenant, "relance demandée depuis l'écran"))
            else:
                raise KeyError(action)
            self.passer(self.maintenant)
            return {"ok": True}

    def _aujourdhui(self) -> date:
        return self.maintenant.astimezone(self.p.tz).date()

    def _futur(self, corps: dict) -> date:
        jour = _jour(corps.get("jour"))
        prevu = self.agenda.prevus.get(jour)
        en_cours = prevu and prevu.retour and prevu.retour >= self._aujourdhui()  # avancer ou reculer le retour
        if jour is None or jour < self._aujourdhui() and not en_cours:
            raise ValueError("choisissez un jour à venir")
        return jour

    def _planifier(self, agenda: Agenda, corps: dict) -> date:
        """Remplace le trajet d'un jour. En cas de refus, rien n'est changé."""
        jour, ancien = self._futur(corps), _jour(corps.get("ancien"))
        essai = copy.deepcopy(agenda)
        for j in {ancien, jour} - {None}:
            essai.effacer(j)
        try:
            type_ = Type(corps.get("type"))
        except ValueError:
            raise ValueError("type de trajet inconnu") from None
        if type_ == Type.AUTRE:
            try:
                depart = time.fromisoformat(str(corps.get("depart")))
            except ValueError:
                raise ValueError("indiquez une heure de départ") from None
            essai.planifier(jour, type_, _nombre(corps.get("km"), "les kilomètres"), depart,
                            str(corps.get("nom") or ""), _jour(corps.get("retour")))
        else:
            essai.planifier(jour, type_)
        agenda.prevus, agenda.confirmes = essai.prevus, essai.confirmes
        return jour

    def _apercu(self, corps: dict) -> dict:
        agenda = copy.deepcopy(self.agenda)
        jour = self._planifier(agenda, corps)
        consos = self.conso(True).kwh_par_km, self.conso(False).kwh_par_km
        trajet = agenda.trajet(jour)
        if trajet is None:
            return {"couleur": "vert", "titre": "Pas de trajet",
                    "texte": f"La batterie remonte à {ecran.pourcent(self.p.plafond_normal_pct)} comme toutes les nuits."}
        conso = consos[0 if trajet.habituel else 1]
        ligne = agenda.planning(jour, 1, *consos)[0]
        plein = int(100 / 100 * self.p.capacite_kwh / conso)
        e = self.decision.vue.etat
        proche = e.branchee and agenda.prochain(self.maintenant) == trajet
        plan = calculer(e, trajet, conso, self.p) if proche else None
        besoin = trajet.km * conso / self.p.capacite_kwh * 100
        cible = min(100.0, (trajet.km + self.p.marge_km) * conso / self.p.capacite_kwh * 100)
        if trajet.habituel:
            cible = ligne.charge_pct
        couleur, titre = "vert", "Ça passe"
        texte = f"Batterie nécessaire : {ecran.pourcent(cible)}. "
        if ligne.recharge_en_route:
            couleur, titre, texte = "orange", "Recharge en route à prévoir", f"Une batterie pleine fait ≈ {plein} km. "
        elif plan and plan.verdict == Verdict.IMPOSSIBLE:
            couleur, titre = "rouge", "Trop court d'ici le départ"
            texte = f"Il manquerait ≈ {plan.km_manquants:.0f} km. Prête vers {ecran._hm(plan.prete_a)}. "
        elif besoin + self.p.marge_km * conso / self.p.capacite_kwh * 100 > 100 and not trajet.habituel:
            couleur, titre = "orange", "Ça passe, marge réduite"
        elif not plan and ligne.brancher_avant:
            couleur, titre = "orange", "À brancher tôt la veille"
        texte += f"Plafond de la voiture : {ecran.pourcent(ligne.charge_pct)} cette nuit-là. "
        if plan and plan.verdict != Verdict.IMPOSSIBLE:
            texte += (f"Prête vers {ecran._hm(plan.prete_a)}, {'≤' if plan.cout_maximal else '≈'} {ecran.euros(plan.cout)}."
                      if plan.niveau < plan.cible_pct else "Déjà assez chargée.")
        elif not plan:
            if ligne.brancher_avant:
                texte += f"Branchez la veille avant {ecran._hm(ligne.brancher_avant)}. "
            texte += "Calcul affiné la veille, avec le vrai niveau."
        return {"couleur": couleur, "titre": titre, "texte": texte.strip()}


def _jour(texte) -> date | None:
    if not texte:
        return None
    try:
        return date.fromisoformat(str(texte))
    except ValueError:
        raise ValueError("date illisible") from None


def _nombre(valeur, nom: str) -> float:
    try:
        nombre = float(str(valeur).replace(",", ".").replace("%", "").strip())
    except ValueError:
        raise ValueError(f"indiquez {nom}") from None
    if nombre != nombre or abs(nombre) == float("inf"):
        raise ValueError(f"indiquez {nom}")
    return nombre
