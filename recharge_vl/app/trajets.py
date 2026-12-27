"""Trajets planifiés à l'avance : jour par jour, voyages compris.

Sans rien de planifié, le trajet habituel est prévu les jours choisis et reste à confirmer le soir.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from parametres import Parametres
from plan import Etat, Trajet, calculer


class Type(StrEnum):
    HABITUEL = "habituel"
    AUTRE = "autre"
    AUCUN = "aucun"


@dataclass(frozen=True)
class Prevu:
    """Ce qui est enregistré pour un jour. `retour` : jour du retour, pour un voyage."""

    type: Type
    km: float = 0.0
    depart: time | None = None
    nom: str = ""
    retour: date | None = None


@dataclass(frozen=True)
class Jour:
    """Une ligne du planning."""

    jour: date
    type: Type
    km: float
    depart: time | None
    nom: str
    absent: bool  # parti en voyage : ni charge ni rappel
    retour: bool
    a_confirmer: bool
    charge_pct: float | None  # charge visée la nuit d'avant
    couleur: str  # « vert », « orange » ou vide
    recharge_en_route: bool
    brancher_avant: datetime | None  # la veille, seulement s'il faut s'y prendre plus tôt


class Agenda:
    def __init__(self, p: Parametres):
        self.p = p
        self.prevus: dict[date, Prevu] = {}
        self.confirmes: set[date] = set()  # trajets habituels par défaut, acceptés

    # --- Écrire ---------------------------------------------------------------

    def planifier(self, jour: date, type: Type, km: float = 0.0, depart: time | None = None, nom: str = "",
                  retour: date | None = None) -> None:
        type = Type(type)
        if type == Type.AUTRE:
            if not 0 < km <= 2000 or depart is None:
                raise ValueError("il faut des kilomètres et une heure de départ")
            if retour is not None and retour <= jour:
                raise ValueError("le retour doit être après le départ")
        else:
            km, depart, nom, retour = 0.0, None, "", None
        voyage = self.voyage(jour)
        if voyage and jour < self.prevus[voyage].retour:
            raise ValueError(f"un voyage est déjà prévu du {voyage:%d/%m} au {self.prevus[voyage].retour:%d/%m}")
        occupe = [j for j in self.prevus if retour and jour < j < retour and self.prevus[j].type != Type.AUCUN]
        if occupe:
            raise ValueError(f"un trajet est déjà prévu le {min(occupe):%d/%m}")
        self.prevus[jour] = Prevu(type, float(km), depart, nom.strip()[:40], retour)

    def effacer(self, jour: date) -> None:
        """Revient au trajet par défaut."""
        self.prevus.pop(jour, None)
        self.confirmes.discard(jour)

    def confirmer(self, *jours: date) -> None:
        self.confirmes.update(jours)

    def confirmer_semaine(self, jour: date) -> None:
        lundi = jour - timedelta(days=jour.weekday())
        self.confirmer(*(lundi + timedelta(days=i) for i in range(7)))

    def oublier_avant(self, jour: date) -> None:
        self.prevus = {j: e for j, e in self.prevus.items() if (e.retour or j) >= jour}
        self.confirmes = {j for j in self.confirmes if j >= jour}

    # --- Lire -----------------------------------------------------------------

    def voyage(self, jour: date) -> date | None:
        """Jour de départ du voyage en cours ce jour-là, jour du retour compris."""
        return next((j for j, e in self.prevus.items() if e.retour and j < jour <= e.retour), None)

    def pour(self, jour: date) -> Prevu:
        if jour in self.prevus:
            return self.prevus[jour]
        if not self.voyage(jour) and jour.weekday() in self.p.trajet_habituel_jours:
            return Prevu(Type.HABITUEL)
        return Prevu(Type.AUCUN)

    def a_confirmer(self, jour: date) -> bool:
        """Trajet prévu par défaut, sans réponse. Un trajet planifié n'est plus demandé."""
        return jour not in self.prevus and jour not in self.confirmes and self.pour(jour).type == Type.HABITUEL

    def trajet(self, jour: date) -> Trajet | None:
        e = self.pour(jour)
        if e.type == Type.AUCUN:
            return None
        if e.type == Type.HABITUEL:
            return Trajet(datetime.combine(jour, self.p.trajet_habituel_depart, self.p.tz),
                          self.p.trajet_habituel_km, habituel=True, valide=not self.a_confirmer(jour))
        return Trajet(datetime.combine(jour, e.depart, self.p.tz), e.km)

    def prochain(self, maintenant: datetime) -> Trajet | None:
        """Prochain départ d'aujourd'hui ou de demain : au-delà, 85 % chaque nuit suffisent."""
        aujourdhui = maintenant.astimezone(self.p.tz).date()
        for jour in (aujourdhui, aujourdhui + timedelta(days=1)):
            trajet = self.trajet(jour)
            if trajet and trajet.depart > maintenant:
                return trajet
        return None

    def absent(self, maintenant: datetime) -> bool:
        """En voyage : parti, et pas encore au jour du retour."""
        local = maintenant.astimezone(self.p.tz)
        for j, e in self.prevus.items():
            if e.retour and datetime.combine(j, e.depart, self.p.tz) <= local and local.date() < e.retour:
                return True
        return False

    # --- Planning -------------------------------------------------------------

    def planning(self, debut: date, jours: int, conso_habituelle: float, conso_autre: float) -> list[Jour]:
        """Charge à viser pour chaque jour. Indicatif : le vrai niveau n'est connu que la veille au soir."""
        return [self._jour(debut + timedelta(days=i), conso_habituelle, conso_autre) for i in range(jours)]

    def _besoin(self, jour: date, conso_h: float, conso_a: float) -> tuple[float, float]:
        """Plafond voulu avant ce jour, et batterie utilisée dans la journée."""
        t = self.trajet(jour)
        if t is None:
            return self.p.plafond_normal_pct, 0.0
        conso = conso_h if t.habituel else conso_a
        plein = Etat(t.depart - timedelta(hours=1), 100.0)
        return calculer(plein, t, conso, self.p).plafond_voulu, t.km * conso / self.p.capacite_kwh * 100

    def _jour(self, jour: date, conso_h: float, conso_a: float) -> Jour:
        voyage, e, t = self.voyage(jour), self.pour(jour), self.trajet(jour)
        nom = self.prevus[voyage].nom if voyage and jour not in self.prevus else e.nom
        if voyage and t is None:
            return Jour(jour, Type.AUCUN, 0.0, None, nom, jour < self.prevus[voyage].retour,
                        jour == self.prevus[voyage].retour, False, None, "", False, None)
        plafond, utilise = self._besoin(jour, conso_h, conso_a)
        if t is None:
            return Jour(jour, e.type, 0.0, None, "", False, False, False, plafond, "", False, None)
        veille = jour - timedelta(days=1)
        if self.voyage(veille) or (veille in self.prevus and self.prevus[veille].retour):
            niveau = 5.0  # retour de voyage : compter presque vide
        else:
            depart_veille, utilise_veille = self._besoin(veille, conso_h, conso_a)
            niveau = max(5.0, depart_veille - utilise_veille)
        midi = datetime.combine(veille, time(12), self.p.tz)
        plan = calculer(Etat(midi, niveau, branchee=False), t, conso_h if t.habituel else conso_a, self.p)
        habituel = datetime.combine(veille, self.p.branchement_habituel, self.p.tz)
        tot = not t.habituel and niveau < plan.cible_pct and plan.brancher_avant < habituel
        route = utilise > 100
        return Jour(jour, e.type, t.km, t.depart.time(), nom, False, False, self.a_confirmer(jour), plafond,
                    "orange" if tot or route else "vert", route, plan.brancher_avant if tot else None)

    # --- Conserver ------------------------------------------------------------

    def en_dict(self) -> dict:
        return {"prevus": {j.isoformat(): {"type": str(e.type), "km": e.km, "nom": e.nom,
                                           "depart": e.depart and e.depart.isoformat("minutes"),
                                           "retour": e.retour and e.retour.isoformat()}
                           for j, e in sorted(self.prevus.items())},
                "confirmes": sorted(j.isoformat() for j in self.confirmes)}

    @classmethod
    def depuis_dict(cls, valeurs: dict, p: Parametres) -> "Agenda":
        a = cls(p)
        for j, e in valeurs.get("prevus", {}).items():
            a.prevus[date.fromisoformat(j)] = Prevu(
                Type(e["type"]), float(e["km"]), time.fromisoformat(e["depart"]) if e["depart"] else None,
                e["nom"], date.fromisoformat(e["retour"]) if e["retour"] else None)
        a.confirmes = {date.fromisoformat(j) for j in valeurs.get("confirmes", [])}
        return a
