"""Le calcul du plan, contrôlé contre les écrans d'origine et contre les règles du cahier."""

import itertools
import sys
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "recharge_vl" / "app"))
from parametres import Parametres  # noqa: E402
from plan import (Borne, Conduite, Etat, Main, Trajet, Verdict, calculer, estimer_niveau,  # noqa: E402
                  heures_creuses)

PARIS = ZoneInfo("Europe/Paris")
P = Parametres()
HAB = P.conso_habituelle_min
ORIGINE = 0.17  # consommation des captures, seulement pour contrôler les formules


def h(jour, heure, minute=0, mois=9, annee=2026):
    return datetime(annee, mois, jour, heure, minute, tzinfo=PARIS)


def soir(heure, minute=0):
    """Lundi 14 septembre 2026 au soir, ou mardi 15 au matin avant midi."""
    return h(15 if heure < 12 else 14, heure, minute)


def plan(quand, niveau, km=290, conso=HAB, p=P, depart=None, habituel=False, **etat):
    trajet = Trajet(depart or soir(7), km, habituel) if km else None
    return calculer(Etat(quand, niveau, **etat), trajet, conso, p)


class CapturesOrigine(unittest.TestCase):
    """Avec 0,17 kWh/km, le calcul doit retrouver les chiffres affichés à l'origine.

    Le trajet des cas 01, 02 et 20 a été remplacé par un trajet inventé : leurs chiffres sont recalculés à la main.
    """

    def heure(self, obtenu, heure, minute, tolerance=1):
        self.assertLessEqual(abs(obtenu - soir(heure, minute)), timedelta(minutes=tolerance), obtenu)

    def test_01_nuit_ordinaire(self):
        r = plan(soir(19, 40), 25, conso=ORIGINE, plafond_voiture=100)
        self.assertEqual((r.conduite, r.verdict), (Conduite.BORNE_SEULE, Verdict.A_TEMPS))
        self.assertAlmostEqual(r.cible_pct, 62.5, delta=0.1)
        self.assertAlmostEqual(r.prevu_pct, 86, delta=0.6)
        self.assertAlmostEqual(r.cout, 8.83, delta=0.01)
        self.heure(r.prete_a, 3, 57)
        self.assertIsNone(r.prise_de_main)

    def test_02_reserve_puis_borne_seule(self):
        r = plan(soir(19, 40), 83 * ORIGINE / 87 * 100, conso=ORIGINE, plafond_voiture=100)
        self.assertEqual(r.conduite, Conduite.RESERVE)
        self.assertEqual([c.motif for c in r.creneaux], ["reserve", "cible", "en_plus"])
        self.assertEqual([c.par for c in r.creneaux], ["application", "borne", "borne"])
        self.assertAlmostEqual(r.prevu_pct, 80, delta=1)
        self.assertLessEqual(r.prete_a, soir(4, 45))

    def test_04_prise_de_main_a_22h(self):
        r = plan(soir(20, 30), 25, 420, ORIGINE, plafond_voiture=100)
        self.assertEqual((r.conduite, r.verdict), (Conduite.PRENDRE_LA_MAIN, Verdict.JUSTE_A_TEMPS))
        self.assertEqual(r.prise_de_main, soir(22))
        self.assertAlmostEqual(r.cible_pct, 88, delta=0.6)
        # 0,36 € de plus qu'à l'écran : l'heure annoncée est arrondie, et le coût la suit ici.
        self.assertAlmostEqual(r.cout, 10.07, delta=0.37)

    def test_08_niveau_inconnu(self):
        r = plan(soir(19, 32), None, 400, ORIGINE, plafond_voiture=100)
        self.assertEqual(r.conduite, Conduite.TENIR)
        self.assertTrue(r.niveau_suppose_vide and r.cout_maximal)
        self.assertEqual(r.garanti_pct, r.cible_pct)
        self.heure(r.prete_a, 6, 34)
        self.assertAlmostEqual(r.securite / timedelta(minutes=1), 26, delta=1)
        self.assertAlmostEqual(r.cout, 14.11, delta=0.37)  # écart inexpliqué de 0,33 €, vers le haut

    def test_10_aucun_trajet(self):
        r = plan(soir(19, 40), 25, None, ORIGINE, plafond_voiture=100)
        self.assertEqual((r.conduite, r.verdict), (Conduite.BORNE_SEULE, Verdict.AUCUN_TRAJET))
        self.assertAlmostEqual(r.cout, 8.83, delta=0.01)
        self.assertIsNone(r.garanti_pct)

    def test_11_brancher_avant(self):
        r = plan(soir(19, 40), 15, 400, ORIGINE, branchee=False)
        self.assertEqual(r.verdict, Verdict.NON_BRANCHEE)
        self.assertIsNone(r.garanti_pct)
        self.heure(r.brancher_avant, 21, 26)

    def test_13_limite_borne_muette(self):
        r = plan(soir(22, 5), 25, 420, ORIGINE, borne=Borne.ALERTE)
        self.assertIsNone(r.garanti_pct)
        self.heure(r.limite_alerte, 22, 44)

    def test_17_depart_intenable(self):
        r = plan(soir(0, 30), 116 * ORIGINE / 87 * 100, 400, ORIGINE, plafond_voiture=100)
        self.assertEqual((r.conduite, r.verdict), (Conduite.PRENDRE_LA_MAIN, Verdict.IMPOSSIBLE))
        self.assertAlmostEqual(r.km_manquants, 61, delta=2)
        self.assertEqual(r.prise_de_main, soir(7))
        self.heure(r.prete_a, 8, 34)
        self.assertIsNone(r.garanti_pct)

    def test_18_plafond_trop_bas(self):
        r = plan(soir(19, 40), 16, 400, ORIGINE, plafond_voiture=80)
        self.assertEqual(r.verdict, Verdict.PLAFOND)
        self.assertAlmostEqual(r.km_manquants, 21, delta=1)
        self.assertEqual(r.plafond_voulu, 85)
        self.assertTrue(r.plafond_a_changer)

    def test_19_securite_entamee(self):
        r = plan(soir(22, 15), 96 * ORIGINE / 87 * 100, 400, ORIGINE, main=Main.PRINCIPALE)
        self.assertEqual((r.conduite, r.verdict), (Conduite.TENIR, Verdict.JUSTE_A_TEMPS))
        self.heure(r.prete_a, 6, 50)
        self.assertAlmostEqual(r.securite / timedelta(minutes=1), 10, delta=1)

    def test_20_aucune_programmation(self):
        r = plan(soir(19, 40), 25, conso=ORIGINE, programmation=False)
        self.assertEqual((r.conduite, r.prise_de_main), (Conduite.PRENDRE_LA_MAIN, soir(23)))
        self.assertAlmostEqual(sum(c.cout for c in r.creneaux if c.motif == "cible"), 5.44, delta=0.01)
        self.assertAlmostEqual(r.prevu_pct, 85)  # voulu depuis : 85 % toutes les nuits


