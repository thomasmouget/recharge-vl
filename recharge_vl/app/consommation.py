"""Consommation réaliste, apprise sur les journées récentes de conduite.

L'unité d'apprentissage est la journée, pas le trajet : un aller-retour avec une recharge sur
place compte alors comme un seul déplacement, ce qui permet de reconnaître le trajet habituel.
L'autonomie affichée par la voiture n'est jamais utilisée.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from parametres import Parametres

SAUT_RECHARGE_PCT = 3.0  # hausse de niveau, voiture débranchée, qui trahit une recharge non vue
FAUX_SAUT = timedelta(minutes=30)  # une hausse effacée avant n'a jamais existé


@dataclass(frozen=True)
class Releve:
    """Valeurs lues à un instant. None : inchangé ou indisponible."""

    instant: datetime
    km: float | None = None
    niveau: float | None = None
    branchee: bool | None = None


@dataclass(frozen=True)
class Journee:
    jour: date
    km: float
    pct: float

    def conso(self, p: Parametres) -> float:
        return self.pct / 100 * p.capacite_kwh / self.km


@dataclass(frozen=True)
class Estimation:
    kwh_par_km: float
    journees: int  # journées prises en compte
    apprise: bool  # faux : valeur choisie par l'utilisateur


def sans_faux_sauts(releves: list[Releve]) -> list[Releve]:
    """Retire les niveaux qui bondissent puis reviennent aussitôt : ni recharge, ni consommation."""
    propres, cru = [], None
    for i, r in enumerate(releves):
        if r.niveau is not None:
            if cru is not None and r.niveau > cru + SAUT_RECHARGE_PCT and any(
                    s.niveau is not None and s.niveau <= cru + SAUT_RECHARGE_PCT
                    for s in releves[i + 1:] if s.instant - r.instant < FAUX_SAUT):
                propres.append(replace(r, niveau=None))
                continue
            cru = r.niveau
        propres.append(r)
    return propres


def journees(releves: list[Releve], p: Parametres) -> list[Journee]:
    """Distance et batterie utilisée, jour par jour. Les journées douteuses sont écartées."""
    cumul: dict[date, list[float]] = {}
    douteux: set[date] = set()
    km = niveau = None
    branchee = False
    for r in sans_faux_sauts(sorted(releves, key=lambda r: r.instant)):
        jour = r.instant.astimezone(p.tz).date()
        total = cumul.setdefault(jour, [0.0, 0.0])
        if r.branchee is not None:
            branchee = r.branchee
        if r.km is not None:
            if km is not None:
                if r.km < km:
                    douteux.add(jour)
                total[0] += r.km - km
            km = r.km
        if r.niveau is not None:
            if niveau is not None and km is not None:
                baisse = niveau - r.niveau
                if baisse > 0 or not branchee:
                    total[1] += baisse
                if not branchee and -baisse > SAUT_RECHARGE_PCT:
                    douteux.add(jour)
            niveau = r.niveau
    resultat = [Journee(j, d, b) for j, (d, b) in sorted(cumul.items())
                if j not in douteux and d >= p.apprentissage_km_min and b > 0]
    return [j for j in resultat if p.conso_plausible_min <= j.conso(p) <= p.conso_plausible_max]


def est_habituelle(j: Journee, p: Parametres) -> bool:
    """Faux sans jour habituel : la distance d'exemple ne doit alors rien classer."""
    return bool(p.trajet_habituel_jours) and abs(j.km - p.trajet_habituel_km) <= p.apprentissage_tolerance_habituel * p.trajet_habituel_km


def _quantile(valeurs: list[float], q: float) -> float:
    v = sorted(valeurs)
    rang = q * (len(v) - 1)
    bas = int(rang)
    haut = min(bas + 1, len(v) - 1)
    return v[bas] + (v[haut] - v[bas]) * (rang - bas)


def estimer(liste: list[Journee], habituel: bool, aujourdhui: date, p: Parametres) -> Estimation:
    """Consommation à retenir pour le trajet habituel ou pour les autres trajets."""
    debut = aujourdhui - timedelta(days=p.apprentissage_age_max_jours)
    retenues = [j for j in liste if debut <= j.jour <= aujourdhui and est_habituelle(j, p) == habituel]
    retenues = sorted(retenues, key=lambda j: j.jour)[-p.apprentissage_journees_max:]
    consos = [j.conso(p) for j in retenues]
    depart = p.conso_habituelle_min if habituel else p.conso_depart
    if len(consos) < p.apprentissage_journees_min:
        return Estimation(depart, len(consos), False)
    apprise = _quantile(consos, p.apprentissage_quantile)
    if habituel and apprise <= depart:  # le minimum choisi par l'utilisateur ne baisse jamais
        return Estimation(depart, len(consos), False)
    return Estimation(apprise, len(consos), True)
