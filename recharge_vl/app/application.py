"""Relie les morceaux : lire, décider, enregistrer, prévenir, répondre à la page.

Ne connaît pas Home Assistant : `lire`, `envoyer` et `prevenir` sont fournis de l'extérieur, par
la maison simulée ou par `serveur.py`.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from threading import RLock

import ecran
from consommation import Estimation, Journee, Releve, estimer, journees
from lecture import Lecture
from parametres import Parametres
from pilote import Decision, Pilote, Rappel, dire
from plan import Borne, Verdict, calculer
from trajets import Agenda, Type

JOURNAL_MAX = 3000
RELEVES_JOURS = 60
FIGEE = timedelta(minutes=5)  # sans nouveau calcul depuis plus longtemps, la page le dit
NOTIFICATION_PERIMEE = timedelta(minutes=30)
BRANCHEE = {"plugged": True, "plugged_waiting_for_charge": True, "unplugged": False}


class Application:
    def __init__(self, p: Parametres, lire: Callable[[], dict[str, Lecture]],
                 envoyer: Callable[[str, str | float | None], None], fichier: Path | None = None,
                 actif: bool | None = None, prevenir: Callable[[str, str, str], None] | None = None,
                 telephones: Callable[[], dict[str, tuple[str, bool | None]]] = dict,
                 erreur: Callable[[], str] = str, horloge: Callable[[], datetime] | None = None,
                 secours: str = "/recharge-voiture", habituel_regle: bool = True,
                 distance: Callable[[str], tuple[str, int]] | None = None,
                 manquantes: Callable[[], list[str]] = list):
        """`actif` à None : comme avant l'arrêt, et en observation la première fois."""
        self.p, self.lire, self.fichier, self.prevenir = p, lire, fichier, prevenir
        self.distance, self.manquantes = distance, manquantes
        self.telephones, self.erreur, self.horloge = telephones, erreur, horloge
        self.telephone: str | None = None  # None : pas encore choisi ; vide : aucun
        self.a_prevenir: list[tuple[datetime, Rappel]] = []
        self.releves: list[Releve] = []
        self._manque_depuis: datetime | None = None
        self._manque_dit: datetime | None = None  # départ déjà annoncé comme manqué
        self._prevision: tuple[datetime, float] | None = None
        self.secours = secours  # tableau de bord de la borne, qui marche sans l'application
        self.verrou = RLock()
        self.journal: list[tuple[datetime, str]] = []
        self.journees: list[Journee] = []
        self.valeurs: dict[str, Lecture] = {}
        self.decision: Decision | None = None
        self.maintenant: datetime | None = None
        self.habituel_regle = habituel_regle
        self._habituel: dict | None = None  # saisi à l'écran ; passe avant les réglages de l'extension
        self._initial = p
        if not habituel_regle:  # ne rien supposer des habitudes de quelqu'un
            self.p = p = replace(p, trajet_habituel_jours=())
        agenda, enregistre = Agenda(p), None
        if fichier and fichier.exists():
            try:
                donnees = json.loads(fichier.read_text(encoding="utf-8"))
                agenda, enregistre = Agenda.depuis_dict(donnees["agenda"], p), donnees["pilote"]
                self.journal = [(datetime.fromisoformat(t), x) for t, x in donnees["journal"]]
                self.telephone = donnees.get("telephone")
                if donnees.get("habituel"):
                    self._regler_habituel(donnees["habituel"])
                    p = agenda.p = self.p
                self.releves = [Releve(datetime.fromisoformat(t), *r) for t, *r in donnees.get("releves", [])]
            except (ValueError, KeyError, TypeError) as erreur:
                agenda, enregistre = Agenda(p), None
                fichier.replace(fichier.with_suffix(".abime"))
                print(f"Données illisibles, mises de côté : {type(erreur).__name__}")
        self.pilote = Pilote(p, agenda, envoyer, journal=lambda t, x: self.journal.append((t, x)))
        if enregistre:
            self.pilote.reprendre(enregistre)
        if actif is not None:
            self.pilote.actif = actif
        self._ecrit = ""
        self._apprendre()

    @property
    def agenda(self) -> Agenda:
        return self.pilote.agenda

    def conso(self, habituel: bool) -> Estimation:
        jour = (self.maintenant or datetime.now(self.p.tz)).astimezone(self.p.tz).date()
        return estimer(self.journees, habituel, jour, self.p)

    # --- Un passage ----------------------------------------------------------------------

    def passer(self, t: datetime) -> Decision:
        valeurs = self.lire()  # hors du verrou : la page répond pendant une lecture lente
        with self.verrou:
            self._calculer(t, valeurs)
        self._envoyer_notifications(t)
        return self.decision

    def _calculer(self, t: datetime, valeurs: dict[str, Lecture]) -> None:
        self.maintenant, self.valeurs = t, valeurs
        self._relever(t)
        self.agenda.oublier_avant(t.astimezone(self.p.tz).date() - timedelta(days=1))
        self.decision = self.pilote.passer(t, self.valeurs, lambda h: self.conso(h).kwh_par_km,
                                            self.telephones().get(self.telephone, ("", None))[1])
        manque = None if self.pilote.actif else self._observer(t)
        self.a_prevenir += [(t, r) for r in (self.decision.rappel, self.decision.alerte, manque) if r]
        self.journal = self.journal[-JOURNAL_MAX:]
        self.enregistrer()

    def _observer(self, t: datetime) -> Rappel | None:
        """En observation : prévenir si la borne seule ne suffira pas, et comparer la prévision au réel."""
        e = ecran.Ecran(self.pilote, self.decision, t, self.p)
        parti = self._prevision and not e.etat.branchee and self._prevision[0] - t < timedelta(hours=3)
        if self._prevision and (parti or t >= self._prevision[0]):
            if not e.inconnu:
                self.journal.append((t, f"{'départ' if parti else 'heure du départ'} : {ecran.pourcent(self.decision.plan.niveau)}, "
                                        f"j'avais prévu {ecran.pourcent(self._prevision[1])} avec la borne seule"))
            self._prevision = None
        if not e.etat.branchee or not e.trajet or e.passe or e.inconnu:
            self._prevision = None
        elif self._prevision is None or self._prevision[0] != e.trajet.depart:
            self._prevision = e.trajet.depart, e.seule[1]
        if not e.perdu_seule or e.passe or self.decision.a_vous or e.etat.borne != Borne.OK:
            self._manque_depuis = None
            return None
        self._manque_depuis = self._manque_depuis or t
        if self._manque_dit == e.trajet.depart or t - self._manque_depuis < timedelta(minutes=self.p.alerte_delai_min):
            return None
        self._manque_dit = e.trajet.depart
        limite = self.decision.plan.limite_alerte
        quand = f"avant {e.heure(limite)}" if limite and limite > t else "dès maintenant"
        titre = e._titre()
        self.journal.append((t, f"notification : {titre}"))
        return Rappel(titre, f"Lancez la charge {quand} et laissez-la tourner.", False)

    def _envoyer_notifications(self, t: datetime) -> None:
        with self.verrou:
            attente, self.a_prevenir = self.a_prevenir, []
        for depuis, r in attente:
            if not self.prevenir or not self.telephone:
                continue
            try:
                self.prevenir(self.telephone, r.titre, r.texte)
            except Exception as erreur:  # noqa: BLE001 : réessayer au passage suivant
                with self.verrou:
                    if t - depuis < NOTIFICATION_PERIMEE:
                        self.a_prevenir.append((depuis, r))
                    else:
                        self.journal.append((t, f"notification perdue ({type(erreur).__name__}) : {r.titre}"))

    # --- Apprendre la consommation ---------------------------------------------------------

    def _relever(self, t: datetime) -> None:
        lu = lambda cle: self.valeurs[cle].valeur if cle in self.valeurs else None
        r = Releve(t, lu("kilometrage"), lu("batterie"), BRANCHEE.get(lu("branchement")))
        dernier = self.releves[-1] if self.releves else None
        if None in (r.km, r.niveau, r.branchee) or dernier and (r.km, r.niveau, r.branchee) == (
                dernier.km, dernier.niveau, dernier.branchee):
            return
        self.releves.append(r)
        self._apprendre()

    def reprendre_historique(self, releves: list[Releve]) -> None:
        with self.verrou:
            premier = self.releves[0].instant if self.releves else None
            self.releves = [r for r in releves if premier is None or r.instant < premier] + self.releves
            self._apprendre()

    def _apprendre(self) -> None:
        if self.releves:
            debut = self.releves[-1].instant - timedelta(days=RELEVES_JOURS)
            self.releves = [r for r in self.releves if r.instant >= debut]
            self.journees = journees(self.releves, self.p)

    def enregistrer(self) -> None:
        if not self.fichier:
            return
        texte = json.dumps({"agenda": self.agenda.en_dict(), "pilote": self.pilote.en_dict(),
                            "telephone": self.telephone, "habituel": self._habituel,
                            "releves": [(r.instant.isoformat(), r.km, r.niveau, r.branchee) for r in self.releves],
                            "journal": [(t.isoformat(), x) for t, x in self.journal]}, ensure_ascii=False)
        if texte != self._ecrit:
            provisoire = self.fichier.with_suffix(".tmp")
            provisoire.write_text(texte, encoding="utf-8")
            provisoire.replace(self.fichier)
            self._ecrit = texte

    # --- Ce que demande la page -------------------------------------------------------

    def voir(self, quoi: str, demande: dict) -> dict:
        with self.verrou:
            if self.decision is None or self.pilote.lecteur.borne_lue_a is None:
                return {"attente": self.erreur() or "Lecture de la borne et de la voiture…"}
            if self.horloge and self.horloge() - self.maintenant > FIGEE:
                raise ValueError("l'application ne calcule plus, redémarrez-la")
            if quoi == "habituel":
                return self._voir_habituel()
            if quoi == "pilotage":
                return self._voir_pilotage()
            if quoi == "accueil":
                page = ecran.accueil(self.pilote, self.decision, self.maintenant, self.p,
                                     not self.prevenir or bool(self.telephone))
                if self._trajet_ignore() and page["bandeau"]["couleur"] == "vert":
                    page["bandeau"] |= {"couleur": "orange", "titre": "Trajet de demain inconnu"}
                return page | {
                    "secours": self.secours, "telephones": self._choix() if self.telephone is None else [],
                    "habituel_a_regler": not self.habituel_regle}
            if quoi == "semaine":
                aujourdhui = self.maintenant.astimezone(self.p.tz).date()
                debut = max(_jour(demande.get("debut")) or aujourdhui, aujourdhui)
                return ecran.semaine(self.agenda, debut, aujourdhui, self.conso(True).kwh_par_km,
                                     self.conso(False).kwh_par_km, self.p) | {"habituel_regle": self.habituel_regle}
            if quoi == "diagnostic":
                return ecran.diagnostic(self.pilote, self.decision, self.maintenant, self.p, self.valeurs, self.journal,
                                        (self.conso(True), self.conso(False)), _jour(demande.get("nuit"))) | {
                    "telephones": self._choix(), "erreur": self.erreur()}
            raise KeyError(quoi)

    def faire(self, action: str, corps: dict) -> dict:
        """Une action de la page. Lève ValueError avec un message lisible si elle est refusée."""
        if action == "distance":  # hors du verrou : la réponse peut prendre quelques secondes
            return self._estimer(str(corps.get("nom") or "")[:80])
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
            elif action == "habituel":
                self._regler_habituel(corps)
                self.journal.append((self.maintenant, "trajet habituel réglé"))
            elif action == "telephone":
                self._choisir(str(corps.get("telephone") or ""))
            elif action == "piloter":
                self._piloter(corps.get("actif"))
            elif action == "essai":
                if not self.telephone:
                    raise ValueError("choisissez d'abord un téléphone")
                self.a_prevenir.append((self.maintenant, Rappel("Recharge voiture", "Essai réussi : ce téléphone sera prévenu.", False)))
            else:
                raise KeyError(action)
            self._calculer(self.maintenant, self.valeurs)
        self._envoyer_notifications(self.maintenant)
        return {"ok": True}

    def _voir_pilotage(self) -> dict:
        """Avant d'activer : ce qui manque, et les ordres qui partiraient aussitôt."""
        manquantes = self.manquantes()
        bloque = self.erreur() or (f"Introuvable dans Home Assistant : {', '.join(manquantes)}" if manquantes else "")
        if not bloque and self.decision.vue.etat.borne == Borne.ILLISIBLE:
            bloque = "La borne ne répond pas, attendez qu'elle soit lue"
        a_savoir = []
        if not self.habituel_regle:
            a_savoir.append("Trajet habituel pas réglé : seuls les trajets que vous ajoutez comptent.")
        if self.prevenir and not self.telephone:
            a_savoir.append("Aucun téléphone choisi : vous ne serez pas prévenu d'une panne.")
        return {"actif": self.pilote.actif, "bloque": bloque, "a_savoir": a_savoir,
                "branchee": self.decision.vue.etat.branchee,
                "aussitot": [] if self.pilote.actif or bloque else [dire(o)[0].upper() + dire(o)[1:] for o in self._essai()]}

    def _essai(self) -> tuple:
        """Les ordres du premier passage, calculés sur une copie : rien n'est envoyé."""
        copie = Pilote(self.p, copy.deepcopy(self.agenda), lambda *_: None, programmation=self.pilote.programmation)
        copie.reprendre(self.pilote.en_dict())
        copie.lecteur = copy.deepcopy(self.pilote.lecteur)
        copie._branchee = self.pilote._branchee
        copie.piloter(True)
        return copie.passer(self.maintenant, self.valeurs, lambda h: self.conso(h).kwh_par_km).ordres

    def _piloter(self, actif) -> None:
        if type(actif) is not bool:
            raise ValueError("demande illisible")
        if actif == self.pilote.actif:
            return
        if actif and (bloque := self._voir_pilotage()["bloque"]):
            raise ValueError(bloque)
        self.pilote.piloter(actif)
        self._prevision = self._manque_depuis = None
        self.journal.append((self.maintenant, "pilotage activé depuis l'écran" if actif else
                             "pilotage arrêté depuis l'écran : plus aucun ordre, la borne garde ses réglages"))

    def _estimer(self, destination: str) -> dict:
        if not self.distance:
            raise ValueError("estimation indisponible, réglez les kilomètres à la main")
        lieu, km = self.distance(destination)
        dizaine = lambda x: -(-x // 10) * 10  # à la dizaine au-dessus, comme le curseur
        return {"lieu": lieu, "aller": dizaine(km), "aller_retour": dizaine(2 * km)}

    def _regler_habituel(self, corps: dict) -> None:
        """Trajet habituel saisi à l'écran. En cas de refus, rien n'est changé."""
        jours = corps.get("jours")
        if not isinstance(jours, list) or not all(type(j) is int and 0 <= j <= 6 for j in jours):
            raise ValueError("choisissez les jours")
        km, pct = _nombre(corps.get("km"), "les kilomètres"), _nombre(corps.get("batterie"), "la batterie utilisée")
        try:
            depart, branchement = (time.fromisoformat(str(corps.get(c))) for c in ("depart", "branchement"))
        except ValueError:
            raise ValueError("indiquez les heures") from None
        if not 0 < km <= 2000:
            raise ValueError("indiquez les kilomètres")
        p = replace(self._initial, trajet_habituel_km=km, trajet_habituel_batterie_pct=pct, trajet_habituel_depart=depart,
                    trajet_habituel_jours=tuple(sorted(set(jours))), branchement_habituel=branchement)
        if not p.conso_plausible_min <= p.conso_habituelle_min <= p.conso_plausible_max:
            raise ValueError(f"{pct:.0f} % pour {km:.0f} km n'est pas plausible, vérifiez les deux valeurs")
        self.p, self.habituel_regle = p, True
        self._habituel = {"km": km, "batterie": pct, "depart": depart.isoformat("minutes"), "jours": sorted(set(jours)),
                          "branchement": branchement.isoformat("minutes")}
        if hasattr(self, "pilote"):
            self.pilote.p = self.pilote.lecteur.p = self.agenda.p = p
            self._apprendre()

    def _trajet_ignore(self) -> bool:
        """Rien n'est réglé ni répondu pour demain : « aucun trajet » serait une supposition."""
        demain = self.maintenant.astimezone(self.p.tz).date() + timedelta(days=1)
        return (not self.habituel_regle and not self.decision.trajet and demain not in self.agenda.prevus
                and not self.agenda.voyage(demain))

    def _voir_habituel(self) -> dict:
        p = self.p
        return {"regle": self.habituel_regle, "km": p.trajet_habituel_km, "batterie": p.trajet_habituel_batterie_pct,
                "depart": p.trajet_habituel_depart.isoformat("minutes"), "jours": list(p.trajet_habituel_jours),
                "branchement": p.branchement_habituel.isoformat("minutes")}

    def _choix(self) -> list[dict]:
        if not self.prevenir:
            return []
        return [{"cle": k, "nom": nom, "choisi": k == self.telephone} for k, (nom, _) in sorted(self.telephones().items())]

    def _choisir(self, telephone: str) -> None:
        connus = self.telephones()
        if telephone and telephone not in connus:
            raise ValueError("téléphone inconnu")
        self.telephone = telephone
        self.journal.append((self.maintenant, f"téléphone à prévenir : {connus[telephone][0] if telephone else 'aucun'}"))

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