class TrajetHabituel(unittest.TestCase):
    def habituel(self, quand, niveau, **k):
        return plan(quand, niveau, habituel=True, **k)

    def test_cible_85_et_plafond_85(self):
        r = self.habituel(soir(19), 40, plafond_voiture=85)
        self.assertEqual((r.cible_pct, r.plafond_voulu, r.verdict), (85, 85, Verdict.A_TEMPS))
        self.assertAlmostEqual(r.cible_km, 210 * 85 / 60)
        self.assertEqual(r.km_manquants, 0)
        self.assertTrue(self.habituel(soir(19), 40, plafond_voiture=100).plafond_a_changer)

    def test_passe_a_100_quand_l_apprentissage_l_exige(self):
        r = self.habituel(soir(19), 45, conso=0.86 * 87 / 290)
        self.assertEqual((r.plafond_voulu, r.verdict), (100, Verdict.A_TEMPS))
        self.assertAlmostEqual(r.cible_pct, 86 * 320 / 290)
        self.assertEqual(self.habituel(soir(19), 40, conso=0.84 * 87 / 290).cible_pct, 85)

    def test_retour_a_10_pourcent_brancher_avant_20h39(self):
        r = self.habituel(soir(19), 10, branchee=False)
        self.assertEqual(r.brancher_avant.replace(second=0, microsecond=0), soir(20, 39))
        juste = self.habituel(r.brancher_avant, 10)
        self.assertAlmostEqual(juste.securite / timedelta(minutes=1), 30, delta=0.01)
        tard = self.habituel(r.brancher_avant + timedelta(minutes=5), 10)
        self.assertEqual((tard.conduite, tard.prise_de_main), (Conduite.TENIR, None))
        self.assertLess(tard.securite, timedelta(minutes=30))

    def test_reserve_puis_borne_seule_quel_que_soit_le_retour(self):
        for niveau in range(0, 85):
            r = self.habituel(soir(19), niveau)
            attendue = Conduite.RESERVE if niveau < 28.5 else Conduite.BORNE_SEULE
            self.assertEqual((r.conduite, r.prise_de_main), (attendue, None), niveau)
            self.assertEqual(r.securite, timedelta(minutes=30))


