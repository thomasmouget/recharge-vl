"""L'extension entière, face à un faux Home Assistant."""

import copy
import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "recharge_vl" / "app"), str(RACINE / "tests")]
import serveur  # noqa: E402
from faux_ha import B, V, FauxHA, interdites, ordres  # noqa: E402
from ha import HomeAssistant  # noqa: E402
from parametres import Parametres  # noqa: E402


class AvecHA(unittest.TestCase):
    def setUp(self):
        self.faux = type("H", (FauxHA,), {"etats": copy.deepcopy(FauxHA.etats), "recues": [], "historique": []})
        s = ThreadingHTTPServer(("127.0.0.1", 0), self.faux)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.ha = HomeAssistant("jeton-essai", racine=f"http://127.0.0.1:{s.server_port}")
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dossier = Path(d.name)

    def tearDown(self):
        """Après chaque essai : rien d'autre que des lectures, sauf les ordres attendus par l'essai."""
        permis = {("select/select_option", f"select.{B}charge_solaire", "off"),
                  ("select/select_option", f"select.{B}charge_solaire", "eco_mode"),
                  ("switch/turn_on", f"switch.{B}pause_reprise", None),
                  ("button/press", f"button.{B}reprendre_la_programmation", None),
                  ("number/set_value", f"number.{V}niveau_de_charge_cible", 85.0),
                  ("number/set_value", f"number.{V}niveau_de_charge_cible", 100.0)} if getattr(self, "pilotage", False) else set()
        self.assertEqual(set(ordres(self.faux.recues)) - permis, set())
        self.assertEqual([r for r in interdites(self.faux.recues) if not r[1].startswith("/core/api/services/")], [])


class Lecture(AvecHA):
    def test_trouve_les_bonnes_entites(self):
        lu = self.ha.lire()
        self.assertEqual(self.ha.erreur, "")
        self.assertEqual({k: v.valeur for k, v in lu.items()}, {
            "etat_borne": "Waiting in queue by Eco-Smart", "charge_solaire": "eco_mode", "pause_reprise": "off",
            "puissance": 0.0, "energie": 0.0, "courant_max": 32.0, "verrou": "unlocked", "batterie": 45.0,
            "kilometrage": 10000.0, "branchement": "plugged", "etat_charge": "waiting_for_current_charge", "plafond": 85.0,
            "reprendre_programmation": None})
        self.assertEqual(self.ha.telephones, {"telephone_un": ("Nom de device_tracker.telephone_un", False),
                                              "telephone_deux": ("Nom de device_tracker.telephone_deux", None)})

    def test_indisponible_et_absente(self):
        self.faux.etats["renault"][f"sensor.{V}batterie"] = "unavailable"
        del self.faux.etats["wallbox"][f"select.{B}charge_solaire"]
        lu = self.ha.lire()
        self.assertIsNone(lu["batterie"].valeur)
        self.assertNotIn("charge_solaire", lu)
        self.assertIn("charge_solaire", self.ha.erreur)

    def test_entite_choisie_a_la_main(self):
        self.ha.choisies = {"batterie": f"sensor.{V}autonomie_de_la_batterie"}
        self.assertEqual(self.ha.lire()["batterie"].valeur, 119.0)

    def test_pannes_de_home_assistant(self):
        self.faux.panne = True
        self.assertEqual(self.ha.lire(), {})
        self.assertIn("ne répond pas", self.ha.erreur)
        self.faux.panne, self.ha.jeton = False, "faux"
        self.assertEqual(self.ha.lire(), {})
        self.assertNotIn("faux", self.ha.erreur)

    def test_telephone_impossible(self):
        for nom in ("../switch/turn_on", "a b", "", "x/y"):
            with self.assertRaises(ValueError):
                self.ha.prevenir(nom, "t", "x", "")


