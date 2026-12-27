"""Fabrique les pages montrant les décisions. Usage : apercu_decisions.py pannes|semaine fichier.html

Ce n'est pas l'écran de l'application : c'est un contrôle.
"""

import re
import sys
from datetime import timedelta
from html import escape
from pathlib import Path

from apercu_nuits import B, G, H, L, STYLE, euros, heure

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "simulation"))
from nuits import HAB, NORMALES, P, PANNES, h, jouer, piloter  # noqa: E402
from plan import heures_creuses  # noqa: E402
from semaine import DEBUT, jouer_semaine  # noqa: E402

CHOIX = {
    "seuil": "Seuil mini aussitôt, puis main rendue sans passer par la pause.",
    "long": "Plafond à 100 %, seuil mini, puis reprise de la main à 21 h 15.",
    "reprise_perdue": "Sans pause, il n'y a plus de reprise à perdre.",
    "sans_programmation": "Rien à 23 h 10 : l'application prend la main à 23 h 11.",
    "pause": "« Ce n'est pas moi, je la relance à 23 h. » Et c'est fait. Sans trajet le lendemain, elle respecterait la pause.",
    "ordre_perdu": "Essais à 19 h, 19 h 03, 19 h 08, puis toutes les 10 min. La charge part à 22 h 08 : trop tard pour 85 %.",
    "plafond": "Plafond remis à 85 % dès le branchement.",
    "off": "Mode éco remis : plus d'heures pleines pour rien.",
    "muette": "Prise de main, puis essais toute la nuit, sans effet. Elle demande ton aide dès 23 h 17.",
    "refus": "Aucun ordre n'y peut rien. Elle te dit de regarder la voiture à 23 h 12.",
    "erreur": "Aucun ordre ne passe. Elle te dit de regarder la borne à 2 h 02.",
}


def insecables(texte):
    return re.sub(r"(?<=\d) (?=h\b|%|min\b)|(?<=\bh) (?=\d)", "\u00a0", texte)


