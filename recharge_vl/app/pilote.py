"""Les décisions : prendre la main, relire, réessayer, rendre la main.

À chaque passage, le pilote lit, calcule le plan, compare ce qu'il veut à ce que la borne montre,
et envoie au plus un ordre à la borne et un à la voiture. Un ordre n'est réussi que quand la
relecture le montre. En mode observation, aucun ordre ne part.

Le pilote ne met jamais la borne en pause : une pause vient donc toujours de quelqu'un d'autre.
Sur « off », la borne suit quand même sa programmation (observé sur la vraie borne) : couper le
pilotage en pleine prise de main ne laisse donc pas la voiture sans charge.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum

from lecture import CHARGE, DELESTAGE, PAUSE, PLEINE, TROP, Lecteur, Lecture, Vue
from parametres import Parametres
from plan import Borne, Conduite, Main, Plan, Trajet, Verdict, calculer, heures_creuses
from trajets import Agenda

SOLAIRE, INTERRUPTEUR, PROGRAMMATION, PLAFOND = ("charge_solaire", "pause_reprise", "reprendre_programmation",
                                               "plafond")
PAS_DEMARREE = "la borne n'a pas démarré"
Ordre = tuple[str, str | float | None]


class Couleur(StrEnum):
    VERT = "vert"  # tenu, avec toute la sécurité
    ORANGE = "orange"  # tenu mais entamé, ou quelque chose à faire
    ROUGE = "rouge"  # pas tenu, ou charge en panne


@dataclass(frozen=True)
class Rappel:
    """Notification à envoyer au téléphone. `question` : proposer les réponses au trajet de demain."""

    titre: str
    texte: str
    question: bool


@dataclass(frozen=True)
class Decision:
    vue: Vue
    plan: Plan
    trajet: Trajet | None
    couleur: Couleur
    main: Main
    je_fais: str
    a_vous: str  # vide : rien à faire
    essais: int  # sans confirmation
    prochain_essai: datetime | None
    ordres: tuple[Ordre, ...]  # envoyés pendant ce passage
    rappel: Rappel | None
    alerte: Rappel | None = None  # charge en panne, geste nécessaire ; à envoyer même la nuit


@dataclass
class Suivi:
    """Essais en cours vers un même but."""

    essais: int = 0
    dernier: datetime | None = None
    ordre: Ordre | None = None

    def prochain(self, ordre: Ordre, delais: tuple[int, ...], enchainer: timedelta) -> datetime | None:
        """Quand envoyer cet ordre. None : tout de suite."""
        if self.dernier is None:
            return None
        if ordre != self.ordre:  # l'ordre d'avant a pris : passer au suivant
            return self.dernier + enchainer
        return self.dernier + timedelta(minutes=delais[min(self.essais, len(delais)) - 1])


@dataclass
class Pilote:
    p: Parametres
    agenda: Agenda
    envoyer: Callable[[str, str | float | None], None]  # lève une exception en cas d'échec
    actif: bool = False  # livré en mode observation
    programmation: bool = True  # la borne a sa programmation heures creuses
    journal: Callable[[datetime, str], None] = lambda _t, _x: None
    main: Main = Main.AUCUNE
    secours: bool = False  # la borne devait charger seule et ne l'a pas fait
    a_rendre: bool = False
    marche_forcee: bool = False  # « reprise » envoyée : elle passe avant la programmation
    geste_utilisateur: bool = False  # charge lancée à la main : ne pas la contrarier
    plafond_utilisateur: bool = False  # plafond relevé à la main dans la voiture : le garder
    heure_passee: datetime | None = None  # départ dont l'heure est passée, voiture encore branchée
    alerte_envoyee: bool = False
    trajet: Trajet | None = None
    borne: Suivi = field(default_factory=Suivi)
    voiture: Suivi = field(default_factory=Suivi)

    def __post_init__(self) -> None:
        self.lecteur = Lecteur(self.p)
        self._solaire: str | None = None
        self._soleil = False
        self._plafond: float | None = None
        self._branchee = False
        self._aurait: Ordre | None = None
        self._note = ""
        self._suspect: float | None = None
        self._maison: bool | None = None
        self._arrivee: datetime | None = None
        self._panne_depuis: datetime | None = None

    # --- Gestes de l'utilisateur ------------------------------------------------

    def relancer(self) -> None:
        """Bouton « Relancer la charge » : essayer tout de suite."""
        self.borne, self.voiture = Suivi(), Suivi()

    def piloter(self, actif: bool) -> None:
        """Active ou coupe le pilotage. Coupé, plus aucun ordre ne part, même pour rendre la main."""
        if actif == self.actif:
            return
        self.actif = actif
        # Ce qui a été déduit dans l'autre mode ne vaut plus : tout est relu au passage suivant.
        self.main, self.secours, self.a_rendre, self.marche_forcee = Main.AUCUNE, False, False, False
        self._solaire = self._aurait = None
        self.relancer()

    # --- Un passage --------------------------------------------------------------

    def passer(self, t: datetime, valeurs: dict[str, Lecture], conso: Callable[[bool], float],
               telephone_maison: bool | None = None) -> Decision:
        """`conso` donne les kWh/km pour le trajet habituel (vrai) ou un autre (faux)."""
        vue = self.lecteur.lire(t, valeurs, self.main, self.programmation)
        self._noter_saut(t)
        if self.lecteur.borne_lue_a and vue.etat.branchee != self._branchee:
            self._changer_branchement(t, vue.etat.branchee)
        self.trajet = self._choisir_trajet(t, vue, conso)
        plan = calculer(vue.etat, self.trajet, conso(bool(self.trajet and self.trajet.habituel)), self.p)
        self._voir_solaire(t, valeurs, vue, plan)
        creuses = self._en_heures_creuses(t)
        charger = self._veut_charger(t, vue, plan, creuses)
        ordres = []
        ordre, bloque = (self._pour_charger(valeurs, creuses) if charger else self._pour_rendre(t, valeurs, creuses))
        if self._agir(t, self.borne, ordre, bloque, self.p.essais_borne_min):
            ordres.append(ordre)
            if charger and self.actif:
                self.a_rendre = True
        if charger and self.a_rendre and self.actif:
            self.main = Main.PRINCIPALE if plan.conduite == Conduite.TENIR or self.secours else Main.RESERVE
        elif not charger and not self.a_rendre:
            self.main = Main.AUCUNE
        self._voir_plafond(t, valeurs, vue)
        plafond = self._pour_plafond(t, vue, plan)
        if self._agir(t, self.voiture, plafond, False, self.p.essais_voiture_min):
            ordres.append(plafond)
        decision = self._raconter(t, vue, plan, charger, ordre, plafond, tuple(ordres), creuses,
                                  self._rappel(t, vue, plan, telephone_maison))
        decision = replace(decision, alerte=self._alerte(t, decision))
        if vue.etat.branchee and decision.a_vous != self._note:
            self._note = decision.a_vous
            self.journal(t, decision.a_vous or "tout est rentré dans l'ordre")
        return decision

    def _noter_saut(self, t: datetime) -> None:
        suspect, cru = self.lecteur.suspect, self.lecteur.dit_par_la_voiture
        if suspect and self._suspect is None:
            self.journal(t, f"batterie annoncée à {suspect[0]:.0f} %, hausse inexpliquée : ignorée, je reste sur {cru:.0f} %")
        elif not suspect and self._suspect is not None:
            self.journal(t, f"batterie : lecture de nouveau crue, {cru:.0f} %")
        self._suspect = suspect[0] if suspect else None

    def _changer_branchement(self, t: datetime, branchee: bool) -> None:
        self._branchee = branchee
        if not branchee:
            self.a_rendre = self.a_rendre or self.main != Main.AUCUNE
            self.main, self.secours, self.geste_utilisateur, self.marche_forcee = Main.AUCUNE, False, False, False
            self.heure_passee, self.alerte_envoyee, self.plafond_utilisateur = None, False, False
        self.borne, self.voiture = Suivi(), Suivi()
        self.journal(t, "voiture branchée" if branchee else "voiture débranchée")

    def _choisir_trajet(self, t: datetime, vue: Vue, conso: Callable[[bool], float]) -> Trajet | None:
        """Le prochain trajet, ou celui dont l'heure vient de passer si la voiture n'est pas prête."""
        ancien = self.trajet
        if ancien and ancien.depart <= t and vue.etat.branchee \
                and t - ancien.depart < timedelta(hours=self.p.poursuite_apres_depart_h):
            plan = calculer(vue.etat, ancien, conso(ancien.habituel), self.p)
            plafond = 100.0 if vue.etat.plafond_voiture is None else vue.etat.plafond_voiture
            if plan.niveau < min(plan.cible_pct, plafond) - 0.5 and self.lecteur.etat_borne != PLEINE:
                return ancien
        if ancien and ancien.depart <= t and vue.etat.branchee:
            self.heure_passee = ancien.depart
        return self.agenda.prochain(t)

    def _pour_bientot(self, t: datetime) -> bool:
        """Un départ avant la nuit suivante."""
        return self.trajet is not None and self.trajet.depart - t < timedelta(hours=24)

    def _en_heures_creuses(self, t: datetime) -> bool:
        return bool(heures_creuses(t, t + timedelta(seconds=1), self.p))

    def _voir_solaire(self, t: datetime, valeurs: dict[str, Lecture], vue: Vue, plan: Plan) -> None:
        """Repère qui a mis la borne sur « off » : l'application, l'utilisateur, ou avant elle."""
        lu, puissance = valeurs.get(SOLAIRE), valeurs.get("puissance")
        if lu is None or lu.valeur is None:
            return
        # À pleine puissance, c'est la programmation de la borne qui charge, pas le soleil.
        self._soleil = lu.valeur != "off" and (puissance is None or (puissance.valeur or 0) < 0.8 * self.p.puissance_kw)
        avant, self._solaire = self._solaire, lu.valeur
        if self._solaire == "off" and self.main == Main.AUCUNE and not self.a_rendre and not self.geste_utilisateur:
            a_la_main = avant not in (None, "off") or (
                self.lecteur.etat_borne == CHARGE and not self._en_heures_creuses(t))
            if a_la_main and vue.etat.branchee:
                self.geste_utilisateur = True
                self.journal(t, "charge lancée à la main : je n'y touche pas jusqu'au débranchement")
            else:
                self.a_rendre = True  # trouvée sur « off » : remettre le mode éco

    def _voir_plafond(self, t: datetime, valeurs: dict[str, Lecture], vue: Vue) -> None:
        """Un plafond relevé à la main, voiture branchée, est respecté jusqu'au débranchement."""
        lu = valeurs.get(PLAFOND)
        if lu is None or lu.valeur is None:
            return
        avant, self._plafond = self._plafond, lu.valeur
        if avant is None or lu.valeur <= avant or not vue.etat.branchee or self.voiture.ordre == (PLAFOND, lu.valeur):
            return
        self.plafond_utilisateur = True
        self.journal(t, f"plafond de la voiture relevé à {lu.valeur:.0f} % à la main : je le garde jusqu'au débranchement")

    # --- Que veut-on ? -------------------------------------------------------------

    def _veut_charger(self, t: datetime, vue: Vue, plan: Plan, creuses: bool) -> bool:
        if not vue.etat.branchee:
            return False
        if plan.conduite in (Conduite.RESERVE, Conduite.TENIR):
            return True
        en_pause = self.lecteur.etat_borne == PAUSE
        if creuses and plan.niveau < plan.plafond_voulu - 0.5 and self.lecteur.etat_borne != PLEINE:
            # Sans trajet dans les 24 h, une pause posée par l'utilisateur est respectée.
            if not self.secours and self.programmation and (
                    vue.motif == PAS_DEMARREE or en_pause and self._pour_bientot(t)):
                self.secours = True
                self.journal(t, "la borne devait charger seule : je prends la main")
        else:
            self.secours = False
        if self.secours:
            return True
        bientot = timedelta(minutes=self.p.garder_la_main_min)
        return bool(self.main != Main.AUCUNE and plan.conduite == Conduite.PRENDRE_LA_MAIN
                    and plan.prise_de_main and plan.prise_de_main - t <= bientot)

    # --- Quel ordre manque-t-il ? ----------------------------------------------------

    def _pour_charger(self, valeurs: dict[str, Lecture], creuses: bool) -> tuple[Ordre | None, bool]:
        """Prochain ordre, et vrai si la borne est dans un état où aucun ordre ne sert."""
        etat, solaire = self.lecteur.etat_borne, self._solaire
        lu = valeurs.get("etat_borne")
        if lu is None or lu.valeur != etat or solaire is None:
            return None, True  # illisible : attendre la lecture suivante
        if etat == CHARGE:
            seule = creuses and self.programmation  # en heures creuses, elle charge déjà d'elle-même
            return (None if solaire == "off" or self.marche_forcee or seule else (SOLAIRE, "off")), False
        if etat == PLEINE:
            return None, False
        if etat in DELESTAGE:
            return None, True  # la maison consomme trop : la borne repart seule, aucun ordre n'y change rien
        if etat == PAUSE:
            return (INTERRUPTEUR, "on"), False
        bouton = valeurs.get(INTERRUPTEUR)
        if bouton is None or bouton.valeur is None:  # en erreur, verrouillée…
            return None, True
        return ((SOLAIRE, "off") if solaire != "off" else (INTERRUPTEUR, "on")), False

    def _pour_rendre(self, t: datetime, valeurs: dict[str, Lecture], creuses: bool) -> tuple[Ordre | None, bool]:
        if not self.a_rendre or self.geste_utilisateur:
            return None, False
        lu, puissance = valeurs.get(SOLAIRE), valeurs.get("puissance")
        if lu is None or lu.valeur is None:
            return None, True
        if lu.valeur != "eco_mode":
            return (SOLAIRE, "eco_mode"), False
        if self.marche_forcee:
            relu = self.borne.ordre == (PROGRAMMATION, None) and lu.lu_a > self.borne.dernier
            forcee = not creuses and puissance and (puissance.valeur or 0) > 0.8 * self.p.puissance_kw
            if not relu or forcee:
                return (PROGRAMMATION, None), False
            self.marche_forcee = False
        self.a_rendre = False
        self.journal(t, "main rendue : la borne est en mode éco")
        return None, False

    def _pour_plafond(self, t: datetime, vue: Vue, plan: Plan) -> Ordre | None:
        """Seulement branchée à la maison. Le retour à 85 % se fait au branchement suivant : le poser
        à l'heure du départ limiterait une recharge en route."""
        if self.heure_passee and t - self.heure_passee < timedelta(hours=12):
            return None  # sur le départ ; au-delà, la voiture n'est pas partie
        releve = self.plafond_utilisateur and (self.lecteur.plafond or 0) >= plan.plafond_voulu
        if vue.etat.branchee and plan.plafond_a_changer and not releve:
            return PLAFOND, plan.plafond_voulu
        return None

    # --- Envoyer et relire ------------------------------------------------------------

    def _agir(self, t: datetime, suivi: Suivi, ordre: Ordre | None, bloque: bool, delais: tuple[int, ...]) -> bool:
        """Envoie l'ordre si c'est le moment. Vrai s'il est parti, même en erreur."""
        if ordre is None:
            if not bloque and suivi.essais:
                self.journal(t, f"confirmé par relecture : {dire(suivi.ordre)}")
                suivi.essais, suivi.dernier, suivi.ordre = 0, None, None
            return False
        if not self.actif:
            if ordre != self._aurait:
                self._aurait = ordre
                self.journal(t, f"observation : j'aurais envoyé « {dire(ordre)} »")
            return False
        # Après un ordre suivi d'effet, une borne qui n'est pas en pause a droit au délai de démarrage.
        vite = ordre[0] != INTERRUPTEUR or self.lecteur.etat_borne == PAUSE
        quand = suivi.prochain(ordre, delais, timedelta(minutes=1 if vite else delais[0]))
        if quand and t < quand:
            return False
        suivi.essais = suivi.essais + 1 if ordre == suivi.ordre else 1
        suivi.ordre, suivi.dernier = ordre, t
        numero = f", essai {suivi.essais}" if suivi.essais > 1 else ""
        try:
            self.envoyer(*ordre)
        except Exception as erreur:  # noqa: BLE001 : toute erreur se traite pareil, on réessaiera
            self.journal(t, f"{dire(ordre)}{numero} : refusé ({nommer(erreur)})")
            return True
        if ordre == (INTERRUPTEUR, "on"):
            self.marche_forcee = True
        self.journal(t, f"{dire(ordre)}{numero}")
        return True

    # --- Dire ce qui se passe -----------------------------------------------------------

    def _raconter(self, t: datetime, vue: Vue, plan: Plan, charger: bool, ordre: Ordre | None,
                  plafond: Ordre | None, ordres: tuple[Ordre, ...], creuses: bool, rappel: Rappel | None) -> Decision:
        def prochain(s: Suivi, o: Ordre | None, delais: tuple[int, ...]) -> datetime | None:
            return s.prochain(o, delais, timedelta(minutes=delais[0])) if o and self.actif else None

        etat, essais = self.lecteur.etat_borne, self.borne.essais if ordre else 0
        limite = f" avant {heure(plan.limite_alerte, self.p)}" if plan.limite_alerte and plan.limite_alerte > t else ""
        du = charger or creuses and self._pour_bientot(t) and plan.niveau < plan.cible_pct
        a_vous = ""
        if not vue.etat.branchee:
            if self.trajet and not self.agenda.absent(t) and (vue.etat.niveau is None or plan.niveau < plan.cible_pct):
                a_vous = (f"branchez la voiture avant {heure(plan.brancher_avant, self.p)}"
                          if plan.brancher_avant > t else "branchez la voiture dès que possible")
        elif vue.etat.borne == Borne.ILLISIBLE:
            a_vous = "la borne ne répond plus : vérifiez dans l'app Wallbox qu'elle charge" if du else ""
        elif vue.motif == "la voiture refuse la charge":
            a_vous = "la voiture refuse la charge : regardez si une programmation est réglée dans la voiture"
        elif vue.motif == TROP:
            a_vous = f"{TROP} : arrêtez un gros appareil"
        elif vue.etat.borne == Borne.ALERTE and vue.motif != PAS_DEMARREE:
            a_vous = f"{vue.motif} : regardez la borne et l'app Wallbox"
        elif etat == PAUSE and not charger:
            relance = "à 23 h" if self.p.hc_debut.hour == 23 else f"à {self.p.hc_debut:%H h %M}"
            if not self._pour_bientot(t):
                a_vous = "la borne est en pause, et ce n'est pas moi : relancez-la si vous voulez charger"
            elif plan.prise_de_main:
                a_vous = f"la borne est en pause, et ce n'est pas moi : je la relance à {heure(plan.prise_de_main, self.p)}"
            else:
                a_vous = f"la borne est en pause, et ce n'est pas moi : je la relance {relance}"
        elif charger and self.actif and essais >= 2:
            a_vous = f"la borne ne suit pas mes ordres : lancez la charge dans l'app Wallbox{limite}"
        elif not charger and self.a_rendre and essais >= 2:
            a_vous = "le mode éco ne revient pas : remettez-le dans l'app Wallbox"
        if vue.etat.branchee and plafond and self.voiture.essais >= 2 and not a_vous:
            a_vous = f"réglez le plafond de la voiture à {plan.plafond_voulu:.0f} %"
        return Decision(vue, plan, self.trajet, self._couleur(vue, plan, du, essais), self.main,
                        self._je_fais(vue, plan, charger, ordre), a_vous, essais,
                        prochain(self.borne, ordre, self.p.essais_borne_min), ordres, rappel)

    def _je_fais(self, vue: Vue, plan: Plan, charger: bool, ordre: Ordre | None) -> str:
        if not vue.etat.branchee:
            return "j'attends le branchement"
        if charger and not self.actif:
            return "rien : mode observation"
        if charger:
            if ordre:
                return "je demande la charge et j'attends la confirmation de la borne"
            return "je charge jusqu'au seuil mini" if plan.conduite == Conduite.RESERVE else "je tiens la charge"
        if plan.conduite == Conduite.PRENDRE_LA_MAIN and plan.prise_de_main:
            return f"je prendrai la main à {heure(plan.prise_de_main, self.p)}"
        return "rien : la borne travaille seule, je surveille"

    def _couleur(self, vue: Vue, plan: Plan, du: bool, essais: int) -> Couleur:
        if not vue.etat.branchee:
            assez = self.trajet is None or vue.etat.niveau is not None and plan.niveau >= plan.cible_pct
            return Couleur.VERT if assez or self.agenda.absent(vue.etat.maintenant) else Couleur.ORANGE
        if vue.etat.borne == Borne.ILLISIBLE:
            return Couleur.ORANGE
        if vue.etat.borne != Borne.OK:
            return Couleur.ROUGE if du or vue.etat.borne == Borne.ALERTE else Couleur.ORANGE
        if vue.etat.niveau is None and self.lecteur.etat_borne == PLEINE:
            return Couleur.ORANGE  # pleine, ou bien elle refuse : impossible à dire sans le niveau
        if plan.verdict == Verdict.PLAFOND:  # l'ordre vient de partir : attendre la relecture
            return Couleur.ORANGE if self.actif and self.voiture.essais < 2 else Couleur.ROUGE
        if plan.verdict == Verdict.IMPOSSIBLE or essais >= 2 and du:
            return Couleur.ROUGE
        if plan.verdict in (Verdict.MARGE_REDUITE, Verdict.RECHARGE_EN_ROUTE):
            return Couleur.ORANGE
        if plan.verdict == Verdict.JUSTE_A_TEMPS and plan.securite < timedelta(minutes=self.p.securite_min):
            return Couleur.ORANGE
        return Couleur.VERT

    def _rappel(self, t: datetime, vue: Vue, plan: Plan, maison: bool | None) -> Rappel | None:
        """Une seule notification par arrivée du téléphone, si la voiture n'est toujours pas branchée."""
        if maison is not None:
            if maison and self._maison is False:
                self._arrivee = t
            elif not maison:
                self._arrivee = None
            self._maison = maison
        if self._arrivee is None or t - self._arrivee < timedelta(minutes=self.p.rappel_delai_min):
            return None
        self._arrivee = None
        demain = t.astimezone(self.p.tz).date() + timedelta(days=1)
        trajet = self.agenda.prochain(t)
        if vue.etat.branchee or self.agenda.absent(t):
            return None
        if trajet is None:
            if demain in self.agenda.prevus:  # « pas de trajet », déjà répondu
                return None
            return Rappel("Voiture non branchée", "Un trajet demain ?", True)
        limite = (f"Branchez la voiture avant {heure(plan.brancher_avant, self.p)}."
                  if plan.brancher_avant > t else "Branchez la voiture dès maintenant.")
        depart = f"{trajet.km:.0f} km, départ à {heure(trajet.depart, self.p)}"
        if not trajet.valide:
            return Rappel("Votre trajet habituel demain ?", f"{depart}. {limite}", True)
        return Rappel("Voiture non branchée", f"Prochain trajet : {depart}. {limite}", False)

    def _alerte(self, t: datetime, d: Decision) -> Rappel | None:
        """Une notification par panne, quelle que soit l'heure, puis une autre quand la charge a repris."""
        illisible = d.vue.etat.borne == Borne.ILLISIBLE
        panne = d.vue.etat.branchee and d.a_vous and (illisible or d.couleur == Couleur.ROUGE)
        if not panne:
            self._panne_depuis = None
            if self.alerte_envoyee and not illisible and self.lecteur.etat_borne in (CHARGE, PLEINE):
                self.alerte_envoyee = False
                self.journal(t, "notification : la charge a repris")
                return Rappel("La charge a repris", "Plus rien à faire.", False)
            return None
        self._panne_depuis = self._panne_depuis or t
        delai = self.p.alerte_illisible_min if illisible else self.p.alerte_delai_min
        if self.alerte_envoyee or t - self._panne_depuis < timedelta(minutes=delai):
            return None
        self.alerte_envoyee = True
        texte = d.a_vous[0].upper() + d.a_vous[1:] + "."
        self.journal(t, f"notification : {texte}")
        return Rappel("Charge à vérifier" if illisible else "La voiture ne charge pas", texte, False)

    # --- Conserver --------------------------------------------------------------------------

    def en_dict(self) -> dict:
        """À enregistrer à chaque passage, pour reprendre après un redémarrage."""
        return {"actif": self.actif, "main": str(self.main), "secours": self.secours, "a_rendre": self.a_rendre,
                "marche_forcee": self.marche_forcee, "geste_utilisateur": self.geste_utilisateur,
                "alerte_envoyee": self.alerte_envoyee, "plafond_utilisateur": self.plafond_utilisateur,
                "plafond": self._plafond, "lecture": self.lecteur.en_dict(),
                "heure_passee": self.heure_passee and self.heure_passee.isoformat()}

    def reprendre(self, valeurs: dict) -> None:
        self.actif = bool(valeurs["actif"])
        self.main = Main(valeurs["main"])
        for nom in ("secours", "a_rendre", "marche_forcee", "geste_utilisateur", "alerte_envoyee",
                    "plafond_utilisateur"):
            setattr(self, nom, bool(valeurs.get(nom)))
        self._plafond = valeurs.get("plafond")
        self.lecteur.reprendre(valeurs.get("lecture") or {})
        passee = valeurs.get("heure_passee")
        self.heure_passee = datetime.fromisoformat(passee) if passee else None
        self._branchee = self.alerte_envoyee or self.main != Main.AUCUNE or self.geste_utilisateur or self.secours \
            or bool(passee) or self.lecteur.branchee


def nommer(erreur: Exception) -> str:
    """Le genre d'erreur et son numéro, jamais son texte : il peut contenir une adresse."""
    return f"{type(erreur).__name__} {getattr(erreur, 'code', '')}".strip()


def heure(t: datetime, p: Parametres) -> str:
    local = t.astimezone(p.tz)
    return f"{local.hour} h {local.minute:02d}" if local.minute else f"{local.hour} h"


def dire(ordre: Ordre) -> str:
    reglage, valeur = ordre
    return {(SOLAIRE, "off"): "charger maintenant", (SOLAIRE, "eco_mode"): "remettre le mode éco",
            (INTERRUPTEUR, "on"): "relancer la charge", (PROGRAMMATION, None): "reprendre la programmation",
            }.get(ordre, f"plafond de la voiture à {valeur:.0f} %" if reglage == PLAFOND else f"{reglage} {valeur}")
