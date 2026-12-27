"""Fabrique les pages montrant les nuits simulées. Usage : apercu_nuits.py normales|pannes|pannes2 fichier.html

Ce n'est pas l'écran de l'application : c'est un contrôle.
"""

import sys
from datetime import timedelta
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "simulation"))
from nuits import NORMALES, P, PANNES, jouer  # noqa: E402
from plan import Verdict, heures_creuses  # noqa: E402

L, H, G, B = 366, 104, 30, 20  # largeur, hauteur, marges gauche et basse
RAISONS = {Verdict.IMPOSSIBLE: "départ impossible à tenir", Verdict.NON_BRANCHEE: "voiture débranchée",
           Verdict.PLAFOND: "plafond trop bas"}


def heure(t):
    t = (t + timedelta(seconds=30)).astimezone(P.tz)
    return f"{t.hour}\u00a0h\u00a0{t.minute:02d}" if t.minute else f"{t.hour}\u00a0h"


def euros(v):
    return f"{v:.2f} €".replace(".", ",")


def graphique(r):
    n = r.nuit
    x = lambda t: G + (t - n.debut) / (n.fin - n.debut) * (L - G - 8)
    y = lambda v: 6 + (100 - v) / 100 * (H - B - 6)
    s = [f'<svg viewBox="0 0 {L} {H}" role="img" aria-label="Niveau de batterie, de {heure(n.debut)} à {heure(n.fin)}">']
    for d, f in heures_creuses(n.debut, n.fin, P):
        s.append(f'<rect x="{x(d):.1f}" y="6" width="{x(f) - x(d):.1f}" height="{H - B - 6}" fill="#E9EDF3"/>')
    for v in (0, 50, 100):
        s.append(f'<line x1="{G}" x2="{L - 8}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#DDE2EA"/>'
                 f'<text x="{G - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    for _, d, f in n.pannes:
        d, f = max(d, n.debut), min(f, n.fin)
        s.append(f'<rect x="{x(d):.1f}" y="6" width="{max(2, x(f) - x(d)):.1f}" height="4" fill="#B42318"/>')
    prevu = [(n.debut, r.plan.niveau)]
    for c in r.plan.creneaux:
        prevu += [(c.debut, min(c.niveau_debut, r.plan.prevu_pct)), (c.fin, min(c.niveau_fin, r.plan.prevu_pct))]
    prevu.append((n.fin, r.plan.prevu_pct))
    trace = lambda pts: " ".join(f"{x(t):.1f},{y(v):.1f}" for t, v in pts if t <= n.fin)
    s.append(f'<polyline points="{trace((q.t, q.reel) for q in r.points)}" fill="none" stroke="#22B464" '
             'stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>')
    s.append(f'<polyline points="{trace(prevu)}" fill="none" stroke="#0F172A" stroke-width="1.5" stroke-dasharray="5 4"/>')
    s.append(f'<circle cx="{x(n.fin):.1f}" cy="{y(r.final):.1f}" r="5" fill="#22B464" stroke="#fff" stroke-width="2"/>')
    s.append(f'<text x="{G}" y="{H - 4}">{heure(n.debut)}</text>')
    if n.fin - n.debut < timedelta(hours=13):
        minuit = n.fin.replace(hour=0)
        s.append(f'<text x="{x(minuit):.1f}" y="{H - 4}" text-anchor="middle">0 h</text>')
    s.append(f'<text x="{L - 8}" y="{H - 4}" text-anchor="end">{heure(n.fin)}</text></svg>')
    return "".join(s)


def carte(n):
    r = jouer(n)
    besoin = P.plafond_normal_pct if n.trajet and n.trajet.habituel else r.plan.prevu_pct
    ok = r.final >= besoin - 1
    titre = f"{r.final:.0f} % à 7 h" + ("" if ok else f", au lieu de {besoin:.0f} %")
    vu = r.vu_a() if n in PANNES else None
    phrases = [n.phrase] if n.phrase else []
    if vu:
        raison = vu.vue.motif or RAISONS[vu.plan.verdict]
        phrases.append(f"Vu à {heure(vu.t)} : {raison}.")
    cases = [("Annoncé", f"{r.plan.prevu_pct:.0f} %"), ("Obtenu", f"{r.final:.0f} %"),
             ("Coût annoncé", ("≤ " if r.plan.cout_maximal else "≈ ") + euros(r.plan.cout)),
             ("Coût simulé", euros(r.maison.cout))]
    reperes = "".join(f"<div><small>{a}</small><b>{b}</b></div>" for a, b in cases)
    return (f"<section><small>{escape(n.titre)}</small><h2 class={'v' if ok else 'r'}>{titre}</h2>{graphique(r)}"
            f"<p>{escape(' '.join(phrases))}</p>" f'<div class="reperes">{reperes}</div></section>')


STYLE = """*{box-sizing:border-box}body{margin:0;background:#F4F6F8;color:#0F172A;font:16px/1.4 Inter,sans-serif}
main{width:430px;padding:22px 16px}h1{font-size:26px;margin:0 0 4px}main>p{color:#5B6474;margin:0 0 14px}
section{background:#fff;border-radius:18px;padding:16px;margin:12px 0}small{color:#5B6474;font-size:14px}
h2{font-size:21px;margin:2px 0 10px}.v{color:#0B5D36}.r{color:#B42318}svg{display:block;width:100%}
svg text{font:12px Inter,sans-serif;fill:#5B6474}section p{margin:8px 0 12px;font-size:15px}
.reperes{display:grid;grid-template-columns:.8fr .8fr 1.1fr 1fr;gap:8px}.reperes small{display:block;font-size:12px}
.leg{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13px;color:#5B6474}
.leg i{display:inline-block;width:16px;margin-right:5px;vertical-align:3px}"""

if __name__ == "__main__":
    pannes = sys.argv[1] != "normales"
    choix = {"normales": NORMALES, "pannes": PANNES[:8], "pannes2": PANNES[8:]}[sys.argv[1]]
    titre, sous_titre = ("Les pannes, suite" if sys.argv[1] == "pannes2" else "Les pannes", "Personne ne réagit ici : on voit ce qui est en jeu. L'application réagira à l'étape 4."
                         ) if pannes else ("Les nuits normales", "Borne et voiture simulées. Ce n'est pas l'écran final.")
    legende = ('<span><i style="border-top:3px solid #22B464"></i>Batterie simulée, en %</span>'
               '<span><i style="border-top:2px dashed #0F172A"></i>Annoncé au branchement</span>'
               '<span><i style="height:12px;background:#E3E8F0;vertical-align:-1px"></i>Heures creuses</span>')
    if pannes:
        legende += '<span><i style="border-top:4px solid #B42318"></i>Durée de la panne</span>'
    Path(sys.argv[2]).write_text(
        f'<!doctype html><html lang="fr"><meta charset="utf-8"><style>{STYLE}</style><main><h1>{titre}</h1>'
        f'<p>{sous_titre}</p><div class="leg">{legende}</div>'
        f'{"".join(carte(n) for n in choix)}</main></html>', encoding="utf-8")
