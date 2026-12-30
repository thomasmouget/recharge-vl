# Historique

## 0.1.0

- Pilotage réel, à activer à l'écran. Tant que ce n'est pas fait, rien ne change : observation, aucun ordre. L'écran montre avant l'activation les ordres qui partiraient aussitôt. Il s'arrête de la même façon, à tout moment, et le choix survit à un redémarrage.
- Ordres possibles : lancer ou relancer la charge, remettre le mode éco et la programmation, plafond de la voiture à 85 ou 100 %. Ni courant maximal, ni verrou, ni pause. 20 ordres par heure au plus.
- Un plafond relevé à la main dans la voiture, une fois branchée, est respecté jusqu'au débranchement.
- Une borne trouvée en charge hors heures creuses, charge solaire à l'arrêt, n'est plus contrariée.
- Borne qui attend parce que la maison consomme trop : dit à l'écran, sans ordre inutile.
- Faux sauts de batterie reconnus aussi juste après un redémarrage.
- Charge solaire à l'arrêt : la borne attend bien ses heures creuses, constaté ; l'avertissement a disparu.

## 0.0.12

- Faux sauts de batterie ignorés : une hausse de plus de 3 points que la charge n'explique pas est mise en doute, et la dernière valeur crédible reste utilisée. L'écran et le journal le disent. Si la voiture la répète pendant 30 minutes, elle est crue.
- Ces sauts ne faussent plus la consommation apprise.

## 0.0.11

- Bouton « Estimer les kilomètres » : la distance par la route depuis la maison, d'après la destination saisie. Aller et retour, ou aller seul si l'on reste sur place. La charge nécessaire suit. Services publics d'OpenStreetMap, interrogés seulement quand on touche le bouton.
- Tant que le trajet habituel n'est pas réglé et que rien n'est répondu pour demain, l'écran est orange, « Trajet de demain inconnu », au lieu de vert.

## 0.0.10

- Mode observation sur la vraie maison : la borne et la voiture sont lues dans Home Assistant toutes les 30 secondes, et les vrais écrans remplacent la page de contrôle. Aucun ordre ne peut partir.
- Notifications vers le téléphone choisi à l'écran : voiture non branchée à l'arrivée, charge en panne, ou borne seule insuffisante.
- Trajet habituel réglé à l'écran, plus aucun horaire supposé.
- Consommation apprise sur les trajets réels, en commençant par l'historique de Home Assistant.
- Le journal compare à chaque départ le niveau prévu et le niveau réel.

## 0.0.9

- Écrans sombres par défaut, avec un bouton « Mode clair » en bas de l'écran Charge. Le choix est gardé sur chaque appareil.
- Les horaires et distances du dépôt sont des exemples ; les vrais se règlent dans Home Assistant.

## 0.0.8

- Les écrans : Charge, Trajets, réglage d'un trajet, saisie du niveau, diagnostic. Reliés aux décisions, testés sur la simulation.
- L'extension installée affiche toujours la page de contrôle et n'envoie aucun ordre : les écrans seront reliés à la maison à l'étape 6.
- Sans branchement, l'écran reste vert quand la batterie suffit déjà pour le prochain trajet.

## 0.0.7

- Notification à toute heure quand la charge est en panne et demande un geste, puis quand elle reprend. Pas encore reliée au téléphone.

## 0.0.6

- Décisions : prise de main, relecture, nouveaux essais à 3, 5 puis 10 min, main rendue sans mettre la borne en pause, plafond à 85 ou 100 %.
- Trajets planifiés à l'avance, voyages compris, et rappel de branchement. Testé sur la simulation seulement ; l'extension n'envoie toujours aucun ordre.

## 0.0.5

- Borne et voiture simulées : 5 nuits normales, 16 pannes, avec leurs tests.
- Lecture de la borne et de la voiture : coupures courtes ignorées, niveau estimé, pannes reconnues. Aucun ordre envoyé.

## 0.0.4

- 85 % visés toutes les nuits, et pour le trajet habituel ; 100 % seulement quand un trajet l'exige.
- En journée : seuil mini aussitôt, puis attente du solaire ou des heures creuses.

## 0.0.3

- Trajet habituel compté à un minimum de batterie réglable ; l'apprentissage ne descend pas dessous.

## 0.0.2

- Calcul du plan de charge et de la consommation, avec leurs tests. Pas encore relié à l'écran ; aucun ordre envoyé.

## 0.0.1

- Test d'installation : page de contrôle, lecture seule, aucun ordre envoyé.
