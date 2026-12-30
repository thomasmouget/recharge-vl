"""Les écrans, sur la maison simulée : textes, couleurs, actions et adresses."""

import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "simulation"), str(RACINE / "recharge_vl" / "app")]
from ecrans import SITUATIONS, Demo  # noqa: E402
from web import FICHIERS, STATIQUE, serveur_web  # noqa: E402


@lru_cache(maxsize=None)
def vu(cle: str) -> dict:
    """L'écran d'accueil d'une situation, en lecture seule."""
    return Demo(SITUATIONS[cle]).app.voir("accueil", {})


def titre(cle: str) -> tuple[str, str]:
    b = vu(cle)["bandeau"]
    return b["couleur"], b["titre"]


class Accueil(unittest.TestCase):
    def test_titres_et_couleurs(self):
        attendus = {
            "soir": ("vert", "Prête à temps pour demain 7 h"),
            "non": ("orange", "Branchez-la avant 1 h 13"),
            "tard": ("orange", "Prête pour 7 h, de justesse"),
            "jour": ("vert", "Prête à temps pour demain 7 h"),
            "long": ("vert", "Prête à temps pour demain 7 h"),
            "route": ("orange", "Recharge en route nécessaire"),
            "impossible": ("rouge", "Il manquera ≈ 129 km à 7 h"),
            "aucun": ("vert", "Aucun trajet prévu"),
            "alerte": ("rouge", "Départ de 7 h en jeu : elle ne charge pas"),
            "refus": ("rouge", "Départ de 7 h en jeu : elle ne charge pas"),
            "erreur": ("rouge", "Départ de 7 h en jeu : elle ne charge pas"),
            "plafond": ("rouge", "Départ de 7 h en jeu : elle s'arrêtera avant"),
            "pause": ("orange", "Prête pour demain 7 h, si la charge reprend"),
            "illisible": ("orange", "Prête pour 7 h, si la charge continue"),
            "muette": ("vert", "Prête à temps pour demain 7 h, même si elle est vide"),
            "obs": ("rouge", "Il manquera ≈ 49 km demain à 7 h"),
            "obs_ok": ("vert", "Prête à temps pour demain 7 h"),
            "voyage": ("vert", "Lyon : retour dimanche"),
            "matin": ("vert", "Déjà assez chargée pour 7 h"),
        }
        for cle, attendu in attendus.items():
            with self.subTest(cle):
                self.assertEqual(titre(cle), attendu)

    def test_paves(self):
        valeurs = lambda cle: [p["valeur"] for p in vu(cle)["paves"]]
        self.assertEqual(valeurs("soir"), ["Oui", "23 h", "4 h 16"])
        self.assertEqual(valeurs("non"), ["Non", "23 h", "4 h 16"])
        self.assertEqual(vu("non")["paves"][0]["couleur"], "orange")
        self.assertEqual(valeurs("alerte")[2], "En pause")

    def test_rien_n_est_garanti_sans_garantie(self):
        for cle in ("alerte", "refus", "erreur", "plafond", "pause", "illisible", "impossible", "obs", "obs_ok", "non", "tard"):
            with self.subTest(cle):
                e = vu(cle)
                self.assertNotIn("garanti", json.dumps(e["anneau"]).lower())
                self.assertNotIn("garanti", [b[2] for b in e["frise"]["barres"]])

    def test_niveau_estime_ou_inconnu(self):
        self.assertTrue(vu("tard")["anneau"]["niveau"].startswith("≈"))
        self.assertEqual(vu("muette")["anneau"]["niveau"], "?")
        self.assertTrue(vu("muette")["frise"]["cout"].startswith("≤"))

    def test_relancer_seulement_en_panne_et_pilotage_actif(self):
        self.assertEqual({c for c in SITUATIONS if vu(c)["relancer"]}, {"alerte"})

    def test_observation_au_conditionnel(self):
        phrases = json.dumps(vu("obs")["frise"]["phrases"], ensure_ascii=False)
        self.assertIn("Ce que je ferais", phrases)
        self.assertIn("lancez la charge avant 21 h 09", phrases)
        for cle in ("obs", "obs_ok"):
            self.assertNotIn("Je prendrai", json.dumps(vu(cle), ensure_ascii=False))

    def test_reperes_utiles(self):
        reperes = lambda cle: [r["texte"] for r in vu(cle)["frise"]["reperes"]]
        self.assertEqual(reperes("soir"), ["19 h 30", "23 h", "4 h 16", "7 h"])
        self.assertEqual(reperes("pause"), ["22 h 45", "7 h"])

    def test_frise_dans_le_cadre_et_reperes_lisibles(self):
        for cle in SITUATIONS:
            f = vu(cle)["frise"]
            if not f:
                continue
            with self.subTest(cle):
                for a, b, *_ in f["barres"] + f["creuses"] + f["soleil"]:
                    self.assertTrue(0 <= a <= b <= 100)
                x = [r["x"] for r in f["reperes"]]
                self.assertTrue(all(b - a >= 15 for a, b in zip(x, x[1:])), x)


