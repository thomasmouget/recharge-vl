# Recharge VL

Extension Home Assistant personnelle : garantir l'autonomie demandée à l'heure du départ, au moindre coût.

Version actuelle : **0.1.0**. L'extension lit la borne et la voiture dans Home Assistant, montre le plan, et pilote la charge si on l'active à l'écran. Livrée en observation : aucun ordre ne part avant l'activation. La liste fermée des ordres possibles est dans `recharge_vl/app/ha.py`.

Ce dépôt ne doit contenir ni immatriculation, ni numéro de série, ni mot de passe, ni habitudes réelles : les trajets et horaires du code, des tests et des simulations sont des exemples.

- `recharge_vl/` : l'extension.
- `tests/` : les tests (`python3 -m unittest discover -s tests`) et l'essai complet en conteneur (`essai_conteneur.sh`).
- `docs/installation.md` : installation et mises à jour depuis un téléphone.
- `docs/calcul.md` : règles du calcul, choix faits et limites.
- `docs/decisions.md` : prise de main, relecture, nouveaux essais, rendu de main, trajets planifiés.
- `docs/ecrans.md` : ce que montre chaque écran, et ce qui change par rapport aux captures.
- `docs/observation.md` : ce que l'extension lit, ce qu'elle envoie, et ce qui reste à confirmer sur la vraie borne.
- `docs/simulation.md` : la borne et la voiture simulées, ce qui est mesuré et ce qui est supposé.
- `simulation/` : la simulation, qui n'est pas installée avec l'extension. `python3 simulation/nuits.py` résume toutes les nuits.
- `outils/demo.py` : ouvre les vrais écrans sur la maison simulée.
- `outils/apercu.py`, `outils/apercu_nuits.py`, `outils/apercu_decisions.py` : fabriquent les aperçus (pages HTML).
