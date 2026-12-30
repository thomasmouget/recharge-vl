# Décisions

`recharge_vl/app/pilote.py` décide, `recharge_vl/app/trajets.py` garde l'agenda. Le pilote passe chaque minute : il lit, calcule le plan, compare ce qu'il veut à ce que la borne montre, et envoie au plus un ordre à la borne et un à la voiture. En observation, il note ce qu'il aurait envoyé et rien ne part ; le pilotage s'active à l'écran.

## Ordres possibles

| But | Ordre |
|---|---|
| Prendre la main | charge solaire sur « off » |
| Relancer une borne en pause, ou qui ne démarre pas sur « off » | interrupteur pause/reprise sur « on » |
| Rendre la main | charge solaire sur « eco_mode » |
| Rendre la main après une relance | puis « reprendre la programmation » |
| Plafond de la voiture | 85 ou 100 %, rien d'autre |

Jamais : courant maximal, verrou, mise en pause. L'application d'origine passait par une pause pour rendre la main ; si la reprise échouait, la voiture ne chargeait plus. Que le mode éco seul suffise à rendre la main est supposé, à vérifier sur la vraie borne.

## Règles

1. La borne suffit : aucun ordre.
2. Seuil mini, ou départ qui ne tient pas en heures creuses : prise de main, selon le plan.
3. La borne devait démarrer à 23 h et ne l'a pas fait 10 min après : prise de main jusqu'au plafond ou à la fin des heures creuses.
4. Un ordre est réussi quand la relecture le montre. Sinon, nouvel essai après 3, 5, puis toutes les 10 min ; 6 puis 10 min pour la voiture, qui n'est relue que toutes les 5 min. Dès le deuxième essai, l'écran passe au rouge et dit le geste à faire.
5. Borne illisible, en erreur, verrouillée, ou voiture qui refuse : aucun ordre inutile, le geste à faire est annoncé.
6. Pause posée par quelqu'un d'autre : dite, puis relancée quand une charge est due (23 h ou l'heure de prise de main). Sans trajet dans les 24 h, elle est respectée.
7. Charge lancée à la main par l'utilisateur : respectée jusqu'au débranchement.
8. Borne trouvée sur « off » sans raison : mode éco remis, pour que le repli et le solaire fonctionnent.
9. Départ en retard : la charge continue jusqu'à 4 h après l'heure prévue si la cible n'est pas atteinte.
10. Plafond : changé seulement voiture branchée à la maison. Le retour à 85 % se fait donc au branchement suivant, pour ne pas limiter une recharge en route.
11. Plafond relevé à la main, voiture branchée : gardé jusqu'au débranchement.
12. Maison qui consomme trop, la borne attend : aucun ordre, une alerte si cela dure.
13. Redémarrage : l'état du pilotage est enregistré, la borne relue, aucun ordre répété.

## Couleurs

Vert : tenu avec les 30 min de sécurité. Orange : sécurité ou marge entamée, recharge en route, voiture à brancher, borne illisible. Rouge : départ pas tenu, ou charge en panne.

## Trajets planifiés

- Par jour : habituel, autre (kilomètres, départ, nom, retour éventuel) ou aucun. Un trajet planifié n'est plus demandé le soir ; une semaine se confirme d'un coup.
- Voyage : ni charge prévue ni rappel entre le départ et le jour du retour. Deux trajets qui se chevauchent sont refusés.
- Le plan regarde le prochain départ d'aujourd'hui ou de demain : au-delà, 85 % chaque nuit suffisent.
- Le planning est indicatif : il suppose un retour à 5 % après un trajet habituel ou un voyage.

## Rappel de branchement

Une notification par arrivée du téléphone à la maison, 5 min après, si la voiture n'est pas branchée : elle rappelle le trajet, ou le demande s'il n'est pas confirmé. 

## Alerte à toute heure

Choix de l'utilisateur : une notification même au milieu de la nuit. Elle part quand la charge est en panne (rouge) et demande un geste depuis 5 min, ou quand la borne est illisible depuis 30 min alors qu'une charge est due. Une seule par panne, puis une autre quand la charge a repris. Elle part aussi en mode observation. Une panne que l'application règle seule n'en envoie pas.
