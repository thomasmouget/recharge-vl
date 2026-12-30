"""Des valeurs lues dans Home Assistant à l'état attendu par le calcul. Aucun ordre ici.

La borne n'est relue que toutes les 90 secondes et la voiture toutes les 5 minutes, avec des
coupures. Ce module garde la dernière valeur sûre, écarte les faux sauts de la batterie, estime le
niveau entre deux lectures et reconnaît une vraie panne.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from parametres import Parametres
from plan import Borne, Etat, Main, estimer_niveau, heures_creuses

CHARGE = "Charging"
PLEINE = "Waiting for car demand"  # la voiture ne demande plus rien
PAUSE = "Paused"
LIBRE = {"Ready", "Locked"}  # aucune voiture
DELESTAGE = {"Waiting in queue by Power Sharing", "Waiting in queue by Power Boost"}  # la maison consomme trop
ATTENTE = {"Waiting in queue by Eco-Smart", "Scheduled", "Waiting"} | DELESTAGE
# « Disconnected » est la borne coupée du nuage, pas la voiture débranchée.
ILLISIBLES = {None, "unavailable", "unknown", "Unknown", "Disconnected", "Updating"}
ANOMALIES = {"Error": "la borne est en erreur", "Locked, car connected": "la borne est verrouillée"}
TROP = "la maison consomme trop, la borne attend"
ARRONDI_PCT = 2.0  # branchée, une baisse plus petite vient de l'arrondi, pas de la batterie
SAUT_PCT = 3.0  # hausse que rien n'explique au-delà : la lecture est mise en doute
SAUT_CONFIRME = timedelta(minutes=30)  # répétée aussi longtemps, elle est crue ; faux sauts vus : 20 min au plus
PRISE = ("plugged", "plugged_waiting_for_charge")
ECART_REFUS_PCT = 3.0  # la voiture s'arrête plus bas que ça sous son plafond : ce n'est pas normal


@dataclass(frozen=True)
class Lecture:
    """Une valeur et l'heure où elle a été relue. None : indisponible."""

    valeur: str | float | None
    lu_a: datetime


@dataclass(frozen=True)
class Vue:
    etat: Etat
    approximatif: bool  # le niveau est estimé : afficher « ≈ »
    motif: str  # pourquoi la borne n'est pas fiable, ou vide


