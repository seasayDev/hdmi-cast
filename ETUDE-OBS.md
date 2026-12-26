# Étude OBS Studio — et ce que HDMI Cast en a retenu

> Objectif : comprendre comment OBS Studio capture, met à l'échelle, recadre et diffuse une
> source vidéo HDMI→USB (dongle UVC / V4L2) avec son audio, puis en tirer une application
> locale dédiée, plus légère et plus directe, pour diffuser un Firestick sur un écran HDMI.

## 1. Méthode

- Dépôt officiel OBS Studio cloné dans `/tmp/opencode/obs-study/obs-studio`,
  commit `1aa92f2402ef4ef79c867e412a57ddc2f344e276` (23 décembre 2026), sans compilation :
  l'étude est une lecture ciblée du code source (C/C++/Qt) des parties utiles.
- Fichiers principaux consultés :
  - `plugins/linux-v4l2/v4l2-input.c`, `v4l2-decoder.c`, `v4l2-udev.c`, `v4l2-helpers.c`
  - `libobs/obs.h` (API asynchrone, monitoring audio)
  - `plugins/obs-filters/crop-filter.c`
  - `frontend/widgets/OBSProjector.cpp`, `frontend/widgets/OBSBasic_Projectors.cpp`
  - `frontend/widgets/OBSBasic_Preview.cpp`, `OBSBasicPreview.cpp`
- L'environnement cible (Fedora 45, GNOME Wayland, GStreamer 1.28, GTK 4.24) a été testé
  directement : OBS n'est pas installé et n'est pas nécessaire à l'exécution de HDMI Cast.

## 2. Architecture d'OBS : ce qui compte pour notre cas

OBS est construit autour d'un **cœur `libobs`** (graphe de sources → scènes → sorties,
rendu OpenGL) et d'un **frontend Qt** (prévisualisation, projecteurs, docks). Pour diffuser
une clé HDMI branchée sur un dongle USB, OBS mobilise quatre briques :

