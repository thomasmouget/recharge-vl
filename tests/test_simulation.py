"""La borne et la voiture simulées, puis les nuits normales et les pannes."""

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "recharge_vl" / "app"), str(RACINE / "simulation")]
from lecture import Lecteur, Lecture  # noqa: E402
from maison import Maison, OrdreInterdit, OrdreRefuse, Panne  # noqa: E402
from nuits import NORMALES, P, PANNES, h, jouer  # noqa: E402
from plan import Borne, Conduite, Verdict  # noqa: E402

MIN = timedelta(minutes=1)
RESULTATS = {n.cle: jouer(n) for n in NORMALES + PANNES}


def maison(quand=h(14, 19), niveau=40, branchee=True, **k):
    return Maison(quand, niveau, branchee=branchee, **k)


def etat(m):
    return m.lire()["etat_borne"].valeur


class ConformeAuxReleves(unittest.TestCase):
    """Ce qui a été relevé en décembre 2026 sur la vraie borne."""

    def test_mode_eco_attend_puis_demarre_vers_23h01(self):
        m = maison()
        m.avancer(h(14, 23, 0))
        self.assertEqual(etat(m), "Waiting in queue by Eco-Smart")
        self.assertEqual(m.lire()["pause_reprise"].valeur, "off")
        m.avancer(h(14, 23, 4))
        self.assertEqual(etat(m), "Charging")
        self.assertEqual(m.lire()["pause_reprise"].valeur, "on")

    def test_passer_sur_off_demarre_tout_de_suite_meme_hors_heures_creuses(self):
        for attend in (True, False):
            m = maison(h(14, 20, 50), off_attend_heures_creuses=attend)
            m.ordonner("charge_solaire", "off")
            m.avancer(h(14, 20, 51))
            self.assertEqual(etat(m), "Charging")

    def test_la_charge_sur_off_continue_apres_7h(self):
        m = maison(h(14, 23, 30), 10, plafond=100)
        m.ordonner("charge_solaire", "off")
        m.avancer(h(15, 7, 20))
        self.assertEqual(etat(m), "Charging")

    def test_charge_complete_mesuree(self):
        """15 à 100 % : 80,3 kWh en 10 h 43, plus lente le soir."""
        debut = h(14, 20, 53)
        m = maison(debut, 15, plafond=100, puissance_kw=lambda t: 6.45 if t < h(14, 22, 20) else 7.65)
        m.ordonner("charge_solaire", "off")
        while etat(m) != "Waiting for car demand":
            m.avancer(m.maintenant + MIN)
        self.assertAlmostEqual(m.kwh, 80.3, delta=0.5)
        self.assertLess(abs(m.maintenant - debut - timedelta(hours=10, minutes=43)), timedelta(minutes=10))

    def test_s_arrete_au_plafond_et_attend_la_voiture(self):
        m = maison(h(14, 23), 80, plafond=85)
        m.avancer(h(15, 8))
        self.assertEqual(etat(m), "Waiting for car demand")
        self.assertAlmostEqual(m.niveau, 85)

    def test_sans_voiture(self):
        m = maison(branchee=False)
        self.assertEqual(etat(m), "Ready")
        self.assertIsNone(m.lire()["pause_reprise"].valeur)

    def test_energie_repart_a_zero_au_branchement_seulement(self):
        m = maison(h(14, 23))
        m.avancer(h(15, 1))
        livre = m.lire()["energie"].valeur
        self.assertGreater(livre, 10)
        m.debrancher()
        m.avancer(h(15, 1, 5))
        self.assertAlmostEqual(m.lire()["energie"].valeur, livre, delta=0.3)
        m.brancher()
        m.avancer(h(15, 1, 7))
        self.assertLess(m.lire()["energie"].valeur, 1)

    def test_rythme_des_releves(self):
        m = maison(h(14, 23))
        borne, voiture = set(), set()
        while m.maintenant < h(15, 0):
            m.avancer(m.maintenant + timedelta(seconds=15))
            borne.add(m.lire()["energie"].lu_a)
            voiture.add(m.lire()["batterie"].lu_a)
        self.assertAlmostEqual(len(borne), 40, delta=2)
        self.assertAlmostEqual(len(voiture), 12, delta=1)