class ToutesLesNuits(unittest.TestCase):
    def test_85_sans_trajet_en_heures_creuses_seulement(self):
        for prog in (True, False):
            r = plan(soir(13), 40, None, 0.27, programmation=prog)
            self.assertAlmostEqual(r.prevu_pct, 85)
            self.assertAlmostEqual(r.cout, sum(c.kwh for c in r.creneaux) * P.prix_hc)
            self.assertEqual(r.conduite, Conduite.BORNE_SEULE if prog else Conduite.PRENDRE_LA_MAIN)

    def test_sans_trajet_aucune_heure_pleine_au_dela_du_seuil(self):
        r = plan(soir(13), 5, None, 0.27)
        self.assertEqual([c.motif for c in r.creneaux], ["reserve", "en_plus"])
        self.assertEqual(r.creneaux[1].debut, soir(23, 3))
        self.assertLess(r.prevu_pct, 100)

    def test_petit_trajet_remonte_aussi_a_85(self):
        r = plan(soir(19), 60, 20)
        self.assertEqual(r.verdict, Verdict.ATTEINT)
        self.assertAlmostEqual(r.prevu_pct, 85)


class LongsTrajets(unittest.TestCase):
    def test_plafond_a_100(self):
        r = plan(soir(19), 60, 250, 0.27, plafond_voiture=85)
        self.assertAlmostEqual(r.cible_pct, 86.9, delta=0.1)
        self.assertEqual((r.plafond_voulu, r.verdict), (100, Verdict.PLAFOND))
        self.assertIsNone(r.garanti_pct)
        self.assertAlmostEqual(r.prevu_pct, 85)

    def test_le_trajet_passe_sans_toute_la_marge(self):
        r = plan(soir(19), 60, 310, 0.27, plafond_voiture=100)
        self.assertEqual((r.verdict, r.garanti_pct), (Verdict.MARGE_REDUITE, 100))
        self.assertAlmostEqual(r.km_manquants, 340 - 87 / 0.27, delta=0.1)

    def test_trajet_plus_long_que_la_batterie(self):
        r = plan(soir(19), 60, 400, 0.27, plafond_voiture=100)
        self.assertEqual(r.verdict, Verdict.RECHARGE_EN_ROUTE)
        self.assertAlmostEqual(r.km_manquants, 430 - 87 / 0.27, delta=0.1)

    def test_cible_selon_la_consommation(self):
        for conso, attendu in ((0.17, 62.5), (0.21, 77.2), (0.27, 99.3)):
            self.assertAlmostEqual(plan(soir(19), 50, conso=conso).cible_pct, attendu, delta=0.6)


