"use strict";
// Dessine ce que l'application a calculé. Aucun calcul de charge ici.
const $ = (s) => document.querySelector(s);
const esc = (x) => String(x ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
// Une valeur et son unité restent sur la même ligne.
const t = (x) => esc(x).replace(/(\d) (?=(h|km|kWh|min)\b|%|€)/g, "$1\u00a0").replace(/(\d\u00a0h) (?=\d\d\b)/g, "$1\u00a0")
  .replace(/(^| )([≈≤àÀ]) (?=[≈\d])/g, "$1$2\u00a0").replace(/ ([:?])/g, "\u00a0$1");
const phrase = ([gras, suite]) => `${gras ? `<b>${t(gras)}</b> ` : ""}${t(suite)}`;
const RAFRAICHIR = 15000;
const MAX_KM = 1000;
const SAISIES = ["edition", "niveau", "habituel", "pilotage"];  // ne pas redessiner pendant une saisie

let vue = "charge", accueil = null, semaine = null, debut = "", nuit = "", edition = null, habituel = null, numero = 0;

// Sombre par défaut ; le choix est gardé sur ce téléphone.
const THEME = "recharge-vl-theme";
function theme(choix) {
  document.documentElement.dataset.theme = choix;
  try { localStorage.setItem(THEME, choix); } catch { /* stockage refusé : le choix vaut pour cette visite */ }
}
const estClair = () => document.documentElement.dataset.theme === "clair";
try { if (localStorage.getItem(THEME) === "clair") theme("clair"); } catch { /* reste sombre */ }

async function appeler(chemin, corps) {
  const options = corps === undefined ? {} : {
    method: "POST", body: JSON.stringify(corps), headers: {"Content-Type": "application/json", "X-Recharge": "1"},
  };
  let reponse;
  try {
    reponse = await fetch(`api/${chemin}`, {cache: "no-store", ...options});
  } catch {
    throw new Error("L'application ne répond pas. Réessayez.");
  }
  const lu = await reponse.json().catch(() => ({}));
  if (!reponse.ok) throw new Error(lu.erreur || "L'application ne répond pas. Réessayez.");
  return lu;
}

// --- Écran Charge ---------------------------------------------------------------
const SIGNES = {
  vert: ["Tout va bien", '<path d="M14 25l7 7 14-15"/>'],
  orange: ["Attention", '<path d="M24 13v14M24 34v.5"/>'],
  rouge: ["Problème", '<path d="M16 16l16 16M32 16L16 32"/>'],
};

function bandeau(b, pilotage) {
  const [mot, trait] = SIGNES[b.couleur];
  return `<header class="bandeau ${b.couleur}"><p${pilotage === "observation" ? ' class="observation"' : ""}><b>${t(b.gras)}</b>${b.suite ? ` · ${t(b.suite)}` : ""}</p>
    <div><h1>${t(b.titre)}</h1><p>${t(b.sous)}</p></div>
    <svg viewBox="0 0 48 48" role="img" aria-label="${mot}" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><circle cx="24" cy="24" r="21.5" stroke-width="3"/>${trait}</svg></header>`;
}

function anneau(a) {
  const tour = 2 * Math.PI * 58;
  const arc = ([pct, ton]) => `<circle cx="68" cy="68" r="58" stroke="var(--${ton})" stroke-dasharray="${pct / 100 * tour} ${tour}"/>`;
  const lignes = a.lignes.map(([ton, nom, valeur]) => `<div><dt><i style="background:var(--${ton})"></i>${t(nom)}</dt><dd>${t(valeur)}</dd></div>`);
  const nombre = a.niveau === "?" ? "?" : `${esc(a.niveau)}<small>%</small>`;
  return `<section class="carte"><div class="anneau"><div>
    <svg viewBox="0 0 136 136" aria-hidden="true"><g fill="none" stroke-width="14" transform="rotate(-90 68 68)"><circle cx="68" cy="68" r="58" stroke="var(--trait)"/>${a.arcs.map(arc).join("")}</g></svg>
    <div class="milieu"><b${a.niveau.length > 2 ? ' class="long"' : ""}>${nombre}</b>${t(a.km)}</div></div>
    <dl>${lignes.join("")}</dl></div><p class="vu">${t(a.note)}</p></section>`;
}

function frise(f) {
  if (!f) return "";
  const zone = (classe, [a, b], style = "") => `<i class="${classe}" style="left:${a}%;width:${b - a}%${style}"></i>`;
  const repere = (r) => `<span class="${r.classe} ${r.x < 8 ? "debut" : r.x > 92 ? "bout" : ""}" style="left:${r.x}%">${t(r.texte)}</span>`;
  return `<section class="carte"><div class="entete"><h2>${t(f.titre)}</h2><span>${t(f.cout)}</span></div>
    <div class="frise" aria-hidden="true">${f.creuses.map((z) => zone("creuses", z)).join("")}<i class="fil${f.pointille ? " pointille" : ""}"></i>
    ${f.soleil.map((z) => zone("soleil", z)).join("")}${f.barres.map(([a, b, ton]) => zone("barre", [a, b], `;background:var(--${ton})`)).join("")}
    ${f.limite === null ? "" : `<i class="limite" style="left:${f.limite}%"></i>`}<i class="fin"></i><i class="ici"></i></div>
    <div class="reperes">${f.reperes.map(repere).join("")}</div>
    ${f.soleil.length ? '<p class="legende"><i></i>Soleil possible, non compté</p>' : ""}${f.phrases.map((p) => `<p>${phrase(p)}</p>`).join("")}</section>`;
}

function trajet(c) {
  if (c.etat === "a_confirmer") {
    return `<section class="carte"><div class="entete"><h2>${t(c.question)}</h2></div><div class="valeur">${t(c.titre)}</div>
      <button class="principal" data-action="oui">C'est bon</button>
      <div class="deux"><button class="second" data-vue="demain">Autre trajet</button><button class="second" data-action="aucun">Pas de trajet</button></div></section>`;
  }
  return `<section class="carte">${c.nom ? `<div class="entete"><h2>${t(c.nom)}</h2></div>` : ""}<div class="entete"><div class="valeur">${t(c.titre)}</div><span class="marque">${t(c.marque)}</span></div>
    <button class="second" data-vue="${c.etat === "voyage" ? "trajets" : "demain"}">${c.etat === "aucun" ? "Ajouter un trajet" : "Modifier"}</button></section>`;
}

const EnObservation = () => `<section class="carte"><h2>En observation</h2><p>Je regarde et je calcule. Aucun ordre ne part vers la borne ni la voiture.</p>
  <button class="principal" data-vue="pilotage">Activer le pilotage</button></section>`;

const ARegler = () => `<section class="carte"><h2>Votre trajet habituel</h2><p>Pas encore réglé : aucun trajet n'est supposé d'avance.</p>
  <button class="principal" data-vue="habituel">Le régler</button></section>`;

function prevenir(liste) {
  const bouton = (cle, nom, choisi) => `<button data-telephone="${esc(cle)}" aria-pressed="${choisi}">${esc(nom)}</button>`;
  return `<section class="carte"><h2>Quel téléphone prévenir ?</h2><p>Voiture non branchée à l'arrivée, ou charge à vérifier, même la nuit.</p>
    <div class="choix telephones">${liste.map((x) => bouton(x.cle, x.nom, x.choisi)).join("")}${bouton("", "Aucun", vue === "diagnostic" && !liste.some((x) => x.choisi))}</div>
    ${liste.some((x) => x.choisi) ? '<button class="second" data-action="essai">Envoyer un essai</button>' : ""}</section>`;
}

function dessinerCharge() {
  const e = accueil;
  if (!e || e.attente) return `<p class="note haut">${t(e?.attente || "Lecture de la borne et de la voiture…")}</p>`;
  return bandeau(e.bandeau, e.pilotage)
    + `<div class="paves">${e.paves.map((p) => `<div class="pave ${p.couleur}">${t(p.libelle)}<b>${t(p.valeur)}</b></div>`).join("")}</div>`
    + (e.relancer ? '<button class="principal" data-action="relancer">Relancer la charge maintenant</button>' : "")
    + (e.niveau_inconnu ? '<button class="principal" data-vue="niveau">Saisir le niveau</button>' : "")
    + (e.habituel_a_regler ? ARegler() : "") + anneau(e.anneau) + frise(e.frise) + trajet(e.trajet) + (e.telephones.length ? prevenir(e.telephones) : "") + (e.pilotage === "observation" ? EnObservation() : "")
    + `<div class="liens">${e.niveau_inconnu ? "" : '<button data-vue="niveau">Saisir le niveau</button>'}${e.pilotage === "observation" ? "" : '<button data-vue="pilotage">Pilotage</button>'}<button data-vue="diagnostic">Diagnostic</button><a href="${esc(e.secours)}" target="_top">Commandes manuelles</a><button data-action="theme">${estClair() ? "Mode sombre" : "Mode clair"}</button></div>
      <p class="note jour-lu">À ${t(`jour à ${e.a_jour}`)}</p>`;
}

// --- Écran Trajets ----------------------------------------------------------------
function dessinerTrajets() {
  const s = semaine;
  if (!s) return '<p class="note haut">Lecture des trajets…</p>';
  const ligne = (j, i) => `<button class="jour" data-jour="${i}"><span class="date">${esc(j.abrege)}<b>${j.numero}</b></span>
    <span><strong>${t(j.nom)}</strong>${j.details.map((d) => `<small>${t(d)}</small>`).join("")}</span><span class="charge ${j.couleur}">${t(j.charge)}</span></button>`;
  return `<div class="semaine"><button data-semaine="${s.precedente}" aria-label="Semaine précédente"${s.precedente ? "" : " disabled"}>‹</button><h1>${t(s.titre)}</h1><button data-semaine="${s.suivante}" aria-label="Semaine suivante">›</button></div>
    <section class="carte jours">${s.jours.map(ligne).join("")}</section>
    <button class="principal" data-action="ajouter">Ajouter un trajet</button>
    ${s.a_confirmer ? '<button class="second" data-action="semaine">Tout est bon pour cette semaine</button>' : '<p class="note" style="text-align:center"><b class="marque">Semaine confirmée</b> : plus de question le soir.</p>'}
    <div class="liens"><button data-vue="habituel">Mon trajet habituel</button></div>
    <p class="note">Touchez un jour pour le changer. À droite, la charge prévue la nuit d'avant : verte si la nuit suffit, orange s'il y a quelque chose à prévoir.</p>`;
}

// --- Régler un trajet ----------------------------------------------------------------
const enHeures = (d) => { const [h, m] = d.split(":"); return +h + m / 60; };
const enTexte = (x) => `${String(Math.floor(x)).padStart(2, "0")}:${String(Math.round(x % 1 * 60)).padStart(2, "0")}`;
const direHeure = (d) => { const [h, m] = d.split(":"); return `${+h} h${m === "00" ? "" : ` ${m}`}`; };
const lendemain = (jour) => { const d = new Date(`${jour}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().slice(0, 10); };

function dessinerEdition() {
  const e = edition, bouton = (type, nom) => `<button data-type="${type}" aria-pressed="${e.type === type}">${nom}</button>`;
  const reglages = `<label>${e.retour ? "Kilomètres de l'aller" : "Kilomètres, aller et retour"}<output id="km-lu"></output><input type="range" id="km" min="10" max="${MAX_KM}" step="10" value="${e.km}"></label>
    <label>Heure de départ<output id="depart-lu"></output><input type="range" id="depart" min="4" max="22" step=".25" value="${enHeures(e.depart)}"></label>`;
  const verdict = '<section class="carte" aria-live="polite"><span id="verdict" class="pastille"></span><p id="detail"></p></section>';
  const fin = `<p id="refus" class="erreur note" role="alert" hidden></p><button class="principal" data-action="enregistrer">${e.court ? "Valider" : "Enregistrer"}</button><button class="second" data-retour>Retour</button>`;
  const o = e.estimation;
  const destination = `<label>Destination ou nom, si vous voulez<input id="nom" maxlength="40" value="${esc(e.nom)}" placeholder="Lyon" autocomplete="off"></label>
    <div><button class="second" data-action="distance">Estimer les kilomètres</button>
    <p id="lieu" class="note" aria-live="polite">${o ? `${t(o.lieu)} : ≈ ${t(`${e.retour ? o.aller : o.aller_retour} km`)}${e.retour ? "" : " aller et retour"}. À corriger si besoin. ` : t("Envoie la destination, et la position de la maison à 1 km près. ")}<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap</a> · <a href="https://www.openstreetmap.org/fixthemap" target="_blank" rel="noopener">corriger la carte</a></p></div>`;
  if (e.court) {
    return `<div class="haut"><h1>${t(e.titre)}</h1><p class="note">À peu près suffit : j'ajoute 30 km de marge.</p></div>
      <section class="carte champs">${destination}${reglages}</section>${verdict}${fin}<div class="liens"><button data-action="aucun">Pas de trajet ce jour-là</button></div>`;
  }
  const autre = e.type !== "autre" ? "" : `${destination}
    <div class="choix"><button data-reste="" aria-pressed="${!e.retour}">Retour le jour même</button><button data-reste="1" aria-pressed="${!!e.retour}">Je reste sur place</button></div>
    ${e.retour ? `<label>Jour du retour à la maison<input type="date" id="retour" min="${lendemain(e.jour)}" value="${e.retour}"></label>` : ""}${reglages}`;
  return `<div class="haut"><h1>${t(e.titre)}</h1></div>
    <div class="choix">${semaine.habituel_regle ? bouton("habituel", "Habituel") : ""}${bouton("autre", "Autre trajet")}${bouton("aucun", "Pas de trajet")}</div>
    <section class="carte champs"><label>Jour du départ<input type="date" id="jour" min="${semaine.aujourdhui}" value="${e.jour}"></label>${autre}</section>${verdict}${fin}`;
}

function lireEdition() {
  for (const cle of ["jour", "nom", "retour"]) if ($(`#${cle}`)) edition[cle] = $(`#${cle}`).value;
  if ($("#km")) { edition.km = +$("#km").value; edition.depart = enTexte(+$("#depart").value); }
  if (edition.retour && edition.jour && edition.retour <= edition.jour) {
    edition.retour = lendemain(edition.jour);
    if ($("#retour")) $("#retour").value = edition.retour;
  }
  if (edition.court) edition.type = !accueil.habituel_a_regler && !edition.nom.trim() && edition.km === edition.habituel.km && edition.depart === edition.habituel.depart ? "habituel" : "autre";
  if ($("#km")) { $("#km-lu").innerHTML = t(`${edition.km} km`); $("#depart-lu").innerHTML = t(direHeure(edition.depart)); }
}

// Aller seul si l'on reste sur place, aller et retour sinon.
function appliquerEstimation() {
  const o = edition.estimation;
  if (o) edition.km = Math.min(MAX_KM, edition.retour ? o.aller : o.aller_retour);
}

function demande() {
  const {jour, ancien, type, km, depart, nom, retour} = edition;
  return {jour, ancien, type, km, depart, nom, retour};
}

let attente;
function apercevoir() {
  clearTimeout(attente);
  attente = setTimeout(async () => {
    const mien = ++numero;
    let lu;
    try { lu = await appeler("apercu", demande()); } catch (x) { lu = {couleur: "orange", titre: "À corriger", texte: `${x.message}.`}; }
    if (mien !== numero || !$("#verdict")) return;
    $("#verdict").className = `pastille ${lu.couleur}`;
    $("#verdict").innerHTML = t(lu.titre);
    $("#detail").innerHTML = t(lu.texte);
  }, 120);
}

function editer(valeurs) {
  edition = {type: "autre", km: 200, depart: "07:00", nom: "", retour: "", ancien: "", retourA: vue, ...valeurs};
  montrer("edition");
}

const JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."];
function dessinerHabituel() {
  const h = habituel;
  const heure = (cle, nom) => `<label>${nom}<input type="time" id="${cle}" step="900" value="${h.regle ? h[cle] : ""}"></label>`;
  return `<div class="haut"><h1>Mon trajet habituel</h1><p class="note">Prévu d'avance les jours choisis. Il reste modifiable jour par jour.</p></div>
    <section class="carte champs"><label>Kilomètres, aller et retour<input id="hkm" inputmode="numeric" value="${h.regle ? h.km : ""}" autocomplete="off"></label>
    <label>Batterie utilisée pour ce trajet, en %<input id="hpct" inputmode="numeric" value="${h.regle ? h.batterie : ""}" autocomplete="off"></label>
    ${heure("depart", "Heure de départ")}
    <div class="choix semaine-jours" role="group" aria-label="Jours">${JOURS.map((j, i) => `<button data-hjour="${i}" aria-pressed="${h.jours.includes(i)}">${j}</button>`).join("")}</div>
    ${heure("branchement", "Branchée d'habitude au plus tard à")}</section>
    <p id="refus" class="erreur note" role="alert" hidden></p><button class="principal" data-action="habituel">Enregistrer</button><button class="second" data-retour>Retour</button>`;
}

// --- Niveau et diagnostic ---------------------------------------------------------------
const dessinerNiveau = () => `<div class="haut"><h1>Niveau de la voiture</h1><p class="note">À saisir si la voiture ne répond plus. Tant que le niveau est inconnu, je compte comme si elle était vide.</p></div>
  <section class="carte champs"><label>Pourcentage affiché au tableau de bord<input id="niveau" inputmode="numeric" placeholder="45" autocomplete="off"></label>
  <p id="refus" class="erreur" role="alert" hidden></p><button class="principal" data-action="niveau">Valider</button></section><button class="second" data-retour>Retour</button>`;

function dessinerPilotage(p) {
  const liste = (titre, lignes) => `<section class="carte"><h2>${titre}</h2><ul>${lignes.map((x) => `<li>${t(x)}</li>`).join("")}</ul></section>`;
  const retour = '<p id="refus" class="erreur note" role="alert" hidden></p>';
  if (p.actif) {
    return `<div class="haut"><h1>Pilotage actif</h1><p class="note">J'envoie des ordres à la borne et à la voiture quand la borne seule ne suffit pas.</p></div>
      ${liste("Si vous l'arrêtez", ["Plus aucun ordre ne part, tout de suite.", "La borne garde son dernier réglage et charge selon sa programmation.", "Une charge en cours n'est pas coupée."])}
      ${retour}<button class="principal" data-action="arreter">Arrêter le pilotage</button><button class="second" data-retour>Retour</button>`;
  }
  const aussitot = p.aussitot.length ? p.aussitot : [p.branchee ? "Aucun ordre pour l'instant." : "Aucun ordre pour l'instant : la voiture n'est pas branchée."];
  return `<div class="haut"><h1>Activer le pilotage ?</h1><p class="note">La borne continue de charger seule en heures creuses. Je n'interviens que si cela ne suffit pas.</p></div>
    ${p.bloque ? `<section class="carte"><p class="erreur">${t(p.bloque)}.</p></section>` : liste("Dès l'activation", aussitot)}
    ${p.a_savoir.length ? liste("À savoir", p.a_savoir) : ""}
    ${liste("Je peux", ["Lancer ou relancer la charge.", "Remettre le mode éco et la programmation.", "Régler le plafond de la voiture à 85 ou 100 %."])}
    ${liste("Jamais", ["Changer le courant maximal de la borne.", "Toucher à son verrou.", "Mettre la charge en pause."])}
    ${retour}<button class="principal" data-action="activer"${p.bloque ? " disabled" : ""}>Activer le pilotage</button><button class="second" data-retour>Pas maintenant</button>`;
}

function dessinerDiagnostic(d) {
  const bloc = ([titre, lignes]) => `<section class="carte"><h2>${t(titre)}</h2>${lignes.map(([a, b]) => `<div class="ligne"><span>${t(a)}</span><b>${t(b)}</b></div>`).join("")}</section>`;
  return `<div class="haut"><h1>Diagnostic</h1><p class="note">Lecture seule.</p>${d.erreur ? `<p class="erreur">${t(d.erreur)}</p>` : ""}</div>${d.blocs.map(bloc).join("")}
    ${d.telephones.length ? prevenir(d.telephones) : ""}<section class="carte"><h2>Journal</h2><div class="nuits" role="group" aria-label="Nuit">${d.nuits.map((n) => `<button data-nuit="${n.jour}" aria-pressed="${n.jour === d.nuit}">${esc(n.texte)}</button>`).join("")}</div>
    ${d.journal.map(([h, x]) => `<div class="trace"><time>${t(h)}</time><span>${t(x)}</span></div>`).join("") || "<p>Rien cette nuit-là.</p>"}</section>
    <button class="second" data-retour>Retour</button>`;
}

// --- Passer d'un écran à l'autre -----------------------------------------------------------
async function charger() {
  if (vue === "habituel" && !habituel) habituel = await appeler("habituel");
  if (vue === "charge") accueil = await appeler("accueil");
  if (vue === "trajets") {
    const lu = await appeler(`semaine?debut=${debut}`);
    if (lu.attente) throw new Error(lu.attente);
    semaine = lu;
  }
}

async function montrer(nouvelle) {
  vue = nouvelle;
  const trajets = ["trajets", "habituel"].includes(vue) || vue === "edition" && !edition.court;
  document.querySelectorAll("#onglets button").forEach((b) => {
    b.toggleAttribute("aria-current", (b.dataset.vue === "trajets") === trajets);
  });
  scrollTo(0, 0);
  await rafraichir(true);
}

let dessine = "";
async function rafraichir(force) {
  const mienne = vue;
  let html;
  try {
    let diagnostic, pilotage;
    if (vue === "pilotage") {
      pilotage = await appeler("pilotage");
      if (pilotage.attente) throw new Error(pilotage.attente);
    }
    if (vue === "diagnostic") {
      diagnostic = await appeler(`diagnostic?nuit=${nuit}`);
      if (diagnostic.attente) throw new Error(diagnostic.attente);
    }
    else await charger();
    if (mienne !== vue) return;
    couper("");
    html = {charge: dessinerCharge, trajets: dessinerTrajets, edition: dessinerEdition, niveau: dessinerNiveau, habituel: dessinerHabituel,
      pilotage: () => dessinerPilotage(pilotage), diagnostic: () => dessinerDiagnostic(diagnostic)}[vue]();
  } catch (x) {
    // Ne jamais laisser croire qu'un ancien écran est à jour.
    couper(accueil?.a_jour ? `L'application ne répond plus. Affichage de ${accueil.a_jour}.` : x.message);
    return;
  }
  if (!force && html === dessine) return;
  dessine = html;
  $("#page").innerHTML = html;
  if (vue === "edition") { lireEdition(); apercevoir(); }
}

function couper(message) {
  $("#coupe").hidden = !message;
  $("#coupe").innerHTML = t(message);
}

function refuser(x) {
  const message = x.message.replace(/^./, (c) => c.toUpperCase()).replace(/\.?$/, ".");
  if ($("#refus")) { $("#refus").hidden = false; $("#refus").innerHTML = t(message); } else couper(message);
}

const ACTIONS = {
  async habituel() {
    await appeler("habituel", {km: $("#hkm").value, batterie: $("#hpct").value, depart: $("#depart").value,
      branchement: $("#branchement").value, jours: habituel.jours});
    await montrer("charge");
  },
  async essai() { await appeler("essai", {}); await rafraichir(true); },
  async activer() { await appeler("piloter", {actif: true}); await montrer("charge"); },
  async arreter() { await appeler("piloter", {actif: false}); await montrer("charge"); },
  async theme() { theme(estClair() ? "sombre" : "clair"); await rafraichir(true); },
  async distance() {
    lireEdition();
    const mienne = edition, nom = edition.nom;
    if ($("#refus")) $("#refus").hidden = true;
    $("#lieu").textContent = "Recherche…";
    try { mienne.estimation = {nom, ...await appeler("distance", {nom})}; } catch (x) { mienne.estimation = null; if (edition === mienne) await rafraichir(true); throw x; }
    if (edition !== mienne || vue !== "edition") return;
    lireEdition();
    appliquerEstimation();
    await rafraichir(true);
  },
  async oui() { await appeler("confirmer", {jour: accueil.trajet.jour}); await montrer("charge"); },
  async aucun() {
    await appeler("trajet", {jour: edition?.court && vue === "edition" ? edition.jour : accueil.trajet.jour, type: "aucun"});
    await montrer("charge");
  },
  async relancer() { await appeler("relancer", {}); await montrer("charge"); },
  async semaine() { await appeler("confirmer_semaine", {jour: semaine.lundi}); await montrer("trajets"); },
  async ajouter() {
    const jour = semaine.lundi > semaine.aujourdhui ? semaine.lundi : lendemain(semaine.aujourdhui);
    editer({titre: "Ajouter un trajet", jour});
  },
  async enregistrer() {
    lireEdition();
    await appeler("trajet", demande());
    if (!edition.court) debut = edition.jour;
    await montrer(edition.retourA);
  },
  async niveau() { await appeler("niveau", {niveau: $("#niveau").value}); await montrer("charge"); },
};

document.addEventListener("click", async (evenement) => {
  const b = evenement.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.action) {
    b.disabled = true;
    try { await ACTIONS[d.action](); } catch (x) { refuser(x); }
    b.disabled = false;
  } else if (d.hjour) {
    const j = +d.hjour, choisi = habituel.jours.includes(j);
    habituel.jours = choisi ? habituel.jours.filter((x) => x !== j) : [...habituel.jours, j];
    b.setAttribute("aria-pressed", !choisi);
  } else if (d.telephone !== undefined) {
    try { await appeler("telephone", {telephone: d.telephone}); await rafraichir(true); } catch (x) { refuser(x); }
  } else if (d.vue === "demain") {
    const c = accueil.trajet;
    editer({court: true, titre: c.editer, jour: c.jour, ancien: c.jour, km: c.km, depart: c.depart, nom: c.libelle,
      retour: c.retour, habituel: c.habituel});
  } else if (d.vue) {
    if (d.vue === "trajets") debut = "";
    nuit = "";
    habituel = null;
    montrer(d.vue);
  } else if (d.retour !== undefined) montrer(vue === "edition" ? edition.retourA : "charge");
  else if (d.semaine) { debut = d.semaine; montrer("trajets"); }
  else if (d.nuit) { nuit = d.nuit; rafraichir(true); }
  else if (d.jour) {
    const j = semaine.jours[+d.jour];
    editer({titre: j.voyage || j.date, jour: j.jour, ancien: j.jour, type: j.type, km: j.km, depart: j.depart, nom: j.libelle, retour: j.retour});
  } else if (d.type || d.reste !== undefined) {
    lireEdition();
    if (d.type) edition.type = d.type;
    else edition.retour = d.reste ? edition.retour || lendemain(edition.jour) : "";
    if (edition.type !== "autre") edition.retour = "";
    if (d.reste !== undefined) appliquerEstimation();
    rafraichir(true);
  }
});
document.addEventListener("input", (evenement) => {
  if (vue !== "edition") return;
  // Une estimation ne vaut que pour la destination cherchée, et cède devant un réglage à la main.
  if (["nom", "km"].includes(evenement.target.id)) edition.estimation = null;
  lireEdition();
  apercevoir();
});
document.addEventListener("visibilitychange", () => { if (!document.hidden && !SAISIES.includes(vue)) rafraichir(); });
setInterval(() => { if (!document.hidden && !SAISIES.includes(vue)) rafraichir(); }, RAFRAICHIR);
montrer("charge");