class Actions(unittest.TestCase):
    def setUp(self):
        self.demo = Demo(SITUATIONS["soir"])
        self.app = self.demo.app

    def accueil(self):
        return self.app.voir("accueil", {})

    def test_confirmer_puis_supprimer(self):
        self.assertEqual(self.accueil()["trajet"]["etat"], "a_confirmer")
        self.app.faire("confirmer", {"jour": "2026-09-15"})
        self.assertEqual(self.accueil()["trajet"]["marque"], "Confirmé")
        self.app.faire("trajet", {"jour": "2026-09-15", "type": "aucun"})
        self.assertEqual(self.accueil()["bandeau"]["titre"], "Aucun trajet prévu")

    def test_apercu_ne_change_rien_et_annonce_le_plan(self):
        demande = {"jour": "2026-09-15", "type": "autre", "km": 260, "depart": "07:00"}
        avant = self.app.agenda.en_dict()
        apercu = self.app.faire("apercu", demande)
        self.assertEqual(self.app.agenda.en_dict(), avant)
        self.assertIn("100 %", apercu["texte"])
        self.app.faire("trajet", demande)
        plan = self.app.decision.plan
        self.assertIn(f"{plan.prete_a:%-H h %M}", apercu["texte"])

    def test_demandes_refusees_sans_rien_changer(self):
        avant = self.app.agenda.en_dict()
        for corps in ({"jour": "2026-09-13", "type": "aucun"}, {"type": "aucun"}, {"jour": "x", "type": "aucun"},
                      {"jour": "2026-09-16", "type": "?"}, {"jour": "2026-09-16", "type": "autre", "km": 100},
                      {"jour": "2026-09-16", "type": "autre", "km": "nan", "depart": "07:00"},
                      {"jour": "2026-09-16", "ancien": "2026-09-15", "type": "autre", "km": 0, "depart": "07:00"},
                      {"jour": "2026-09-16", "type": "autre", "km": 50, "depart": "07:00", "retour": "2026-09-16"}):
            with self.subTest(corps), self.assertRaises(ValueError):
                self.app.faire("trajet", corps)
        for niveau in ("", "abc", "120", None):
            with self.subTest(niveau), self.assertRaises(ValueError):
                self.app.faire("niveau", {"niveau": niveau})
        self.assertEqual(self.app.agenda.en_dict(), avant)

    def test_deplacer_un_trajet(self):
        self.app.faire("trajet", {"jour": "2026-09-16", "type": "autre", "km": 100, "depart": "09:00", "nom": "A"})
        self.app.faire("trajet", {"jour": "2026-09-17", "ancien": "2026-09-16", "type": "autre", "km": 100,
                                  "depart": "09:00", "nom": "A"})
        noms = [j["nom"] for j in self.app.voir("semaine", {})["jours"]]
        self.assertEqual(noms[2:4], ["Trajet habituel", "A"])

    def test_semaine(self):
        s = self.app.voir("semaine", {})
        self.assertEqual((s["titre"], s["precedente"], len(s["jours"])), ("Cette semaine", "", 7))
        self.assertTrue(s["a_confirmer"])
        self.app.faire("confirmer_semaine", {"jour": s["lundi"]})
        self.assertFalse(self.app.voir("semaine", {})["a_confirmer"])
        self.assertEqual(self.app.voir("semaine", {"debut": "2026-09-28"})["titre"], "28 septembre au 4 octobre")

    def test_niveau_saisi(self):
        d = Demo(SITUATIONS["muette"])
        self.assertTrue(d.app.voir("accueil", {})["niveau_inconnu"])
        d.app.faire("niveau", {"niveau": "42 %"})
        self.assertEqual(d.app.voir("accueil", {})["anneau"]["niveau"], "42")

    def test_niveau_saisi_tient_jusqu_a_une_nouvelle_lecture(self):
        self.app.faire("niveau", {"niveau": 60})
        self.demo.jusqu_a(self.demo.t + timedelta(minutes=20))  # la voiture répète 45 %
        self.assertEqual(self.accueil()["anneau"]["niveau"], "≈60")
        self.assertIn("saisi", self.accueil()["anneau"]["note"])
        self.demo.maison.niveau = 52.0
        self.demo.jusqu_a(self.demo.t + timedelta(minutes=10))
        self.assertEqual(self.accueil()["anneau"]["niveau"], "52")

    def test_avancer_le_retour_d_un_voyage_commence(self):
        d = Demo(SITUATIONS["voyage"])
        self.assertEqual(d.app.voir("accueil", {})["trajet"]["etat"], "voyage")
        absent = next(j for j in d.app.voir("semaine", {})["jours"] if j["nom"] == "Absent")
        self.assertEqual((absent["jour"], absent["retour"], absent["voyage"]), ("2026-09-18", "2026-09-20", "Lyon"))
        d.app.faire("trajet", {"jour": "2026-09-18", "ancien": "2026-09-18", "type": "autre", "km": 460,
                               "depart": "08:00", "nom": "Lyon", "retour": "2026-09-19"})
        self.assertEqual(d.app.voir("accueil", {})["bandeau"]["titre"], "Lyon : retour samedi")

    def test_diagnostic_dans_chaque_situation(self):
        for cle in SITUATIONS:
            with self.subTest(cle):
                d = Demo(SITUATIONS[cle]).app.voir("diagnostic", {})
                self.assertEqual(len(d["blocs"]), 5)
                json.dumps(d)

    def test_observation_previent_une_fois_que_la_borne_ne_suffira_pas(self):
        d = Demo(SITUATIONS["obs"])
        d.jusqu_a(d.t + timedelta(hours=1))
        self.assertEqual(d.notifications, [("tel", "Il manquera ≈ 49 km demain à 7 h",
                                            "Lancez la charge avant 21 h 09 et laissez-la tourner.")])

    def test_rappel_a_l_arrivee(self):
        d = Demo(SITUATIONS["non"])
        d.chez_moi = False
        d.jusqu_a(d.t + timedelta(minutes=5))
        d.chez_moi = True
        d.jusqu_a(d.t + timedelta(minutes=30))
        self.assertEqual([n[1] for n in d.notifications], ["Votre trajet habituel demain ?"])

    def test_borne_sur_off_en_observation(self):
        e = Demo(SITUATIONS["obs_off"]).app.voir("accueil", {})
        self.assertEqual((e["bandeau"]["couleur"], e["bandeau"]["titre"]), ("vert", "Prête à temps pour demain 7 h"))
        self.assertEqual(len(e["telephones"]), 1)

    def test_prevision_comparee_au_reel(self):
        d = Demo(SITUATIONS["obs_ok"])
        d.jusqu_a(d.t.replace(hour=7, minute=5) + timedelta(days=1))
        self.assertIn("heure du départ : 85 %, j'avais prévu 85 % avec la borne seule", [x for _, x in d.app.journal])

    def test_observation_n_envoie_rien(self):
        d = Demo(SITUATIONS["obs"])
        d.app.faire("relancer", {})
        d.jusqu_a(d.t + timedelta(hours=2))
        self.assertEqual(d.maison.ordres, [])


