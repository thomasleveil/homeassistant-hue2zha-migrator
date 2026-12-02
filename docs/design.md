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
pending → backup_done → removing_from_hue → waiting_pairing → joined_zha → configured → restored
   │            │                                  │              │
   └──────── skipped ◄─────────────────────────────┘              │
 tout état non terminal ─────────► failed ──(réessayer)──► pending
 skipped ──(réinclure)──► pending
```

Chaque transition est vérifiée (table `TRANSITIONS`), horodatée et rejouable :
- `backup_done` : la sauvegarde référencée par le plan existe et contient l'appareil.
- `removing_from_hue` : si l'appareil n'est plus sur le bridge, on ne refait pas la suppression.
  Avant le DELETE, dans cet ordre : (1) une lampe ou une prise Hue que le bridge ne joint plus
  (`zigbee_connectivity` ≠ `connected`) n'est **pas** supprimée (`hue_unreachable`) : le bridge la
  réinitialise en lui parlant, injoignable elle resterait liée au réseau Hue ; les appareils à
  réinitialiser à la main (télécommandes, capteurs) ne sont pas concernés ; (2) l'appairage ZHA est
  ouvert (`zha.permit`) : s'il échoue, rien n'est supprimé. L'appareil supprimé (ou trouvé absent)
  porte `removed_from_hue`.
- `waiting_pairing` → `joined_zha` : on constate la présence de l'IEEE (= MAC Hue) dans ZHA ;
  si elle y est déjà, on avance sans rien faire.
- `configured` : nom, zone, entity_ids appliqués (entités secondaires renommées d'après l'appareil),
  puis réglages Hue écrits (avec relecture).
- `restored` : automatisations créées ou reportées, vérification faite.
Au redémarrage de HA, une exécution en cours repasse en « attend votre clic » (`paused_reason:
restart`) : jamais de reprise automatique sans l'utilisateur. Le lot en cours est abandonné quel que
soit le statut où il s'était arrêté (attente, délai dépassé, échec) : la suppression suivante est
reconfirmée.

« Passer » un appareil déjà supprimé du bridge et pas encore vu dans ZHA le laisserait dans aucun des
deux réseaux : `run/skip` exige alors `confirm_deleted: true` (sinon `confirm_skip_deleted`), et
l'appareil est marqué `orphan`. Le réinclure (lui seul ou sa pièce) le remet dans la file : il est
ré-appairé sans nouvelle suppression. « Réessayer » après l'appairage ne rouvre pas le réseau et ne
remet pas une seconde fois l'état de la lampe lu avant le DELETE.

À la fin d'un appareil, ce que la reprise a laissé à faire est calculé (`issues.collect`) et rangé
dans `item.issues`, puis dans le récapitulatif du lot (`last_batch.issues`) : `entity_ids_manual`,
`entity_id_conflicts`, `name_not_applied`, `area_not_applied`, `light_state_not_restored`,
`settings_failed` (l'écriture d'un réglage a échoué : l'appareil reste migré), `settings_mismatch`
(valeur relue différente de la valeur écrite), `rules_not_loaded` (automatisation écrite puis refusée
par Home Assistant au rechargement).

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

Avertissements : pile faible (niveau < 5 %, seuil unique pour tous les types d'appareils ; l'état Hue `low`/`critical` ne compte que si le niveau est inconnu) — confirmation
obligatoire avant de lancer ; `connectivity_issue` (tout statut Hue autre que `connected` :
`connectivity_issue`, `disconnected`, `unidirectional_incoming`) ; appareil absent du registre HA Hue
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

Deux boucles. **Externe** : un appareil à la fois, sur clic « Migrer cet appareil » (statut
`ready`). **Interne** : les étapes `check_backup`, `remove_from_hue`, `permit_join`, `wait_join`,
`restore`, `settings`, `rules`, `verify` s'enchaînent sans clic (`running`). L'état de chaque étape
(`todo` / `active` / `done` / `failed` / `timeout` / `skipped`) et le point humain qu'elle demande
sont calculés par `runner.progress()` et envoyés au panneau dans l'état.

- `wait_join` : détection par événements (`EVENT_DEVICE_REGISTRY_UPDATED`,
  `EVENT_ENTITY_REGISTRY_UPDATED`) : appareil ZHA portant la MAC + au moins une entité, puis 3 s
  (`SETTLE`) pour laisser ZHA créer les autres. Délai 250 s (`JOIN_TIMEOUT`, jamais plus long que la
  fenêtre d'appairage ZHA de 254 s, `PERMIT_DURATION`) → statut `timeout` (journalisé en
  *warning*, pas en erreur) ; « Relancer l'appairage » rouvre l'appairage sans re-supprimer ; ce bouton (et « Réessayer » pour une étape en échec) est aussi sur la ligne de l'étape, avec le geste du modèle.
- `restore` (t480u) : l'état de la lampe (allumée/éteinte, luminosité, couleur : `color_temp_kelvin` ou
  `xy_color`) est lu sur l'entité Hue juste avant la suppression (`light_state`, gardé dans
  `item.pre_state`, jamais relu à la reprise) puis remis sur la lampe ZHA après l'appairage
  (`restore_light`) : une lampe éteinte avant la migration ne reste pas allumée après. Échec ou état
  inconnu → noté dans `item.light_restore`, l'appareil ne passe jamais en échec pour ça.
- `rules` : propositions générées depuis les behaviors Hue. Hors « pas à pas » (t478u), aucune revue :
  choix par défaut sûrs (`safe_modes`) — `missing` → créée ; `identical`, ou faite à la main sur la
  télécommande sans différence → adoptée ; `conflict` avec différence, `different` (modifiée dans HA),
  entrées d'aide manquantes → mode `keep` : rien écrit, rien désactivé, signalée dans
  `run.last_batch` (récapitulatif de fin de lot). Les entrées d'aide du lot (`batch/helpers`, noms tirés
  de Hue seulement) sont créées par le panneau au clic du lot. En « pas à pas » : statut `review` jusqu'à « Créer » ou
  « Plus tard ». Une automatisation est proposée une seule fois, à son appareil source, ou au dernier
  de ses appareils à migrer.
- Échec : `failed_step` mémorisé ; « Réessayer » reprend à cette étape.
- Progression : événement bus `hue2zha_progress` et abonnement WebSocket `hue2zha/subscribe`.

Points humains de la boucle interne (calculés par `progress()` : `human` / `auto` / `proof`) :
- `remove_from_hue` est **automatique** (DELETE via l'API du bridge, confirmé par le clic
  « Migrer ») : badge « automatique », jamais « votre confirmation » ;
- `wait_join` d'un appareil à geste (télécommande, capteur, Tap…) : appel à l'action bloquant
  (« Action requise », instructions, détection automatique avec spinner, compte à rebours).
  L'étape ne passe au vert **que** sur preuve : appareil ZHA + entité dans les registres (réel,
  `join_proof: detected`). « C'est fait — rouvrir l'appairage » relance `permit_join` mais ne
  valide rien. En simulation, l'étape attend le clic « C'est fait (simulé) » (avant : vert
  automatique au bout de 3 s) et s'affiche « simulé » (icône et couleur distinctes) ;
- `rules` : revue des automatisations (`review`).

### Points de confirmation

1. sauvegarde faite (obligatoire, sinon refus de lancer) ;
2. confirmation des piles faibles (appareils à migrer sous 5 %) ; quand « Lancer » est désactivé,
   la raison exacte est écrite à côté du bouton (et dans son `title` / `aria-label`) : appareils
   concernés avec leur pourcentage, case à cocher recopiée près du bouton et mise en évidence dans
   le plan, bouton qui mène à la correction (sauvegarde, plan, case). Même chose pour « pas de
   sauvegarde » et « plus rien à migrer » ;
3. passage en mode réel : `dry_run: false` + `confirm: "MIGRATE"` ; sinon tout est simulé ;
4. par **lot**, une seule confirmation en mode réel : un dialogue dans le panneau (pas de
   `confirm()` natif, qui ne suit pas le thème) liste les N appareils et rappelle que chacun est
   supprimé du bridge (DELETE) avant l'appairage ZHA ; il remplace aussi l'ancienne saisie
   « MIGRATE » au lancement. « Migrer les N appareils » (`run/migrate batch=all`) ou « Seulement
   … » (`batch=one`, un lot de 1) envoient `confirm_remove: true` une fois ; ensuite les appareils
   s'enchaînent sans redemander, seuls les gestes physiques arrêtent le déroulé (les automatisations
   s'appliquent avec les choix sûrs, récapitulatif à la fin). Option « Pas à pas » (décochée par
   défaut, `step_by_step`) : pause avant chaque appareil (« Migrer cet appareil », sans redemander la
   suppression déjà confirmée) et revue des automatisations de chaque appareil. « Arrêter après cet appareil » (`run/batch_stop`) termine l'appareil en
   cours puis rend la main ; un redémarrage de HA annule le lot (à reconfirmer). La simulation
   reste appareil par appareil, sans dialogue ;
5. en « pas à pas » seulement, la validation des automatisations générées. Le geste physique n'est jamais cliqué :
   il est détecté.

## Réglage Hue → équivalent HA/ZHA

Légende : **couvert** (reproduit fidèlement), **approché** (comportement voisin, dit dans les notes
de la proposition), **impossible** (signalé, rien n'est écrit).

| Réglage Hue | Équivalent HA / ZHA | Statut |
|---|---|---|
| Nom de l'appareil, pièce | `name_by_user`, zone HA (registre des appareils) | couvert |
| entity_id des entités Hue | renommage des entités ZHA (lumière, batterie, luminosité, température) | couvert |
| Entités secondaires ZHA (`*_rssi`, `*_lqi`…) | renommées d'après le nom de l'appareil | couvert |
| Entités propres à Hue (`event.*`, `*_zigbee_connectivity`) | aucune (listées « Hue seulement ») | impossible |
| Powerup « safety » | valeurs écrites telles que la sauvegarde les décrit (`on`, luminosité, mirek) dans les attributs de démarrage | couvert |
| Powerup « powerfail » / last_on_state | `start_up_on_off` = PreviousValue (0xFF), niveau 0xFF, temp. 0xFFFF (`zha.set_zigbee_cluster_attribute`, ep 11, relu après écriture) | couvert |
| Powerup custom : on/off, niveau, température | attributs ZCL de démarrage correspondants | couvert |
| Powerup custom : couleur xy | pas d'attribut de démarrage xy en ZCL : couleur précédente gardée (`powerup_color_xy_unsupported`) | impossible |
| Sensibilité du capteur de mouvement | select ZHA `motion_sensitivity` (SML001 3 niveaux, SML002+ 5 niveaux) | couvert |
| Seuils lumière du capteur (`dark_threshold`) | lux = 10^((v−1)/10000) (13678 ≈ 23,3 lx) : `numeric_state` (1 capteur) ou moyenne en modèle (plusieurs) ; ≥ 65534 = toujours sombre, pas de condition | couvert |
| Marge de luminosité (`offset`) | ignorée, seul le seuil compte (`daylight_offset_ignored`) | approché |
| Scène Hue | scène HA lumière par lumière : luminosité %×2,54, mirek → kelvin, xy, `color_mode` | couvert |
| Luminosité 0 % d'une scène | plancher de la lampe : max(3, min_dim_level×2,54) ; jamais le niveau 1 (invisible en ZHA) | couvert |
| Même créneau sur plusieurs pièces | une scène HA fusionnée (« hue2zha – Séjour+Cuisine Lecture ») | couvert |
| Scène dynamique / effets | scène fixe, effets non recréés (`dynamic_scene_static`, `scene_effects_dropped`) | approché |
| Smart scene rappelée (capteur, bouton `recall_single`) | `choose` sur ses propres créneaux, coucher du soleil compris (`sun.sun`, `sunset_needs_sun`) | couvert |
| Smart scene : `transition_duration` (ex. 60 000 ms) | c'est le passage lent d'un créneau de la smart scene au suivant **pendant qu'elle est active** (doc API Hue), pas un fondu au rappel. Recréé dans la règle de capteur : déclencheur à l'heure de début de chaque créneau (ou `sun` coucher du soleil), si les lampes ont été allumées par le capteur et sont encore allumées, scène du nouveau créneau avec `transition: 60` (ZHA : move_to_level_with_on_off, en dixièmes de seconde) | couvert |
| Smart scene dans un créneau de bouton `time_based` | scène de son premier créneau (`smart_scene_approx`) | approché |
| Bouton : appui court `time_based_extended` | scène du créneau courant ; appuis rapprochés (fenêtre input_number partagée, **2 s**) → créneau suivant ; `with_off` : un appui sur lampes allumées hors fenêtre éteint, sans `with_off` On n'éteint jamais ; déclencheur `remote_button_short_press` seul | couvert (validé RDM005 + RWL021) |
| Index de scène | input_number partagé par toutes les télécommandes des mêmes lampes (`hue2zha <pièces> index scene`, max 19, lu avec `i if 0 <= i < n`) | couvert (validé) |
| RWL02x On : double appui | ZHA `remote_button_double_press` → deux scènes plus loin (comme deux appuis rapprochés) | couvert (validé) |
| RWL02x Off `all_off` | bascule : allumé → tout éteint ; éteint → dernière scène (index partagé), sinon celle du créneau (`rwl_off_toggle`) | couvert (constaté sur la vraie télécommande, le backup dit seulement `all_off`) |
| RWL02x +/− `on_repeat` `dim_up`/`dim_down` | appui court = un cran de 15 %, maintien = crans répétés (long_press répété par ZHA) ; montée `brightness_step_pct` sur les lampes allumées (ou toutes) ; descente lampe par lampe, plancher 3 | couvert (validé) |
| Bouton : appui long `dim_alternate` | baisse d'abord, alternance à chaque relâchement (input_boolean sans `initial`), retour à la baisse après un appui court ou 10 s ; plancher 3 | couvert (validé) |
| Bouton : `all_off`, `home_off`, `do_nothing` | `light.turn_off` des lampes de la règle / de toutes les lampes de la maison pilotables ; rien | couvert |
| Bouton : `recall_single(_extended)` | scène, ou `last_on` = `light.turn_on` sans données (HA rallume avec le dernier état) ; `with_off` = bascule | couvert |
| Bouton : `scene_cycle_extended` | allumé → scène suivante de la liste, éteint → reprend à la première (`scene_cycle_restart_approx`). Index propre au bouton (`hue2zha <bouton> index cycle`) quand la liste diffère des créneaux, pour ne pas décaler l'index partagé des autres télécommandes | approché (reprise à la première : constat de Thomas sur le Tap séjour, non documenté par Hue) |
| Bouton resté sur Hue (Tap Green Power…) | déclencheur `hue_event` (appareil HA trouvé par identifiant Hue dans le registre) ; seules les lampes migrées sont pilotées, le bridge garde les autres | couvert |
| Règle de capteur : créneaux, extinction après N min | mouvement sur n'importe quel capteur (service_group : tous ses capteurs) → scène du créneau ; extinction quand chaque capteur est sans mouvement depuis le délai du créneau courant (temps écoulé depuis le dernier changement du capteur revenu au calme en dernier), vérifié à la fin de chaque minuterie (`no_motion_N`) et au début de chaque créneau (`slot_start`, quand les délais diffèrent) : avec des créneaux 08:00 (4 min) et 23:00 (2 min), un mouvement fini à 22:57 éteint à 23:00, avec les étapes d'extinction du créneau courant, une seule fois ; mode `queued` | couvert |
| Capteur et lampes allumées à la main | input_boolean « allumé par le capteur » : le capteur n'allume que si aucune lampe de la règle n'est allumée (une lampe coupée au mur, `unavailable`, ne bloque pas) et qu'il fait sombre, n'éteint que ce qu'il a allumé ; remis à zéro quand plus aucune n'est allumée (éteinte à la main ou coupée) (`motion_manual_lights`) | approché (comportement Hue documenté, non vérifié ici) |
| Pré-extinction (avertissement avant extinction) | 30 s avant l'extinction (délai > 30 s, extinction par `light.turn_off`), si les lampes ont été allumées par le capteur : luminosité divisée par 2, plancher 3 (déclencheur `pre_off_N` du délai du créneau courant, ou début de créneau ; une seule fois, celle du capteur revenu au calme en dernier). Un mouvement pendant ces 30 s rappelle la scène du créneau en cours ; hors pré-extinction, un mouvement sur une lampe déjà allumée par le capteur ne change rien. Constaté sous Hue : une mise à jour de la lampe 30 s avant chaque extinction (t479u) ; que ce soit une baisse de moitié est une hypothèse | approché |
| Réveil (wake-up), désactivé sur Hue | automatisation générée `disabled` : heure + jours, minimum puis fondu jusqu'à `end_brightness` en `fade_in_duration`, extinction après `turn_lights_off_after` ; listée, jamais créée ; style « sunrise » sans couleurs (`wake_up_sunrise_approx`) | listé |
| Règles désactivées sur Hue (tous types) | générées avec `disabled`, hors revue d'exécution, jamais créées (`hue_rule_disabled`) | listé |
| Quitter le domicile (recette, présence) | non recréé : listé dans les restes du bridge (`leaving_home_unsupported`) | non couvert |

### Création idempotente et adoptive (`audit.py`)

Avant d'écrire, chaque automatisation générée est comparée à ce qui existe dans Home Assistant
(`automations.yaml`, `scenes.yaml`, états des entrées) :
- **même id** → identique (rien à faire) ou différente (« Mettre à jour », diff YAML affiché) ;
- **autre automatisation déclenchée par la même télécommande** (déclencheur `device`, `zha_event`
  par `device_id` ou IEEE, entrée de blueprint = id de l'appareil ZHA ; ex. faites à la main
  `hue2zha_bouton_bureau`, blueprint `hue2zha_variateur_bureau`) ou, pour un capteur, déclenchée
  par le même `binary_sensor` (déclencheur `state`, `trigger:` ancien format compris) **et** qui
  pilote une lampe de la règle (nommée dans ses actions ou dans une scène qu'elle rappelle ; une
  simple notification n'est pas un conflit) → **conflit** : rien n'est écrit sans choix. Une
  automatisation désactivée (éteinte, ex. après « Remplacer ») est listée mais ne fait pas de
  conflit, et n'est jamais adoptée. « Adopter » garde la vôtre telle quelle (comptée comme faite),
  « Mettre à jour » la réécrit sous **son** id avec **vos** entrées d'aide (même rôle reconnu par
  la fin du nom : `…_index_scene`, `…_fenetre_cycle`) ; jamais une automatisation de blueprint
  (son `use_blueprint` serait perdu) ni quand deux automatisations actives tirent déjà sur la
  télécommande (`update_blocked` : `blueprint` / `several`, seuls Adopter / Remplacer restent).
  « Remplacer » écrit la générée et **désactive** (sans supprimer) les autres. Deux
  automatisations actives ou plus sur la même télécommande sont signalées ;
- **scènes** : les entités ajoutées par l'utilisateur (ex. lampe corner) sont conservées par
  Créer / Mettre à jour ; « Remplacer » les liste dans la confirmation avant de les retirer.
  Les écarts d'attributs sont affichés (tolérance luminosité ±1, kelvin ±10, xy ±0,002).

Dans la boucle interne, un conflit ne bloque pas : rien n'est écrit pour cette automatisation,
l'appareil finit avec `rules.status = conflict`, et le choix se fait dans « Automatisations des
appareils migrés ». Relancer donne les mêmes fichiers (même id, `_write_by_id`). Après le
rechargement, seules les automatisations chargées par Home Assistant (entité présente et non
`unavailable`) sont dans `created` ; celles qu'il a rejetées sont dans `not_loaded`.

### Audit d'une sauvegarde (même ancienne)

Section « Audit : sauvegarde vs Home Assistant actuel » : choisir une sauvegarde de
`/config/hue2zha/backups` ou importer un fichier JSON (`backup/import` : validé, clés retirées,
copié dans le dossier). `audit/run` n'utilise **que** la sauvegarde (pont vide ou absent possible) :
- appareils : dans ZHA / encore sur Hue / absent ; nom et pièce comparés à la vue HA de la
  sauvegarde ; réglages de démarrage et sensibilité comparés aux états des entités de
  configuration ZHA (`start_up_on_off`, `start_up_current_level`, `start_up_color_temperature`,
  `motion_sensitivity` ; dernière valeur lue par ZHA, pas de lecture Zigbee ici) ;
- automatisations et scènes que la sauvegarde produit pour les appareils déjà dans ZHA :
  manquant / identique / différent / conflit, avec les mêmes actions (Créer / Adopter / Mettre à
  jour / Remplacer, `audit/apply`) ;
- objets `hue2zha*` présents dans HA que la sauvegarde ne produit pas.
`plan/generate {backup_id}` construit le plan depuis la sauvegarde seule (`source: backup`).

Les entrées d'aide (input_number, input_datetime, input_boolean) sont créées par le panneau via
l'API standard des entrées (comme Paramètres > Entrées), seulement si elles manquent, sans valeur
`initial` ; le serveur refuse de créer l'automatisation tant qu'elles manquent (`helpers_missing`).
Les modèles Jinja lisent les input_number avec `| float(..) | int(..)` (`'4.0' | int(0)` vaut 0 dans HA).
Les scènes visent les entity_id finaux : entités ZHA après renommage, entités Hue actuelles (registre).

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
