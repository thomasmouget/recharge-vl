# Borne et voiture simulées

`simulation/maison.py` imite la borne et la voiture telles que Home Assistant les montre : mêmes états, mêmes délais, mêmes coupures. `simulation/nuits.py` joue les nuits. `recharge_vl/app/lecture.py`, qui fera partie de l'extension, traduit les valeurs lues pour le calcul. Rien ici ne connaît le réseau : aucun ordre ne peut atteindre la vraie borne.

`jouer` montre une nuit sans décision : ordres écrits à l'avance, personne ne réagit aux pannes. `piloter` rejoue la même nuit avec les vraies décisions (`docs/decisions.md`). `simulation/semaine.py` enchaîne huit jours avec un voyage et un oubli.

## Mesuré dans l'historique

- Borne relue toutes les 90 s, voiture toutes les 5 min environ, niveau en nombre entier.
- Mode éco : attente, puis départ vers 23 h 01.
- Passage sur « off », voiture branchée : charge immédiate, qui continue après 7 h. Une reprise manuelle avait été envoyée 12 secondes avant : on ne sait pas lequel des deux a agi.
- Voiture branchée alors que la borne est déjà sur « off » : attente (« Scheduled »), puis départ vers 23 h.
- Au plafond : « Waiting for car demand ». Débranchée : « Ready », interrupteur indisponible.
- Énergie de la session remise à zéro au branchement, pas au débranchement.
- Une charge complète : 80,3 kWh, 7,5 kW en moyenne, rendement de 0,92 si la capacité est de 87 kWh. En soirée, la puissance descendait parfois à 4 kW, 6,4 kW en moyenne. La cause n'est pas vérifiée.

## Lu dans la documentation

- Une pause ou une reprise manuelle passe avant la programmation et le solaire ; « reprendre la programmation » y ramène (Wallbox, Home Assistant).
- Mode éco : démarre à 2 A de surplus, après 2 min. Tout solaire : 6 A. Arrêt après 30 s sans surplus.
- « Trop de demandes » : le nuage Wallbox peut refuser un ordre.

## Supposé, à confirmer avec les premiers ordres réels

1. Passer sur « off » lance la charge à lui seul. L'autre possibilité, une reprise en plus, se simule avec `off_lance_la_charge`.
2. Une pause tient encore à 23 h, tant que personne ne reprend.
3. En mode éco, la charge s'arrête à 7 h si la voiture n'est pas pleine.
4. Après une coupure de courant, la borne repart sur sa programmation.
5. « Reprendre la programmation » arrête une charge en cours hors heures creuses.
6. La voiture accepte un changement de plafond pendant qu'elle est branchée.
7. Le niveau affiché est arrondi à l'entier inférieur.

## Quand une panne est reconnue

| Situation | Délai |
|---|---|
| Borne illisible | 5 min (les coupures courtes durent 90 s) |
| Borne en pause ou en erreur | au relevé suivant |
| Charge due en heures creuses, pas commencée | 10 min |
| Voiture qui refuse la charge, plus de 3 points sous son plafond | 10 min |
| Niveau sans nouvelle | 15 min ; ensuite estimé par l'énergie livrée, avec « ≈ » |

Ces délais sont des choix, réglables dans `parametres.py`. Un niveau lu plus de 15 min avant le branchement est refusé : la voiture a pu rouler depuis.

## Faux sauts de batterie

Observé sur la vraie voiture : le niveau bondit de 6 à 8 points sans charge, puis revient 5 à 20 minutes plus tard. Cause inconnue. Un faux niveau trop haut pourrait arrêter une charge trop tôt.

- Hausse acceptée : l'énergie livrée par la borne depuis la dernière valeur crue, plus 3 points. Au-delà, la lecture est ignorée ; le niveau reste estimé d'après la charge, avec « ≈ ».
- Une hausse répétée pendant 30 minutes est crue. Dans ce cas, la charge dure au plus 30 minutes de trop, et le plafond de la voiture l'arrête de toute façon.
- Une baisse est toujours crue.
- Crue aussitôt : hausse pendant que la voiture est branchée ailleurs, ou après plus de 15 minutes de silence hors de la borne.
- Le dernier niveau cru est enregistré : il sert encore après un redémarrage, si l'arrêt a duré moins de 15 minutes.
- Limite : un faux saut de 3 points ou moins passe.

Un ordre perdu est reconnu à la relecture, 3 min après.