class Lecteur:
    """Garde en mémoire ce qui a été lu, pour traverser les coupures courtes."""

    def __init__(self, p: Parametres):
        self.p = p
        self.etat_borne: str | None = None
        self.borne_lue_a: datetime | None = None
        self.depuis: datetime | None = None  # début de l'état actuel de la borne
        self.branchee = False
        self.branchee_a: datetime | None = None
        self.niveau: float | None = None
        self.niveau_lu_a: datetime | None = None
        self.dit_par_la_voiture: float | None = None  # dernière valeur crue
        self.dit_a: datetime | None = None  # dernière fois que la voiture a parlé, crue ou non
        self.energie_dite: float | None = None  # énergie de la session à cette valeur crue
        self.suspect: tuple[float, datetime] | None = None  # niveau mis en doute, et depuis quand
        self.saisi = False  # niveau donné par l'utilisateur : il tient tant que la voiture répète l'ancien
        self.energie: float | None = None
        self.energie_au_niveau: float | None = None  # énergie de la session quand le niveau a été lu
        self.plafond: float | None = None
        self.affiche: float | None = None  # dernier niveau donné, voiture branchée
        self.repris = False  # valeurs d'avant un redémarrage, pas encore confrontées à une lecture

    def lire(self, maintenant: datetime, valeurs: dict[str, Lecture], main: Main = Main.AUCUNE,
             programmation: bool = True) -> Vue:
        maintenant = maintenant.astimezone(timezone.utc)
        if self.repris and maintenant - self.dit_a > timedelta(minutes=self.p.tolerance_voiture_min):
            self.__init__(self.p)  # arrêt trop long : la voiture a pu rouler ou charger ailleurs
        self.repris = False
        self._borne(maintenant, valeurs)
        self._voiture(maintenant, valeurs)
        borne, motif = self._diagnostic(maintenant, programmation)
        niveau, approximatif = self._niveau(maintenant)
        if not self.branchee or niveau is None:
            self.affiche = None
        else:
            if self.affiche is not None and 0 < self.affiche - niveau < ARRONDI_PCT:
                niveau = self.affiche
            self.affiche = niveau
        return Vue(Etat(maintenant, niveau, branchee=self.branchee,
                        en_charge=self.branchee and self.etat_borne == CHARGE and borne != Borne.ILLISIBLE,
                        main=main, plafond_voiture=self.plafond, programmation=programmation,
                        borne=borne, recu_pct=self._recu()), approximatif, motif)

    def en_dict(self) -> dict:
        """Dernier niveau cru, pour juger la première lecture après un redémarrage."""
        if self.dit_par_la_voiture is None:
            return {}
        return {"niveau": self.dit_par_la_voiture, "dit_a": self.dit_a.isoformat(), "energie": self.energie,
                "energie_dite": self.energie_dite, "branchee_a": self.branchee_a and self.branchee_a.isoformat()}

    def reprendre(self, valeurs: dict) -> None:
        if not valeurs:
            return
        self.dit_par_la_voiture, self.energie_dite, self.energie = (valeurs[c] for c in ("niveau", "energie_dite", "energie"))
        self.repris = True
        self.dit_a = self.niveau_lu_a = datetime.fromisoformat(valeurs["dit_a"])
        self.niveau, self.energie_au_niveau = self.dit_par_la_voiture, self.energie_dite
        if valeurs.get("branchee_a"):
            self.branchee, self.branchee_a = True, datetime.fromisoformat(valeurs["branchee_a"])

    def saisir(self, niveau: float, maintenant: datetime) -> None:
        """Pourcentage lu par l'utilisateur au tableau de bord."""
        if not 0 <= niveau <= 100:
            raise ValueError("le niveau doit être compris entre 0 et 100")
        self.niveau, self.energie_au_niveau = float(niveau), self.energie
        self.niveau_lu_a, self.affiche, self.saisi = maintenant.astimezone(timezone.utc), None, True
        if self.suspect and abs(niveau - self.suspect[0]) <= SAUT_PCT:  # l'utilisateur donne raison à la voiture
            self.dit_par_la_voiture, self.energie_dite, self.suspect = self.suspect[0], self.energie, None

    def _borne(self, maintenant: datetime, valeurs: dict[str, Lecture]) -> None:
        lu = valeurs.get("etat_borne")
        if lu is None or lu.valeur in ILLISIBLES:
            if self.etat_borne is None:  # rien lu depuis le démarrage : croire la voiture
                prise = valeurs.get("branchement")
                if prise and prise.valeur in PRISE:
                    self._brancher(maintenant)
            return
        if lu.valeur != self.etat_borne:
            self.etat_borne, self.depuis = lu.valeur, lu.lu_a
        self.borne_lue_a = lu.lu_a
        if lu.valeur in LIBRE:
            if self.branchee:
                self.saisi = False  # elle part : ses prochaines lectures font foi
            self.branchee, self.branchee_a = False, None
        elif lu.valeur != "Error":
            self._brancher(lu.lu_a)
        energie = valeurs.get("energie")
        if energie and energie.valeur is not None:
            valeur = float(energie.valeur)
            if self.energie is not None and valeur < self.energie:  # nouvelle session
                self.energie_au_niveau = self.energie_dite = 0.0
            self.energie = valeur

    def _brancher(self, quand: datetime) -> None:
        if not self.branchee:
            self.branchee, self.branchee_a = True, quand

    def _voiture(self, maintenant: datetime, valeurs: dict[str, Lecture]) -> None:
        plafond, niveau = valeurs.get("plafond"), valeurs.get("batterie")
        if plafond and plafond.valeur is not None:
            self.plafond = float(plafond.valeur)
        if niveau and niveau.valeur is not None:
            valeur = float(niveau.valeur)
            credible = self._credible(valeur, niveau.lu_a, maintenant, valeurs)
            self.dit_a = niveau.lu_a
            if not credible:
                return
            self.suspect = None
            if self.saisi and valeur == self.dit_par_la_voiture:
                return
            if valeur != self.dit_par_la_voiture or self.energie_dite is None:
                self.energie_dite = self.energie
            self.dit_par_la_voiture, self.saisi = valeur, False
            if valeur != self.niveau or self.energie_au_niveau is None:
                self.niveau, self.energie_au_niveau = valeur, self.energie
            self.niveau_lu_a = niveau.lu_a

    def _credible(self, valeur: float, lu_a: datetime, maintenant: datetime, valeurs: dict[str, Lecture]) -> bool:
        """Faux pour une hausse que la charge n'explique pas. Une baisse est toujours crue : au pire,
        la charge dure plus longtemps."""
        if self.dit_par_la_voiture is None:
            return True
        silence = lu_a - self.dit_a
        if silence > timedelta(minutes=self.p.tolerance_voiture_min) and (
                not self.branchee or self.dit_a < self.branchee_a):
            return True  # muette avant d'être branchée ici : elle a pu charger ailleurs
        if self.branchee:
            debut = self.energie if self.energie_dite is None else self.energie_dite
            hausse = max(0.0, (self.energie or 0.0) - (debut or 0.0)) * self.p.rendement / self.p.capacite_kwh * 100
            if self.borne_lue_a is None or maintenant - self.borne_lue_a > timedelta(minutes=self.p.tolerance_borne_min):
                hausse = max(hausse, silence / timedelta(hours=1) * self.p.pct_par_heure)  # énergie inconnue
        else:
            prise = valeurs.get("branchement")
            if prise and prise.valeur in PRISE:
                return True  # elle charge ailleurs
            hausse = 0.0
        reference = max(self.dit_par_la_voiture, self.niveau) if self.saisi else self.dit_par_la_voiture
        if valeur <= reference + hausse + SAUT_PCT:  # se rapprocher d'un niveau saisi n'a rien de suspect
            return True
        self.suspect = valeur, self.suspect[1] if self.suspect else lu_a
        return lu_a - self.suspect[1] >= SAUT_CONFIRME

    def _recu(self) -> float:
        return (self.energie or 0.0) * self.p.rendement / self.p.capacite_kwh * 100 if self.branchee else 0.0

    def _niveau(self, maintenant: datetime) -> tuple[float | None, bool]:
        if self.niveau is None:
            return None, False
        tolerance = timedelta(minutes=self.p.tolerance_voiture_min)
        # Une lecture d'avant le branchement ne vaut que si elle est récente : la voiture a pu
        # rouler depuis. Une fois branchée, l'énergie livrée suffit à suivre le niveau.
        repere = self.branchee_a if self.branchee else maintenant
        vu = max(self.niveau_lu_a, self.dit_a) if self.suspect else self.niveau_lu_a
        if repere is not None and vu < repere - tolerance:
            return None, False
        livre = max(0.0, (self.energie or 0.0) - (self.energie_au_niveau or 0.0)) if self.branchee else 0.0
        estime = estimer_niveau(self.niveau, livre, self.plafond, self.p)
        plafond = self.p.plafond_normal_pct if self.plafond is None else self.plafond
        if self.etat_borne == PLEINE and self.branchee and estime >= plafond - ECART_REFUS_PCT:
            estime = max(estime, plafond)  # la voiture s'est arrêtée d'elle-même à son plafond
        vieux = self.branchee and maintenant - vu > tolerance
        return estime, bool(self.suspect) or vieux or estime - self.niveau >= 0.5

    def _diagnostic(self, maintenant: datetime, programmation: bool) -> tuple[Borne, str]:
        tolerance = timedelta(minutes=self.p.tolerance_borne_min)
        if self.borne_lue_a is None or maintenant - self.borne_lue_a > tolerance:
            return Borne.ILLISIBLE, "borne illisible"
        etat = self.etat_borne
        if etat == PAUSE:
            return Borne.EN_PAUSE, "borne en pause"
        connus = {CHARGE, PLEINE, "Discharging"} | ATTENTE | LIBRE
        if etat not in connus:  # Error, Locked car connected, état nouveau
            return Borne.ALERTE, ANOMALIES.get(etat, f"la borne affiche « {etat} »")
        retard = timedelta(minutes=self.p.retard_alerte_min)
        plafond = self.p.plafond_normal_pct if self.plafond is None else self.plafond
        niveau, _ = self._niveau(maintenant)
        if etat == PLEINE and maintenant - self.depuis > retard and niveau is not None \
                and niveau < plafond - ECART_REFUS_PCT:
            return Borne.ALERTE, "la voiture refuse la charge"
        if etat in ATTENTE and programmation and self.branchee and (niveau is None or niveau < plafond - 1):
            creuses = heures_creuses(maintenant - timedelta(days=1), maintenant + timedelta(seconds=1), self.p)
            for debut, fin in creuses:
                if debut <= maintenant < fin and maintenant - max(debut, self.depuis) > retard:
                    return Borne.ALERTE, TROP if etat in DELESTAGE else "la borne n'a pas démarré"
        return Borne.OK, ""
