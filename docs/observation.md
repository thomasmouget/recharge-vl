# Mode observation

## Ce que l'extension demande à Home Assistant

| Appel | Quand | Pourquoi |
|---|---|---|
| Rendu d'un modèle fixe | toutes les 30 s | lire l'état de la borne, de la voiture et la présence des téléphones |
| Historique de 10 jours | une fois, au premier démarrage | apprendre la consommation : kilométrage, niveau, branchement |
| `notify.mobile_app_…` | en cas de rappel ou d'alerte | prévenir le téléphone choisi à l'écran |
| Ordres (liste ci-dessous) | seulement pilotage activé | charger, rendre la main, plafond de la voiture |
| Nom de l'extension | au démarrage | ouvrir la bonne page depuis la notification |

Tout est dans `app/ha.py`. Les ordres y forment une liste fermée : `select.select_option` (« off » ou « eco_mode »), `switch.turn_on`, `button.press` (reprendre la programmation), `number.set_value` (plafond de la voiture, 85 ou 100 %). Tout le reste est refusé, comme une entité du mauvais genre ou plus de 20 ordres en une heure. Un test vérifie le code, un autre contrôle chaque demande reçue par un faux Home Assistant.

Pourquoi un modèle et non l'API des états : celle-ci peut donner une heure de lecture périmée quand la valeur ne change pas (home-assistant/core#181392). Constaté sur la vraie borne. Le modèle donne la bonne heure.

## Entités

Elles sont trouvées seules, par l'intégration (Wallbox, Renault) et la fin de leur nom en français. Aucun nom complet n'est dans le code. Si l'une change de nom, l'écran dit laquelle manque, et elle peut être indiquée dans les réglages de l'extension.

## Estimation des kilomètres

Seule sortie vers internet, uniquement quand on touche « Estimer les kilomètres » (`app/distance.py`) :

| Service | Reçoit | Donne |
|---|---|---|
| nominatim.openstreetmap.org | la destination saisie | le lieu trouvé, montré à l'écran |
| routing.openstreetmap.de (FOSSGIS) | le lieu trouvé et la position de la maison, arrondie à 1 km près environ | la route la plus rapide |

Ces services sont gratuits, sans clé et sans garantie. Leurs règles sont suivies : une demande par seconde au plus, nom d'application, réponses gardées, source affichée. Ils reçoivent aussi l'adresse internet de la maison, comme tout site, et le second garde un journal des demandes. En cas d'échec, les kilomètres se règlent à la main. Trafic, péages et détours ne sont pas comptés.

Écartés : l'action Waze de Home Assistant (n'existe que si l'intégration est ajoutée, avec un trajet fixe interrogé toutes les 5 minutes) et le service de l'IGN (réseau routier français).

## Trajet habituel

Aucun horaire réel n'est dans le code. Le trajet habituel se règle dans l'onglet Trajets, « Mon trajet habituel », et reste sur le mini PC. Tant qu'il n'est pas réglé, aucun trajet n'est supposé et l'écran Charge le demande. Il peut aussi être donné dans les réglages de l'extension ; la saisie à l'écran passe avant.

## Notifications

- Téléphone de l'utilisateur arrivé à la maison, voiture non branchée depuis 5 minutes : rappel, avec le trajet du lendemain. La réponse se donne dans l'application, ouverte par la notification.
- Charge due en panne, ou borne illisible depuis 30 minutes : alerte, à toute heure.
- Borne seule insuffisante depuis 5 minutes : une alerte par départ, avec l'heure limite pour lancer la charge soi-même.
- Une notification qui échoue est renvoyée pendant 30 minutes, puis notée au journal.

## Données

`/data/donnees.json` : trajets, journal, relevés des 60 derniers jours, téléphone choisi. Compris dans les sauvegardes de l'extension, jamais envoyé ailleurs.

## Constaté sur la vraie borne

- Charge solaire sur « off » : la voiture branchée le soir attend (« Scheduled ») et la charge démarre vers 23 h. C'est la borne qui attend, pas la voiture. Le repli marche donc aussi sur « off ».
- La programmation de la borne peut durer plus longtemps que les heures creuses : la charge continue alors en heures pleines, l'extension ne l'arrête pas.
- La charge et le plafond peuvent être changés hors de Home Assistant (application de la voiture ou de la borne). Ces gestes sont respectés.

## À confirmer avec les premiers ordres réels

- « off » lance-t-il la charge à lui seul ? Sinon la reprise part 3 minutes après ; simulé, le résultat est le même.
- Le mode éco, puis « reprendre la programmation », rendent-ils bien la main ?

- Écart entre niveau prévu et niveau réel au départ : noté au journal chaque matin.
- Délais de relecture réels, coupures, et réaction de la borne en mode éco après une pause.
- Lien « Commandes manuelles » et ouverture par la notification dans l'app du téléphone.
- Accès d'un membre du foyer non administrateur.
- Le Supervisor annonce la fin future de l'accès par le réseau au profit d'un accès par socket : à suivre, sans effet aujourd'hui.
