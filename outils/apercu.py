"""Fabrique une page montrant les résultats du calcul sur des cas types.

Ce n'est pas l'écran de l'application : c'est un contrôle. Usage : apercu.py fichier.html
"""

import sys
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "recharge_vl" / "app"))
from parametres import Parametres  # noqa: E402
from plan import Conduite, Etat, Trajet, Verdict, calculer, heures_creuses  # noqa: E402

P = Parametres()
SOIR = datetime(2026, 9, 14, 19, 0, tzinfo=P.tz)
MATIN = datetime(2026, 9, 15, 7, 0, tzinfo=P.tz)
HAB = P.conso_habituelle_min
CAS = [
    ("Retour à 10 %, trajet habituel", SOIR, 10, P.trajet_habituel_km, HAB),
    ("Retour à 40 %, trajet habituel", SOIR, 40, P.trajet_habituel_km, HAB),
    ("Trajet de 200 km, retour à 25 %", SOIR, 25, 200, P.conso_depart),
    ("Trajet de 400 km, retour à 50 %", SOIR, 50, 400, P.conso_depart),
    ("Branchée trop tard : minuit, à 10 %", SOIR + timedelta(hours=5), 10, P.trajet_habituel_km, HAB),
    ("Niveau inconnu, trajet habituel", SOIR, None, P.trajet_habituel_km, HAB),
    ("Dimanche 13 h, à 12 %, 300 km le lundi", SOIR - timedelta(hours=6), 12, 300, P.conso_depart),
    ("Pas de trajet demain, retour à 20 %", SOIR, 20, None, P.conso_depart),
]
TITRES = {Verdict.A_TEMPS: ("Prête à temps", "v"), Verdict.JUSTE_A_TEMPS: ("Prête, juste à temps", "a"),
          Verdict.MARGE_REDUITE: ("Le trajet passe, avec moins de marge", "a"),
          Verdict.RECHARGE_EN_ROUTE: ("Recharge en route nécessaire", "r"),
          Verdict.IMPOSSIBLE: ("Pas prête à 7 h", "r"), Verdict.AUCUN_TRAJET: ("Aucun trajet", "v")}


def heure(t):
    t += timedelta(seconds=30)
    return f"{t.hour} h {t.minute:02d}" if t.minute else f"{t.hour} h"


