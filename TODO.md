# TODO

## Avant migration
- [x] **Avertir des batteries faibles** avant de lancer la migration : lister les appareils sur pile sous un seuil (relevé du 30/11/2026 : dimmer cuisine 2 %, Smart button petite chambre 1 %, Smart button chambre (2) 1 %) et demander confirmation / remplacement avant de continuer. Risque (hypothèse) : ré-appairage qui échoue avec une pile trop faible.

## Ordre de migration (plan + boucle)
Source : [guide communautaire HA](https://community.home-assistant.io/t/migrating-from-a-philips-hue-bridge-to-the-zha-zigbee-home-automation-integration/620862)

- [x] **Pièce par pièce, en partant du coordinateur ZHA vers l'extérieur**, en gardant un équilibre secteur / pile sur l'ancien et le nouveau réseau.
- [x] **Routeurs d'abord** : migrer d'abord la plupart des appareils sur secteur connus comme routeurs Zigbee, en commençant par les plus proches du coordinateur, pour construire l'ossature du nouveau maillage.
  - Ne sont PAS routeurs (connu de la communauté) : ampoules Sengled, variateurs/interrupteurs sans neutre (2 fils), la plupart des interrupteurs Zemismart.
- [x] **End devices (pile) ensuite, mais pas tout à la fin** : une fois toutes les ampoules retirées de Hue, les capteurs/boutons restants deviennent « Not accessible » s'il ne reste aucun appareil secteur à portée ; il faudrait alors les passer en appairage autrement. → intercaler les appareils sur pile d'une pièce dès que ses routeurs (ou ceux d'à côté) sont passés côté ZHA, et garder des routeurs Hue à portée de ceux qui restent.
- [ ] **Appairer sur place** : en cas d'échec, ne PAS rapprocher l'appareil du coordinateur ; appairer là où il sera utilisé (bonne pratique générale).
- [ ] Données nécessaires : position des pièces par rapport au coordinateur (à demander à l'utilisateur, ou une distance/ordre de pièces en config), rôle routeur/end device (déductible : secteur = routeur probable, pile = end device, Tap = Green Power).

## Méthodes de mise en appairage à proposer (invite à l'utilisateur)
- [x] Suppression dans Hue (API, codée derrière le mode réel ; à valider sur matériel) → mode appairage.
- [x] **Appareils Hue sur pile** : bouton reset (trou d'aiguille) — capteur de mouvement : au dos, en haut ; autres : dans le compartiment pile ; capteur extérieur : bouton au dos (le décrocher du mur). Maintenir 10 s jusqu'à LED verte puis clignotement orange/vert.
- [x] **Ampoules** : avec un dimmer Hue, lampe allumée, dimmer collé à l'ampoule, maintenir haut + bas ~10 s jusqu'au clignotement.

## Reste à faire (outil générique, après l'incrément du 30/11/2026)
- [ ] **Valider sur matériel, avec un seul appareil peu important** : `DELETE clip/v2/resource/device/<id>`
      (supporté ? l'ampoule se remet-elle bien en usine ?), `zha.permit`, détection de l'arrivée, reprise.
      Le mode réel n'a été testé que contre des mocks.
- [ ] Remplacer le polling d'arrivée ZHA par l'événement `zha_event`/registre (device_registry_updated).
- [ ] Conflits d'entity_id : l'ancienne entité Hue occupe encore l'id → proposer de la supprimer
      (aujourd'hui : signalé en « conflicts », à faire à la main).
- [ ] Réordonner les pièces directement (aujourd'hui : appareil par appareil) et saisir la
      distance des pièces au coordinateur.
- [ ] Options (délai d'appairage, seuil de pile) dans un options flow.
- [ ] Green Power (Hue Tap) : vérifier l'état du support dans zigpy/ZHA ; aujourd'hui exclu.
- [ ] Conversion assistée des behaviors (boutons, capteurs) et scènes Hue en automatisations /
      blueprints HA, scènes HA.
- [ ] Restaurer depuis une sauvegarde (réappairage Hue guidé) ; import d'une sauvegarde.
- [ ] Traduire les événements du journal dans le panneau ; tests frontend automatisés (seulement
      un essai headless manuel pour l'instant).
- [ ] Empaquetage HACS (`hacs.json`), release.
