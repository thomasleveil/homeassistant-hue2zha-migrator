# hue2zha — conception de l'outil de migration

Objectif : un outil générique, utilisable sur n'importe quelle installation Hue + ZHA, qui
sauvegarde la configuration Hue, propose un plan de migration expliqué, laisse l'utilisateur
le modifier, puis l'exécute (automatique ou pas à pas) avec suivi de progression.
Aucune hypothèse sur les appareils d'une maison donnée : tout vient du dump CLIP v2 de
chaque bridge et des registres HA.

## Architecture

```
navigateur ── panneau « Hue → ZHA » (panel_custom, web component sans build)
                 │  WebSocket HA (commandes hue2zha/*, abonnement à la progression)
                 │  HTTP authentifié (téléchargement des sauvegardes)
HA core ──── custom_components/hue2zha
               ├─ normalize.py   pur : dump CLIP v2 → vue normalisée
               ├─ plan.py        pur : génération du plan, réordonnancement, machine à états
               ├─ runner.py      pur (asyncio) : exécution auto / pas à pas, pause/reprise
               ├─ backend.py     effets : dry-run (par défaut) ou réel (Hue, ZHA, registres)
               ├─ backup.py      sauvegarde complète (bridges + config HA liée)
               ├─ websocket.py   API du panneau
               └─ __init__.py    setup, action hue2zha.dump, panneau, stockage .storage
```

Choix : **intégration custom + panneau `panel_custom` + API WebSocket**.
- Une intégration tourne dans le core : elle réutilise la connexion Hue déjà authentifiée
  (`entry.runtime_data.api`) et voit les registres et ZHA. Une app (add-on) ne le pourrait pas.
- Un config flow + options ne suffit pas : pas de liste réordonnable, pas de suivi en direct.
  Le config flow sert seulement à installer l'intégration depuis l'UI (instance unique) ;
  `hue2zha:` en YAML reste accepté.
- Le panneau est un web component JavaScript sans dépendance ni étape de build : il utilise
  `hass.connection` (sendMessagePromise / subscribeMessage) et `hass.fetchWithAuth`.
  Réservé aux administrateurs (`require_admin`), comme toutes les commandes WebSocket.
- La logique (plan, états, exécution) est pure et testée sans HA ; les effets sont isolés
  dans un backend injecté.

## Données persistées

`.storage/hue2zha` (helpers.storage.Store), réécrit après chaque transition :

```
plan: {version, created_at, backup_id, order: [item_id], acks: {low_battery},
       room_order: [...], warnings: [...], items: {item_id: item}}
run:  {status: idle|running|paused|waiting_user|done|failed, mode: auto|step,
       dry_run: bool, current: item_id|null, log: [...]}
```

Item (un appareil d'un bridge, `item_id = <hue entry_id>:<hue device id>`) : bridge, MAC,
nom, modèle, pièce, rôle (router / end_device / green_power), catégorie (light, plug,
motion_sensor, dimmer, button, switch…), batterie, vue HA (device, nom, zone, entity_ids,
automatisations/scripts qui les utilisent), drapeaux `excluded` et `keep_last`,
avertissements, méthode d'appairage, étapes expliquées (codes + paramètres, traduits côté
panneau en/fr), état et historique.

### Machine à états par appareil

```
pending → backup_done → removing_from_hue → waiting_pairing → joined_zha → restored
   │            │                                  │              │
   └──────── skipped ◄─────────────────────────────┘              │
 tout état non terminal ─────────► failed ──(réessayer)──► pending
 skipped ──(réinclure)──► pending
```

Chaque transition est vérifiée (table `TRANSITIONS`), horodatée et rejouable :
- `backup_done` : la sauvegarde référencée par le plan existe et contient l'appareil.
- `removing_from_hue` : si l'appareil n'est plus sur le bridge, on ne refait pas la suppression.
- `waiting_pairing` → `joined_zha` : on constate la présence de l'IEEE (= MAC Hue) dans ZHA ;
  si elle y est déjà, on avance sans rien faire.
- `restored` : nom, zone, entity_ids appliqués s'ils ne le sont pas déjà.
Au redémarrage de HA, une exécution « running » repasse en « paused » : jamais de reprise
automatique sans l'utilisateur.

## Plan par défaut (modifiable)

Stratégie (TODO.md, guide communautaire HA) :
1. pièces en partant de celle du coordinateur ZHA (zone HA du coordinateur si connue),
   puis les pièces qui ont le plus de routeurs ;
2. dans chaque pièce : les routeurs secteur d'abord, puis les appareils sur pile de la même
   pièce (pour ne pas laisser des capteurs orphelins à la fin) ;
