"""Les décisions, rejouées sur la borne et la voiture simulées."""

import json
import sys
import unittest
from dataclasses import replace
from datetime import time, timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "recharge_vl" / "app"), str(RACINE / "simulation")]
from maison import Maison, Panne  # noqa: E402
from nuits import HAB, NORMALES, P, PANNES, SOIR, Geste, Nuit, h, piloter  # noqa: E402
from pilote import Couleur, Pilote  # noqa: E402
from plan import Main, Trajet  # noqa: E402
from semaine import jouer_semaine  # noqa: E402
from trajets import Agenda, Type  # noqa: E402

NUITS = {n.cle: n for n in NORMALES + PANNES}
R = {cle: piloter(n) for cle, n in NUITS.items()}
SEMAINE = jouer_semaine()


def ordres(r):
    return [(o[1], o[2]) for o in r.maison.ordres]


def heures(r, sort=None):
    return [f"{o[0].astimezone(P.tz):%H:%M}" for o in r.maison.ordres if sort in (None, o[3])]


def couleurs(r):
    return {q.decision.couleur for q in r.points}


class BorneDAbord(unittest.TestCase):
    def test_aucun_ordre_quand_la_borne_suffit(self):
        for cle in ("habituelle", "sans_trajet", "soleil", "coupures_courtes", "illisible", "courant", "arret_ha",
                    "niveau_fige"):
            self.assertEqual(ordres(R[cle]), [], cle)
            self.assertAlmostEqual(R[cle].final, 85, delta=0.1)

    def test_seuil_puis_main_rendue_sans_pause(self):
        r = R["seuil"]
        self.assertEqual(ordres(r), [("charge_solaire", "off"), ("charge_solaire", "eco_mode")])
        self.assertAlmostEqual(r.final, 85, delta=0.1)
        self.assertEqual(couleurs(r), {Couleur.VERT})

    def test_long_trajet(self):
        r = R["long"]
        self.assertEqual(ordres(r), [("charge_solaire", "off"), ("plafond", "100.0"), ("charge_solaire", "eco_mode"),
                                     ("charge_solaire", "off"), ("charge_solaire", "eco_mode")])
        self.assertEqual(heures(r)[3], "21:15")
        self.assertAlmostEqual(r.final, 100, delta=0.1)

    def test_jamais_de_pause_ni_d_ordre_interdit(self):
        for r in [*R.values(), SEMAINE]:
            self.assertNotIn(("pause_reprise", "off"), ordres(r))
            self.assertNotIn("interdit", [o[3] for o in r.maison.ordres])


