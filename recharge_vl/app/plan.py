"""Calcul du plan de charge. Aucune lecture, aucun ordre : des valeurs entrent, un plan sort.

Les niveaux sont en % de batterie, les énergies en kWh à la borne. Les calculs se font en temps
universel, pour rester justes les nuits de changement d'heure ; les résultats sont en heure locale.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta, timezone
from enum import StrEnum

from parametres import Parametres

EPS = 1e-6


class Borne(StrEnum):
    OK = "ok"
    EN_PAUSE = "en_pause"
    ILLISIBLE = "illisible"
    ALERTE = "alerte"


class Main(StrEnum):
    """Pourquoi l'application tient déjà la charge."""

    AUCUNE = "aucune"
    RESERVE = "reserve"
    PRINCIPALE = "principale"


class Conduite(StrEnum):
    BORNE_SEULE = "borne_seule"  # surveiller, aucun ordre
    RESERVE = "reserve"  # charger jusqu'à la réserve, puis voir la suite du plan
    TENIR = "tenir"  # charger sans pause jusqu'à la cible
    PRENDRE_LA_MAIN = "prendre_la_main"  # plus tard, à l'heure annoncée


class Verdict(StrEnum):
    AUCUN_TRAJET = "aucun_trajet"
    A_TEMPS = "a_temps"
    JUSTE_A_TEMPS = "juste_a_temps"
    ATTEINT = "atteint"
    MARGE_REDUITE = "marge_reduite"  # le trajet passe, batterie pleine, sans toute la marge
    RECHARGE_EN_ROUTE = "recharge_en_route"  # le trajet dépasse une batterie pleine
    IMPOSSIBLE = "impossible"  # pas le temps de charger avant le départ
    PLAFOND = "plafond"  # la voiture est réglée pour s'arrêter avant la cible
    NON_BRANCHEE = "non_branchee"
    NON_GARANTI = "non_garanti"  # borne illisible, en pause ou en alerte


GARANTIS = {Verdict.A_TEMPS, Verdict.JUSTE_A_TEMPS, Verdict.ATTEINT, Verdict.MARGE_REDUITE,
            Verdict.RECHARGE_EN_ROUTE}


@dataclass(frozen=True)
class Trajet:
    depart: datetime
    km: float
    habituel: bool = False
    valide: bool = True  # faux : prévu par défaut, sans réponse de l'utilisateur


@dataclass(frozen=True)
class Etat:
    maintenant: datetime
    niveau: float | None  # None : inconnu, donc compté comme vide
    branchee: bool = True
    en_charge: bool = False
    main: Main = Main.AUCUNE
    plafond_voiture: float | None = None
    programmation: bool = True  # la borne a sa programmation heures creuses
    borne: Borne = Borne.OK
    recu_pct: float = 0.0  # niveau inconnu : au moins ce que la borne a déjà livré


@dataclass(frozen=True)
class Creneau:
    debut: datetime
    fin: datetime
    par: str  # « borne » ou « application »
    motif: str  # « reserve », « cible » ou « en_plus »
    niveau_debut: float
    niveau_fin: float
    kwh: float
    cout: float


@dataclass(frozen=True)
class Plan:
    conduite: Conduite
    verdict: Verdict
    conso: float
    creneaux: tuple[Creneau, ...]
    niveau: float
    niveau_suppose_vide: bool
    reserve_pct: float
    cible_km: float | None
    cible_pct: float | None  # 100 au plus
    garanti_pct: float | None  # None : rien n'est garanti
    prevu_pct: float  # au départ, ou à la fin des heures creuses sans trajet
    prise_de_main: datetime | None
    prete_a: datetime | None  # cible atteinte ; sert aussi de « départ possible »
    avance: timedelta | None  # au-delà des 30 min de sécurité
    securite: timedelta | None  # ce qu'il reste des 30 min
    brancher_avant: datetime | None  # sécurité comprise ; peut être passé
    limite_alerte: datetime | None  # sans la sécurité ; peut être passée
    km_manquants: float
    plafond_voulu: float
    plafond_a_changer: bool
    cout: float
    cout_maximal: bool  # vrai : « au plus », car le niveau est inconnu

    def km(self, pct: float, p: Parametres) -> float:
        return pct / 100 * p.capacite_kwh / self.conso


def heures_creuses(debut: datetime, fin: datetime, p: Parametres) -> list[tuple[datetime, datetime]]:
    """Plages d'heures creuses entre deux instants, en temps universel."""
    resultat = []
    jour = debut.astimezone(p.tz).date() - timedelta(days=1)
    dernier = fin.astimezone(p.tz).date()
    while jour <= dernier:
        lendemain = jour + timedelta(days=1) if p.hc_fin <= p.hc_debut else jour
        d = datetime.combine(jour, p.hc_debut, p.tz).astimezone(timezone.utc)
        f = datetime.combine(lendemain, p.hc_fin, p.tz).astimezone(timezone.utc)
        d, f = max(d, debut), min(f, fin)
        if d < f:
            resultat.append((d, f))
        jour += timedelta(days=1)
    return resultat


