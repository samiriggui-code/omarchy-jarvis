# La bibliothèque des appareils de Jarvis

Une **fiche par modèle** (ou par famille, `generique = true`, en repli) : ce qu'est l'appareil, comment Jarvis le
reconnaît sur le réseau, ce qu'il peut en faire, et sa fiche technique. Le cockpit Maison de la tablette (et Jarvis)
affiche la fiche de chaque machine **réellement connectée** qu'il identifie ; les fiches sans appareil restent en
réserve (vue « Bibliothèque »). Lu par `bibliotheque.py` (à côté) ; réuni au réseau et à Home Assistant par `inventaire.py`.

Règles : pas d'adresse IP, de prénom, de numéro de série ni de secret dans une fiche. Une fiche dit la vérité : une
caractéristique douteuse n'y entre pas. Fichiers : `fiches/<famille>/<id>.toml`.

Une référence donnée par le propriétaire pour SON appareil va dans `~/.config/jarvis/references_appareils.toml`
(`"nom sur le réseau" = "id de la fiche"`) : le fichier est local, ces noms portent des prénoms.

Les appareils que le propriétaire déclare lui-même vont dans `~/.config/jarvis/mes_appareils.toml` (local aussi) : ils restent dans la
maison même débranchés, et gardent le nom choisi.

```toml
[[appareil]]
nom = "Caméra du salon"
fiche = "ezviz_h6c_2k"
piece = "Salon"                          # facultatif
reseau = ["nom exact sur le réseau"]     # facultatif : pour la reconnaître quand elle est connectée
usb = "LGE_AN-VC500"                     # facultatif : une caméra branchée au PC
```

## Format

```toml
id = "apple_tv_4k_2017"                  # = nom du fichier
nom = "Apple TV 4K (1re génération)"
fabricant = "Apple"
famille = "apple_tv"                     # le dessin et l'écran : voir FAMILLES ci-dessous
categorie = "multimedia"                 # multimedia securite eclairage climat ouvrants electromenager energie reseau informatique mobiles capteurs
generique = false                        # true : fiche de repli d'une famille (« Téléphone Android »)
annee = 2017                             # facultatif
photo = "apple_tv_4k_1"                  # facultatif : ~/.config/jarvis/tablette/appareils/<photo>.png (hors dépôt)
modele_3d = "sketchfab:dcea0dc1…"        # facultatif
resume = "Une phrase : ce que c'est, à quoi il sert à la maison."

[identifier]                             # PREUVES — la fiche qui en réunit le plus gagne ; une seule exacte suffit
mdns_modele = ["AppleTV6,2"]             # valeur exacte d'un champ TXT mDNS : model= am= rpMd= md= ty= product= device_type= box_model= name=
mdns_service = ["_airplay._tcp"]         # services mDNS annoncés (faible)
ha_modele = ["Apple TV 4K"]              # modèle Home Assistant (sous-chaîne, casse ignorée)
ha_fabricant = ["Apple"]
ha_integration = ["apple_tv"]            # domaine de l'intégration Home Assistant (identifiers)
fabricant_reseau = ["Apple"]             # fabricant de la carte réseau (OUI), sous-chaîne
nom_modele = ["Galaxy-Note20-5G"]        # le nom d'usine que l'appareil garde sur le réseau, propre à ce modèle
nom_reseau = ["appletv"]                 # nom d'hôte (lettres et chiffres seuls, minuscules), sous-chaîne
type_reseau = ["multimedia_device"]      # type d'hôte de la Freebox : smartphone tablet workstation laptop television multimedia_device freebox_player printer networking_device repeater ip_camera nas car watch other
oui = ["40:CB:C0"]                       # préfixes d'adresse matérielle, si propres au modèle
paquet_ha = ["jarvis_ecran_salon"]       # le paquet Home Assistant DE JARVIS qui définit ses entités (preuve exacte)

[pilotage]
niveau = "pilotable"                     # pilotable | partiel | lecture | non_pilotable
voies = ["Home Assistant — intégration Apple TV", "AirPlay"]
note = "Ce que Jarvis fait et ne fait pas avec cet appareil."
raccorder = "Ce qu'il faut faire pour que Jarvis le pilote (s'il ne le pilote pas encore)."

[[action]]                               # chaque possibilité = un bouton
cle = "allumer"
libelle = "Allumer"
groupe = "Alimentation"                  # Alimentation · Lecture · Volume · Navigation · Applications · Réseau · Maintenance · Réglages · Sécurité…
icone = "power"                          # power play pause stop next prev plus moins mute home menu up down left right ok refresh moon sun wifi lock unlock print camera mic fan thermo apps search info
voie = "ha"                              # ha : service Home Assistant sur l'entité du domaine · jarvis : une phrase dite à Jarvis · appareil : faisable sur l'appareil seulement (affiché, non pilotable)
domaine = "media_player"                 # voie ha
service = "turn_on"                      # voie ha
donnees = { }                            # voie ha, facultatif (ex. { command = "home" } pour remote.send_command)
entite = ["redemarr", "reboot"]          # voie ha : QUELLE entité du domaine (motifs dans son identifiant ou son nom). Obligatoire
                                         # dès que l'appareil peut en avoir plusieurs (button, select, number, switch) : sinon,
                                         # s'il y en a plusieurs, le bouton reste inactif. Un select_option ne vise que les
                                         # select qui proposent son option.
demande = "lance YouTube sur {nom}"      # voie jarvis ; {nom} = le nom de l'appareil
confirmer = false                        # true : écran de confirmation avant
critique = false                         # true : jamais depuis la tablette (paiement, serrure, alarme…)

[[parametre]]                            # réglages de l'appareil
libelle = "Résolution de sortie"
voie = "appareil"                        # ha | jarvis | appareil
domaine = "select"                       # voie ha : l'entité du domaine qui le règle
description = "4K SDR/HDR, 1080p… (Réglages › Vidéo et audio)"

[caracteristiques]                       # fiche technique, dans l'ordre
"Processeur" = "Apple A10X Fusion"
"Vidéo" = "2160p, HDR10, Dolby Vision"
```

FAMILLES : tv box apple_tv routeur repeteur lave_linge seche_linge lave_vaisselle refrigerateur four imprimante serveur
ordinateur portable nas tablette telephone montre camera sonnette interphone alarme serrure thermostat radiateur climatiseur
ventilateur lumiere prise interrupteur volet store portail garage capteur detecteur enceinte assistant console
aspirateur solaire compteur borne voiture passerelle capteur.