| Brique | Implémentation OBS | Rôle |
|---|---|---|
| Capture vidéo | `linux-v4l2` (plugin `v4l2-input.c`) | ouvre `/dev/videoN`, négocie le format V4L2, lit les images dans un thread dédié |
| Audio | source ALSA/PulseAudio séparée + *monitoring* | capture le son du dongle (souvent l'audio HDMI embarqué) et l'envoie à une sortie |
| Cadrage | transformation d'item de scène + filtre « Recadrage » | recadre, met à l'échelle, positionne la source dans le canevas |
| Sortie plein écran | « Projecteur » (`OBSProjector`, Qt) | affiche directement une source en plein écran sur un moniteur choisi |

Tout le reste (scènes multiples, transitions, streaming RTMP, enregistrement, filtres,
plugins, mode studio) n'est pas nécessaire pour un simple « relais HDMI → écran ».

## 3. Capture V4L2 telle que OBS la pratique

### 3.1 Thread et cadence de lecture

`v4l2-input.c` lance un thread de capture par source (`v4l2_thread`). Le débit de la source
est lu dans les réglages (`v4l2_unpack_tuple(&fps_num, &fps_denom, data->framerate)`), puis :

- **délai d'attente** : `timeout_usec = (1000000 * timeout_frames) / ffps`, avec
  `timeout_frames` par défaut à **5** (réglable de 2 à 120) ;
- **`select()`** sur le descripteur V4L2 ; en cas de dépassement (`r == 0`) OBS journalise
  « select timed out », demande un `VIDIOC_LOG_STATUS` et, si l'option **`auto_reset`** est
  active, réinitialise la capture (`v4l2_reset_capture`) avant de continuer ;
- **`VIDIOC_DQBUF`** (mémoire `V4L2_MEMORY_MMAP`), avec gestion de `EAGAIN` ;
- les tampons marqués **`V4L2_BUF_FLAG_ERROR`** sont remis en file sans être décodés ;
- l'horodatage de la première image sert d'origine (`out.timestamp -= first_ts`) ;
- **`VIDIOC_QBUF`** remet immédiatement le tampon à disposition du pilote.

Leçon retenue : une capture USB ne doit jamais bloquer indéfiniment sur une image ; il faut
un délai de garde et un mécanisme de reprise. HDMI Cast s'appuie sur GStreamer (`v4l2src`)
pour la lecture V4L2 et surveille l'âge de la dernière image (`frame_age`) dans l'interface ;
en cas de coupure ou d'erreur (`Gst.MessageType.ERROR`, EOS), il arrête puis relance
automatiquement le pipeline si « Reconnexion automatique » est cochée.

### 3.2 Formats : brut ou MJPEG

OBS énumère les formats V4L2 (`VIDIOC_ENUM_FMT`) et accepte :

- les formats bruts reconnus par `v4l2_to_obs_video_format()` (YUYV, UYVY, NV12, I420, etc.) ;
- **MJPEG** (et H.264) : les images sont décodées par FFmpeg (`v4l2-decoder.c`,
  `avcodec_find_decoder(AV_CODEC_ID_MJPEG)`), puis publiées comme images OBS.

Leçon retenue : sur un dongle **USB 2.0** (480 Mb/s), le flux brut 1080p (YUYV ≈ 1 Gb/s)
ne passe pas ; c'est le **MJPEG** qui permet le 1080p (30 ou 60 i/s) car le dongle compresse
en matériel. Sur **USB 3**, le flux brut (NV12 en priorité) évite le décodage et la latence
associée. HDMI Cast automatise exactement ce choix dans `devices.choose_optimal_mode()` :

1. résolution : 1920×1080 d'abord, puis 2560×1440, 3840×2160, 1280×720, puis le reste
   (les résolutions < 640×360 sont écartées s'il existe mieux) ;
2. cadence : parmi 60, 50, 30, 25, 24 i/s (23,5–61 i/s), la plus proche d'une cadence
   préférée ;
3. format : **MJPEG d'abord sur USB 2.0** (ou débit inconnu), **brut d'abord sur USB 3**
   (`NV12`, `YUYV`, `UYVY`, …) ;
4. `jpegdec` est inséré dans le pipeline uniquement pour MJPEG ; `videoconvert` normalise
   ensuite en `NV12` (seul format accepté sans copie par `gtk4paintablesink`).

### 3.3 Buffering, latence et mise à l'échelle

- Réglage V4L2 **`buffering`** (vrai par défaut) : OBS appelle
  `obs_source_set_async_unbuffered(data->source, !buffering)`. Décochez « Use Buffering »
  pour supprimer la file d'attente asynchrone de libobs et réduire la latence, au prix
  d'une moindre tolérance aux à-coups.
- OBS rend la source à la résolution du **canevas vidéo** (souvent 1920×1080 ou 1280×720) ;
  la **prévisualisation** est calculée à part (`previewScale` dans `OBSBasic_Preview.cpp`)
  pour n'afficher qu'une version réduite, sans changer la qualité de la sortie.
- Le projecteur affiche la source ou le rendu du canevas en plein écran, à la résolution
  du moniteur cible.

Leçon retenue pour HDMI Cast :

- un seul flux décodé, partagé entre l'aperçu et l'écran de diffusion sous forme de
  `Gdk.Paintable` (`gtk4paintablesink`) : le cadrage est appliqué **à l'affichage**
  (matrice affine au moment du `snapshot`), donc zoomer/recadrer/déplacer ne redémarre
  jamais le pipeline ;
- latence minimale : `v4l2src do-timestamp=true`, conversion `NV12`, **file fuyante de
  2 tampons** (`queue leaky=downstream max-size-buffers=2`), `gtk4paintablesink sync=false
  max-lateness=-1 qos=false` — les images en retard sont jetées au lieu de s'accumuler ;
- audio : `pulsesrc buffer-time=200000 latency-time=20000` (200 ms de tampon, 20 ms de
  latence), file de 24 tampons, délai A/V réglable par `identity ts-offset` (±2 s en ms) ;
- qualité : `jpegdec` décode le MJPEG matériel du dongle en logiciel (multithreadé) ;
  `videoconvert` fait la conversion finale vers NV12. Aucun ré-encodage : la qualité est
  celle de la source.

### 3.4 Hotplug (branchement à chaud)

OBS utilise **libudev** (`v4l2-udev.c`) : le plugin s'abonne aux événements du noyau et
reconnecte automatiquement la source lorsqu'un dongle est débranché/rebranché (option
« Use Buffering » mise à part, OBS journalise « You can't reconnect devices » s'il est
compilé sans libudev).

HDMI Cast n'a pas de dépendance à libudev : il interroge `/sys/class/video4linux/video*`
toutes les **1,5 s** (`quick_signature()` : nom du nœud + présence de `/dev/videoN`), sans
ioctl pendant la lecture. Un changement de signature déclenche un nouveau scan
(`scan_devices()`), la mise à jour de la liste des dongles, et la reconnexion si le dongle
sélectionné réapparaît (clé stable `usb:vendor:produit:numéro de série`, ou `chemin USB`,
ou à défaut `v4l2:nom:/dev/videoN`).

## 4. Audio : capture, écoute, synchronisation

### 4.1 Ce que fait OBS

Dans OBS, le son d'une source est géré par `libobs` (`obs_source_set_monitoring_type`) avec
trois modes (`libobs/obs.h`, `enum obs_monitoring_type`) :

| Mode OBS | Effet |
|---|---|
| `OBS_MONITORING_TYPE_NONE` | aucun son vers les sorties ; la source est muette |
| `OBS_MONITORING_TYPE_MONITOR_ONLY` | le son est envoyé uniquement à la sortie d'écoute (monitoring) |
| `OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT` | le son est envoyé à la sortie d'écoute **et** dans la sortie d'enregistrement/diffusion |

Les sources audio OBS sont distinctes des sources vidéo : pour un dongle HDMI→USB, l'audio
HDMI est exposé par le noyau comme une carte USB (source PulseAudio/PipeWire « USB Video
Analog Stereo » ou « USB Audio »), tandis que la vidéo est un nœud V4L2.

### 4.2 Ce que fait HDMI Cast

- Découverte des sources et sorties via `/usr/bin/pactl -f json list sources|sinks`
  (compatible PulseAudio et PipeWire, présent sur Fedora) ; les moniteurs de sortie sont
  exclus de la liste des sources de capture.
- **Devinette de la source du dongle** (`audio.guess_capture_source()`) : favorise les
  sources de bus `usb`, dont le nom contient `usb`, `capture`, `video`, `hdmi`, `grabber`,
  et recoupe avec le nom du dongle (`uvc`, `capture`, `hdmi`). L'utilisateur peut toujours
  choisir une autre source dans la liste.
- Chaîne audio :
  `pulsesrc (device) → audioconvert → F32LE 48 kHz stéréo → audioresample → level → identity (ts-offset) → volume (volume, mute) → queue (24 tampons) → pulsesink (device, sync=true)`.
- **Écoute** : l'interrupteur « Écouter sur la sortie » pilote la propriété `mute` de
  l'élément `volume` (la source continue d'être analysée par le VU-mètre). C'est
  l'équivalent direct des modes `MONITOR_AND_OUTPUT` (coché) et `NONE`/`MONITOR_ONLY`
  (décoché) d'OBS, sans avoir à recréer le pipeline.