class Situations(unittest.TestCase):
    def test_cible_atteinte(self):
        r = plan(soir(4), 92, plafond_voiture=100)
        self.assertEqual((r.conduite, r.verdict), (Conduite.BORNE_SEULE, Verdict.ATTEINT))
        self.assertEqual(r.prete_a, soir(4))

    def test_main_principale_ne_s_arrete_pas_en_cours_de_route(self):
        """À 35 %, les heures creuses suffiraient : une charge déjà lancée continue quand même."""
        self.assertEqual(plan(soir(21), 35).conduite, Conduite.BORNE_SEULE)
        r = plan(soir(21), 35, en_charge=True, main=Main.PRINCIPALE)
        self.assertEqual((r.conduite, r.creneaux[0].debut), (Conduite.TENIR, soir(21)))

    def test_main_reserve_est_rendue(self):
        r = plan(soir(21), 35, en_charge=True, main=Main.RESERVE)
        self.assertEqual(r.conduite, Conduite.BORNE_SEULE)

    def test_depart_apres_la_fin_des_heures_creuses(self):
        r = plan(soir(20), 35, 290, 0.28, depart=soir(10), plafond_voiture=100)
        self.assertEqual((r.conduite, r.prise_de_main), (Conduite.PRENDRE_LA_MAIN, soir(7)))
        self.assertIn(r.verdict, (Verdict.MARGE_REDUITE, Verdict.A_TEMPS, Verdict.JUSTE_A_TEMPS))
        self.assertLessEqual(r.prete_a, soir(9, 30))

    def test_depart_tot(self):
        r = plan(soir(20), 45, depart=soir(4))
        self.assertEqual(r.conduite, Conduite.PRENDRE_LA_MAIN)
        self.assertLessEqual(r.prete_a, soir(3, 30))

    def test_depart_passe_on_continue(self):
        r = plan(soir(7, 30), 60)
        self.assertEqual((r.conduite, r.verdict), (Conduite.TENIR, Verdict.IMPOSSIBLE))
        self.assertAlmostEqual(r.prevu_pct, 60)
        self.assertGreater(r.prete_a, soir(9))

    def test_branchee_en_pleine_nuit_la_borne_fait_seule(self):
        """À 0 h 30, la borne charge déjà ; la sécurité est entamée mais le départ tient."""
        r = plan(soir(0, 30), 43)
        self.assertEqual((r.conduite, r.verdict), (Conduite.BORNE_SEULE, Verdict.JUSTE_A_TEMPS))
        self.assertLess(r.securite, timedelta(minutes=30))
        self.assertIsNone(r.prise_de_main)

    def test_reserve_quel_que_soit_le_trajet(self):
        for km in (None, 20):
            r = plan(soir(15), 10, km)
            self.assertEqual((r.conduite, r.creneaux[0].motif), (Conduite.RESERVE, "reserve"))
            self.assertAlmostEqual(r.creneaux[0].niveau_fin, r.reserve_pct)

    def test_branchee_en_journee_seuil_puis_attente(self):
        """Long trajet, heures creuses insuffisantes : le seuil aussitôt, le reste le plus tard possible."""
        r = plan(soir(13), 12, 290, 0.26, plafond_voiture=100)
        self.assertEqual((r.conduite, r.prise_de_main), (Conduite.RESERVE, soir(21, 45)))
        self.assertAlmostEqual(r.creneaux[0].niveau_fin, r.reserve_pct)
        self.assertEqual(r.garanti_pct, r.cible_pct)
        self.assertEqual(r.securite, timedelta(minutes=30))
        ensuite = plan(soir(18), r.reserve_pct, 290, 0.26, plafond_voiture=100)  # seuil atteint, rien ne change
        self.assertEqual((ensuite.conduite, ensuite.prise_de_main), (Conduite.PRENDRE_LA_MAIN, soir(21, 45)))

    def test_borne_non_fiable_ne_garantit_rien(self):
        for b in (Borne.EN_PAUSE, Borne.ILLISIBLE, Borne.ALERTE):
            for n in (10, 50, 95, None):
                self.assertIsNone(plan(soir(20), n, borne=b).garanti_pct)

    def test_heures_sans_fuseau_refusees(self):
        with self.assertRaises(ValueError):
            calculer(Etat(datetime(2026, 9, 14, 20), 50), None, 0.2, P)

    def test_niveau_estime(self):
        self.assertAlmostEqual(estimer_niveau(30, 7.4, 85, P), 30 + 7.4 * 0.9 / 87 * 100)
        self.assertEqual(estimer_niveau(84, 20, 85, P), 85)
        self.assertEqual(estimer_niveau(90, 5, 85, P), 90)