def carte(n):
    avant, apres = jouer(n), piloter(n)
    x = lambda t: G + (t - n.debut) / (n.fin - n.debut) * (L - G - 8)
    y = lambda v: 6 + (100 - v) / 100 * (H - B - 6)
    s = [f'<svg viewBox="0 0 {L} {H}" role="img" aria-label="Niveau de batterie avec et sans décisions">']
    s += [f'<rect x="{x(d):.1f}" y="6" width="{x(f) - x(d):.1f}" height="{H - B - 6}" fill="#E9EDF3"/>'
          for d, f in heures_creuses(n.debut, n.fin, P)]
    for v in (0, 50, 100):
        s.append(f'<line x1="{G}" x2="{L - 8}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#DDE2EA"/>'
                 f'<text x="{G - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    trace = lambda r: " ".join(f"{x(q.t):.1f},{y(q.reel):.1f}" for q in r.points)
    normale = n in NORMALES
    s.append(f'<polyline points="{trace(apres)}" fill="none" stroke="#22B464" stroke-width="3" stroke-linejoin="round"/>')
    if not normale:
        s.append(f'<polyline points="{trace(avant)}" fill="none" stroke="#5B6474" stroke-width="1.5" stroke-dasharray="5 4"/>')
    for t, _, _, _ in apres.maison.ordres:
        s.append(f'<path d="M{x(t):.1f} {H - B:.1f} l-4 7 h8 z" fill="#0F172A"/>')
    s.append(f'<circle cx="{x(n.fin):.1f}" cy="{y(apres.final):.1f}" r="5" fill="#22B464" stroke="#fff" stroke-width="2"/>')
    s.append(f'<text x="{G}" y="{H - 1}">{heure(n.debut)}</text><text x="{L - 8}" y="{H - 1}" text-anchor="end">{heure(n.fin)}</text></svg>')
    besoin = 100 if n.cle == "long" else P.plafond_normal_pct
    ok = apres.final >= besoin - 1
    nb = len(apres.maison.ordres)
    cases = [("Sans décision", f"{avant.final:.0f} %") if not normale else ("Annoncé", f"{apres.plan.prevu_pct:.0f} %"),
             ("Avec", f"{apres.final:.0f} %"), ("Ordres", str(nb)), ("Coût", euros(apres.maison.cout))]
    return (f"<section><small>{escape(n.titre)}</small><h2 class={'v' if ok else 'r'}>{apres.final:.0f} % à 7 h"
            f"{'' if ok else f', au lieu de {besoin:.0f} %'}</h2>{''.join(s)}<p>{escape(insecables(CHOIX[n.cle]))}</p>"
            f'<div class="reperes">{"".join(f"<div><small>{a}</small><b>{b}</b></div>" for a, b in cases)}</div></section>')


JOURS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")


def semaine():
    s = jouer_semaine()
    lignes = []
    departs = {d.t.date(): d for d in s.departs}
    for j in s.agenda.planning(h(14, 0).date(), 8, HAB, P.conso_depart):
        nom = {"habituel": "Trajet habituel"}.get(j.type, j.nom or "Pas de trajet")
        detail = f"{j.km:.0f} km · départ {heure(h(1, j.depart.hour, j.depart.minute))}" if j.depart else (
            "Absent, ni charge ni rappel" if j.absent else "Retour" if j.retour else "")
        if j.brancher_avant:
            detail += f"<br>Brancher la veille avant {heure(j.brancher_avant - timedelta(seconds=30))}"
        if j.recharge_en_route:
            detail += "<br>Recharge en route à prévoir"
        d = departs.get(j.jour)
        lignes.append(f'<div class="j"><span>{JOURS[j.jour.weekday()]}<b>{j.jour.day}</b></span><span><b>{escape(nom)}</b>'
                      f'<small>{detail}</small></span><span class="p {j.couleur}">{f"{j.charge_pct:.0f} %" if j.charge_pct else "–"}</span>'
                      f'<span class="n">{f"{int(d.niveau + .05)} %" if d else ""}</span></div>')
    large = 366
    fin = s.points[-1][0]
    x = lambda t: G + (t - DEBUT) / (fin - DEBUT) * (large - G - 6)
    y = lambda v: 6 + (100 - v) / 100 * 110
    c = [f'<svg viewBox="0 0 {large} 136" role="img" aria-label="Niveau de batterie pendant la semaine">']
    for v in (0, 50, 100):
        c.append(f'<line x1="{G}" x2="{large - 6}" y1="{y(v)}" y2="{y(v)}" stroke="#DDE2EA"/><text x="{G - 6}" y="{y(v) + 4}" text-anchor="end">{v}</text>')
    c.append(f'<polyline points="{" ".join(f"{x(t):.1f},{y(v):.1f}" for t, v, _, _ in s.points)}" fill="none" stroke="#22B464" stroke-width="2" stroke-linejoin="round"/>')
    for i in range(14, 21):
        c.append(f'<text x="{x(h(i, 12)):.1f}" y="132" text-anchor="middle">{JOURS[i - 14]}</text>')
    c.append("</svg>")
    rappel = "".join(f"<p><b>Jeudi {heure(t)}, voiture oubliée.</b> Notification : «\u00a0{escape(titre)}. {escape(texte)}\u00a0»</p>" for t, titre, texte in s.rappels)
    ordres = [o for o in s.maison.ordres if o[1] == "plafond"]
    return (f'<section><div class="j tete"><span></span><span></span><span>Plafond</span><span class="n">Au départ</span></div>{"".join(lignes)}</section>'
            f'<section><small>Batterie, en %</small>{"".join(c)}<p>Rentrée à 19 h chaque soir. Lyon : absent du vendredi au dimanche.</p></section>'
            f"<section>{rappel}<p>{len(s.maison.ordres)} ordres en huit jours, tous confirmés, dont {len(ordres)} pour le plafond de la voiture : 100 % la veille de mercredi et de vendredi, 85 % sinon. Mercredi, il fallait 90 % : tenu.</p></section>")


PLUS = """.j{display:grid;grid-template-columns:38px 1fr 58px 58px;gap:8px;align-items:center;padding:9px 0;border-top:1px solid #E3E7EE;font-size:15px}
.j:first-child{border:0}.j small{display:block;font-size:13px}.j>span:first-child{font-size:12px;color:#5B6474}.j>span:first-child b{display:block;font-size:17px;color:#0F172A}
.p{border-radius:9px;text-align:center;padding:4px 0;font-weight:600;background:#EEF1F5}.vert{background:#0B6B3C;color:#fff}.orange{background:#B4540A;color:#fff}
.n{text-align:right;font-weight:600}.tete{font-size:12px;color:#5B6474;padding:0 0 6px}.tete span{text-align:center;font-weight:400}.reperes{grid-template-columns:1.2fr .7fr .7fr .8fr}"""

if __name__ == "__main__":
    if sys.argv[1] == "semaine":
        titre, sous, legende, corps = "Une semaine planifiée", "Trajets saisis le dimanche, puis plus rien à toucher. Simulation.", "", semaine()
    else:
        titre, sous = "Les décisions", "Les mêmes nuits qu'à l'étape 3, avec l'application aux commandes. Simulation."
        legende = ('<span><i style="border-top:3px solid #22B464"></i>Avec décisions</span>'
                   '<span><i style="border-top:2px dashed #5B6474"></i>Sans</span><span>▲ Ordre envoyé</span>'
                   '<span><i style="height:12px;background:#E3E8F0;vertical-align:-1px"></i>Heures creuses</span>')
        toutes = {n.cle: n for n in NORMALES + PANNES}
        corps = "".join(carte(toutes[c]) for c in CHOIX)
    Path(sys.argv[2]).write_text(
        f'<!doctype html><html lang="fr"><meta charset="utf-8"><style>{STYLE}{PLUS}</style><main><h1>{titre}</h1>'
        f'<p>{sous}</p><div class="leg">{legende}</div>{corps}</main></html>', encoding="utf-8")