class Ordres(unittest.TestCase):
    def test_courant_maximal_et_verrou_interdits(self):
        m = maison()
        for reglage, valeur in (("courant_max", 16), ("verrou", "locked"), ("plafond", 90.0), ("inconnu", 1)):
            with self.assertRaises(OrdreInterdit):
                m.ordonner(reglage, valeur)
        self.assertEqual((m.lire()["courant_max"].valeur, m.lire()["verrou"].valeur, m.plafond),
                         (32.0, "unlocked", 85.0))

    def test_plafond_85_ou_100(self):
        m = maison()
        m.ordonner("plafond", 100.0)
        m.avancer(m.maintenant + 6 * MIN)
        self.assertEqual(m.lire()["plafond"].valeur, 100.0)

    def test_pause_tient_a_23h_et_la_reprise_charge(self):
        m = maison()
        m.ordonner("pause_reprise", "off")
        m.avancer(h(14, 23, 30))
        self.assertEqual(etat(m), "Paused")
        m.ordonner("pause_reprise", "on")
        m.avancer(h(14, 23, 31))
        self.assertEqual(etat(m), "Charging")

    def test_rendre_la_main_hors_heures_creuses_arrete_la_charge(self):
        m = maison()
        m.ordonner("charge_solaire", "off")
        m.avancer(h(14, 20))
        m.ordonner("charge_solaire", "eco_mode")
        m.ordonner("reprendre_programmation")
        m.avancer(h(14, 20, 2))
        self.assertEqual(etat(m), "Waiting in queue by Eco-Smart")

    def test_ordre_perdu_ou_refuse(self):
        m = maison(pannes=[(Panne.ORDRES_PERDUS, h(14, 19), h(14, 20)), (Panne.ORDRES_REFUSES, h(14, 20), h(14, 21))])
        m.ordonner("charge_solaire", "off")
        m.avancer(h(14, 20))
        self.assertEqual(m.lire()["charge_solaire"].valeur, "eco_mode")
        with self.assertRaises(OrdreRefuse):
            m.ordonner("charge_solaire", "off")
        m.avancer(h(14, 21))
        m.ordonner("charge_solaire", "off")
        m.avancer(h(14, 21, 1))
        self.assertEqual(etat(m), "Charging")
        self.assertEqual([o[3] for o in m.ordres], ["perdu", "refusé", "exécuté"])

    def test_aucun_ordre_quand_rien_ne_repond(self):
        for panne in (Panne.COUPURE_BORNE, Panne.HA_ARRETE, Panne.COURANT_COUPE):
            m = maison(pannes=[(panne, h(14, 19), h(14, 20))])
            with self.assertRaises(OrdreRefuse):
                m.ordonner("charge_solaire", "off")


class Soleil(unittest.TestCase):
    def test_eco_demarre_avec_peu_de_soleil_pas_le_tout_solaire(self):
        for mode, attendu in (("eco_mode", "Charging"), ("full_solar", "Waiting in queue by Eco-Smart")):
            m = maison(h(14, 12), solaire=mode, soleil_kw=lambda _: 0.8)
            m.avancer(h(14, 12, 10))
            self.assertEqual(etat(m), attendu)

    def test_plafond_atteint_sur_le_soleil(self):
        m = maison(h(14, 12), 84, soleil_kw=lambda _: 3.0)
        m.avancer(h(14, 18))
        self.assertAlmostEqual(m.niveau, 85)
        self.assertAlmostEqual(m.cout, 0)

    def test_un_nuage_arrete_la_charge(self):
        m = maison(h(14, 12), soleil_kw=lambda t: 3.0 if t < h(14, 13) else 0.0)
        m.avancer(h(14, 12, 30))
        self.assertEqual(etat(m), "Charging")
        m.avancer(h(14, 13, 3))
        self.assertEqual(etat(m), "Waiting in queue by Eco-Smart")


