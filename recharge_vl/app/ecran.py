"""Ce que disent les écrans. Tous les textes et toutes les positions sont décidés ici, pas dans la page.

La page ne calcule rien : elle dessine le dictionnaire produit par `accueil`, `semaine` ou
`diagnostic`. Une valeur estimée porte « ≈ » ; rien n'est « garanti » si le plan ne le garantit pas.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from lecture import CHARGE, PAUSE, PLEINE
from parametres import Parametres
from pilote import Couleur, Decision, Pilote
from plan import Borne, Conduite, Creneau, Main, Verdict, borne_seule, heures_creuses
from trajets import Agenda, Jour, Type

JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre")
VERT, ORANGE, ROUGE = "vert", "orange", "rouge"
MINUTE = timedelta(minutes=1)
VALEURS = {  # traduites pour la page de diagnostic ; le reste s'affiche tel quel
    "Charging": "en charge", "Paused": "en pause", "Ready": "prête", "Locked": "verrouillée", "Scheduled": "programmée",
    "Waiting for car demand": "la voiture ne demande rien", "Waiting in queue by Eco-Smart": "attend (mode éco)",
    "Error": "erreur", "Disconnected": "déconnectée", "off": "arrêt", "on": "marche", "eco_mode": "éco",
    "full_solar": "solaire seul", "locked": "verrouillé", "unlocked": "déverrouillé", "plugged": "branchée",
    "unplugged": "débranchée", "charge_in_progress": "en charge", "not_in_charge": "à l'arrêt",
    "waiting_for_current_charge": "attend le courant", "charge_ended": "finie"}


def euros(v: float) -> str:
    return f"{v:.2f} €".replace(".", ",")


def pourcent(v: float) -> str:
    return f"{v + 1e-6:.0f} %"


def kwh(v: float) -> str:
    return f"{v:.1f} kWh".replace(".", ",")


class Ecran:
    def __init__(self, pilote: Pilote, d: Decision, t: datetime, p: Parametres, rappels: bool = True):
        self.pilote, self.d, self.p, self.rappels = pilote, d, p, rappels
        self.t = t.astimezone(p.tz)
        self.plan, self.trajet, self.etat = d.plan, d.trajet, d.vue.etat
        self.lecteur = pilote.lecteur
        self.depart = self.trajet.depart.astimezone(p.tz) if self.trajet else None
        self.passe = bool(self.depart and self.depart <= t)
        self.en_charge = self.etat.en_charge
        fin_hc = heures_creuses(t, t + timedelta(days=2), p)[0][1].astimezone(p.tz)
        self.horizon = self.depart if self.depart and not self.passe else fin_hc
        self.inconnu = self.etat.niveau is None
        # Sur « off », une charge en cours continue sans attendre les heures creuses.
        self.sur_off = pilote._solaire == "off"
        self.libre = self.en_charge and (pilote.geste_utilisateur or self.sur_off and not pilote.actif)
        self.voyage = self.t.date() if pilote.agenda.absent(t) else None
        self.seule: tuple[tuple[Creneau, ...], float] = borne_seule(
            self.etat, self.horizon, self._plafond(), p, self.libre)

    def _plafond(self) -> float:
        lu = self.etat.plafond_voiture
        return self.p.plafond_normal_pct if lu is None else lu

    # --- Petits morceaux ----------------------------------------------------------

    def heure(self, t: datetime) -> str:
        local = t.astimezone(self.p.tz)
        return f"{local.hour} h {local.minute:02d}" if local.minute else f"{local.hour} h"

    def quand(self) -> str:
        """« demain 7 h », « 7 h » le jour même."""
        ecart = (self.depart.date() - self.t.date()).days
        return {0: "", 1: "demain "}.get(ecart, f"{JOURS[self.depart.weekday()]} ") + self.heure(self.depart)

    def km(self, pct: float) -> str:
        return f"{int(self.plan.km(pct, self.p) + 0.01)} km"

    def valeur(self, pct: float, environ: bool = False) -> str:
        return f"{pourcent(pct)} · {'≈ ' if environ else ''}{self.km(pct)}"

    def manque(self, niveau: float) -> int:
        """Kilomètres qui manquent, marge comprise."""
        besoin = self.plan.cible_km - self.plan.km(niveau, self.p)
        return max(0, round(besoin))

    @property
    def du(self) -> bool:
        """Le départ compte sur cette charge."""
        return bool(self.trajet) and self.plan.niveau < self.plan.cible_pct - 0.5

    @property
    def alerte(self) -> bool:
        """La borne ne charge pas alors qu'il le faudrait."""
        return self.etat.branchee and self.etat.borne != Borne.ILLISIBLE and self.d.couleur == Couleur.ROUGE and (
            self.etat.borne != Borne.OK or self.d.essais >= 2)

    @property
    def plafond_bas(self) -> bool:
        """La voiture est réglée trop bas et n'a pas suivi la demande."""
        return self.plan.verdict == Verdict.PLAFOND and self.d.couleur == Couleur.ROUGE

    @property
    def observe(self) -> bool:
        return not self.pilote.actif

    @property
    def perdu_seule(self) -> bool:
        """En observation : la borne seule n'atteindra pas la cible."""
        return self.observe and self.etat.branchee and self.du and self.seule[1] < self.plan.cible_pct - 0.5

    @property
    def incertain(self) -> bool:
        """Jamais observé : une borne laissée sur « off » attend-elle les heures creuses ?"""
        return self.observe and self.etat.branchee and self.sur_off and not self.en_charge and self.du \
            and not self.perdu_seule and self.etat.borne == Borne.OK and self.lecteur.etat_borne != PLEINE

    # --- Bandeau --------------------------------------------------------------------

    def couleur(self) -> str:
        if self.perdu_seule and self.etat.borne != Borne.ILLISIBLE:
            return ROUGE
        if self.observe and self.etat.branchee and self.d.couleur == Couleur.ROUGE and not self.du \
                and self.etat.borne == Borne.OK:
            return VERT
        return ORANGE if self.incertain and self.d.couleur == Couleur.VERT else str(self.d.couleur)

    def _ligne(self) -> tuple[str, str]:
        d, plan, borne = self.d, self.plan, self.lecteur.etat_borne
        depuis = self.lecteur.depuis
        if self.voyage:
            return "En voyage", "ni charge ni rappel"
        if self.observe:
            return "Mode observation", "aucun ordre envoyé"
        if not self.etat.branchee and self.etat.borne == Borne.ILLISIBLE:
            return f"Je ne lis plus la borne depuis {self.heure(self.lecteur.borne_lue_a)}", "voiture alors débranchée"
        if not self.etat.branchee:
            return "Voiture non branchée", "rappel à votre arrivée" if self.trajet and self.rappels else ""
        if self.etat.borne == Borne.ILLISIBLE:
            lue = self.lecteur.borne_lue_a
            return (f"Je ne lis plus la borne depuis {self.heure(lue)}" if lue else "Je ne lis pas la borne"), ""
        if borne == PAUSE:
            return f"La borne est en pause depuis {self.heure(depuis)}", ""
        if self.etat.borne == Borne.ALERTE:
            return d.vue.motif[0].upper() + d.vue.motif[1:], ""
        if d.essais >= 2:
            return "La borne n'a pas confirmé la charge", f"{d.essais} essais"
        if self.plafond_bas:
            return f"La voiture s'arrêtera à {pourcent(self.etat.plafond_voiture)}", ""
        if self.inconnu and self.en_charge:
            return "Niveau inconnu", "je charge comme si elle était vide" if d.main != Main.AUCUNE else "la borne charge"
        if d.main != Main.AUCUNE and self.en_charge:
            if plan.conduite == Conduite.RESERVE:
                fin = plan.creneaux[0].fin
                return "Je charge maintenant", f"jusqu'à {self.p.reserve_km:.0f} km, vers {self.heure(fin)}"
            vers = f", vers {self.heure(plan.prete_a)}" if plan.prete_a and self.du else ""
            return "Je charge maintenant", f"jusqu'à {pourcent(plan.cible_pct or plan.plafond_voulu)}{vers}"
        if self.libre:
            return "Charge lancée à la main", "je n'y touche pas"
        if self.en_charge:
            creuses = bool(heures_creuses(self.t, self.t + MINUTE, self.p))
            return ("La borne charge" if creuses else "La borne charge au soleil"), f"depuis {self.heure(depuis)}"
        if plan.prise_de_main and plan.conduite in (Conduite.PRENDRE_LA_MAIN, Conduite.RESERVE):
            return "Pilotage actif", f"je prendrai la main à {self.heure(plan.prise_de_main)}"
        if borne == PLEINE or not plan.creneaux:
            return "Pilotage actif", "la charge est finie"
        return "Pilotage actif", f"la borne charge seule à {self._debut()}"

    def _titre(self) -> str:
        plan, v = self.plan, self.plan.verdict
        if self.voyage:
            return self._nom_voyage()
        if not self.etat.branchee:
            if not self.trajet:
                return "Aucun trajet prévu"
            if not self.inconnu and plan.niveau >= plan.cible_pct:
                return f"Déjà assez chargée pour {self.quand()}"
            tot = plan.brancher_avant > self.t
            return f"Branchez-la avant {self.heure(plan.brancher_avant)}" if tot else "Branchez-la dès que possible"
        if not self.trajet:
            return "La charge est en panne" if self.alerte else "Aucun trajet prévu"
        dep = self.quand()
        if self.alerte and self.du:
            return f"Départ de {self.heure(self.depart)} en jeu : elle ne charge pas"
        if self.etat.borne == Borne.ILLISIBLE and self.du:
            suite = "continue" if self.lecteur.etat_borne == CHARGE else "démarre"
            return f"Prête pour {dep}, si la charge {suite}"
        if self.perdu_seule:
            return f"Il manquera ≈ {self.manque(self.seule[1])} km {dep.replace('demain ', 'demain à ') if 'demain' in dep else 'à ' + dep}"
        if self.incertain and v != Verdict.IMPOSSIBLE:
            return f"Prête pour {dep}, si la borne démarre"
        if self.lecteur.etat_borne == PAUSE and self.du:
            return f"Prête pour {dep}, si la charge reprend"
        if v == Verdict.PLAFOND:
            return (f"Prête pour {dep}, si la voiture accepte {pourcent(plan.plafond_voulu)}"
                    if self.couleur() != ROUGE else f"Départ de {self.heure(self.depart)} en jeu : elle s'arrêtera avant")
        if self.inconnu and self.lecteur.etat_borne == PLEINE:
            return "Charge finie, niveau à vérifier"
        if v == Verdict.IMPOSSIBLE:
            if self.passe:
                return f"Pas encore prête : comptez {self.heure(plan.prete_a)}"
            return f"Il manquera ≈ {round(plan.km_manquants)} km à {self.heure(self.depart)}"
        if v == Verdict.RECHARGE_EN_ROUTE:
            return "Recharge en route nécessaire"
        if v == Verdict.MARGE_REDUITE:
            return f"Prête pour {dep}, marge réduite"
        if not self.du:
            return f"Déjà assez chargée pour {dep}"
        if self.couleur() == ORANGE:
            return f"Prête pour {dep}, de justesse"
        return f"Prête à temps pour {dep}" + (", même si elle est vide" if self.inconnu else "")

    def _nom_voyage(self) -> str:
        jour = next(j for j, e in self.pilote.agenda.prevus.items()
                    if e.retour and j <= self.t.date() < e.retour)
        e = self.pilote.agenda.prevus[jour]
        return f"{e.nom or 'Voyage'} : retour {JOURS[e.retour.weekday()]}"

    def _sous_titre(self) -> str:
        plan = self.plan
        if self.voyage:
            return "La charge reprendra à votre retour"
        if not self.trajet:
            if self.alerte:
                return "Aucun trajet prévu"
            if plan.niveau >= self.p.plafond_normal_pct - 0.5:
                return f"Batterie à {pourcent(plan.niveau)}"
            suite = "Remontée à" if self.etat.branchee else "Branchée, elle remonterait à"
            return f"{suite} {pourcent(plan.plafond_voulu)}, comme toutes les nuits"
        km = f"Trajet de {self.trajet.km:.0f} km"
        if plan.verdict == Verdict.IMPOSSIBLE and self.etat.branchee and not self.alerte and not self.passe:
            return f"{km} · départ possible à {self.heure(plan.prete_a)}"
        if self.couleur() == ORANGE and plan.verdict == Verdict.JUSTE_A_TEMPS and self.etat.branchee and self.du:
            return f"{km} · {plan.securite // MINUTE} min d'avance au lieu de {self.p.securite_min:.0f}"
        if plan.verdict in (Verdict.MARGE_REDUITE, Verdict.RECHARGE_EN_ROUTE):
            return f"{km} · batterie pleine ≈ {self.km(100)}"
        return f"{km} · {round(plan.cible_km - self.trajet.km)} km de marge"

    # --- Trois pavés -------------------------------------------------------------------

    def _creneaux(self) -> tuple[Creneau, ...]:
        """Ce qui va vraiment se passer : la borne seule en observation, rien pendant une panne."""
        if self.voyage or self.alerte or self.lecteur.etat_borne == PLEINE and not self.inconnu:
            return ()
        return self.seule[0] if self.observe and self.etat.branchee else self.plan.creneaux

    def _debut(self) -> str:
        if self.etat.branchee and self.lecteur.etat_borne == CHARGE:
            return self.heure(self.lecteur.depuis)
        c = self._creneaux()
        if not c:
            return "–"
        return self.heure(max(self.t, c[0].debut - timedelta(minutes=self.p.delai_demarrage_min)))

    def paves(self) -> list[dict]:
        b = self.etat.branchee
        c = self._creneaux()
        libelle, fin, couleur = "Fin", "–", self.couleur() if b else ORANGE
        if self.voyage:
            couleur = ""
        elif self.alerte:
            fin = {PAUSE: "En pause"}.get(self.lecteur.etat_borne, "En panne")
        elif self.etat.borne == Borne.ILLISIBLE:
            fin = "À vérifier"
        elif self.plafond_bas and self.du:
            fin = f"À {pourcent(self.etat.plafond_voiture)}"
        elif not c:
            fin = "Faite" if not self.du else "Aucune"
            couleur = couleur if self.du else VERT
        else:
            derniere = c[-1].fin
            if self.depart and not self.passe and self.plan.verdict != Verdict.IMPOSSIBLE:
                derniere = min(derniere, self.depart)
            fin = self.heure(derniere)
            if not b:
                libelle = "Fin si branchée"
                couleur = ORANGE if self.trajet else ""
        return [{"libelle": "Branchée", "valeur": "Oui" if b else "Non", "couleur": VERT if b else "" if self.voyage else ORANGE},
                {"libelle": "Début", "valeur": self._debut() if b or not self.voyage else "–", "couleur": ""},
                {"libelle": libelle, "valeur": fin, "couleur": couleur}]

    # --- Anneau ----------------------------------------------------------------------------

    def anneau(self) -> dict:
        plan, n = self.plan, self.plan.niveau
        environ = self.d.vue.approximatif
        arcs: list = []
        maintenant = "Maintenant" if self.etat.branchee else "Dernier niveau lu"
        lignes = [["maintenant", f"{maintenant} · {self.heure(self.t)}" if self.etat.branchee else maintenant,
                   "Inconnu" if self.inconnu else ("≈ " if environ else "") + self.valeur(n, environ)]]
        a = f"à {self.heure(self.horizon)}"
        if self.voyage:
            pass
        elif not self.etat.branchee:
            if self.trajet:
                arcs.append([plan.cible_pct, "manque"])
                lignes.append(["manque", f"Il faudrait {a}", self.valeur(plan.cible_pct)])
        elif self.alerte or self.perdu_seule or plan.verdict in (Verdict.IMPOSSIBLE, Verdict.PLAFOND):
            if self.trajet:
                arcs.append([plan.cible_pct, "manque"])
            if self.alerte:
                pause = self.lecteur.etat_borne == PAUSE
                if self.trajet:
                    lignes.append(["manque", f"Visé {a}", self.valeur(plan.cible_pct)])
                reste = n if self.etat.borne != Borne.OK else self.seule[1]
                lignes.append(["maintenant", "Si la pause dure" if pause else "Si rien ne change", self.valeur(reste, True)])
            else:
                prevu = self.seule[1] if self.observe else plan.prevu_pct
                arcs.append([prevu, "prevu"])
                lignes.append(["prevu", f"{'Borne seule' if self.observe else 'Prévu'} {a}", self.valeur(prevu, True)])
                lignes.append(["manque", "Il faudrait", self.valeur(plan.cible_pct)])
        else:
            prevu = max(n, self.seule[1] if self.observe else plan.prevu_pct)
            serre = self.couleur() == ORANGE and plan.garanti_pct is None or self.d.couleur == Couleur.ORANGE \
                and plan.verdict == Verdict.JUSTE_A_TEMPS
            arcs.append([prevu, "juste" if serre else "prevu"])
            if plan.garanti_pct is not None and not serre and not self.observe:
                arcs.append([max(n, plan.garanti_pct), "garanti"])
                lignes.append(["garanti", f"Garanti {a}", self.valeur(plan.garanti_pct)])
            if self.inconnu:
                lignes.append(["prevu", "Si elle n'est pas vide", "Davantage"])
            elif not (self.trajet and self.passe):
                lignes.append(["juste" if serre else "prevu", f"Prévu {a}", self.valeur(prevu, True)])
        arcs.append([n, "maintenant"])
        vu = self.lecteur.niveau_lu_a
        if self.inconnu:
            note = "La voiture ne donne pas son niveau. Saisissez-le pour un plan plus juste."
        elif self.lecteur.suspect:
            note = (f"La voiture annonce {self.lecteur.suspect[0]:.0f} %, une hausse que rien n'explique. "
                    f"Je l'ignore et je pars du niveau {'saisi' if self.lecteur.saisi else 'vu'} à {self.heure(vu)}.")
        elif environ:
            source = "le niveau saisi à" if self.lecteur.saisi else "la lecture de"
            note = f"Niveau estimé d'après la charge, depuis {source} {self.heure(vu)}."
        else:
            note = f"Niveau {'saisi' if self.lecteur.saisi else 'vu'} à {self.heure(vu)}."
        return {"niveau": "?" if self.inconnu else ("≈" if environ else "") + f"{n + 1e-6:.0f}",
                "km": "inconnu" if self.inconnu else ("≈ " if environ else "") + self.km(n),
                "arcs": arcs, "lignes": lignes, "note": note}

    # --- Frise -------------------------------------------------------------------------------

    def frise(self) -> dict | None:
        if self.voyage:
            return None
        plan, creneaux = self.plan, self._creneaux()
        if not self.etat.branchee:
            creneaux = ()
        a = self.t
        fin = max([self.horizon] + [c.fin.astimezone(self.p.tz) for c in creneaux if plan.verdict == Verdict.IMPOSSIBLE])
        fin = max(fin, a + MINUTE)
        x = lambda t: round(min(100.0, max(0.0, (t - a) / (fin - a) * 100)), 2)
        rouge = self.couleur() == ROUGE
        orange = self.d.couleur == Couleur.ORANGE and plan.verdict in (Verdict.JUSTE_A_TEMPS, Verdict.NON_GARANTI)
        barres = []
        for c in creneaux:
            ton = "manque" if rouge else "juste" if orange else "prevu" if c.motif == "en_plus" or self.observe else "garanti"
            if barres and barres[-1][2] == ton and barres[-1][1] == x(c.debut):
                barres[-1][1] = x(c.fin)
            elif c.debut < fin:
                barres.append([x(c.debut), x(c.fin), ton])
        limite = None
        if not self.etat.branchee and self.du:
            limite = plan.brancher_avant
        elif self.alerte or self.perdu_seule:
            limite = plan.limite_alerte
        elif plan.verdict == Verdict.IMPOSSIBLE and self.depart:
            limite = self.depart
        limite = limite if limite and a < limite < fin else None
        reperes = [(limite, self.heure(limite), "limite")] if limite else []
        reperes += [(b, self.heure(b), "") for b in (a, fin) if not limite or abs(x(b) - x(limite)) >= 24]
        assure = plan.prete_a if self.du and creneaux and not self.observe else None
        derniere = creneaux[-1].fin.astimezone(self.p.tz) if creneaux else None
        prise = plan.prise_de_main if not self.observe and self.etat.branchee and not self.alerte else None
        creuses = heures_creuses(a, fin, self.p)
        debut_hc = creuses[0][0].astimezone(self.p.tz) if creuses else None
        for t, classe in ((assure, "fort"), (prise, "fort"), (derniere, "fort"), (debut_hc, "")):
            if not t or not a < t < fin:
                continue
            if classe and 10 <= x(t) < 24:  # plus utile que l'heure actuelle, déjà dans l'anneau
                reperes = [r for r in reperes if r[0] != a]
            if all(abs(x(t) - x(r[0])) >= (24 if r[0] == a else 15) for r in reperes):
                reperes.append((t, self.heure(t), classe))
        soleil = []
        if self.etat.branchee and self.etat.borne == Borne.OK and not self.observe and plan.conduite != Conduite.TENIR:
            for j in range(2):
                d = (a + timedelta(days=j)).replace(hour=10, minute=0, second=0, microsecond=0)
                f, d = min(d.replace(hour=17), fin), max(d, a, barres and creneaux[0].motif == "reserve" and creneaux[0].fin or a)
                if d < f and self.plan.niveau < self.p.plafond_normal_pct:
                    soleil.append([x(d), x(f)])
        titre = "Cette nuit" if a.hour >= 18 or a.hour < 7 else "D'ici le départ" if self.trajet else "D'ici demain"
        if not self.etat.branchee:
            titre += ", une fois branchée"
        elif self.perdu_seule:
            titre += ", si rien ne change"
        elif self.inconnu:
            titre += ", si elle est vide"
        cout = sum(c.cout for c in creneaux) if self.observe and self.etat.branchee else plan.cout
        phrases = self._phrases(assure, creneaux, bool(soleil))
        if not creneaux and not limite and not phrases:
            return None
        montre = not self.alerte and cout > 0.005 and self.etat.borne != Borne.ILLISIBLE
        return {"titre": titre, "cout": f"{'≤' if plan.cout_maximal else '≈'} {euros(cout)}{' sans soleil' if soleil else ''}" if montre else "",
                "creuses": [[x(d), x(f)] for d, f in creuses], "barres": barres, "soleil": soleil,
                "limite": x(limite) if limite else None, "pointille": not self.etat.branchee,
                "reperes": [{"x": x(t), "texte": s, "classe": k} for t, s, k in sorted(reperes)],
                "phrases": phrases}

    def _phrases(self, assure: datetime | None, creneaux: tuple[Creneau, ...], soleil: bool) -> list[list[str]]:
        """Couples [mots en gras, suite]."""
        d, plan, r = self.d, self.plan, []
        geste = d.a_vous.split(" : ")[-1]  # la cause est déjà dans le bandeau
        if not self.etat.branchee:
            if self.trajet and plan.niveau < plan.cible_pct:
                r.append(["", "Branchée avant 23 h, la borne fera tout en heures creuses."
                          if plan.conduite == Conduite.BORNE_SEULE else
                          "Branchée maintenant, une partie se ferait avant les heures creuses."])
            return r
        if self.observe and self.du and (self.perdu_seule or self.alerte):
            r.append(["Ce que je ferais :", self._au_conditionnel()])
            if self.alerte and d.a_vous:
                r.append(["À vous :", geste + "."])
            else:
                limite = f" avant {self.heure(plan.limite_alerte)}" if plan.limite_alerte > self.t else ""
                r.append(["À vous :", f"lancez la charge{limite} et laissez-la tourner."])
            return r
        if d.a_vous or self.alerte:
            fait = d.je_fais
            if self.alerte and d.essais:
                fait = f"je renvoie l'ordre. {d.essais} essai{'s' if d.essais > 1 else ''} sans confirmation"
                fait += f", prochain à {self.heure(d.prochain_essai)}" if d.prochain_essai else ""
            elif self.etat.borne == Borne.ALERTE or self.etat.borne == Borne.ILLISIBLE:
                fait = "je surveille, et je reprends dès que la borne répond"
                if d.vue.motif == "la voiture refuse la charge":
                    fait = "je surveille : aucun ordre à la borne n'y changerait rien"
            if self.plafond_bas and not self.observe:
                fait = f"je redemande {pourcent(plan.plafond_voulu)} à la voiture, sans confirmation pour l'instant"
            if self.lecteur.etat_borne == PAUSE and not d.essais:
                r.append(["", d.a_vous[0].upper() + d.a_vous[1:] + "."])
                return r
            r.append(["Ce que je fais :", fait + "."])
            if d.a_vous:
                r.append(["À vous :", geste + "."])
            return r
        if self.observe:
            pass
        elif plan.conduite == Conduite.RESERVE and plan.prise_de_main and plan.prise_de_main > self.t:
            r.append(["", f"Je m'arrête à {self.p.reserve_km:.0f} km et je reprends à {self.heure(plan.prise_de_main)} : "
                          "la borne seule ne suffirait pas."])
        elif plan.conduite == Conduite.RESERVE:
            attente = "le soleil, sinon les heures creuses" if soleil else "les heures creuses"
            r.append(["", f"Au-delà de {self.p.reserve_km:.0f} km, aucune heure pleine : j'attends {attente}."])
        elif plan.prise_de_main and plan.conduite in (Conduite.PRENDRE_LA_MAIN, Conduite.RESERVE):
            r.append(["", f"Je prendrai la main à {self.heure(plan.prise_de_main)} : la borne seule ne suffirait pas."])
        elif plan.verdict == Verdict.IMPOSSIBLE:
            r.append(["", "Je charge sans arrêt, et je continue après l'heure prévue tant qu'elle reste branchée."])
        elif d.main == Main.AUCUNE and creneaux:
            r.append(["", "Rien à faire pour moi. Je prends la main si la borne ne démarre pas."
                      if not self.en_charge else "Rien à faire pour moi, je surveille."])
        if assure and creneaux and creneaux[-1].fin - assure > timedelta(minutes=15):
            r.append(["", f"Le trajet est assuré dès {self.heure(assure)}, la charge continue ensuite."])
        if plan.verdict == Verdict.MARGE_REDUITE:
            r.append(["", f"Il manque {round(plan.km_manquants)} km sur les {self.p.marge_km:.0f} de marge."])
        if plan.verdict == Verdict.RECHARGE_EN_ROUTE:
            r.append(["", f"Il manquera ≈ {round(plan.km_manquants - self.p.marge_km)} km, plus la marge."])
        if self.observe:
            if plan.plafond_a_changer:
                r.append(["Plafond de la voiture :", f"je le mettrais à {pourcent(plan.plafond_voulu)}, il est à "
                          f"{pourcent(self.etat.plafond_voiture)}." if self.etat.plafond_voiture is not None else
                          f"je le mettrais à {pourcent(plan.plafond_voulu)}."])
        elif plan.plafond_voulu > self.p.plafond_normal_pct and self.trajet:
            r.append([f"Plafond de la voiture : {pourcent(plan.plafond_voulu)} cette nuit,",
                      f"puis {pourcent(self.p.plafond_normal_pct)} quand vous la rebrancherez."])
        if self.observe and self.sur_off and not self.en_charge and creneaux:
            r.append(["Charge solaire à l'arrêt :", "je n'ai pas encore vu si la borne attend 23 h ou démarre aussitôt. "
                      "Vérifiez qu'elle a démarré."])
        if self.observe and not r:
            r.append(["", "La borne suffit seule : je ne prendrais pas la main." if creneaux else "Rien à charger."])
        return r

    def _au_conditionnel(self) -> str:
        plan = self.plan
        fin = f" Prête vers {self.heure(plan.prete_a)}." if plan.prete_a else ""
        if self.lecteur.etat_borne == PAUSE or self.etat.borne != Borne.OK:
            return "relancer la charge."
        if plan.conduite == Conduite.RESERVE:
            return f"charger tout de suite jusqu'à {self.p.reserve_km:.0f} km, puis finir en heures creuses.{fin}"
        if plan.conduite == Conduite.PRENDRE_LA_MAIN:
            return f"prendre la main à {self.heure(plan.prise_de_main)}.{fin}"
        return f"charger sans arrêt.{fin}"

    # --- Trajet -----------------------------------------------------------------------------------

    def carte_trajet(self) -> dict:
        agenda, demain = self.pilote.agenda, self.t.date() + timedelta(days=1)
        jour = self.depart.date() if self.depart else demain
        mot = {0: "aujourd'hui", 1: "demain"}.get((jour - self.t.date()).days, JOURS[jour.weekday()])
        h = self.p.trajet_habituel_depart.isoformat("minutes")
        habituel = {"km": self.p.trajet_habituel_km, "depart": h}
        e = agenda.pour(jour)
        base = {"jour": jour.isoformat(), "habituel": habituel, "km": e.km or self.p.trajet_habituel_km,
                "depart": e.depart.isoformat("minutes") if e.depart else h, "libelle": e.nom,
                "retour": e.retour.isoformat() if e.retour else "",
                "editer": "Trajet d'aujourd'hui" if mot == "aujourd'hui" else f"Trajet de {mot}"}
        if self.voyage:
            return base | {"etat": "voyage", "titre": self._nom_voyage(), "marque": "", "nom": ""}
        if not self.trajet:
            return base | {"etat": "aucun", "titre": "Pas de trajet demain", "marque": "", "nom": ""}
        texte = f"{self.trajet.km:.0f} km · départ {self.heure(self.depart)}"
        if agenda.a_confirmer(jour) and jour == demain:
            return base | {"etat": "a_confirmer", "question": "Demain, votre trajet habituel ?", "titre": texte}
        marque = "Habituel" if agenda.a_confirmer(jour) else "Planifié" if e.type == Type.AUTRE else "Confirmé"
        return base | {"etat": "prevu", "titre": texte, "marque": marque,
                       "nom": e.nom or ("" if mot == "demain" else mot.capitalize())}

    def tout(self) -> dict:
        gras, suite = self._ligne()
        return {"pilotage": "observation" if self.observe else "actif",
                "bandeau": {"couleur": self.couleur(), "gras": gras, "suite": suite, "titre": self._titre(),
                            "sous": self._sous_titre()},
                "paves": self.paves(), "anneau": self.anneau(), "frise": self.frise(),
                "trajet": self.carte_trajet(), "niveau_inconnu": self.inconnu and self.etat.branchee,
                "relancer": self.alerte and not self.observe and self.d.essais > 0, "a_jour": self.heure(self.t)}


