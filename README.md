# hue2zha – migration Philips Hue → ZHA (PoC)

Intégration custom Home Assistant (`custom_components/hue2zha`). Elle tourne dans le
process core de HA, ce qui lui permet de réutiliser le bridge Hue déjà connecté par
l'intégration officielle (`entry.runtime_data.api`, un `aiohue.v2.HueBridgeV2`) :
pas de nouvelle clé, pas de bouton du bridge.

Pourquoi pas une « app » (add-on) : une app est un conteneur à part, elle ne voit ni
les config entries ni les objets Python du core. Elle devrait refaire sa propre clé
Hue et passer par l'API WebSocket.

## Phase 1 (ce PoC) : lecture seule

L'action `hue2zha.dump` :
- fait uniquement des GET sur le bridge (`/clip/v2/resource`, plus
  `behavior_instance`/`behavior_script` si absents) ;
- lit les registres HA (appareils, entités, pièces) et ZHA, sans rien modifier ;
- écrit dans `/config/hue2zha/` : `hue_dump_raw.json`, `hue_dump.json` (normalisé),
  `zha_devices.json`, `report.md`. Aucune clé n'y figure.

Jointure : la MAC Zigbee Hue = l'IEEE ZHA. Dans HA, les deux intégrations l'enregistrent
comme connexion `("zigbee", "00:17:88:…")` sur l'appareil.

## Installation

1. Copier `custom_components/hue2zha` dans `/config/custom_components/`.
2. Ajouter `hue2zha:` dans `configuration.yaml`.
3. Redémarrer HA.
4. Outils de développement → Actions → `hue2zha.dump` (cocher « réponse »).

## Tests

```
uv run --group dev pytest
```