- **Volume** : gain 0–150 % (jusqu'à +3,5 dB) appliqué à chaud (`volume.set_property`).
- **Délai A/V** : `identity ts-offset` en nanosecondes (±2000 ms, pas de 10 ms), réglable
  en direct (positif = retarde l'audio, négatif = l'avance).
- **VU-mètre** : l'élément `level` émet un message de bus toutes les 50 ms avec `rms` et
  `peak` **déjà en dBFS** (pas en linéaire) ; deux barres stéréo + maintien de crête +
  texte « RMS / crête » en dB.
- **Démo** : une tonalité 330 Hz à 6 % (`audiotestsrc`) remplace la source réelle pour
  tester le cadrage et le son sans dongle.
- Limite assumée : HDMI Cast ne fait pas de mixage multipiste ni d'enregistrement ;
  il diffuse un seul flux et son son (ou le coupe).

## 5. Cadrage, positionnement, mise à l'échelle

### 5.1 Dans OBS

- Chaque source est placée dans une **scène** avec une transformation (position, échelle,
  rotation, alignement, cadre de sélection « bounds » : `OBS_BOUNDS_*`).
- Le **filtre Recadrage** (`plugins/obs-filters/crop-filter.c`) propose quatre marges
  `left`, `top`, `right`, `bottom` (en pixels, ou relatifs si `relative` est coché, vrai
  par défaut), plus `cx`/`cy` pour la taille. Le filtre agit sur le rendu de la source.
- La prévisualisation affiche le canevas complet, la source recadrée et mise à l'échelle
  à l'intérieur (poignées de transformation).
- Le projecteur (« Source » ou « Programme ») rend la source en plein écran sans
  l'interface.

### 5.2 Dans HDMI Cast

Le modèle `Framing` (module `framing.py`, sans GTK) reprend ces idées et ajoute ce qui est
utile pour un écran unique :

| Réglage | Détail |
|---|---|
| `fit` | `cover` (remplir, recadre les débordements), `contain` (ajuster, bandes noires), `stretch` (étirer) |
| `zoom` | 25 % à 800 %, appliqué après l'ajustement de base |
| `offset_x`, `offset_y` | ±200 % de la taille du canevas (glisser-déposer : 1 px souris = 1 px image) |
| `crop_l/t/r/b` | pixels **source** retirés de chaque côté, comme le filtre OBS ; minimum 16 px conservé |
| `rotation` | 0°, 90°, 180°, 270° (sens horaire) |
| `flip_h`, `flip_v` | miroirs horizontaux / verticaux |
| `guides` | règle des tiers + zones d'action (10 %) et de titre (5 %) |

- Un **format cible** (16:9, 4:3, 21:9, 1:1, 9:16) calcule un recadrage centré exact
  (`center_crop`), comme le recadrage centré d'une source dans OBS.
- **Mode « Recadrer »** : contrairement au rendu final (qui n'affiche que la fenêtre
  conservée), l'aperçu affiche l'image entière avec les zones retirées assombries et des
  poignées orange sur les bords de la fenêtre conservée ; on tire un bord pour retirer de
  la matière. En mode « Déplacer », glisser déplace, la molette zoome, le double-clic
  recentre.
- **Un seul état de cadrage** (`FramingState` avec observateurs) est partagé entre
  l'aperçu (`FramedVideo`) et la fenêtre de diffusion (`ProjectorWindow`) : le geste dans
  l'aperçu est instantanément visible sur l'écran HDMI, comme le projecteur OBS.
- Toute la géométrie est une **matrice affine** (`Affine` + `Layout.layout()`), appliquée
  au `Gdk.Paintable` du flux au moment du rendu : aucun redémarrage du pipeline, aucun
  ré-encodage, coût négligeable.
- Le cadrage est **persisté** dans la configuration (arrêt propre ou Ctrl+S) et restauré au
  redémarrage.

## 6. Projecteur plein écran

### 6.1 OBS

`OBSProjector` (`frontend/widgets/OBSProjector.cpp`) est une fenêtre Qt de type
`OBSQTDisplay` :

- ouverte sur un moniteur choisi (`OBSProjector(..., int monitor, ProjectorType type)`),
  elle prend la géométrie de l'écran (`setGeometry(screens()[monitor]->geometry())`) puis
  `showFullScreen()` ;
- le curseur est masqué par défaut (`HideProjectorCursor`, `setCursor(Qt::BlankCursor)`)
  sauf pour le multiview ; Échap/le menu permettent d'en sortir ;
- `WA_DeleteOnClose` + `WA_QuitOnClose = false` : fermer le projecteur ne quitte pas OBS ;
- OBS gère aussi le projecteur « plein écran sur un moniteur » depuis le menu contextuel
  d'une source (`OBSBasic::OpenProjector`) et se souvient des projecteurs ouverts
  (`monitor`, `type`).

### 6.2 HDMI Cast

`ProjectorWindow` (GTK 4, `projector.py`) reprend le principe :

- fenêtre **sans décoration**, **plein écran** sur le `Gdk.Monitor` choisi (liste des
  écrans de l'application, ex. `eDP-1 — 1366×768`, ou l'écran HDMI externe branché en
  plus) ; la même matrice de cadrage que l'aperçu s'applique au `FramedVideo` du projecteur ;
- **barre de contrôle superposée** qui s'affiche au mouvement de souris et se masque
  automatiquement après 3,2 s ; elle donne l'état, les raccourcis et un bouton « Quitter » ;
- **Échap** ou **F11** ferment le projecteur et rendent la main à la fenêtre principale ;
- ouvrir/fermer le projecteur ne touche pas au flux (le `Gdk.Paintable` est simplement
  partagé) ; il peut aussi être ouvert directement au démarrage (`--projector`) pour un
  usage « boîtier » sur un seul écran ;
- la fenêtre principale propose un bouton « Écran de diffusion » et le raccourci F11 ; dans
  la capture d'écran QA, le projecteur occupe tout `eDP-1` (1366×768), sans chrome.

## 7. Synthèse : correspondances OBS → HDMI Cast

| Fonction | OBS Studio | HDMI Cast | Pourquoi ce choix |
|---|---|---|---|
| Capture USB | plugin `linux-v4l2`, thread + `select` + MMAP | `v4l2src` GStreamer + sondage V4L2 (ioctls ctypes) pour lister formats/résolutions/cadences | pas de compilation C, importe la robustesse de GStreamer ; le sondage permet le « Mode optimal » |
| Décodage MJPEG | FFmpeg (`v4l2-decoder.c`) | `jpegdec` | même principe, élément GStreamer éprouvé |
| Affichage | OpenGL (`libobs`) + Qt | `gtk4paintablesink` → `Gdk.Paintable` → GSK (GTK 4) | natif GNOME/Wayland, zéro copie CPU superflue |
| Aperçu + sortie | canvas + preview scaling + projecteur | un seul flux, deux widgets qui dessinent le même paintable avec la même matrice | simplicité et latence minimale |
| Recadrage | filtre `crop-filter` (4 marges, relatif/absolu) | `Framing.crop_l/t/r/b` en pixels source, + formats cibles centrés | même sémantique, adaptée à un seul flux |
| Zoom / position | transformation d'item de scène | `zoom`, `offset_x/y`, glisser-déposer, molette | gestes directs dans l'aperçu |
| Plein écran | `OBSProjector` (Qt, `showFullScreen`) | `ProjectorWindow` (GTK 4, sans décoration, moniteur choisi) | Échap/F11, barre auto-masquée |
| Audio | source ALSA/Pulse + `obs_monitoring_type` | `pulsesrc → … → volume(mute) → pulsesink`, VU `level` | couvre écoute/muet, volume, délai A/V |
| Latence | option « Use Buffering » (async unbuffered), file de rendu | file fuyante 2 images, `sync=false`, `max-lateness=-1`, tampon audio 200 ms | flux live : on jette les images en retard |
| Hotplug | libudev | polling sysfs toutes les 1,5 s + reconnexion auto | zéro dépendance, suffisant pour un dongle |
| Configuration | profils JSON OBS | `~/.config/hdmicast/config.json` | lisible, éditable, persistée à la fermeture |
| Diagnostic | journaux OBS | onglet Diagnostic + `--diagnose` | état du pipeline, débit USB, conseils ciblés |
| Démo sans matériel | sources virtuels / mire | `--demo` : mire SMPTE + tonalité 330 Hz | test du cadrage et du son sans dongle |

## 8. Ce que HDMI Cast ne reprend pas (volontairement)

- **Scènes, sources multiples, transitions, mode studio** : hors du besoin « un Firestick →
  un écran ».
- **Streaming et enregistrement** (RTMP, SRT, disque) : non demandés ; l'application est un
  relais de lecture en direct.
- **Filtres et plugins tiers** : seuls les réglages utiles (cadrage, son, guide) sont
  exposés.
- **Contrôles V4L2 avancés** (exposition, balance des blancs, gain via `v4l2-ctl`) : non
  pilotés pour l'instant ; le dongle applique ses réglages par défaut. Voir les pistes
  ci-dessous.
- **Capture H.264** : OBS sait décoder le H.264 V4L2 ; HDMI Cast ne propose que les formats
  listés dans `FOURCC_TABLE` (MJPEG + formats bruts). Les dongles bon marché exposent
  MJPEG/YUYV/NV12, ce qui couvre le cas visé.
- **HDCP** : comme OBS avec un dongle non HDCP, les contenus protégés (Netflix, Prime
  Video, Disney+…) donnent un écran noir ou un message d'erreur. Il faut privilégier des
  sources non protégées (YouTube, Plex/Jellyfin, IPTV, applications maison, jeux).
- **Multi-écrans simultanés** : un seul projecteur à la fois dans HDMI Cast.

## 9. Pistes d'évolution inspirées d'OBS

1. Contrôles V4L2 (exposition, gain, balance) via `v4l2-ctl --set-ctrl` ou ioctls
   `VIDIOC_S_CTRL`.
2. `auto_reset` à la V4L2 (réinitialiser le flux après N timeouts sans image) plutôt que
   seulement relancer le pipeline.
3. Enregistrement local (Matroska/H.264) et sortie virtuelle (caméra virtuelle / NDI) sur
   le modèle des sorties OBS.
4. Profils de cadrage nommés (par application : 16:9, 4:3, plein écran) et bascule par
   raccourci.
5. Support de plusieurs dongles simultanés (une source par dongle, un projecteur chacun).

## 10. Références consultées

- `plugins/linux-v4l2/v4l2-input.c` — thread de capture, `select()`, `timeout_frames`
  (défaut 5), `auto_reset`, `V4L2_BUF_FLAG_ERROR`, `buffering` →
  `obs_source_set_async_unbuffered`, `obs_source_output_video`.
- `plugins/linux-v4l2/v4l2-decoder.c` — décodage MJPEG/H.264 via FFmpeg.
- `plugins/linux-v4l2/v4l2-udev.c` — hotplug udev.
- `libobs/obs.h` — `enum obs_monitoring_type` (`NONE`, `MONITOR_ONLY`,
  `MONITOR_AND_OUTPUT`).
- `plugins/obs-filters/crop-filter.c` — `left/top/right/bottom` (−8192..8192),
  `relative` (défaut vrai), `cx/cy`.
- `frontend/widgets/OBSProjector.cpp`, `OBSBasic_Projectors.cpp` — projecteur plein écran
  (`setGeometry(screen->geometry())`, `showFullScreen()`, curseur masqué).
- `frontend/widgets/OBSBasic_Preview.cpp`, `OBSBasicPreview.cpp` — échelle et centrage de
  la prévisualisation (`previewScale`).
- Code HDMI Cast correspondant : `hdmicast/devices.py`, `engine.py`, `framing.py`,
  `video_widget.py`, `projector.py`, `audio.py`, `diagnose.py`, `mainwindow.py`.