class Pannes(unittest.TestCase):
    def test_reprise_perdue_n_a_plus_d_effet(self):
        self.assertAlmostEqual(R["reprise_perdue"].final, 85, delta=0.1)

    def test_borne_sans_programmation_rattrapee(self):
        r = R["sans_programmation"]
        self.assertEqual(heures(r)[0], "23:11")
        self.assertAlmostEqual(r.final, 85, delta=0.1)

    def test_pause_de_l_utilisateur_annoncee_puis_relancee(self):
        r = R["pause"]
        self.assertTrue(any("ce n'est pas moi : je la relance à 23 h" in x for _, x in r.journal))
        self.assertEqual(heures(r)[0], "23:00")
        self.assertAlmostEqual(r.final, 85, delta=0.1)

    def test_pause_respectee_sans_trajet(self):
        r = piloter(replace(NUITS["pause"], trajet=None))
        self.assertEqual((ordres(r), round(r.final)), ([], 40))

    def test_plafond_corrige(self):
        self.assertEqual(ordres(R["plafond"]), [("plafond", "85.0")])
        self.assertAlmostEqual(R["plafond"].final, 85, delta=0.1)

    def test_mode_eco_remis_avant_la_nuit(self):
        r = R["off"]
        self.assertEqual(ordres(r), [("charge_solaire", "eco_mode")])
        self.assertAlmostEqual(r.maison.cout, R["habituelle"].maison.cout, delta=0.05)

    def test_espacement_3_5_10(self):
        self.assertEqual(heures(R["ordre_perdu"])[:6], ["19:00", "19:03", "19:08", "19:18", "19:28", "19:38"])
        self.assertAlmostEqual(R["ordre_perdu"].final, 80, delta=1)

    def test_borne_qui_ne_suit_pas(self):
        r = R["muette"]
        self.assertEqual(heures(r)[:5], ["23:11", "23:14", "23:17", "23:22", "23:32"])
        self.assertTrue(any("lancez la charge dans l'app Wallbox avant" in x for _, x in r.journal))
        q = next(q for q in r.points if q.t >= h(14, 23, 20))
        self.assertEqual((q.decision.couleur, q.decision.essais), (Couleur.ROUGE, 2))
        self.assertGreater(q.decision.prochain_essai, q.t)

    def test_borne_qui_finit_par_repondre(self):
        r = piloter(replace(NUITS["muette"], pannes=[(Panne.BORNE_MUETTE, SOIR, h(15, 0, 30))]))
        self.assertAlmostEqual(r.final, 85, delta=0.1)

    def test_pas_d_ordre_inutile(self):
        for cle in ("refus", "erreur"):
            self.assertEqual(ordres(R[cle]), [], cle)
            self.assertIn(Couleur.ROUGE, couleurs(R[cle]))

    def test_ordres_refuses(self):
        n = replace(NUITS["seuil"], pannes=[(Panne.ORDRES_REFUSES, SOIR, h(14, 19, 20))])
        r = piloter(n)
        self.assertEqual(heures(r, "refusé"), ["19:00", "19:03", "19:08", "19:18"])
        self.assertAlmostEqual(r.final, 85, delta=0.1)

    def test_reprise_perdue_apres_une_relance(self):
        """Relancée après une pause, la borne doit revenir à sa programmation : réessayer jusque-là."""
        n = replace(NUITS["seuil"], gestes=[Geste(h(14, 19, 30), "pause", lambda s: s.maison.pause_dans_l_app_wallbox())],
                    pannes=[(Panne.REPRISE_PERDUE, h(14, 21), h(14, 22))])
        r = piloter(n)
        self.assertGreater(ordres(r).count(("reprendre_programmation", "")), 2)
        q = next(q for q in r.points if q.t >= h(14, 22, 40))
        self.assertEqual(q.etat_borne, "Waiting in queue by Eco-Smart")
        self.assertAlmostEqual(r.final, 85, delta=0.1)


class BorneReelle(unittest.TestCase):
    """Ce qui n'est pas certain sur la vraie borne ne doit pas compter."""

    def test_off_qui_ne_lance_pas_la_charge_a_lui_seul(self):
        for cle in ("seuil", "long", "off", "pause"):
            n = NUITS[cle]
            r = piloter(replace(n, maison={**n.maison, "off_lance_la_charge": False}))
            with self.subTest(cle):
                self.assertGreaterEqual(r.final, R[cle].final - 0.6)
                self.assertNotIn(("pause_reprise", "off"), ordres(r))
                self.assertLess(len(r.maison.ordres), 13)

    def test_maison_qui_consomme_trop(self):
        m = Maison(h(14, 23), 40, branchee=True)
        p = Pilote(P, Agenda(P), m.ordonner, True)
        alertes = []
        while m.maintenant < h(14, 23, 40):
            m.avancer(m.maintenant + timedelta(minutes=1))
            valeurs = m.lire()
            valeurs["etat_borne"] = replace(valeurs["etat_borne"], valeur="Waiting in queue by Power Boost")
            d = p.passer(m.maintenant, valeurs, lambda _: HAB)
            if d.alerte:
                alertes.append(d.alerte.texte)
        self.assertEqual(m.ordres, [])
        self.assertEqual(alertes, ["La maison consomme trop, la borne attend : arrêtez un gros appareil."])


