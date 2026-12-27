# Calcul du plan

Trois fichiers, dans `recharge_vl/app/` : `parametres.py` (tous les réglages), `consommation.py` (apprentissage), `plan.py` (le plan). Ils ne lisent rien et n'envoient rien.

## Règles, dans l'ordre

1. Niveau sous le seuil mini (réserve de 100 km) : charge immédiate jusqu'à ce seuil, à toute heure.
2. Au-delà, attendre : le mode éco profite du solaire en journée, puis viennent les heures creuses.
3. Toutes les nuits, avec ou sans trajet, la batterie remonte à 85 % en heures creuses. La borne le fait seule ; l'application le fait si la borne n'a pas de programmation.
4. Si les heures creuses ne suffisent pas pour un trajet, 30 min de sécurité comprises : prise de main le plus tard possible, à une heure annoncée, au quart d'heure inférieur. Sans trajet, aucune heure pleine au-delà du seuil mini.
5. Départ après 7 h : la borne fait ses heures creuses, et la main est prise à leur fin s'il manque de l'énergie.
6. Trop tard : charge sans arrêt, kilomètres manquants et heure de départ possible.
7. Une charge principale commencée continue jusqu'à la cible.

Les règles 1 à 4 viennent de la réponse de l'utilisateur du 27 décembre 2026. Elles remplacent la charge continue dès le branchement du cahier (§ 5, point 3). Le plan ne prévoit pas la production solaire : il se recalcule quand le niveau monte.

## Consommation

- Trajet habituel : un pourcentage de batterie compté au minimum pour une distance, au choix de l'utilisateur. Les valeurs du dépôt (210 km, 60 %) sont des exemples. L'apprentissage peut relever cette valeur, jamais la baisser. Autres trajets : 0,27 kWh/km.
- L'apprentissage compte par journée : un aller-retour avec recharge sur place reste un seul déplacement. Il commence à trois journées de plus de 50 km dans les 45 derniers jours, et retient une valeur prudente (quantile 0,8).
- La réserve de 100 km et les kilomètres affichés utilisent la même consommation que le trajet prévu.

## Trajet habituel

Cible fixe de 85 %, égale au plafond normal. Quand le trajet utilise presque toute cette charge, il reste moins de 30 km de marge. Si la consommation apprise ne tient plus dans 85 %, la cible redevient trajet + 30 km et le plafond passe à 100 %.

## Plafond de la voiture

85 % si la cible tient dessous, 100 % sinon. Le plan dit le plafond voulu ; le pilote le demande à la voiture (`docs/decisions.md`). Si le plafond lu est sous la cible, rien n'est garanti tant qu'il n'est pas relevé.

## Choix faits, à connaître

- « Juste à temps » : moins de 15 min d'avance en plus des 30 min de sécurité. Déduit des captures.
- Sans validation le soir, le trajet habituel est prévu les jours réglés, jours fériés compris.
- Borne en pause ou illisible : le plan est calculé mais rien n'est garanti. Le niveau prévu ne tient pas encore compte de la panne (étape 4).

## Contrôles

- Avec 0,17 kWh/km, le calcul est comparé à onze captures d'origine. Trois d'entre elles utilisent un trajet inventé et des chiffres recalculés. Heures, niveaux et kilomètres concordent. Deux coûts sont plus élevés de 0,33 et 0,36 € : l'un vient de l'arrondi de l'heure annoncée, l'autre n'est pas expliqué.
- Capacité de 87 kWh et rendement de 0,90 sont déduits. Sur la charge complète mesurée en décembre, la voiture a gagné 8,1 % par heure ; le calcul en compte 7,7, donc il est prudent.