def estimer_niveau(dernier_pct: float, kwh_borne: float, plafond: float | None, p: Parametres) -> float:
    """Niveau estimé entre deux lectures, d'après l'énergie livrée depuis la dernière."""
    estime = dernier_pct + max(0.0, kwh_borne) * p.rendement / p.capacite_kwh * 100
    return max(dernier_pct, min(estime, 100.0 if plafond is None else plafond))


class _Simulation:
    """Avance dans le temps en notant les créneaux de charge."""

    def __init__(self, t: datetime, niveau: float, en_charge: bool, p: Parametres):
        self.t, self.niveau, self.en_charge, self.p = t, niveau, en_charge, p
        self.creneaux: list[Creneau] = []

    def copie(self) -> "_Simulation":
        s = _Simulation(self.t, self.niveau, self.en_charge, self.p)
        s.creneaux = list(self.creneaux)
        return s

    def attendre(self, t: datetime) -> None:
        if t > self.t:
            self.t, self.en_charge = t, False

    def charger(self, cible: float, par: str, motif: str, fin: datetime | None = None) -> None:
        if self.niveau >= cible - EPS or (fin and self.t >= fin):
            return
        debut = self.t
        if not self.en_charge:
            debut += timedelta(minutes=self.p.delai_demarrage_min)
        if fin and debut >= fin:
            self.t = fin
            return
        arret = debut + timedelta(hours=(cible - self.niveau) / self.p.pct_par_heure)
        niveau = cible
        if fin and arret > fin:
            arret = fin
            niveau = self.niveau + (fin - debut) / timedelta(hours=1) * self.p.pct_par_heure
        kwh, cout = self._energie(debut, arret)
        self.creneaux.append(Creneau(debut, arret, par, motif, self.niveau, niveau, kwh, cout))
        self.t, self.niveau, self.en_charge = arret, niveau, True

    def _energie(self, debut: datetime, fin: datetime) -> tuple[float, float]:
        heure = timedelta(hours=1)
        total = (fin - debut) / heure * self.p.puissance_kw
        creuses = sum((f - d) / heure for d, f in heures_creuses(debut, fin, self.p)) * self.p.puissance_kw
        return total, creuses * self.p.prix_hc + (total - creuses) * self.p.prix_hp

    def atteint_a(self, cible: float) -> datetime | None:
        """Instant où la cible est atteinte, ou None."""
        for c in self.creneaux:
            if c.niveau_fin >= cible - EPS:
                part = (cible - c.niveau_debut) / (c.niveau_fin - c.niveau_debut)
                return c.debut + min(1.0, max(0.0, part)) * (c.fin - c.debut)
        return None

    def en_heures_creuses(self, cible: float, par: str, motif: str, fin: datetime) -> None:
        for d, f in heures_creuses(self.t, fin, self.p):
            self.attendre(d)
            self.charger(cible, par, motif, f)