class Redemarrage(unittest.TestCase):
    def test_pendant_que_l_application_tient_la_charge(self):
        n = replace(NUITS["seuil"], pannes=[(Panne.HA_ARRETE, h(14, 20), h(14, 20, 30))])
        r = piloter(n)
        self.assertEqual(ordres(r), [("charge_solaire", "off"), ("charge_solaire", "eco_mode")])
        self.assertAlmostEqual(r.final, 85, delta=0.1)

    def test_etat_conservable_en_json(self):
        a, b = (Pilote(P, Agenda(P), lambda *_: None) for _ in range(2))
        a.actif, a.main, a.a_rendre, a.heure_passee = True, Main.RESERVE, True, h(14, 7)
        b.reprendre(json.loads(json.dumps(a.en_dict())))
        self.assertEqual(a.en_dict(), b.en_dict())

    def test_borne_illisible_au_demarrage_ne_lache_pas_la_main(self):
        p = Pilote(P, Agenda(P), lambda *_: self.fail("aucun ordre attendu"))
        p.reprendre({**p.en_dict(), "actif": True, "main": "reserve", "a_rendre": True})
        p.passer(h(14, 20), {}, lambda _: HAB)
        self.assertEqual(p.main, Main.RESERVE)


class Observation(unittest.TestCase):
    def test_aucun_ordre_ne_part(self):
        for cle, n in NUITS.items():
            r = piloter(n, actif=False)
            self.assertEqual(ordres(r), [], cle)
            self.assertTrue(all(q.decision.main == Main.AUCUNE for q in r.points))

    def test_dit_ce_qui_aurait_ete_envoye(self):
        r = piloter(NUITS["seuil"], actif=False)
        self.assertIn("observation : j'aurais envoyé « charger maintenant »", [x for _, x in r.journal])

    def test_mode_par_defaut(self):
        self.assertFalse(Pilote(P, Agenda(P), lambda *_: None).actif)


class Utilisateur(unittest.TestCase):
    def test_charge_lancee_a_la_main_respectee(self):
        def lancer(s):
            s.maison.ordonner("charge_solaire", "off")
        n = replace(NUITS["habituelle"], gestes=[Geste(h(14, 20), "charge forcée", lancer)])
        r = piloter(n)
        self.assertEqual(ordres(r), [("charge_solaire", "off")])  # le sien, et aucun de l'application
        self.assertEqual(r.maison.solaire, "off")

    def test_plafond_releve_a_la_main_garde_jusqu_au_debranchement(self):
        m = Maison(SOIR, 60, branchee=True)
        notes = []
        p = Pilote(P, Agenda(P), m.ordonner, True, journal=lambda t, x: notes.append(x))

        def passer(minutes):
            for _ in range(minutes):
                m.avancer(m.maintenant + timedelta(minutes=1))
                p.passer(m.maintenant, m.lire(), lambda _: HAB)
        passer(10)
        m.plafond = 100.0
        passer(60)
        self.assertEqual((m.plafond, m.ordres), (100.0, []))
        self.assertEqual(len([x for x in notes if "à la main : je le garde" in x]), 1)
        q = Pilote(P, Agenda(P), m.ordonner, journal=lambda *_: None)  # et après un redémarrage
        q.reprendre(json.loads(json.dumps(p.en_dict())))
        q.passer(m.maintenant, m.lire(), lambda _: HAB)
        self.assertEqual(m.ordres, [])
        m.debrancher()
        passer(5)
        m.brancher()
        passer(15)
        self.assertEqual([o[1:3] for o in m.ordres], [("plafond", "85.0")])

    def test_borne_qui_charge_apres_7h_laissee_seule(self):
        """La programmation réglée dans la borne peut durer plus longtemps que les heures creuses."""
        m = Maison(h(15, 4), 40, branchee=True, p=replace(P, hc_fin=time(9)))
        a = Agenda(P)
        a.planifier(h(15, 0).date(), Type.AUCUN)
        p = Pilote(P, a, m.ordonner, True)
        while m.maintenant < h(15, 9, 30):
            m.avancer(m.maintenant + timedelta(minutes=1))
            p.passer(m.maintenant, m.lire(), lambda _: HAB)
        self.assertEqual(m.ordres, [])
        self.assertEqual(m.etat, "Waiting in queue by Eco-Smart")

    def test_activee_pendant_une_charge_lancee_a_la_main(self):
        m = Maison(h(14, 15), 45, branchee=True, solaire="off")
        m.manuel = "charge"
        m.avancer(h(14, 15, 5))
        p = Pilote(P, Agenda(P), m.ordonner)
        p.passer(m.maintenant, m.lire(), lambda _: HAB)
        p.piloter(True)
        d = p.passer(m.maintenant, m.lire(), lambda _: HAB)
        self.assertEqual((d.ordres, d.vue.etat.en_charge, p.geste_utilisateur), ((), True, True))

    def test_depart_en_retard_la_charge_continue(self):
        n = replace(NUITS["habituelle"], niveau=5, debut=h(14, 23, 30))
        r = piloter(n, fin=h(15, 10))
        q = next(q for q in r.points if q.t >= h(15, 7, 30))
        self.assertEqual(q.etat_borne, "Charging")
        self.assertEqual(q.decision.trajet.depart, h(15, 7))
        self.assertAlmostEqual(r.final, 85, delta=0.7)

    def test_relancer_n_attend_pas(self):
        m = Maison(SOIR, 10, branchee=True, pannes=[(Panne.ORDRES_PERDUS, SOIR, h(14, 19, 1))])
        a = Agenda(P)
        p = Pilote(P, a, m.ordonner, True)
        p.passer(SOIR, m.lire(), lambda _: HAB)
        m.avancer(h(14, 19, 1))
        p.relancer()
        d = p.passer(h(14, 19, 1), m.lire(), lambda _: HAB)
        self.assertEqual(d.ordres, (("charge_solaire", "off"),))

    def test_niveau_saisi(self):
        m = Maison(SOIR, 60, branchee=True, pannes=[(Panne.COUPURE_VOITURE, SOIR, h(15, 7))])
        p = Pilote(P, Agenda(P), m.ordonner, True)
        self.assertIsNone(p.passer(SOIR, m.lire(), lambda _: HAB).vue.etat.niveau)
        p.lecteur.saisir(60, SOIR)
        self.assertEqual(p.passer(SOIR, m.lire(), lambda _: HAB).vue.etat.niveau, 60)


