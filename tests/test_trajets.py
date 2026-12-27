"""Trajets planifiés à l'avance."""

import json
import sys
import unittest
from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "recharge_vl" / "app"))
from parametres import Parametres  # noqa: E402
from trajets import Agenda, Type  # noqa: E402

P = Parametres()


def h(jour, heure, minute=0):
    return datetime(2026, 9, jour, heure, minute, tzinfo=P.tz)


def j(jour):
    return date(2026, 9, jour)


def lyon(p=P):
    a = Agenda(p)
    a.planifier(j(18), Type.AUTRE, 460, time(8), "Lyon", j(20))
    return a


class ParDefaut(unittest.TestCase):
    def test_semaine_habituelle_a_confirmer(self):
        a = Agenda(P)
        t = a.prochain(h(14, 19))
        self.assertEqual((t.depart, t.km, t.habituel, t.valide), (h(15, 6, 30), 210, True, False))
        self.assertTrue(a.a_confirmer(j(15)))
        a.confirmer(j(15))
        self.assertTrue(a.prochain(h(14, 19)).valide)

    def test_week_end_sans_trajet(self):
        self.assertIsNone(Agenda(P).prochain(h(18, 19)))
        self.assertEqual(Agenda(P).prochain(h(20, 12)).depart, h(21, 6, 30))

    def test_apres_minuit_puis_apres_le_depart(self):
        a = Agenda(P)
        self.assertEqual(a.prochain(h(15, 1)).depart, h(15, 6, 30))
        self.assertEqual(a.prochain(h(15, 6, 30)).depart, h(16, 6, 30))

    def test_toute_la_semaine_d_un_coup(self):
        a = Agenda(P)
        a.confirmer_semaine(j(16))
        self.assertFalse(any(a.a_confirmer(j(d)) for d in range(14, 21)))
        self.assertTrue(a.a_confirmer(j(21)))


class Planifies(unittest.TestCase):
    def test_un_trajet_planifie_n_est_plus_demande(self):
        a = Agenda(P)
        a.planifier(j(16), "autre", 260, time(6, 30), "Déplacement")
        t = a.prochain(h(15, 19))
        self.assertEqual((t.depart, t.km, t.habituel, t.valide), (h(16, 6, 30), 260, False, True))
        self.assertFalse(a.a_confirmer(j(16)))
        a.effacer(j(16))
        self.assertTrue(a.a_confirmer(j(16)))

    def test_pas_de_trajet(self):
        a = Agenda(P)
        a.planifier(j(16), Type.AUCUN)
        self.assertIsNone(a.prochain(h(15, 19)))

    def test_voyage(self):
        a = lyon()
        self.assertEqual(a.prochain(h(17, 19)).km, 460)
        self.assertFalse(a.absent(h(18, 7)))
        self.assertTrue(a.absent(h(18, 9)))
        self.assertTrue(a.absent(h(19, 12)))
        self.assertFalse(a.absent(h(20, 12)))
        self.assertEqual(a.prochain(h(20, 12)).depart, h(21, 6, 30))

    def test_pendant_un_voyage_en_semaine_pas_de_trajet_habituel(self):
        a = Agenda(P)
        a.planifier(j(15), Type.AUTRE, 500, time(9), "Bordeaux", j(16))
        self.assertIsNone(a.trajet(j(16)))
        self.assertTrue(a.trajet(j(17)).habituel)

    def test_refus(self):
        a = lyon()
        for args in ((j(19), Type.AUTRE, 50, time(9)), (j(22), Type.AUTRE, 0, time(9)), (j(22), Type.AUTRE, 50),
                     (j(22), Type.AUTRE, 50, time(9), "", j(22)), (j(17), Type.AUTRE, 50, time(9), "", j(19))):
            with self.assertRaises(ValueError):
                a.planifier(*args)

    def test_conserve(self):
        a = lyon()
        a.confirmer(j(15))
        b = Agenda.depuis_dict(json.loads(json.dumps(a.en_dict())), P)
        self.assertEqual((a.prevus, a.confirmes), (b.prevus, b.confirmes))
        b.oublier_avant(j(19))
        self.assertIn(j(18), b.prevus)
        b.oublier_avant(j(21))
        self.assertEqual((b.prevus, b.confirmes), ({}, set()))


class Planning(unittest.TestCase):
    """Les valeurs de la maquette approuvée."""

    def test_semaine_de_la_maquette(self):
        p = replace(P, trajet_habituel_batterie_pct=80.0, branchement_habituel=time(19, 30))
        a = lyon(p)
        a.planifier(j(16), Type.AUTRE, 260, time(6, 30), "Déplacement")
        lignes = a.planning(j(14), 7, p.conso_habituelle_min, p.conso_depart)
        self.assertEqual([x.charge_pct for x in lignes], [85, 85, 100, 85, 100, None, None])
        self.assertEqual([x.couleur for x in lignes], ["vert", "vert", "orange", "vert", "orange", "", ""])
        self.assertEqual(f"{lignes[2].brancher_avant:%d %H:%M}", "15 18:50")
        self.assertEqual(f"{lignes[4].brancher_avant:%d %H:%M}", "17 19:02")
        self.assertEqual([x.recharge_en_route for x in lignes], [False] * 4 + [True, False, False])
        self.assertTrue(lignes[5].absent and lignes[6].retour)

    def test_petit_trajet_reste_vert_a_85(self):
        a = Agenda(P)
        a.planifier(j(19), Type.AUTRE, 60, time(10))
        ligne = a.planning(j(19), 1, P.conso_habituelle_min, P.conso_depart)[0]
        self.assertEqual((ligne.charge_pct, ligne.couleur, ligne.brancher_avant), (85, "vert", None))


if __name__ == "__main__":
    unittest.main()