def _derniere_prise(sim: _Simulation, cible: float, limite: datetime, programmation: bool,
                    p: Parametres) -> datetime | None:
    """Dernier quart d'heure où prendre la main et finir avant `limite`. None : trop tard."""

    def finit_a_temps(t: datetime) -> bool:
        s = sim.copie()
        if programmation:
            s.en_heures_creuses(cible, "borne", "cible", t)
        s.attendre(t)
        s.charger(cible, "application", "cible")
        return s.t <= limite

    quart = timedelta(minutes=15)
    t = limite.replace(minute=limite.minute // 15 * 15, second=0, microsecond=0)
    while t > sim.t and not finit_a_temps(t):
        t -= quart
    if t <= sim.t:
        return sim.t if finit_a_temps(sim.t) else None
    # Pas de trou inutile : avec la programmation, enchaîner à la fin des heures creuses ;
    # sans elle, commencer avec les heures creuses.
    for d, f in reversed(heures_creuses(sim.t, limite, p)):
        repere = f if programmation else d
        if repere <= t:
            return repere
    return t


def calculer(etat: Etat, trajet: Trajet | None, conso: float, p: Parametres) -> Plan:
    """Calcule le plan pour un état lu, un trajet et une consommation en kWh/km."""
    if etat.maintenant.tzinfo is None or (trajet and trajet.depart.tzinfo is None):
        raise ValueError("les heures doivent porter leur fuseau")
    if conso <= 0:
        raise ValueError("la consommation doit être supérieure à 0")

    def en_pct(km: float) -> float:
        return km * conso / p.capacite_kwh * 100

    maintenant = etat.maintenant.astimezone(timezone.utc)
    niveau = min(100.0, max(0.0, etat.recu_pct if etat.niveau is None else etat.niveau))
    en_charge = etat.en_charge and etat.branchee
    main = etat.main if etat.branchee else Main.AUCUNE
    reserve = min(100.0, en_pct(p.reserve_km))
    reserve_due = niveau < reserve - EPS

    cible_km = trajet.km + p.marge_km if trajet else None
    brute = en_pct(cible_km) if trajet else None
    if trajet and trajet.habituel and en_pct(trajet.km) <= p.plafond_normal_pct + EPS:
        # Choix de l'utilisateur : 85 % pour le trajet habituel, tant qu'il tient dedans.
        brute = p.plafond_normal_pct
        cible_km = brute / en_pct(1.0)
    cible = min(100.0, brute) if trajet else None
    besoin = max(reserve if reserve_due else 0.0, cible or 0.0)
    plafond_voulu = p.plafond_normal_pct if besoin <= p.plafond_normal_pct + EPS else p.plafond_long_trajet_pct
    # Le calcul suppose le bon plafond ; un plafond lu trop bas est signalé par le verdict.
    lu = etat.plafond_voiture
    plafond = max(besoin, plafond_voulu if lu is None else lu)

    sim = _Simulation(maintenant, niveau, en_charge, p)
    prise = None
    conduite = Conduite.RESERVE if reserve_due else Conduite.BORNE_SEULE

    if not trajet:
        if reserve_due:
            sim.charger(reserve, "application", "reserve")
        depart = None
        horizon = heures_creuses(sim.t, sim.t + timedelta(days=2), p)[0][1]
        prete = None
    else:
        depart = horizon = trajet.depart.astimezone(timezone.utc)
        limite = depart - timedelta(minutes=p.securite_min)
        assez = sim.copie()  # la réserve, puis les seules heures creuses
        if reserve_due:
            assez.charger(reserve, "application", "reserve")
        apres_reserve = assez.copie()
        par = "borne" if etat.programmation else "application"
        assez.en_heures_creuses(cible, par, "cible", max(depart, assez.t))
        fin_creuses = maintenant if niveau >= cible - EPS else assez.atteint_a(cible)
        creuses_suffisent = fin_creuses is not None and (fin_creuses <= limite or niveau >= cible - EPS)

        if niveau >= cible - EPS and not reserve_due:
            pass
        elif creuses_suffisent and main != Main.PRINCIPALE:
            sim = assez
            if not etat.programmation:
                a_venir = [c.debut for c in sim.creneaux if c.motif == "cible"]
                if a_venir:
                    prise = heures_creuses(apres_reserve.t, depart, p)[0][0]
                    if not reserve_due:
                        conduite = Conduite.TENIR if prise <= maintenant else Conduite.PRENDRE_LA_MAIN
        elif main == Main.PRINCIPALE:
            conduite = Conduite.TENIR
            sim.charger(max(cible, reserve if reserve_due else 0.0), "application", "cible")
        else:
            sim = apres_reserve
            prise = _derniere_prise(sim, cible, limite, etat.programmation, p)
            if prise is None:
                # Trop tard pour garder la sécurité : charger sans arrêt. Si la borne est dans ses
                # heures creuses, elle charge déjà ; la main n'est prise qu'à leur fin. Mais une
                # charge que l'application a dû lancer pour le seuil mini n'est pas lâchée en route.
                debut_hc, fin_hc = heures_creuses(sim.t, sim.t + timedelta(days=2), p)[0]
                borne_charge = debut_hc == sim.t and etat.programmation and not reserve_due
                prise = fin_hc if borne_charge else sim.t
            enchaine = prise <= sim.t
            if etat.programmation:
                sim.en_heures_creuses(cible, "borne", "cible", prise)
            if sim.niveau >= cible - EPS:
                prise = None
            else:
                sim.attendre(prise)
                sim.charger(cible, "application", "cible")
                if enchaine:  # aucune attente possible, avec ou sans réserve à faire
                    conduite, prise = Conduite.TENIR, None
                elif not reserve_due:
                    conduite = Conduite.PRENDRE_LA_MAIN
        prete = maintenant if niveau >= cible - EPS else sim.atteint_a(cible)

    # Toutes les nuits, remonter jusqu'au plafond en heures creuses : la borne s'en charge seule,
    # ou l'application si la borne n'a pas de programmation.
    if etat.programmation:
        sim.en_heures_creuses(plafond, "borne", "en_plus", horizon)
    else:
        avant = len(sim.creneaux)
        sim.en_heures_creuses(max(besoin, plafond_voulu), "application", "en_plus", horizon)
        if conduite == Conduite.BORNE_SEULE and len(sim.creneaux) > avant:
            debut_hc = heures_creuses(maintenant, horizon, p)[0][0]
            prise = debut_hc
            conduite = Conduite.TENIR if debut_hc <= maintenant else Conduite.PRENDRE_LA_MAIN

    prevu = niveau
    for c in sim.creneaux:
        if c.fin <= horizon:
            prevu = c.niveau_fin
        elif c.debut < horizon:
            prevu = c.niveau_debut + (horizon - c.debut) / (c.fin - c.debut) * (c.niveau_fin - c.niveau_debut)
    if lu is not None:
        prevu = max(niveau, min(prevu, lu))

    avance = securite = brancher_avant = limite_alerte = None
    km_manquants = 0.0
    if not trajet:
        verdict = Verdict.AUCUN_TRAJET
        if etat.borne != Borne.OK:
            verdict = Verdict.NON_GARANTI
        elif not etat.branchee:
            verdict = Verdict.NON_BRANCHEE
        elif lu is not None and besoin > max(lu, niveau) + EPS:
            verdict = Verdict.PLAFOND
    else:
        duree = timedelta(hours=max(0.0, cible - niveau) / p.pct_par_heure)
        limite_alerte = depart - duree - timedelta(minutes=p.delai_demarrage_min)
        brancher_avant = limite_alerte - timedelta(minutes=p.securite_min)
        reste = depart - prete
        securite = max(timedelta(0), min(timedelta(minutes=p.securite_min), reste))
        avance = max(timedelta(0), reste - timedelta(minutes=p.securite_min))
        km_manquants = max(0.0, brute - prevu) / en_pct(1.0)
        km_manquants = 0.0 if km_manquants < 1e-3 else km_manquants
        if etat.borne != Borne.OK:
            verdict = Verdict.NON_GARANTI
        elif not etat.branchee:
            verdict = Verdict.NON_BRANCHEE
        elif lu is not None and cible > max(lu, niveau) + EPS:
            verdict = Verdict.PLAFOND
        elif niveau < cible - EPS and prete > depart:
            verdict = Verdict.IMPOSSIBLE
        elif en_pct(trajet.km) > 100 + EPS:
            verdict = Verdict.RECHARGE_EN_ROUTE
        elif brute > 100 + EPS:
            verdict = Verdict.MARGE_REDUITE
        elif niveau >= cible - EPS:
            verdict = Verdict.ATTEINT
        elif avance < timedelta(minutes=15):
            verdict = Verdict.JUSTE_A_TEMPS
        else:
            verdict = Verdict.A_TEMPS

    def local(t: datetime | None) -> datetime | None:
        return t.astimezone(p.tz) if t else None

    return Plan(
        conduite=conduite, verdict=verdict, conso=conso,
        creneaux=tuple(Creneau(local(c.debut), local(c.fin), c.par, c.motif, c.niveau_debut,
                               c.niveau_fin, c.kwh, c.cout) for c in sim.creneaux),
        niveau=niveau, niveau_suppose_vide=etat.niveau is None, reserve_pct=reserve,
        cible_km=cible_km, cible_pct=cible, garanti_pct=cible if verdict in GARANTIS else None,
        prevu_pct=prevu, prise_de_main=local(prise), prete_a=local(prete), avance=avance,
        securite=securite, brancher_avant=local(brancher_avant), limite_alerte=local(limite_alerte),
        km_manquants=km_manquants, plafond_voulu=plafond_voulu,
        plafond_a_changer=lu is not None and abs(lu - plafond_voulu) > EPS,
        cout=sum(c.cout for c in sim.creneaux), cout_maximal=etat.niveau is None,
    )


def borne_seule(etat: Etat, horizon: datetime, plafond: float, p: Parametres,
                continue_: bool = False) -> tuple[tuple[Creneau, ...], float]:
    """Ce que la borne ferait sans l'application : créneaux et niveau à l'horizon.

    `continue_` : la charge a été lancée à la main et ne s'arrêtera pas à la fin des heures creuses.
    """
    niveau = min(100.0, max(0.0, etat.recu_pct if etat.niveau is None else etat.niveau))
    sim = _Simulation(etat.maintenant.astimezone(timezone.utc), niveau, etat.en_charge, p)
    fin = horizon.astimezone(timezone.utc)
    if etat.borne == Borne.OK or etat.borne == Borne.ILLISIBLE:
        if continue_:
            sim.charger(plafond, "borne", "cible", fin)
        elif etat.programmation:
            sim.en_heures_creuses(plafond, "borne", "cible", fin)
    return tuple(replace(c, debut=c.debut.astimezone(p.tz), fin=c.fin.astimezone(p.tz))
                 for c in sim.creneaux), sim.niveau