class FauxSaut(unittest.TestCase):
    def test_la_charge_n_est_pas_arretee(self):
        """En pleine charge vers le seuil mini, 7 points de trop pendant 20 min."""
        m = Maison(h(14, 15), 22, branchee=True)
        notes = []
        p = Pilote(P, Agenda(P), m.ordonner, True, journal=lambda t, x: notes.append(x))
        debut, vus = h(14, 15, 30), []
        while m.maintenant < h(14, 16, 5):
            valeurs = m.lire()
            faux = debut <= m.maintenant < debut + timedelta(minutes=20)
            if faux:
                valeurs["batterie"] = replace(valeurs["batterie"], valeur=valeurs["batterie"].valeur + 7)
            d = p.passer(m.maintenant, valeurs, lambda _: HAB)
            if faux:
                vus.append((d.main, d.vue.etat.en_charge, abs(d.vue.etat.niveau - m.niveau) < 2))
            m.avancer(m.maintenant + timedelta(minutes=1))
        self.assertEqual(set(vus), {(Main.RESERVE, True, True)})
        rendue = [o[0] for o in m.ordres if o[2] == "eco_mode"]
        self.assertTrue(all(t >= debut + timedelta(minutes=20) for t in rendue), rendue)  # au vrai seuil seulement
        self.assertEqual(len([x for x in notes if "inexpliquée" in x]), 1)
        self.assertEqual(len([x for x in notes if "de nouveau crue" in x]), 1)