def carte(titre, quand, niveau, km, conso):
    trajet = Trajet(MATIN, km, habituel=km == P.trajet_habituel_km) if km else None
    r = calculer(Etat(quand, niveau), trajet, conso, P)
    texte, ton = TITRES[r.verdict]
    debut, fin = min(quand, SOIR), MATIN + timedelta(hours=4 if r.verdict == Verdict.IMPOSSIBLE else 0)
    pos = lambda t: min(100, max(0, (t - debut) / (fin - debut) * 100))
    barre = "".join(f'<i class="hc" style="left:{pos(d):.1f}%;width:{pos(f) - pos(d):.1f}%"></i>'
                    for d, f in heures_creuses(debut, fin, P))
    barre += "".join(f'<i class="{c.par} {c.motif}" style="left:{pos(c.debut):.1f}%;'
                     f'width:{pos(c.fin) - pos(c.debut):.1f}%"></i>' for c in r.creneaux)
    barre += f'<i class="dep" style="left:{pos(MATIN):.1f}%"></i>'
    phrases = []
    if r.conduite == Conduite.RESERVE:
        phrases.append(f"L'application charge aussitôt jusqu'à {r.reserve_pct:.0f} % (100 km), jusque vers "
                       f"{heure(r.creneaux[0].fin)}. " + (
                           f"Elle attend le soleil ou le soir, et reprend la main à {heure(r.prise_de_main)}."
                           if r.prise_de_main else "Puis la borne fait le reste seule."))
    elif r.conduite == Conduite.TENIR:
        phrases.append("L'application charge sans pause depuis le branchement.")
    elif r.conduite == Conduite.PRENDRE_LA_MAIN:
        phrases.append(f"L'application prend la main à {heure(r.prise_de_main)}.")
    else:
        phrases.append("La borne charge seule en heures creuses. Aucun ordre.")
    if r.verdict == Verdict.IMPOSSIBLE:
        phrases.append(f"Il manquerait {r.km_manquants:.0f} km à 7 h ; départ possible à {heure(r.prete_a)}.")
    elif r.verdict == Verdict.RECHARGE_EN_ROUTE:
        phrases.append(f"Même pleine, il manque {r.km_manquants:.0f} km, marge comprise.")
    elif trajet:
        vide = ", même si elle est vide" if niveau is None else ""
        phrases.append(f"{r.cible_pct:.0f} % atteints vers {heure(r.prete_a)}{vide}.")
    reperes = [("Il faut", f"{r.cible_pct:.0f} %" if trajet else "—"),
               ("Plafond", f"{r.plafond_voulu:.0f} %"),
               ("Brancher avant", heure(r.brancher_avant - timedelta(seconds=30)) if trajet else "—"),
               ("Coût", ("≤ " if r.cout_maximal else "≈ ") + f"{r.cout:.2f} €".replace(".", ","))]
    cases = "".join(f"<div><small>{a}</small><b>{b}</b></div>" for a, b in reperes)
    return (f"<section><small>{escape(titre)}</small><h2 class={ton}>{texte}</h2>"
            f'<div class="barre">{barre}</div><div class="bornes"><span>{heure(debut)}</span>'
            f"<span>{heure(fin)}</span></div><p>{escape(' '.join(phrases))}</p>"
            f'<div class="reperes">{cases}</div></section>')


STYLE = """*{box-sizing:border-box}body{margin:0;background:#F4F6F8;color:#0F172A;font:16px/1.4 Inter,sans-serif}
main{width:430px;padding:22px 16px}h1{font-size:26px;margin:0 0 4px}main>p{color:#5B6474;margin:0 0 14px}
section{background:#fff;border-radius:18px;padding:16px;margin:12px 0}small{color:#5B6474;font-size:14px}
h2{font-size:21px;margin:2px 0 14px}.v{color:#0B5D36}.a{color:#8A5300}.r{color:#B42318}
.barre{position:relative;height:26px}.barre:before{content:"";position:absolute;top:11px;width:100%;height:4px;background:#E3E7EE}
i{position:absolute;top:8px;height:10px}.hc{top:0;height:26px;background:#E9EDF3;border-radius:5px}
.application{background:#0B5D36}.borne{background:#22B464}.borne.en_plus{background:#BFEBD2}
.dep{top:0;width:2px;height:26px;background:#0F172A;margin-left:-2px}
.bornes{display:flex;justify-content:space-between;font-size:13px;color:#5B6474;margin-top:4px}
section p{margin:10px 0 12px;font-size:15px}.reperes{display:grid;grid-template-columns:.7fr .7fr 1.1fr .9fr;gap:8px}
.reperes small{display:block;font-size:12px}.leg{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13px;color:#5B6474}
.leg i{position:static;display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-1px}"""

if __name__ == "__main__":
    legende = "".join(f'<span><i class="{c}"></i>{t}</span>' for c, t in (
        ("application", "Application"), ("borne", "Borne seule, jusqu'à la cible"),
        ("borne en_plus", "Charge en plus"), ("hc", "Heures creuses")))
    Path(sys.argv[1]).write_text(
        f'<!doctype html><html lang="fr"><meta charset="utf-8"><style>{STYLE}</style><main>'
        "<h1>Contrôle du calcul</h1><p>Départ à 7 h. Exemples calculés, pas l'écran final.</p>"
        f'<div class="leg">{legende}</div>{"".join(carte(*c) for c in CAS)}</main></html>', encoding="utf-8")