class NuitsNormales(unittest.TestCase):
    def test_le_niveau_annonce_est_tenu_sans_alerte(self):
        for n in NORMALES:
            with self.subTest(n.cle):
                r = RESULTATS[n.cle]
                self.assertAlmostEqual(r.final, r.plan.prevu_pct, delta=0.1)
                self.assertFalse([q for q in r.points if q.vue.motif])
                self.assertTrue(all(o[3] == "exécuté" for o in r.maison.ordres))

    def test_la_borne_seule_ne_recoit_aucun_ordre(self):
        for cle in ("habituelle", "sans_trajet", "soleil"):
            self.assertEqual(RESULTATS[cle].maison.ordres, [], cle)
            self.assertEqual(RESULTATS[cle].plan.conduite, Conduite.BORNE_SEULE)

    def test_cout_annonce_proche_du_cout_simule(self):
        for cle in ("habituelle", "seuil", "long", "sans_trajet"):
            r = RESULTATS[cle]
            self.assertAlmostEqual(r.plan.cout, r.maison.cout, delta=0.3)

    def test_niveau_estime_a_moins_d_un_point_et_demi(self):
        for n in NORMALES:
            for q in RESULTATS[n.cle].points:
                self.assertLess(abs(q.vue.etat.niveau - q.reel), 1.5, (n.cle, q.t))

    def test_soleil_moins_cher(self):
        r = RESULTATS["soleil"]
        self.assertLess(r.maison.cout, r.plan.cout - 1)


class Pannes(unittest.TestCase):
    def verifier(self, cle, borne, heure, minute, final=None):
        r = RESULTATS[cle]
        vu = r.vu_a()
        self.assertEqual(vu.vue.etat.borne, borne)
        self.assertLessEqual(abs(vu.t - h(14 if heure > 12 else 15, heure, minute)), 6 * MIN, vu.t)
        self.assertIsNone(vu.plan.garanti_pct)
        if final is not None:
            self.assertAlmostEqual(r.final, final, delta=1)

    def test_reprise_perdue_en_rendant_la_main(self):
        self.verifier("reprise_perdue", Borne.EN_PAUSE, 21, 24, 28.6)

    def test_borne_muette(self):
        self.verifier("muette", Borne.ALERTE, 23, 13, 40)

    def test_pause_oubliee(self):
        self.verifier("pause", Borne.EN_PAUSE, 21, 4, 40)

    def test_voiture_qui_refuse(self):
        self.verifier("refus", Borne.ALERTE, 23, 13, 40)

    def test_erreur(self):
        self.verifier("erreur", Borne.ALERTE, 2, 4)

    def test_coupure_de_courant_puis_reprise(self):
        self.verifier("courant", Borne.ILLISIBLE, 1, 5, 85)

    def test_illisible_mais_en_charge(self):
        self.verifier("illisible", Borne.ILLISIBLE, 0, 5, 85)

    def test_ordre_perdu(self):
        r = RESULTATS["ordre_perdu"]
        self.assertEqual(r.vu_a().plan.verdict, Verdict.IMPOSSIBLE)
        self.assertLess(r.final, 80)

    def test_sans_programmation_rien_ne_charge(self):
        r = RESULTATS["sans_programmation"]
        self.assertEqual((r.plan.conduite, r.plan.prise_de_main), (Conduite.PRENDRE_LA_MAIN, h(14, 23)))
        self.assertAlmostEqual(r.final, 40)

    def test_plafond_trop_bas(self):
        r = RESULTATS["plafond"]
        self.assertEqual((r.plan.verdict, r.plan.plafond_voulu), (Verdict.PLAFOND, 85))
        self.assertAlmostEqual(r.final, 80)

    def test_debranchee(self):
        self.assertEqual(RESULTATS["debranchee"].vu_a().plan.verdict, Verdict.NON_BRANCHEE)

    def test_coupures_courtes_sans_alerte(self):
        self.assertIsNone(RESULTATS["coupures_courtes"].vu_a())

    def test_redemarrage_relit_l_etat_reel(self):
        r = RESULTATS["arret_ha"]
        apres = next(q for q in r.points if q.t >= h(15, 4))
        self.assertTrue(apres.vue.etat.en_charge)
        self.assertAlmostEqual(apres.vue.etat.niveau, apres.reel, delta=2)  # relevé arrondi, vieux de 5 min au plus
        self.assertEqual(r.maison.ordres, [])
        self.assertAlmostEqual(r.final, 85)

    def test_niveau_fige_suivi_par_l_energie(self):
        points = RESULTATS["niveau_fige"].points
        for q in points:
            self.assertLess(abs(q.vue.etat.niveau - q.reel), 1.5, q.t)
        self.assertTrue(any(q.vue.approximatif for q in points))

    def test_niveau_inconnu_compte_comme_vide_puis_par_l_energie(self):
        r = RESULTATS["voiture_muette"]
        self.assertTrue(all(q.vue.etat.niveau is None for q in r.points))
        self.assertEqual(r.plan.niveau, 0)
        self.assertAlmostEqual(r.points[-1].plan.niveau, 44, delta=2)

    def test_rien_n_est_garanti_pendant_une_panne_connue(self):
        for r in RESULTATS.values():
            for q in r.points:
                if q.vue.motif:
                    self.assertIsNone(q.plan.garanti_pct)


