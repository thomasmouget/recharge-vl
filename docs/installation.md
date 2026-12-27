# Installer Recharge VL depuis un téléphone

Vérifié le 26 décembre 2026 sur les documentations et le code du Supervisor, avec Home Assistant 2026.12.2, Home Assistant OS 18.4, Supervisor 2026.12.4, machine amd64.

## Moyen proposé : un dépôt GitHub

1. Claude dépose le code dans le dépôt GitHub du projet.
2. Dans Home Assistant : Paramètres > Applications > Installer une application > menu > Dépôts > Ajouter, puis l'adresse du dépôt. Un lien « My Home Assistant » ouvre cet écran avec l'adresse déjà remplie.
3. Ouvrir « Recharge VL », puis Installer, puis Démarrer. Le mini PC construit l'extension lui-même.
4. Dans le menu, ouvrir « Recharge voiture ». L'écran demande deux choses : le trajet habituel (kilomètres, batterie utilisée, heures, jours) et le téléphone à prévenir. Un essai de notification est proposé dans Diagnostic.
5. Mise à jour : Claude publie une nouvelle version, et Home Assistant propose le bouton « Mettre à jour ».

## Moyens écartés

| Moyen | Raison |
|---|---|
| Dépôt privé avec jeton dans l'adresse | Le jeton est gardé dans l'adresse et écrit dans le journal du Supervisor ; les retours d'utilisateurs sont contradictoires ; un jeton expiré bloque les mises à jour. Non essayé. |
| Dossier « Applications locales » | Il faut une autre extension et recopier les fichiers à chaque version. Les sauvegardes complètes oublient ce dossier (anomalie 7258 du Supervisor, ouverte lors de la dernière lecture disponible, en septembre). |
| Marketplace (ex-HACS) | Réservée aux intégrations, cartes et thèmes, pas aux extensions. |

## Ce qui est vérifié

- La configuration est acceptée par le code de validation du Supervisor (branche principale du 24 décembre 2026).
- L'image se construit pour amd64 et la page s'affiche à travers un faux Supervisor : `tests/essai_conteneur.sh`.
- Les données survivent à un redémarrage, l'accès hors Ingress est refusé, seules des lectures sont envoyées.

## Ce qui reste à vérifier sur le vrai mini PC

- L'ajout du dépôt, la construction et l'affichage dans l'app Home Assistant du téléphone.
- L'accès pour un utilisateur non administrateur : l'entrée du menu lui est ouverte depuis la version 0.0.10 (`panel_admin: false`).

## Points techniques

- `homeassistant_api: true` donne à l'extension un accès administrateur à Home Assistant ; il n'existe pas de variante en lecture seule. L'absence d'ordre est donc garantie par le code et ses tests.
- L'installation peut prendre quelques minutes : le mini PC construit l'image lui-même.
- Le jeton `SUPERVISOR_TOKEN` reste le moyen documenté pour une extension. Le Supervisor prépare un accès par socket : à surveiller.

## Sources

- https://www.home-assistant.io/common-tasks/os/apps/
- https://contributors.home-assistant.io/apps/guides/repository/
- https://contributors.home-assistant.io/apps/guides/communication/
- https://developers.home-assistant.io/docs/apps/configuration
- https://community.home-assistant.io/t/using-private-github-repo-for-haos-add-on/741183
- https://github.com/home-assistant/supervisor/issues/7258
