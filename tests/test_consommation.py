"""Apprentissage de la consommation, sur des relevés inventés."""

import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "recharge_vl" / "app"))
from consommation import Journee, Releve, estimer, journees  # noqa: E402
from parametres import Parametres  # noqa: E402

P = Parametres()
JOUR = date(2026, 9, 14)


def r(heure, km=None, niveau=None, branchee=None, jour=14):
    return Releve(datetime(2026, 9, jour, heure, tzinfo=ZoneInfo("Europe/Paris")), km, niveau, branchee)


def jours(*pct, km=210):
    return [Journee(JOUR - timedelta(days=i), km, x) for i, x in enumerate(pct)]


class Journees(unittest.TestCase):
    def test_aller_retour_avec_recharge_sur_place(self):
        """Deux tronçons et une charge entre les deux : une seule journée de 210 km."""
        liste = journees([r(6, 1000, 100, True), r(7, branchee=False), r(8, 1105, 62), r(9, None, None, True),
                          r(12, None, 75), r(13, branchee=False), r(15, 1210, 34), r(16, branchee=True),
                          r(23, None, 60)], P)
        self.assertEqual([(j.km, j.pct) for j in liste], [(210, 38 + 41)])

    def test_faux_saut_sans_effet(self):
        """Bond de 6 points effacé en 5 min : ni consommation en plus, ni journée perdue."""
        base = [r(6, 1000, 90, False), r(8, 1100, 60), r(9, branchee=True)]
        quand = datetime(2026, 9, 14, 12, tzinfo=ZoneInfo("Europe/Paris"))
        saut = [Releve(quand, 1100, 66), Releve(quand + timedelta(minutes=5), 1100, 60)]
        for avant in (base, base[:2]):  # branchée, puis débranchée
            self.assertEqual([(j.km, j.pct) for j in journees(avant + saut, P)], [(100, 30)])

    def test_coupures_ignorees(self):
        liste = journees([r(6, 1000, 90, False), r(7), r(8, 1100, None), r(9, None, 60)], P)
        self.assertEqual([(j.km, j.pct) for j in liste], [(100, 30)])

    def test_recharge_non_vue_ou_kilometrage_en_baisse(self):
        self.assertEqual(journees([r(6, 1000, 90, False), r(8, 1100, 60), r(9, None, 80), r(10, 1200, 50)], P), [])
        self.assertEqual(journees([r(6, 1000, 90, False), r(8, 900, 60), r(9, 1200, 50)], P), [])

    def test_petits_trajets_et_valeurs_absurdes_ecartes(self):
        self.assertEqual(journees([r(6, 1000, 90, False), r(8, 1030, 80)], P), [])
        self.assertEqual(journees([r(6, 1000, 90, False), r(8, 1300, 85)], P), [])


class Estimer(unittest.TestCase):
    def test_valeurs_de_depart(self):
        self.assertEqual(estimer([], False, JOUR, P).kwh_par_km, 0.27)
        hab = estimer([], True, JOUR, P)
        self.assertAlmostEqual(hab.kwh_par_km, 0.60 * 87 / 210)
        self.assertFalse(hab.apprise)

    def test_apprend_apres_trois_journees_avec_prudence(self):
        self.assertFalse(estimer(jours(61.5, 67.5), True, JOUR, P).apprise)
        e = estimer(jours(61.5, 63, 67.5), True, JOUR, P)
        self.assertTrue(e.apprise)
        self.assertAlmostEqual(e.kwh_par_km * 210 / 87 * 100, 65.7)  # entre 63 et 67,5, côté haut

    def test_le_trajet_habituel_ne_descend_jamais_sous_le_minimum(self):
        e = estimer(jours(48, 49, 50, 51), True, JOUR, P)
        self.assertAlmostEqual(e.kwh_par_km * 210 / 87, 0.60)
        self.assertFalse(e.apprise)

    def test_les_autres_trajets_peuvent_baisser(self):
        self.assertAlmostEqual(estimer(jours(35, 35, 35, km=150), False, JOUR, P).kwh_par_km, 0.203)

    def test_categories_separees_et_journees_anciennes_oubliees(self):
        liste = jours(67.5, 67.5, 67.5) + jours(50, 50, 50, km=150)
        self.assertAlmostEqual(estimer(liste, False, JOUR, P).kwh_par_km, 0.29)
        self.assertFalse(estimer(liste, True, JOUR + timedelta(days=60), P).apprise)


if __name__ == "__main__":
    unittest.main()