class Lire(unittest.TestCase):
    def test_vieux_niveau_d_avant_le_branchement_refuse(self):
        """Voiture muette pendant le retour : son dernier niveau ne vaut plus rien."""
        def valeurs(t, borne, niveau):
            lu = {"etat_borne": Lecture(borne, t), "energie": Lecture(0.0, t), "batterie": Lecture(niveau, t)}
            return lu
        l = Lecteur(P)
        l.lire(h(14, 8), valeurs(h(14, 8), "Ready", 90.0))
        vue = l.lire(h(14, 19), valeurs(h(14, 19), "Waiting in queue by Eco-Smart", None))
        self.assertIsNone(vue.etat.niveau)
        vue = l.lire(h(14, 19, 5), valeurs(h(14, 19, 5), "Waiting in queue by Eco-Smart", 20.0))
        self.assertEqual(vue.etat.niveau, 20)

    def test_etat_jamais_vu_est_une_alerte(self):
        t = h(14, 19)
        vue = Lecteur(P).lire(t, {"etat_borne": Lecture("Nouvel état", t)})
        self.assertEqual(vue.etat.borne, Borne.ALERTE)

    def test_rien_lu(self):
        vue = Lecteur(P).lire(h(14, 19), {})
        self.assertEqual((vue.etat.borne, vue.etat.niveau, vue.etat.branchee), (Borne.ILLISIBLE, None, False))

    def test_changement_d_heure(self):
        """Dimanche 25 octobre : une heure creuse de plus."""
        debut = datetime(2026, 10, 24, 22, tzinfo=P.tz)
        m = maison(debut, 5, plafond=100)
        m.avancer(datetime(2026, 10, 25, 12, tzinfo=P.tz))
        self.assertAlmostEqual(m.kwh, (9 - 1 / 60) * 7.5, delta=0.1)


