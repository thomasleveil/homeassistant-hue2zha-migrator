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
3. **Exécution**, en deux boucles :
   - **par appareil** : une carte « Appareil N/M » (icône, nom, pièce, type, méthode d'appairage)
     avec « Migrer cet appareil » / « Passer », et la file (faits ✓ / ensuite) ;
   - **par étape** : un stepper (vérifier la sauvegarde → supprimer du bridge Hue → ouvrir
     l'appairage → appairage détecté → nom/pièce/entity_id → réglages Hue → automatisations →
     vérification), une icône par étape : à faire, en cours (spinner), fait (check verte),
     échec (croix rouge + Réessayer/Passer).

   Les étapes automatiques s'enchaînent seules. Il n'y a que deux points humains : le clic
   « Migrer cet appareil » (en réel il confirme la suppression : DELETE sur le bridge Hue, après quoi
   l'intégration Philips Hue retire d'elle-même l'appareil HA et ses entités) et le geste physique
   (reset d'un capteur…), **détecté automatiquement** : l'appairage est vu par les événements des
   registres (appareil ZHA + première entité, puis 3 s), avec compte à rebours (250 s, la durée
   pendant laquelle ZHA garde l'appairage ouvert).
   Délai dépassé : « Relancer l'appairage » (rouvre l'appairage, ne supprime rien une 2e fois) ou Passer ; le bouton est en haut de la carte et sur la ligne de l'étape, avec le geste du modèle rappelé.
   Les automatisations générées (boutons, capteurs, scènes) s'appliquent seules pendant un lot,
   sans jamais remplacer les vôtres : nouvelles créées, identiques adoptées, une des vôtres différente
   (ou modifiée) gardée telle quelle et signalée ; récapitulatif à la fin du lot avec « Réviser les
   automatisations ». Avec l'option « Pas à pas » du dialogue de lot : pause avant chaque appareil
   et revue par appareil (résumé + YAML) : « Créer ces automatisations » ou « Plus tard ».
   **Simulation (dry-run) par défaut** : rien n'est écrit, l'appairage est simulé en quelques
   secondes. Le mode réel demande de décocher la simulation et de taper `MIGRATE`.

**Barre de statut.** Collée en haut dès qu'une exécution existe (non numérotée) : bandeau
SIMULATION (bleu) / MODE RÉEL (rouge), statut, progression x/N, appareil en cours avec un
mini-stepper, compte à rebours et les boutons utiles maintenant.

Chaque bouton n'est actif que dans l'état où il a un sens, et son infobulle dit ce qu'il fait et,
s'il est grisé, pourquoi :

| Statut | Actifs | Explication |
|---|---|---|
| inactif / terminé | Lancer | rien n'est en cours |
| attend votre clic | Migrer cet appareil, Passer | après Lancer, après chaque appareil, après un redémarrage de HA |
| en cours | Arrêter d'attendre (pendant l'appairage seulement) | les étapes s'enchaînent seules |
| appairage non détecté | Relancer l'appairage (haut de carte ou ligne de l'étape), Passer | rien n'est supprimé une 2e fois ; Passer demande une confirmation : l'appareil n'est plus sur Hue et pas encore dans ZHA |
| automatisations à valider (pas à pas seulement) | Créer ces automatisations, Plus tard | une validation par appareil |
| échec | Réessayer (reprend à l'étape en échec), Passer | |

**Appareils déjà migrés.** « Réappliquer les réglages Hue » réécrit les réglages de la sauvegarde
(comportement au rallumage, sensibilité du capteur) ; « Automatisations des appareils migrés »
liste et (re)crée les automatisations générées. Les pièces/zones Hue vidées, les scènes Hue
orphelines et les automatisations Hue non recréées (ex. « Quitter le domicile ») sont listées.

**Règles Hue recréées** (détail et statut couvert/approché dans `docs/design.md`) : boutons
(créneaux horaires, cycle par appuis rapprochés dans une fenêtre de 2 s, index de scène partagé
par les télécommandes des mêmes lampes), variateurs RWL02x (On = créneau/cycle + double appui,
Off = bascule, +/− = cran de 15 % et maintien, plancher 3), Tap Green Power resté sur Hue
(`hue_event`), `last_on`, `home_off`, cycle de scènes, capteurs de mouvement (seuil de
luminosité, scène par créneau dont smart scenes avec coucher du soleil, délai d'extinction par
créneau, lampes allumées à la main laissées tranquilles, groupes de capteurs). Les règles
désactivées sur Hue (réveils…) sont listées « désactivée sur Hue » et ne sont jamais créées.

**Pas de doublon, audit d'une sauvegarde.** Avant de créer une automatisation, le panneau regarde
ce qui existe déjà : une automatisation faite à la main (ou un blueprint) sur la même télécommande
n'est jamais doublée ; on choisit « Adopter » (garder la vôtre), « Mettre à jour » (réécrite sous
son id, avec vos entrées d'aide, diff affiché) ou « Remplacer » (la générée, les autres
désactivées). Les entités ajoutées à une scène (ex. une lampe en plus) sont gardées, sauf
« Remplacer » qui les liste avant. La section « Audit » compare une sauvegarde, même ancienne ou
importée (fichier JSON), avec Home Assistant actuel (appareils, nom, pièce, réglages,
automatisations, scènes), sans lire le pont : utile quand le pont est déjà vide. Elle peut aussi
générer le plan depuis cette sauvegarde.

**Thème sombre.** Toutes les couleurs viennent du thème Home Assistant (clair et sombre) ; un test
headless vérifie le contraste WCAG AA de chaque texte dans les deux thèmes.

**Simulation séparée.** Une simulation travaille sur une copie du plan : le plan réel n'est jamais
marqué « commencé ». « Terminer la simulation » l'abandonne ; décocher Simulation puis Lancer la
termine et lance la vraie migration ; Régénérer reste possible. Seul un vrai run commencé bloque
Régénérer : « Réinitialiser le plan » (avec confirmation) oublie le plan et l'exécution sans rien
annuler sur les appareils, puis on régénère depuis l'état réel. Chaque message d'erreur dit quoi
faire et propose le bouton correspondant.

**Migrer une seule pièce.** Le tableau du plan est regroupé par pièce (dans l'ordre du plan).
Chaque en-tête de pièce a un compteur (`3/5 à migrer`), une case « tout inclure / tout exclure »
(à trois états : cochée, décochée, ou mixte quand la pièce est partiellement sélectionnée) et un
bouton « Migrer seulement cette pièce » qui exclut tous les autres appareils. Ces raccourcis ne
touchent jamais aux appareils déjà commencés ni aux exclus d'office (Green Power, déjà dans ZHA) ;
la sélection est enregistrée dans le plan (`.storage/hue2zha`) et survit à un redémarrage.

### Icônes Hue (facultatif)

Si [hass-hue-icons](https://github.com/arallsopp/hass-hue-icons) est installé (HACS, ressource
frontend), le panneau affiche les icônes des produits Hue (`hue:bulb-sultan`, `hue:dimmer-switch`,
`hue:motion-sensor`, `hue:tap`…) ; sinon il se replie sur des icônes `mdi:` standard. La
détection se fait dans le navigateur (`window.customIcons.hue`).

hass-hue-icons est sous licence **CC BY-NC-SA 4.0** : ce dépôt n'en embarque ni les SVG ni le JS,
il ne référence que des noms d'icônes (`custom_components/hue2zha/icons.py`, correspondance par
model_id puis product_archetype puis type d'appareil). `scripts/check_hue_icon_names.py`
revérifie ces noms contre la version publiée (téléchargée en mémoire, jamais enregistrée).

## Signaler un problème / donner les logs à un agent IA

Chaque opération est journalisée dans `/config/hue2zha/logs/hue2zha.jsonl` (JSON Lines, un objet
par ligne ; rotation à 2 Mo, 5 fichiers `.1`…`.5` gardés). Chaque ligne a un horodatage ISO (UTC),
la session HA, un numéro d'ordre et selon l'opération : `run_id`, appareil, étape, entrée/sortie,
durée (`duration_ms`), `ok`, l'erreur et sa traceback, le mode (`dry_run`). Sont journalisés : les
commandes du panneau (`op: "ws"`), les événements d'exécution (`run`), chaque étape de migration
(`backend`), chaque appel au bridge Hue (`bridge_api` : méthode, ressource, résultat), à ZHA
(`zha_api`) et aux registres HA (`ha_api`), les erreurs vues dans le navigateur (`client`, ex. délai
dépassé), et au démarrage les versions (HA, hue2zha, intégrations Hue/ZHA, Python, aiohue, zha,
zigpy, bellows…). Les clés Hue, jetons et mots de passe sont masqués avant écriture.

Dans le panneau, **« Exporter un rapport de diagnostic »** télécharge un zip : journaux, plan,
état, versions et un `README.txt`. Par défaut les adresses MAC/IEEE, identifiants (Hue, HA) et
adresses IP sont remplacés par des jetons stables (`mac-1`, `uuid-2`, `id-3`, `ip-1` — la même valeur
a le même jeton dans tous les fichiers) ; les noms d'appareils et de pièces sont gardés.

- **Issue GitHub** : ouvrir une issue avec le modèle « Bug report » et y joindre le zip.
- **Agent IA** : lui donner le zip en demandant de lire `logs/*.jsonl` en partant de la fin, de
  repérer les lignes `"ok": false` / `"level": "error"` et de les relier à `plan.json` et `state.json`.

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