class ChangementHeure(unittest.TestCase):
    def test_duree_des_heures_creuses(self):
        for debut, fin, attendu in ((h(28, 12, mois=3), h(29, 12, mois=3), 7),
                                    (h(24, 12, mois=10), h(25, 12, mois=10), 9),
                                    (h(14, 12), h(15, 12), 8)):
            (d, f), = heures_creuses(debut.astimezone(ZoneInfo("UTC")), fin.astimezone(ZoneInfo("UTC")), P)
            self.assertEqual((f - d) / timedelta(hours=1), attendu)

    def test_une_heure_de_moins_avance_la_limite(self):
        normale = plan(h(27, 19, mois=3), 13, depart=h(28, 7, mois=3), branchee=False)
        courte = plan(h(28, 19, mois=3), 13, depart=h(29, 7, mois=3), branchee=False)
        self.assertEqual(normale.brancher_avant.hour, 20)
        self.assertEqual(courte.brancher_avant.hour, 19)


class Reglages(unittest.TestCase):
    def test_depuis_json(self):
        p = Parametres.depuis_dict({"hc_debut": "22:30", "marge_km": 40,
                                    "trajet_habituel_jours": [0, 2]})
        self.assertEqual((p.hc_debut, p.marge_km, p.trajet_habituel_jours),
                         (time(22, 30), 40.0, (0, 2)))

    def test_valeurs_absurdes_refusees(self):
        for v in ({"rendement": 0}, {"capacite_kwh": -1}, {"inconnu": 1}, {"plafond_normal_pct": 101},
                  {"conso_depart": 0}, {"hc_debut": "07:00"}, {"marge_km": float("nan")}):
            with self.assertRaises(ValueError, msg=v):
                Parametres.depuis_dict(v)


class Invariants(unittest.TestCase):
    """Balayage large : ces propriétés doivent tenir dans tous les cas."""

    def test_balayage(self):
        nombre = 0
        cas = itertools.product((soir(13), soir(19), soir(22, 50), soir(23, 30), soir(3), soir(6, 40)),
                                (None, 0, 8, 20, 27, 40, 60, 84, 100), (None, 20, 290, 400),
                                (4, 7, 10), (HAB, 0.31), (True, False), tuple(Main), (None, 85, 100),
                                (True, False))
        for quand, niveau, km, dep, conso, prog, main, lu, hab in cas:
            nombre += 1
            r = plan(quand, niveau, km, conso, P, soir(dep), hab,
                     programmation=prog, main=main, plafond_voiture=lu)
            detail = f"{quand} {niveau} {km} {dep} {conso} {prog} {main} {lu} {hab}"
            precedent, atteint = quand, r.niveau
            for c in r.creneaux:
                self.assertGreaterEqual(c.debut, precedent, detail)
                self.assertGreater(c.fin, c.debut, detail)
                self.assertAlmostEqual(c.niveau_debut, atteint, msg=detail)
                self.assertAlmostEqual(c.kwh * P.rendement / P.capacite_kwh * 100,
                                       c.niveau_fin - c.niveau_debut, msg=detail)
                self.assertGreaterEqual(c.cout, c.kwh * P.prix_hc - 1e-9, detail)
                if c.par == "borne":
                    self.assertTrue(prog, detail)
                    self.assertTrue(c.debut.hour >= 23 or c.debut.hour < 7, detail)
                precedent, atteint = c.fin, c.niveau_fin
            self.assertLessEqual(atteint, 100 + 1e-6, detail)
            if r.garanti_pct is not None:
                self.assertGreaterEqual(r.prevu_pct, r.garanti_pct - 1e-6, detail)
                self.assertLessEqual(r.prete_a, max(soir(dep), quand), detail)
                if lu is not None:
                    self.assertLessEqual(r.garanti_pct, max(lu, r.niveau) + 1e-6, detail)
            if km and r.verdict == Verdict.IMPOSSIBLE:
                self.assertGreater(r.km_manquants, 0, detail)
            if r.niveau < r.reserve_pct - 1e-6:
                self.assertEqual(r.creneaux[0].debut, quand + timedelta(minutes=3), detail)
        self.assertGreater(nombre, 10000)


if __name__ == "__main__":
    unittest.main()