def accueil(pilote: Pilote, d: Decision, t: datetime, p: Parametres, rappels: bool = True) -> dict:
    return Ecran(pilote, d, t, p, rappels).tout()


# --- Planning ---------------------------------------------------------------------------------------

def _hm(t) -> str:
    return "" if t is None else f"{t.hour} h {t.minute:02d}" if t.minute else f"{t.hour} h"


def ligne_jour(j: Jour, agenda: Agenda, p: Parametres) -> dict:
    voyage = agenda.voyage(j.jour)
    nom = {Type.HABITUEL: "Trajet habituel", Type.AUTRE: j.nom or "Autre trajet", Type.AUCUN: "Pas de trajet"}[j.type]
    details = [f"{j.km:.0f} km · départ {_hm(j.depart)}"] if j.depart else [
        f"Batterie remontée à {pourcent(p.plafond_normal_pct)}"]
    if j.absent or j.retour:
        nom, details = ("Absent" if j.absent else "Retour"), [f"{j.nom or 'Voyage'} · ni charge ni rappel"
                                                             + (" avant le retour" if j.retour else "")]
    if j.recharge_en_route:
        details.append("Recharge en route à prévoir")
    if j.brancher_avant:
        details.append(f"Brancher la veille avant {_hm(j.brancher_avant)}")
    e, jour = agenda.pour(j.jour), j.jour
    if voyage and (j.absent or j.retour):  # toucher un jour d'absence ouvre le voyage
        e, jour = agenda.prevus[voyage], voyage
    return {"jour": jour.isoformat(), "voyage": (e.nom or "Voyage") if e.retour else "",
            "abrege": JOURS[j.jour.weekday()][:3] + ".", "numero": j.jour.day,
            "date": f"{JOURS[j.jour.weekday()]} {j.jour.day} {MOIS[j.jour.month - 1]}".capitalize(),
            "nom": nom, "details": details, "charge": pourcent(j.charge_pct) if j.charge_pct else "–",
            "couleur": j.couleur, "type": str(e.type), "km": e.km or 200,
            "depart": (e.depart or p.trajet_habituel_depart).isoformat("minutes"), "libelle": e.nom,
            "retour": e.retour.isoformat() if e.retour else ""}