class Extension(AvecHA):
    def app(self):
        return serveur.preparer(self.ha, self.dossier)

    def test_premier_affichage(self):
        app = self.app()
        app.passer(datetime.now(timezone.utc))
        e = app.voir("accueil", {})
        self.assertEqual(e["pilotage"], "observation")
        self.assertEqual(e["anneau"]["niveau"], "45")
        self.assertEqual([t["cle"] for t in e["telephones"]], ["telephone_deux", "telephone_un"])
        self.assertFalse(app.pilote.actif)

    def test_home_assistant_absent_au_demarrage(self):
        self.faux.panne = True
        app = self.app()
        app.passer(datetime.now(timezone.utc))
        self.assertIn("ne répond pas", app.voir("accueil", {})["attente"])
        self.faux.panne = False
        app.passer(datetime.now(timezone.utc))
        self.assertIn("bandeau", app.voir("accueil", {}))

    def test_calcul_arrete(self):
        app = self.app()
        app.passer(datetime.now(timezone.utc) - timedelta(minutes=6))
        with self.assertRaisesRegex(ValueError, "ne calcule plus"):
            app.voir("accueil", {})

    def test_aucun_ordre_tant_que_le_pilotage_n_est_pas_active(self):
        app = self.app()
        self.faux.etats["renault"][f"number.{V}niveau_de_charge_cible"] = "80"
        self.faux.etats["wallbox"][f"select.{B}charge_solaire"] = "off"
        for _ in range(3):
            app.passer(datetime.now(timezone.utc))
        app.voir("pilotage", {})
        self.assertEqual(ordres(self.faux.recues), [])
        self.assertEqual(serveur.etat(app), "en observation")

    def test_activer_puis_arreter(self):
        self.pilotage = True
        app = self.app()
        self.faux.etats["wallbox"][f"select.{B}charge_solaire"] = "off"
        self.faux.etats["renault"][f"number.{V}niveau_de_charge_cible"] = "100"
        app.passer(datetime.now(timezone.utc))
        demain = datetime.now(app.p.tz).date() + timedelta(days=1)
        app.faire("trajet", {"jour": demain.isoformat(), "type": "aucun"})
        annonce = app.voir("pilotage", {})
        self.assertEqual((annonce["actif"], annonce["bloque"], len(annonce["a_savoir"])), (False, "", 2))
        self.assertEqual(annonce["aussitot"], ["Remettre le mode éco", "Plafond de la voiture à 85 %"])
        self.assertEqual(ordres(self.faux.recues), [])  # l'annonce n'envoie rien
        for faux in (None, 1, "oui"):
            with self.assertRaises(ValueError):
                app.faire("piloter", {"actif": faux})
        app.faire("piloter", {"actif": True})
        envoyes = [("select/select_option", f"select.{B}charge_solaire", "eco_mode"),
                   ("number/set_value", f"number.{V}niveau_de_charge_cible", 85.0)]
        self.assertEqual(ordres(self.faux.recues), envoyes)  # exactement ce qui était annoncé
        app.passer(datetime.now(timezone.utc))
        self.assertIn("confirmé par relecture : remettre le mode éco", [x for _, x in app.journal])
        autre = self.app()  # le choix survit à un redémarrage, sans ordre de plus
        self.assertEqual(serveur.etat(autre), "pilotage actif")
        autre.passer(datetime.now(timezone.utc))
        self.assertEqual(ordres(self.faux.recues), envoyes)
        autre.faire("piloter", {"actif": False})
        self.faux.etats["renault"][f"number.{V}niveau_de_charge_cible"] = "70"
        autre.passer(datetime.now(timezone.utc))
        self.assertEqual(ordres(self.faux.recues), envoyes)
        self.assertFalse(self.app().pilote.actif)

    def test_activation_refusee_si_un_ordre_est_impossible(self):
        app = self.app()
        del self.faux.etats["wallbox"][f"button.{B}reprendre_la_programmation"]
        app.passer(datetime.now(timezone.utc))
        self.assertIn("reprendre la programmation", app.voir("pilotage", {})["bloque"])
        with self.assertRaisesRegex(ValueError, "reprendre la programmation"):
            app.faire("piloter", {"actif": True})
        self.assertFalse(app.pilote.actif)

    def test_seuls_les_ordres_de_la_liste(self):
        self.pilotage = True
        self.app()
        self.ha.lire()
        for reglage, valeur in (("courant_max", 16), ("verrou", "locked"), ("pause_reprise", "off"), ("charge_solaire", "full_solar"),
                                ("plafond", 80.0), ("plafond", None), ("etat_borne", "x"), ("reprendre_programmation", "x")):
            with self.subTest(reglage), self.assertRaises(PermissionError):
                self.ha.ordonner(reglage, valeur)
        self.assertEqual(ordres(self.faux.recues), [])
        self.ha.trouvees["pause_reprise"] = f"lock.{B}verrou"  # mauvaise entité donnée dans les réglages
        with self.assertRaises(PermissionError):
            self.ha.ordonner("pause_reprise", "on")
        for _ in range(20):
            self.ha.ordonner("charge_solaire", "eco_mode")
        with self.assertRaisesRegex(PermissionError, "trop d'ordres"):
            self.ha.ordonner("charge_solaire", "eco_mode")

    def test_ordre_refuse_par_home_assistant(self):
        app = self.app()
        app.passer(datetime.now(timezone.utc))
        self.faux.panne = True
        app.pilote.piloter(True)
        app.pilote.a_rendre, app.pilote.main = True, app.pilote.main
        self.faux.etats["wallbox"][f"select.{B}charge_solaire"] = "off"
        app.valeurs["charge_solaire"] = type(app.valeurs["charge_solaire"])("off", app.valeurs["charge_solaire"].lu_a)
        app._calculer(datetime.now(timezone.utc), app.valeurs)
        self.assertTrue(any("refusé (HTTPError 502)" in x for _, x in app.journal), app.journal)
        self.pilotage = True  # la demande est partie, sans effet

    def test_faux_saut_juste_apres_un_redemarrage(self):
        app = self.app()
        t = datetime.now(timezone.utc)
        app.passer(t)
        self.faux.etats["renault"][f"sensor.{V}batterie"] = "52"
        apres = self.app()
        apres.passer(t + timedelta(minutes=1))
        self.assertAlmostEqual(apres.decision.vue.etat.niveau, 45, delta=1)
        self.assertIsNotNone(apres.pilote.lecteur.suspect)

    def test_choix_du_telephone_et_essai(self):
        app = self.app()
        app.passer(datetime.now(timezone.utc))
        with self.assertRaises(ValueError):
            app.faire("essai", {})
        with self.assertRaises(ValueError):
            app.faire("telephone", {"telephone": "inconnu"})
        app.faire("telephone", {"telephone": "telephone_un"})
        app.faire("essai", {})
        _, chemin, corps = self.faux.recues[-1]
        self.assertEqual(chemin, "/core/api/services/notify/mobile_app_telephone_un")
        self.assertEqual((corps["title"], corps["data"]["clickAction"]), ("Recharge voiture", "/abc123_recharge_vl"))
        self.assertEqual(app.voir("accueil", {})["telephones"], [])
        self.assertEqual(self.app().telephone, "telephone_un")  # gardé après un redémarrage

    def test_notification_reessayee(self):
        app = self.app()
        t = datetime.now(timezone.utc)
        app.passer(t)
        app.faire("telephone", {"telephone": "telephone_un"})
        self.faux.panne = True
        app.faire("essai", {})
        self.assertEqual(len(app.a_prevenir), 1)
        self.faux.panne = False
        app.passer(t + timedelta(minutes=1))
        self.assertEqual(app.a_prevenir, [])
        app.a_prevenir.append((t, app_rappel()))
        self.faux.panne = True
        app.passer(t + timedelta(minutes=40))
        self.assertEqual(app.a_prevenir, [])
        self.assertIn("notification perdue", app.journal[-1][1])

    def test_trajet_habituel_a_regler(self):
        app = self.app()
        app.passer(datetime.now(timezone.utc))
        self.assertTrue(app.voir("accueil", {})["habituel_a_regler"])
        self.assertIsNone(app.decision.trajet)  # rien n'est supposé
        self.assertEqual(app.voir("accueil", {})["bandeau"]["couleur"], "orange")
        demain = datetime.now(app.p.tz).date() + timedelta(days=1)
        app.faire("trajet", {"jour": demain.isoformat(), "type": "aucun"})
        self.assertEqual(app.voir("accueil", {})["bandeau"]["titre"], "Aucun trajet prévu")  # répondu
        app.faire("trajet", {"jour": demain.isoformat(), "type": "habituel"})
        app.agenda.prevus.clear()
        bon = {"km": "120", "batterie": "35", "depart": "08:15", "branchement": "19:00", "jours": list(range(7))}
        for faux in ({"km": "0"}, {"km": "x"}, {"depart": ""}, {"jours": [7]}, {"jours": "1"}, {"batterie": "90"}, {"batterie": "0"}):
            with self.subTest(faux), self.assertRaises(ValueError):
                app.faire("habituel", bon | faux)
        self.assertTrue(app.voir("accueil", {})["habituel_a_regler"])
        app.faire("habituel", bon)
        for a in (app, self.app()):  # et après un redémarrage
            a.passer(datetime.now(timezone.utc))
            self.assertFalse(a.voir("accueil", {})["habituel_a_regler"])
            self.assertEqual((a.decision.trajet.km, a.decision.trajet.depart.astimezone(a.p.tz).hour), (120.0, 8))
            self.assertEqual(a.voir("habituel", {})["depart"], "08:15")

    def test_historique_et_apprentissage(self):
        j = datetime.now(timezone.utc).replace(hour=5, minute=0, second=0, microsecond=0)
        point = lambda t, x: {"state": x, "last_changed": t.isoformat()}
        km, pct, prise = [], [], []
        for n in range(4, 0, -1):
            t = j - timedelta(days=n)
            km += [point(t, str(5000 - n * 200)), point(t + timedelta(hours=3), str(5200 - n * 200))]
            pct += [point(t, "90"), point(t + timedelta(hours=2), "unavailable"), point(t + timedelta(hours=3), "20")]
            prise += [point(t + timedelta(minutes=1), "unplugged"), point(t + timedelta(hours=4), "plugged")]
        prise[0]["entity_id"] = f"sensor.{V}etat_du_branchement"
        km[0]["entity_id"], pct[0]["entity_id"] = f"sensor.{V}kilometrage", f"sensor.{V}batterie"
        self.faux.historique = [km, pct, prise, []]
        app, arret = self.app(), threading.Event()
        passage = app.passer
        app.passer = lambda t: (passage(t), arret.set())
        serveur.tourner(app, self.ha, arret, 0)
        self.assertEqual(len(app.journees), 4)
        self.assertAlmostEqual(app.conso(False).kwh_par_km, 0.7 * 87 / 200, places=3)
        app.faire("habituel", {"km": "200", "batterie": "60", "depart": "08:15", "branchement": "19:00", "jours": [0]})
        self.assertAlmostEqual(app.conso(True).kwh_par_km, 0.7 * 87 / 200, places=3)  # reclassés une fois réglé

    def test_boucle_survit_a_une_erreur(self):
        app, arret, vus = self.app(), threading.Event(), []

        def passer(_t):
            vus.append(1)
            if len(vus) == 3:
                arret.set()
            raise RuntimeError("essai")
        app.passer = passer
        serveur.tourner(app, self.ha, arret, 0)
        self.assertEqual(len(vus), 3)

    def test_reglages(self):
        lire = lambda x: ((self.dossier / "options.json").write_text(json.dumps(x)), serveur.reglages(self.dossier / "options.json"))[1]
        self.assertEqual(serveur.reglages(self.dossier / "absent.json"), (Parametres(), {}, "", False))
        self.assertEqual(lire({"reglages": {"prix_hc": 0.1, "hc_debut": "22:30"}, "entites": {}})[0].prix_hc, 0.1)
        for mauvais in ({"rendement": 3}, {"inconnu": 1}, {"hc_debut": "99:99"}):
            p, _, souci, _ = lire({"reglages": mauvais})
            self.assertEqual(p, Parametres())
            self.assertIn("ignorés", souci)


def app_rappel():
    from pilote import Rappel
    return Rappel("t", "x", False)


if __name__ == "__main__":
    unittest.main()