class Memoire(unittest.TestCase):
    def test_redemarrage_et_fichier_abime(self):
        with tempfile.TemporaryDirectory() as dossier:
            fichier = Path(dossier) / "donnees.json"
            a = Demo(SITUATIONS["semaine"], fichier).app
            b = type(a)(a.p, a.lire, lambda *_: None, fichier)
            self.assertEqual(b.agenda.en_dict(), a.agenda.en_dict())
            self.assertEqual(b.journal, a.journal)
            self.assertTrue(b.pilote.actif)  # une coupure de courant n'arrête pas le pilotage
            fichier.write_text("{", encoding="utf-8")
            c = type(a)(a.p, a.lire, lambda *_: None, fichier)
            self.assertEqual(c.agenda.prevus, {})
            self.assertFalse(c.pilote.actif)  # choix perdu : retour en observation
            self.assertTrue(fichier.with_suffix(".abime").exists())


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = serveur_web(Demo(SITUATIONS["soir"]).app, 0, "127.0.0.1")
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def demander(self, chemin, corps=None, entetes=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.serveur.server_port}{chemin}", data=corps, headers=entetes or {})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=5) as reponse:
                return reponse.status, reponse.read()
        except urllib.error.HTTPError as erreur:
            with erreur:
                return erreur.code, erreur.read()

    def test_fichiers_et_vues(self):
        for chemin in [*FICHIERS, "/api/accueil", "/api/semaine?debut=", "/api/diagnostic?nuit="]:
            self.assertEqual(self.demander(chemin)[0], 200, chemin)
        for chemin in ("/serveur.py", "/../serveur.py", "/api/", "/api/trajet", "/accueil"):
            self.assertEqual(self.demander(chemin)[0], 404, chemin)

    def test_actions_protegees(self):
        bon = {"X-Recharge": "1"}
        self.assertEqual(self.demander("/api/confirmer", b'{"jour":"2026-09-15"}')[0], 403)
        self.assertEqual(self.demander("/api/confirmer", b'{"jour":"2026-09-15"}', bon)[0], 200)
        self.assertEqual(self.demander("/api/accueil", b"{}", bon)[0], 404)
        self.assertEqual(self.demander("/api/niveau", b"[1]", bon)[0], 400)
        self.assertEqual(self.demander("/api/niveau", b"x" * 5000, bon)[0], 413)
        code, corps = self.demander("/api/niveau", b'{"niveau": 300}', bon)
        self.assertEqual((code, json.loads(corps)["erreur"]), (400, "le niveau doit être compris entre 0 et 100"))

    def test_aucune_adresse_exterieure(self):
        for nom in ("index.html", "style.css", "app.js"):
            texte = (STATIQUE / nom).read_text(encoding="utf-8")
            texte = re.sub(r'<a href="https://www\.openstreetmap\.org/\w+" target="_blank" rel="noopener">', "", texte)  # liens à toucher, rien de chargé
            self.assertNotRegex(texte, r"https?://|[\"'(]/api|src=\"/|url\(/")


if __name__ == "__main__":
    unittest.main()