3. les appareils sans pièce ensuite ; « garder à la fin » repousse un appareil après tous
   les autres (lampes routeurs à garder côté Hue pour le maillage restant).

Exclus par défaut, avec la raison affichée : appareils déjà dans ZHA, appareils Green
Power (Hue Tap : ZHA ne les gère pas, hypothèse à revérifier selon la version), bridge et
appareils non Zigbee (absents du plan).

Avertissements : pile faible (état `low`/`critical` ou niveau < 15 %) — confirmation
obligatoire avant de lancer ; `connectivity_issue` ; appareil absent du registre HA Hue
(rien à reprendre côté HA).

L'utilisateur peut monter/descendre un appareil, exclure/réinclure, marquer « garder à la
fin ». L'ordre n'est modifiable que pour les appareils pas encore commencés.

## Explication par appareil

Pour chaque appareil, le panneau liste ce qui sera fait :
1. vérifier qu'il est dans la sauvegarde ;
2. le supprimer du bridge `<nom du bridge>` ;
3. ouvrir l'appairage ZHA et le mettre en appairage selon sa catégorie :
   - lampes / prises Hue : la suppression du bridge les remet en usine et elles cherchent un
     réseau (hypothèse communautaire) ; sinon reset avec un dimmer Hue (On + Off 10 s
     contre l'ampoule) ou méthode du fabricant ;
   - capteur de mouvement Hue : bouton reset au dos, 10 s ;
   - dimmer / bouton Hue : bouton reset (compartiment pile), 10 s ;
   - autres marques : méthode du fabricant ;
4. attendre l'arrivée de la MAC dans ZHA ;
5. reprendre nom, zone, entity_ids (règle : par domaine, si l'ancien et le nouvel appareil
   ont exactement une entité de ce domaine ; sinon à faire à la main) ;
6. à recréer à la main : actions des boutons (behavior Hue détaillé bouton par bouton),
   règles des capteurs de mouvement, scènes contenant ses lampes, automatisations/scripts
   HA qui utilisaient ses entités.

## Exécution

- **Pas à pas** : chaque clic « Étape suivante » fait une seule transition.
- **Automatique** : enchaîne les transitions ; s'arrête quand une action physique est
  nécessaire (reset d'un appareil sur pile), quand la MAC n'arrive pas avant le délai, en
  cas d'erreur, ou sur « Pause ». « Reprendre » relance la boucle.
- Progression : événement bus `hue2zha_progress` et abonnement WebSocket
  `hue2zha/subscribe` (état du run + item modifié).

### Points de confirmation

1. sauvegarde faite et téléchargeable (obligatoire, sinon refus de lancer) ;
2. confirmation des piles faibles ;
3. passage en mode réel : `dry_run: false` + `confirm: "MIGRATE"` ; sinon tout est simulé ;
4. pour chaque appareil nécessitant un geste (reset), attente du clic de l'utilisateur.

### Dry-run (par défaut)

Le backend dry-run ne fait que des lectures et journalise ce qu'il aurait fait
(`would_delete clip/v2/resource/device/<id>`, `would_permit_join`, `would_rename …`).
Les mutations réelles n'existent que dans le backend réel, testé uniquement contre des mocks.

## Sauvegarde

`/config/hue2zha/backups/hue2zha_backup_<horodatage>.json`, téléchargeable depuis le
panneau (vue HTTP authentifiée `/api/hue2zha/backups/<id>`, admin) :
- par bridge : titre, entry_id, toutes les ressources CLIP v2 (GET `clip/v2/resource` +
  behaviors), **sans la clé applicative** (jamais exportée) ;
- côté HA : pour chaque appareil Hue, nom, zone, entités (entity_id, unique_id, nom,
  plateforme, désactivée ou non) et automatisations / scripts qui les référencent ;
  la liste des zones.
Elle ne remplace pas une sauvegarde complète de HA (conseillée avant de passer en réel).

## Rollback et limites

- Pas de retour automatique : un appareil supprimé du bridge se réappaire dans l'app Hue
  (la sauvegarde liste ses noms, pièces, scènes, behaviors pour les recréer).
- La suppression d'un appareil par `DELETE clip/v2/resource/device/<id>` est supposée
  supportée par le bridge (hypothèse à valider sur matériel avant le premier run réel).
- Les scènes, behaviors et scènes intelligentes Hue ne sont pas convertis automatiquement :
  l'outil les liste pour recréation (automatisations / blueprints HA, plus tard).
- Green Power (Hue Tap) : exclu par défaut.
- Multi-bridge : chaque item porte son bridge ; un plan couvre tous les bridges chargés.