class FauxSauts(unittest.TestCase):
    """Le niveau annoncé bondit sans que la charge l'explique."""

    def suivre(self, lectures, borne="Waiting for car demand", energie=5.0, prise="plugged", lecteur=None, debut=h(14, 9)):
        """Une lecture toutes les 5 min : un niveau, ou (niveau, énergie, état de la borne)."""
        l, vues = lecteur or Lecteur(P), []
        for i, x in enumerate(lectures):
            niveau, kwh, etat_ = x if isinstance(x, tuple) else (x, energie, borne)
            t = debut + 5 * i * MIN
            vues.append(l.lire(t, {"etat_borne": Lecture(etat_, t), "energie": Lecture(kwh, t), "batterie": Lecture(niveau, t),
                                   "plafond": Lecture(100.0, t), "branchement": Lecture(prise, t)}))
        return l, [v.etat.niveau for v in vues], vues

    def test_saut_puis_retour(self):
        for borne, prise in (("Waiting for car demand", "plugged"), ("Ready", "unplugged")):
            with self.subTest(borne):
                l, niveaux, vues = self.suivre([80.0, 87.0, 87.0, 87.0, 87.0, 79.0], borne, prise=prise)
                self.assertEqual(niveaux[:5], [80] * 5)
                self.assertEqual([v.approximatif for v in vues[:5]], [False] + [True] * 4)
                self.assertIsNone(l.suspect)
                self.assertEqual(l.dit_par_la_voiture, 79)

    def test_saut_au_moment_ou_la_charge_reprend(self):
        """Le faux niveau est écarté, et l'énergie livrée fait avancer l'estimation."""
        _, niveaux, _ = self.suivre([(80.0, 5.0, "Scheduled"), (86.0, 5.1, "Charging"), (86.0, 5.7, "Charging"),
                                     (81.0, 6.3, "Charging")])
        self.assertAlmostEqual(niveaux[1], 80.1, delta=0.05)
        self.assertAlmostEqual(niveaux[2], 80.7, delta=0.05)
        self.assertAlmostEqual(niveaux[3], 81, delta=0.01)

    def test_hausse_repetee_30_min_est_crue(self):
        _, niveaux, _ = self.suivre([60.0] + [70.0] * 7)
        self.assertEqual(niveaux, [60] * 7 + [70])

    def test_vraie_charge_jamais_mise_en_doute(self):
        l = Lecteur(P)
        for pas in (1, 12):  # lectures toutes les 5 min, puis voiture muette une heure
            for i in range(0, 60, pas):
                kwh = i * 0.62
                l, niveaux, _ = self.suivre([(20.0 + int(kwh * P.rendement / P.capacite_kwh * 100), kwh, "Charging")],
                                            lecteur=l if i else Lecteur(P), debut=h(14, 9) + 5 * i * MIN)
                self.assertIsNone(l.suspect)

    def test_charge_ailleurs_crue(self):
        self.assertEqual(self.suivre([40.0, 55.0, 70.0], "Ready")[1], [40, 55, 70])  # borne rapide
        l, _, _ = self.suivre([40.0], "Ready", prise="unplugged")  # puis muette, et branchée à la maison
        self.assertEqual(self.suivre([75.0], "Scheduled", lecteur=l, debut=h(14, 12))[1], [75])

    def test_borne_muette_la_charge_reste_plausible(self):
        l, _, _ = self.suivre([40.0], "Charging")
        t = h(14, 11)
        l.lire(t, {"batterie": Lecture(55.0, t)})
        self.assertEqual(l.dit_par_la_voiture, 55)

    def test_l_utilisateur_tranche(self):
        l, _, _ = self.suivre([80.0, 87.0])
        l.saisir(87, h(14, 9, 6))
        self.assertIsNone(l.suspect)
        self.assertEqual(self.suivre([87.0], lecteur=l, debut=h(14, 9, 10))[1], [87])
        l, _, _ = self.suivre([80.0, 87.0])
        l.saisir(80, h(14, 9, 6))
        self.assertEqual(self.suivre([87.0], lecteur=l, debut=h(14, 9, 10))[1], [80])


if __name__ == "__main__":
    unittest.main()
