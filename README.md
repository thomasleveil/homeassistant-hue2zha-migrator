# hue2zha – migration Philips Hue → ZHA

Intégration custom Home Assistant (`custom_components/hue2zha`). Elle tourne dans le
process core de HA, ce qui lui permet de réutiliser le bridge Hue déjà connecté par
l'intégration officielle (`entry.runtime_data.api`, un `aiohue.v2.HueBridgeV2`) :
pas de nouvelle clé, pas de bouton du bridge.

Pourquoi pas une « app » (add-on) : une app est un conteneur à part, elle ne voit ni
les config entries ni les objets Python du core. Elle devrait refaire sa propre clé
Hue et passer par l'API WebSocket.

## Le panneau « Hue → ZHA »

Outil générique : tout est déduit du dump CLIP v2 de chaque bridge chargé et des registres
HA, sans hypothèse sur les appareils. Conception détaillée : [docs/design.md](docs/design.md).

1. **Sauvegarde** (obligatoire avant de lancer) : toutes les ressources CLIP v2 de chaque
   bridge (sans la clé applicative) + noms, zones, entités, automatisations et scripts liés.
   Fichier `/config/hue2zha/backups/hue2zha_backup_<date>.json`, téléchargeable depuis le panneau.
2. **Plan** : pièces en partant de celle du coordinateur ZHA, routeurs secteur d'abord puis
   appareils sur pile de la même pièce. Pour chaque appareil : ce qui sera fait (suppression
   du bridge, méthode d'appairage selon le type, reprise nom/zone/entity_id, boutons, règles de
   capteur, scènes et automatisations à recréer). Monter/descendre ou glisser-déposer, exclure,
   « garder à la fin » (lampes routeurs à garder côté Hue pour le maillage). Exclus d'office :
   appareils déjà dans ZHA, Green Power (Hue Tap). Piles faibles : confirmation demandée.
3. **Exécution** : pas à pas ou automatique, pause/reprise, progression et journal en direct.
   **Simulation (dry-run) par défaut** : rien n'est écrit, le journal décrit ce qui serait fait.
   Le mode réel demande de décocher la simulation et de taper `MIGRATE`. Il n'a jamais été
   essayé sur du vrai matériel (voir TODO.md).

### Icônes Hue (facultatif)

Si [hass-hue-icons](https://github.com/arallsopp/hass-hue-icons) est installé (HACS, ressource
frontend), le panneau affiche les icônes des produits Hue (`hue:bulb-sultan`, `hue:dimmer-switch`,
`hue:motion-sensor`, `hue:tap`…) ; sinon il se replie sur des icônes `mdi:` standard. La
détection se fait dans le navigateur (`window.customIcons.hue`).

hass-hue-icons est sous licence **CC BY-NC-SA 4.0** : ce dépôt n'en embarque ni les SVG ni le JS,
il ne référence que des noms d'icônes (`custom_components/hue2zha/icons.py`, correspondance par
model_id puis product_archetype puis type d'appareil). `scripts/check_hue_icon_names.py`
revérifie ces noms contre la version publiée (téléchargée en mémoire, jamais enregistrée).

## L'action `hue2zha.dump` (lecture seule)

- fait uniquement des GET sur le bridge (`/clip/v2/resource`, plus
  `behavior_instance`/`behavior_script` si absents) ;
- lit les registres HA (appareils, entités, pièces) et ZHA, sans rien modifier ;
- écrit dans `/config/hue2zha/` : `hue_dump_raw.json`, `hue_dump.json` (normalisé),
  `zha_devices.json`, `report.md`. Aucune clé n'y figure.

Jointure : la MAC Zigbee Hue = l'IEEE ZHA. Dans HA, les deux intégrations l'enregistrent
comme connexion `("zigbee", "00:17:88:…")` sur l'appareil.

## Installation

1. Copier `custom_components/hue2zha` dans `/config/custom_components/` (remplacer l'ancien dossier).
2. Soit garder/ajouter `hue2zha:` dans `configuration.yaml`, soit Paramètres → Appareils et
   services → Ajouter une intégration → « Hue → ZHA migrator ».
3. Redémarrer HA (nouvelles dépendances, nouveau panneau : un rechargement ne suffit pas).
4. Le panneau « Hue → ZHA » apparaît dans la barre latérale (administrateurs uniquement).

## Tests

Sans matériel ni réseau. Prérequis : [uv](https://docs.astral.sh/uv/) (installe Python 3.14 dans `.venv`).

```
uv python install 3.14
uv sync --group dev
make test        # ou : uv run pytest -q
make lint
```

- `tests/test_normalize.py` : normalisation pure.
- `tests/test_plan.py`, `tests/test_runner.py` : plan, réordonnancement, machine à états,
  exécution (maisons fictives variées générées par `tests/hue_factory.py` : minimale, avec
  Tap/Green Power, piles faibles, multi-bridge).
- `tests/test_icons.py` : correspondance modèles/archétypes → icônes `hue:` (noms vérifiés) et repli `mdi:`.
- `tests/test_panel_api.py` : sauvegarde et téléchargement, API WebSocket du panneau, exécution
  en simulation de bout en bout, reprise après redémarrage, backend réel contre des mocks.
- `tests/test_dump.py` : vrai Home Assistant 2026.11.3 de test (`pytest-homeassistant`), vraie
  intégration Hue avec un `aiohue.v2.HueBridgeV2` dont seule la couche HTTP est remplacée par
  `tests/fixtures/hue_v2_resources.json` (GET uniquement, toute écriture fait échouer le test),
  vraie intégration ZHA avec radio zigpy mockée (fixtures vendorisées de HA Core,
  `tests/zha_fixtures.py`).
- Fixture Hue : maison fictive, MAC factices `00:17:88:01:aa:00:00:xx`, régénérable par
  `make fixture`.

## Garde-fou

`scripts/check_no_real_macs.py` refuse un commit qui contiendrait une adresse Zigbee présente
dans un relevé réel local (`dumps/`, ignoré par git). À brancher en hook :
`printf '#!/bin/sh\nexec python3 scripts/check_no_real_macs.py\n' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit`.
