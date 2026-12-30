# Écrans

La page ne calcule rien. `app/ecran.py` décide de tous les textes, couleurs et positions ; `app/application.py` relie lecture, décisions et enregistrement ; `app/web.py` répond à la page ; `app/statique/` la dessine. Aucune adresse extérieure : les polices (Inter et Space Grotesk, licence OFL) sont dans l'extension.

## Charge

- Bandeau : vert, tenu avec les 30 minutes de sécurité entières ; orange, tenu mais entamé, ou un geste à faire ; rouge, pas tenu ou charge en panne. Le signe (coche, point d'exclamation, croix) dit la même chose sans la couleur.
- Trois pavés : Branchée, Début, Fin.
- « ≈ » marque une estimation, « ≤ » un coût maximal. « Garanti » n'apparaît que si le plan le garantit : jamais en pause, en panne, borne illisible ou en mode observation.
- Trait rouge sur la frise : dernière limite pour agir, ou l'heure de départ si elle ne peut pas être tenue.
- Hachures jaunes : soleil possible, de 10 h à 17 h. Ce n'est pas une prévision, et le coût n'en tient pas compte.
- « Relancer la charge maintenant » n'apparaît que si des ordres sont restés sans effet.
- Si l'application ne répond plus, un bandeau le dit avec l'heure du dernier affichage.

## Sombre ou clair

Sombre par défaut, quel que soit le réglage du téléphone. « Mode clair », en bas de l'écran Charge, change l'affichage ; le choix est gardé sur chaque appareil.

## Mode observation

L'écran montre ce que la borne fera seule, puis « Ce que je ferais » au conditionnel et la limite pour agir soi-même.

## Trajets

Semaine par semaine, avec la charge visée la nuit d'avant. Toucher un jour ouvre son réglage ; toucher un jour d'absence ouvre le voyage, même commencé, par exemple pour avancer le retour. Le résultat annoncé pendant le réglage vient du même calcul que le plan.

## Saisir le niveau

Le niveau saisi tient tant que la voiture répète son ancienne valeur. Dès qu'elle en donne une nouvelle, ou après un débranchement, c'est elle qui fait foi.

## Diagnostic

Lecture seule : décision, connexions, plan, valeurs lues, consommation retenue, journal par nuit (de midi à midi). 

## Pilotage

En observation, une carte de l'écran Charge propose « Activer le pilotage ». L'écran suivant dit ce qui partirait aussitôt, calculé sur une copie sans rien envoyer, et ce qui manque. L'activation est refusée si une entité nécessaire est introuvable ou si la borne est illisible. Une fois actif, le lien « Pilotage » permet d'arrêter. Le choix survit à un redémarrage ; si le fichier de données est abîmé, retour en observation.

## Par rapport aux captures d'origine

- Demandé par l'utilisateur : pas de pavé d'avance, couleurs pleines, onglet Trajets, trajet du lendemain à confirmer.
- Conséquence : les légendes sous la frise et le lien « actualiser » ont disparu. La page se met à jour seule toutes les 15 secondes et affiche l'heure de la dernière mise à jour.
- La capture 15 affiche « Garanti » alors que la borne est en pause ; le cahier des charges l'interdit et il est suivi.