class Rappels(unittest.TestCase):
    def arriver(self, agenda, quand=h(14, 19), branchee=False):
        m = Maison(quand - timedelta(minutes=5), 30, branchee=branchee)
        p, recus = Pilote(P, agenda, m.ordonner, True), []
        for i in range(60):
            t = quand + timedelta(minutes=i)
            m.avancer(t)
            d = p.passer(t, m.lire(), lambda x: HAB if x else P.conso_depart, i > 2)
            if d.rappel:
                recus.append((i, d.rappel))
        return recus

    def test_trajet_habituel_a_confirmer(self):
        (minute, r), = self.arriver(Agenda(P))
        self.assertEqual(minute, 8)
        self.assertTrue(r.question)
        self.assertIn("210 km, départ à 7 h. Branchez la voiture avant", r.texte)

    def test_trajet_planifie_seulement_rappele(self):
        a = Agenda(P)
        a.confirmer_semaine(h(14, 0).date())
        (_, r), = self.arriver(a)
        self.assertFalse(r.question)

    def test_rien_si_branchee_ou_si_pas_de_trajet_deja_repondu(self):
        self.assertEqual(self.arriver(Agenda(P), branchee=True), [])
        a = Agenda(P)
        a.planifier(h(15, 0).date(), Type.AUCUN)
        self.assertEqual(self.arriver(a), [])

    def test_veille_de_week_end_demande(self):
        (_, r), = self.arriver(Agenda(P), h(18, 19))
        self.assertEqual((r.texte, r.question), ("Un trajet demain ?", True))


class Alertes(unittest.TestCase):
    def alertes(self, r):
        return [(f"{q.t:%H:%M}", q.titre) for q in r.alertes]

    def test_une_par_panne_meme_la_nuit(self):
        self.assertEqual(self.alertes(R["muette"]), [("23:22", "La voiture ne charge pas")])
        self.assertEqual(self.alertes(R["refus"]), [("23:17", "La voiture ne charge pas")])
        self.assertEqual(self.alertes(R["erreur"]), [("02:07", "La voiture ne charge pas")])
        self.assertIn("app Wallbox avant", R["muette"].alertes[0].texte)

    def test_previent_quand_la_charge_reprend(self):
        self.assertEqual(self.alertes(R["ordre_perdu"]), [("19:08", "La voiture ne charge pas"), ("22:09", "La charge a repris")])

    def test_borne_illisible_30_min_alors_qu_une_charge_est_due(self):
        self.assertEqual(self.alertes(R["illisible"]), [("00:34", "Charge à vérifier"), ("03:00", "La charge a repris")])

    def test_rien_quand_tout_se_regle_seul(self):
        for cle in ("habituelle", "seuil", "long", "sans_trajet", "soleil", "reprise_perdue", "sans_programmation",
                    "pause", "plafond", "off", "voiture_muette", "niveau_fige", "coupures_courtes", "arret_ha"):
            self.assertEqual(self.alertes(R[cle]), [], cle)

    def test_pas_de_doublon_apres_un_redemarrage(self):
        n = replace(NUITS["erreur"], pannes=[*NUITS["erreur"].pannes, (Panne.HA_ARRETE, h(15, 3), h(15, 3, 30))])
        self.assertEqual(len(piloter(n).alertes), 1)

    def test_prevenu_aussi_en_mode_observation(self):
        self.assertEqual(len(piloter(NUITS["erreur"], actif=False).alertes), 1)


class SemaineComplete(unittest.TestCase):
    def test_chaque_depart_a_la_charge_visee(self):
        self.assertEqual(len(SEMAINE.departs), 6)
        for d in SEMAINE.departs:
            self.assertGreaterEqual(d.niveau, d.visee - 0.1, d)

    def test_plafond_100_deux_fois_puis_retour_a_85(self):
        plafonds = [o[2] for o in SEMAINE.maison.ordres if o[1] == "plafond"]
        self.assertEqual(plafonds, ["85.0", "100.0", "85.0", "100.0", "85.0"])

    def test_plafond_jamais_touche_sur_le_depart(self):
        for o in SEMAINE.maison.ordres:
            if o[1] == "plafond":
                self.assertGreater(o[0].astimezone(P.tz).hour, 12)

    def test_un_seul_rappel_le_soir_de_l_oubli(self):
        self.assertEqual([f"{r[0]:%d}" for r in SEMAINE.rappels], ["17"])

    def test_tous_les_ordres_confirmes(self):
        self.assertTrue(all(o[3] == "exécuté" for o in SEMAINE.maison.ordres))
        self.assertLess(len(SEMAINE.maison.ordres), 25)


if __name__ == "__main__":
    unittest.main()
