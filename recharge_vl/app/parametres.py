"""Réglages de Recharge VL. Toute valeur utilisée par le calcul est ici, et modifiable."""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import time
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Parametres:
    # Voiture et borne
    capacite_kwh: float = 87.0  # déduit des écrans d'origine, à vérifier
    rendement: float = 0.90  # déduit ; 0,92 sur la charge complète mesurée en décembre 2026
    puissance_kw: float = 7.4
    delai_demarrage_min: float = 3.0

    # Sécurités
    marge_km: float = 30.0
    reserve_km: float = 100.0
    securite_min: float = 30.0

    # Contrat d'électricité
    hc_debut: time = time(23, 0)
    hc_fin: time = time(7, 0)
    prix_hc: float = 0.15
    prix_hp: float = 0.22
    fuseau: str = "Europe/Paris"

    # Plafond de charge de la voiture
    plafond_normal_pct: float = 85.0  # visé toutes les nuits, et cible du trajet habituel
    plafond_long_trajet_pct: float = 100.0

    # Trajet habituel, prévu par défaut les jours indiqués (0 = lundi).
    # Valeurs d'exemple : les vraies se règlent dans Home Assistant, jamais dans ce dépôt public.
    trajet_habituel_km: float = 210.0
    trajet_habituel_depart: time = time(6, 30)
    trajet_habituel_jours: tuple[int, ...] = (0, 1, 2, 3)
    trajet_habituel_batterie_pct: float = 60.0  # minimum compté pour ce trajet

    # Lecture de la borne et de la voiture : en deçà, une coupure n'est pas une alerte
    tolerance_borne_min: float = 5.0
    tolerance_voiture_min: float = 15.0
    retard_alerte_min: float = 10.0  # charge due en heures creuses, mais pas commencée

    # Ordres : relire, puis réessayer de plus en plus lentement (le dernier délai se répète)
    essais_borne_min: tuple[int, ...] = (3, 5, 10)
    essais_voiture_min: tuple[int, ...] = (6, 10, 10)  # la voiture n'est relue que toutes les 5 min
    garder_la_main_min: float = 15.0  # ne pas rendre la main pour la reprendre aussitôt
    poursuite_apres_depart_h: float = 4.0  # départ en retard : continuer si la cible n'est pas atteinte

    # Alerte au téléphone, à toute heure : le temps de laisser passer un incident qui se règle seul
    alerte_delai_min: float = 5.0
    alerte_illisible_min: float = 30.0  # borne muette alors qu'une charge est due

    # Rappel de branchement, après l'arrivée du téléphone à la maison
    rappel_delai_min: float = 5.0
    branchement_habituel: time = time(19, 0)  # au plus tard après un trajet habituel, pour le planning

    # Consommation des autres trajets et apprentissage
    conso_depart: float = 0.27  # kWh/km
    apprentissage_journees_min: int = 3
    apprentissage_journees_max: int = 10
    apprentissage_age_max_jours: int = 45
    apprentissage_km_min: float = 50.0
    apprentissage_quantile: float = 0.8  # 0,5 = trajet moyen ; plus haut = plus prudent
    apprentissage_tolerance_habituel: float = 0.10
    conso_plausible_min: float = 0.10
    conso_plausible_max: float = 0.45

    def __post_init__(self) -> None:
        for nom in ("capacite_kwh", "puissance_kw", "conso_depart", "trajet_habituel_km"):
            if not getattr(self, nom) > 0:
                raise ValueError(f"{nom} doit être supérieur à 0")
        for nom in ("delai_demarrage_min", "marge_km", "reserve_km", "securite_min", "prix_hc", "prix_hp",
                    "tolerance_borne_min", "tolerance_voiture_min", "retard_alerte_min"):
            if not getattr(self, nom) >= 0:
                raise ValueError(f"{nom} ne peut pas être négatif")
        if not 0 < self.rendement <= 1:
            raise ValueError("rendement doit être compris entre 0 et 1")
        if not 0 < self.plafond_normal_pct <= self.plafond_long_trajet_pct <= 100:
            raise ValueError("plafonds incohérents")
        if not 0 < self.trajet_habituel_batterie_pct <= 100:
            raise ValueError("trajet_habituel_batterie_pct doit être compris entre 0 et 100")
        if not 0 <= self.apprentissage_quantile <= 1:
            raise ValueError("apprentissage_quantile doit être compris entre 0 et 1")
        if not 1 <= self.apprentissage_journees_min <= self.apprentissage_journees_max:
            raise ValueError("nombre de journées d'apprentissage incohérent")
        for nom in ("essais_borne_min", "essais_voiture_min"):
            if not getattr(self, nom) or min(getattr(self, nom)) < 1:
                raise ValueError(f"{nom} : il faut des délais d'au moins 1 min")
        if self.hc_debut == self.hc_fin:
            raise ValueError("les heures creuses ne peuvent pas durer 0 ou 24 h")
        ZoneInfo(self.fuseau)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.fuseau)

    @property
    def conso_habituelle_min(self) -> float:
        """kWh/km déduits de la batterie comptée au minimum pour le trajet habituel."""
        return self.trajet_habituel_batterie_pct / 100 * self.capacite_kwh / self.trajet_habituel_km

    @property
    def pct_par_heure(self) -> float:
        return self.puissance_kw * self.rendement / self.capacite_kwh * 100

    @classmethod
    def depuis_dict(cls, valeurs: dict) -> "Parametres":
        """Construit les réglages depuis du JSON ; les heures s'écrivent « 23:00 »."""
        connus = {f.name: f for f in fields(cls)}
        inconnus = set(valeurs) - set(connus)
        if inconnus:
            raise ValueError(f"réglages inconnus : {', '.join(sorted(inconnus))}")
        propres = {}
        for nom, v in valeurs.items():
            defaut = connus[nom].default
            if isinstance(defaut, time):
                v = time.fromisoformat(v) if isinstance(v, str) else v
            elif isinstance(defaut, tuple):
                v = tuple(int(x) for x in v)
            elif isinstance(defaut, (int, float)):
                v = type(defaut)(v)
            propres[nom] = v
        return cls(**propres)