def semaine(agenda: Agenda, debut: date, aujourdhui: date, conso_h: float, conso_a: float, p: Parametres) -> dict:
    lundi = debut - timedelta(days=debut.weekday())
    cette = aujourdhui - timedelta(days=aujourdhui.weekday())
    fin = lundi + timedelta(days=6)
    premier = max(lundi, aujourdhui)
    jours = agenda.planning(premier, (fin - premier).days + 1, conso_h, conso_a)
    court = lambda j: f"{j.day} {MOIS[j.month - 1]}"
    reste = any(j.a_confirmer for j in jours if j.jour > aujourdhui)
    return {"titre": "Cette semaine" if lundi == cette else f"{court(lundi) if lundi.month != fin.month else lundi.day} au {court(fin)}",
            "precedente": (lundi - timedelta(days=7)).isoformat() if lundi > cette else "",
            "suivante": (lundi + timedelta(days=7)).isoformat(), "lundi": lundi.isoformat(),
            "aujourdhui": aujourdhui.isoformat(), "a_confirmer": reste,
            "jours": [ligne_jour(j, agenda, p) for j in jours]}


# --- Diagnostic ----------------------------------------------------------------------------------------

def diagnostic(pilote: Pilote, d: Decision, t: datetime, p: Parametres, valeurs: dict, journal: list,
               consos: tuple, nuit: date | None) -> dict:
    e = Ecran(pilote, d, t, p)
    plan, l = d.plan, pilote.lecteur
    h = lambda x: e.heure(x) if x else "–"
    age = lambda x: "jamais" if x is None else "à l'instant" if t - x < 2 * MINUTE else f"à {h(x)}"
    conduites = {Conduite.BORNE_SEULE: "la borne fait seule", Conduite.RESERVE: "charger jusqu'au seuil mini",
                 Conduite.TENIR: "tenir la charge jusqu'à la cible",
                 Conduite.PRENDRE_LA_MAIN: f"prendre la main à {h(plan.prise_de_main)}"}
    noms = {"etat_borne": "État de la borne", "charge_solaire": "Charge solaire", "pause_reprise": "Pause et reprise",
            "puissance": "Puissance", "energie": "Énergie de la session", "courant_max": "Courant maximal",
            "verrou": "Verrou", "batterie": "Batterie", "kilometrage": "Kilométrage", "branchement": "Branchement",
            "etat_charge": "Charge vue par la voiture", "plafond": "Plafond de la voiture"}
    unites = {"puissance": " kW", "energie": " kWh", "courant_max": " A", "batterie": " %", "kilometrage": " km",
              "plafond": " %"}

    def lu(nom):
        v = valeurs[nom]
        if v.valeur is None:
            return "indisponible"
        x = f"{v.valeur:g}".replace(".", ",") if isinstance(v.valeur, float) else VALEURS.get(v.valeur, str(v.valeur))
        ignore = " · ignorée" if nom == "batterie" and l.suspect else ""
        return f"{x}{unites.get(nom, '')} · {h(v.lu_a)}{ignore}"

    nuits = sorted({nuit_de(j[0], p) for j in journal} | {nuit_de(t, p)}, reverse=True)
    nuit = nuit if nuit in nuits else nuits[0]
    conso_h, conso_a = consos
    apprise = lambda c: f"{c.kwh_par_km:.2f} kWh/km · ".replace(".", ",") + (
        f"apprise sur {c.journees} journées" if c.apprise else f"valeur de départ")
    return {
        "blocs": [
            ["En ce moment", [
                ["Pilotage", "actif, les ordres partent" if pilote.actif else "observation, aucun ordre ne part"],
                ["Voiture branchée", f"oui, depuis {h(l.branchee_a)}" if d.vue.etat.branchee else "non"],
                ["Décision", conduites[plan.conduite]],
                ["Main tenue", {"aucune": "non", "reserve": "oui, seuil mini", "principale": "oui, jusqu'à la cible"}[str(d.main)]],
                ["Verdict", str(plan.verdict).replace("_a_", " à ").replace("_", " ")],
                ["Garanti", f"{pourcent(plan.garanti_pct)} à {h(e.depart)}" if plan.garanti_pct and e.depart else "rien"],
                ["Borne seule", f"{pourcent(e.seule[1])} à {h(e.horizon)}"],
                ["Essais non confirmés", f"{d.essais}, prochain à {h(d.prochain_essai)}" if d.essais else "aucun"],
                ["Plafond voulu / lu", f"{pourcent(plan.plafond_voulu)} / "
                                       + (pourcent(l.plafond) if l.plafond is not None else "inconnu")]]],
            ["Connexions", [
                ["Borne", ("répond" if d.vue.etat.borne != Borne.ILLISIBLE else "ne répond pas") + f", lue {age(l.borne_lue_a)}"],
                ["Voiture", ("niveau connu" if not e.inconnu else "niveau inconnu") + f", lue {age(l.niveau_lu_a)}"]]],
            ["Plan", [[f"{h(c.debut)} à {h(c.fin)}", f"{pourcent(c.niveau_debut)} à {pourcent(c.niveau_fin)} · "
                                                     f"{kwh(c.kwh)} · {euros(c.cout)} · par {'la borne' if c.par == 'borne' else 'moi'}"]
                      for c in plan.creneaux] or [["Aucun créneau", ""]]],
            ["Valeurs lues", [[nom, lu(cle)] for cle, nom in noms.items() if cle in valeurs]],
            ["Consommation retenue", [["Trajet habituel", apprise(conso_h) if p.trajet_habituel_jours else "aucun jour choisi"], ["Autres trajets", apprise(conso_a)]]]],
        "nuits": [{"jour": n.isoformat(), "texte": f"{JOURS[n.weekday()][:3]}. {n.day}"} for n in nuits[:7]],
        "nuit": nuit.isoformat(),
        "journal": [[h(j), texte] for j, texte in reversed(journal) if nuit_de(j, p) == nuit],
    }


def nuit_de(t: datetime, p: Parametres) -> date:
    """La nuit du 14 va du 14 à midi au 15 à midi."""
    return (t.astimezone(p.tz) - timedelta(hours=12)).date()


