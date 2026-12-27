"""Interface bilingue français/anglais.

Les textes sources sont écrits en français dans le code ; `tr()` les traduit
en anglais quand la langue courante est l'anglais (et inversement lors d'une
bascule en direct). Les libellés statiques sont traduits par un parcours de
l'arbre de widgets (`translate_tree`) ; les textes dynamiques passent par
`tr()` à leur point d'émission (gabarits, préfixes, suffixes, fragments).

Langue : réglage de configuration `language` — "auto" (langue du système :
`fr` si `fr_*`, sinon anglais), "fr" ou "en".
"""
from __future__ import annotations

import os

from gi.repository import Gtk  # noqa: E402

# ---------------------------------------------------------------------------
# Dictionnaire français → anglais (texte intégral ou gabarit {} )
_FR_EN: dict[str, str] = {
    # ---------------------------------------------------------------- en-tête
    "À propos et raccourcis (F1)": "About and shortcuts (F1)",
    "Capture d'écran PNG de la fenêtre (Ctrl+P)": "PNG screenshot of the window (Ctrl+P)",
    "Écran de diffusion": "Projector screen",
    "Ouvrir/fermer la diffusion plein écran sur l'écran choisi (F11)": "Open/close the fullscreen projector on the chosen monitor (F11)",
    "Fermer l'écran": "Close projector",
    "Langue de l'interface (Auto = langue du système). Le choix est enregistré avec la configuration.":
        "Interface language (Auto = system language). The choice is saved with the configuration.",
    # ---------------------------------------------------------------- transport
    "Glissez pour déplacer · molette pour zoomer · double-clic pour recentrer":
        "Drag to move · scroll to zoom · double-click to recenter",
    "Démarrer": "Start",
    "Déplacer": "Move",
    "Glisser l'image dans le cadre": "Drag the picture inside the frame",
    "Recadrer": "Crop",
    "Tirer les bords pour recadrer l'image": "Drag the edges to crop the picture",
    "Recentrer": "Recenter",
    "Réinitialiser zoom et position (Ctrl+0)": "Reset zoom and position (Ctrl+0)",
    "● Enregistrer": "● Record",
    "Enregistrer le flux dans un fichier Matroska (Vidios/hdmi-cast-….mkv) sans interrompre la diffusion. Le fichier capte la source complète (cadrage non appliqué) avec le son entrant.":
        "Record the stream to a Matroska file (Videos/hdmi-cast-….mkv) without interrupting the broadcast. The file captures the full source (framing not applied) with the incoming audio.",
    "Enregistrement indisponible : installez gstreamer1-plugins-good (matroskamux, vorbisenc) et rechargez l'application.":
        "Recording unavailable: install gstreamer1-plugins-good (matroskamux, vorbisenc) and restart the app.",
    # ---------------------------------------------------------------- source
    "SOURCE VIDÉO": "VIDEO SOURCE",
    "Source de démonstration (mire + tonalité)": "Demo source (test pattern + tone)",
    "Dongle de capture (HDMI → USB)": "Capture dongle (HDMI → USB)",
    "Relancer la détection des périphériques V4L2": "Rescan V4L2 devices",
    "Format de pixel": "Pixel format",
    "Mode optimal": "Optimal mode",
    "Choisir le meilleur format/résolution/cadence pour ce dongle et ce lien USB":
        "Pick the best format/resolution/framerate for this dongle and USB link",
    "Appliquer": "Apply",
    "Appliquer le mode choisi et démarrer / redémarrer le flux": "Apply the chosen mode and start / restart the stream",
    "Aucun dongle détecté. Branchez le dongle de capture (HDMI → USB).": "No dongle detected. Plug the capture dongle (HDMI → USB).",
    "Aucun format pris en charge": "No supported format",
    "Aucune résolution": "No resolution",
    # ---------------------------------------------------------------- écran / latence
    "ÉCRAN DE DIFFUSION": "PROJECTOR SCREEN",
    "Écran cible du plein écran": "Fullscreen target monitor",
    "LATENCE & STABILITÉ": "LATENCY & STABILITY",
    "Reconnexion automatique en cas de coupure": "Automatic reconnection on signal loss",
    "Audio faible latence (tampon 200 ms / 20 ms)": "Low-latency audio (200 ms / 20 ms buffers)",
    "Le flux est lu sans mise en tampon (file de 2 images max, horodatage à la source) : c'est le réglage d'OBS « Use Buffering » désactivé, adapté à un Firestick.":
        "The stream plays unbuffered (2-frame queue max, timestamps at the source): the OBS « Use Buffering » setting turned off, tuned for a Fire Stick.",
    # ---------------------------------------------------------------- cadrage
    "TRANSFORMATION": "TRANSFORM",
    "Ajustement dans le cadre (canevas 16:9)": "Fit inside the frame (16:9 canvas)",
    "Zoom": "Zoom",
    "Position horizontale": "Horizontal position",
    "Position verticale": "Vertical position",
    "Miroir H": "Mirror H",
    "Miroir V": "Mirror V",
    "Rotation et miroirs": "Rotation and mirrors",
    "Centrer (position 0,0)": "Center (position 0,0)",
    "Tout réinitialiser": "Reset everything",
    "Zoom, position, recadrage, rotation, miroirs (Ctrl+R)": "Zoom, position, crop, rotation, mirrors (Ctrl+R)",
    "RECADRAGE (CROP)": "CROP",
    "Recadrer au centre sur le rapport choisi": "Center-crop to the chosen aspect ratio",
    "Format cible (recadrage centré)": "Target format (centered crop)",
    "Pixels source retirés de ce côté": "Source pixels removed on this side",
    "Réinitialiser le recadrage": "Reset crop",
    "Guides (tiers, zones sûres)": "Guides (thirds, safe areas)",
    "Affiche la règle des tiers et les zones de titre (5 %) / d'action (10 %) dans l'aperçu":
        "Shows the rule of thirds and title (5 %) / action (10 %) safe areas in the preview",
    "Astuce : l'outil « Recadrer » de la barre de transport permet de tirer directement les bords de l'image. Le cadrage est appliqué à l'affichage : l'aperçu et l'écran de diffusion sont toujours identiques, sans redémarrage du flux.":
        "Tip: the transport bar's « Crop » tool lets you drag the picture's edges directly. Framing is a display setting: preview and projector are always identical, without restarting the stream.",
    "Remplir (recadre pour occuper l'écran)": "Fill (crops to fill the screen)",
    "Ajuster (tout afficher, bandes noires)": "Fit (show everything, black bars)",
    "Étirer (remplit en déformant)": "Stretch (fills by distorting)",
    "Image entière": "Whole picture",
    # ---------------------------------------------------------------- audio
    "SON DE LA CAPTURE": "CAPTURE AUDIO",
    "Activer le son de la capture HDMI": "Enable HDMI capture audio",
    "Source audio (PulseAudio / PipeWire)": "Audio source (PulseAudio / PipeWire)",
    "Relire les sources et sorties audio (pactl)": "Reload audio sources and outputs (pactl)",
    "Sortie d'écoute (casque, barre de son…)": "Monitoring output (headphones, soundbar…)",
    "Écouter sur la sortie (monitoring)": "Monitor on the output",
    "Activé : type OBS « Monitor and Output ». Désactivé : muet « Monitor Off » (Ctrl+M)":
        "On: OBS-style « Monitor and Output ». Off: muted « Monitor Off » (Ctrl+M)",
    "Gain d'écoute de la sortie (comme le monitoring d'OBS). Au-delà de 100 % l'audio est amplifié numériquement : pratique pour un dongle au niveau faible, mais un signal fort peut saturer (vérifiez le VU-mètre).":
        "Output monitoring gain (like OBS monitoring). Above 100 % the audio is digitally amplified: handy for a quiet dongle, but a strong signal may clip (watch the VU meter).",
    "Volume (gain d'écoute)": "Volume (monitoring gain)",
    "Optimiser le gain": "Optimize gain",
    "Mesure la crête du signal entrant pendant 2 s, puis règle le gain pour approcher −3 dBFS : le maximum de puissance sans saturation. Le dongle doit être en lecture et émettre du son.":
        "Measures the incoming signal peak for 2 s, then sets the gain to approach −3 dBFS: maximum clean power. The dongle must be playing sound.",
    "Mesure en cours…": "Measuring…",
    "Remettre le délai à zéro": "Reset the delay to zero",
    "Délai audio / vidéo": "A/V delay",
    "Positif : retarde l'audio (identity ts-offset) pour le recaler sur l'image.":
        "Positive: delays the audio (identity ts-offset) to realign it with the picture.",
    "NIVEAU (VU-MÈTRE)": "LEVEL (VU METER)",
    "CONSEILS AUDIO": "AUDIO ADVICE",
    "−∞ dBFS (aucun signal)": "−∞ dBFS (no signal)",
    # ---------------------------------------------------------------- diagnostic
    "DIAGNOSTIC EN DIRECT": "LIVE DIAGNOSTIC",
    "Rafraîchir le diagnostic": "Refresh diagnostic",
    "FLUX GSTREAMER": "GSTREAMER STREAM",
    "PÉRIPHÉRIQUE V4L2": "V4L2 DEVICE",
    "AUDIO (PIPEWIRE / PULSEAUDIO)": "AUDIO (PIPEWIRE / PULSEAUDIO)",
    "GSTREAMER": "GSTREAMER",
    "ENTRÉES / SORTIES AUDIO": "AUDIO INPUTS / OUTPUTS",
    "ÉCRANS": "MONITORS",
    "SOURCE": "SOURCE",
    "État": "State", "Images": "Frames", "Résolution": "Resolution", "Latence": "Latency",
    "Mode": "Mode", "Chemin": "Path", "Nom": "Name", "Pilote": "Driver",
    "Identité": "Identity", "Formats": "Formats", "Erreur": "Error",
    "Écoute": "Monitoring", "Volume": "Volume", "Délai A/V": "A/V delay",
    "Détecté": "Detected", "Version": "Version", "Éléments": "Elements",
    "Sortie vidéo": "Video output", "Sortie": "Output", "Source": "Source",
    "arrêté": "stopped", "connexion…": "connecting…", "en lecture": "playing",
    "reconnexion automatique…": "automatic reconnection…",
    "présent": "present", "aucun": "none", "active": "active", "muette (Monitor Off)": "muted (Monitor Off)",
    "tous présents ✔": "all present ✔", "manquants : ": "missing: ",
    "pactl indisponible ou aucun périphérique": "pactl unavailable or no device",
    "aucun dongle de capture détecté": "no capture dongle detected",
    "aucun écran détecté": "no monitor detected",
    "démonstration (mire SMPTE 1280×720 @ 30 i/s + tonalité 330 Hz)":
        "demo (SMPTE pattern 1280×720 @ 30 fps + 330 Hz tone)",
    "gtk4paintablesink (GdkPaintable partagé aperçu / plein écran)":
        "gtk4paintablesink (GdkPaintable shared by preview / fullscreen)",
    "file 2 images · tampons audio 200 ms": "2-frame queue · 200 ms audio buffers",
    "file 2 images · tampons audio par défaut": "2-frame queue · default audio buffers",
    "source": "source", "sortie": "output", "écran {}": "monitor {}",
    # ---------------------------------------------------------------- états/messages statiques
    "ARRÊTÉ": "STOPPED", "● EN DIRECT": "● LIVE", "CONNEXION…": "CONNECTING…", "RECONNEXION…": "RECONNECTING…",
    "Prêt.": "Ready.",
    "Prêt. Choisissez une source puis « Démarrer », ou « Écran de diffusion » pour le plein écran.":
        "Ready. Pick a source then « Start », or « Projector screen » for fullscreen.",
    "Mire de démonstration · 1280×720 · 30 i/s": "Demo test pattern · 1280×720 · 30 fps",
    "Aucun dongle détecté": "No dongle detected",
    "Aucun mode sélectionné": "No mode selected",
    "Source modifiée : cliquez sur « Appliquer » pour redémarrer le flux.":
        "Source changed: click « Apply » to restart the stream.",
    "Mode modifié : cliquez sur « Appliquer » pour redémarrer le flux.":
        "Mode changed: click « Apply » to restart the stream.",
    "Son modifié : cliquez sur « Appliquer » pour redémarrer le flux avec/sans audio.":
        "Audio changed: click « Apply » to restart the stream with/without audio.",
    "Réglage de latence audio modifié : il sera pris en compte au prochain démarrage du flux.":
        "Audio latency setting changed: it applies on the next stream start.",
    "Le mode optimal s'applique à un dongle de capture réel.":
        "The optimal mode applies to a real capture dongle.",
    "Ce périphérique n'annonce aucun mode exploitable.":
        "This device advertises no usable mode.",
    "Aucun dongle de capture sélectionné : branchez-le ou activez la source de démonstration.":
        "No capture dongle selected: plug it in or enable the demo source.",
    "Aucun format/résolution/cadence sélectionné pour ce dongle.":
        "No format/resolution/framerate selected for this dongle.",
    "Échec du démarrage du pipeline GStreamer (voir Diagnostic).":
        "Failed to start the GStreamer pipeline (see Diagnostic).",
    "Flux vidéo démarré, mais aucune source audio n'est sélectionnée (muet).":
        "Video stream started, but no audio source is selected (mute).",
    "Lancez d'abord le flux pour mesurer le niveau audio.": "Start the stream first to measure the audio level.",
    "Mesure du niveau audio entrant (2 s)…": "Measuring the incoming audio level (2 s)…",
    "Aucun signal audio mesuré : mettez le dongle à jouer du son et réessayez.":
        "No audio signal measured: make the dongle play sound and retry.",
    "Impossible de démarrer l'enregistrement (flux actif et éléments GStreamer requis).":
        "Cannot start recording (requires a running stream and the GStreamer elements).",
    "La mire de démonstration ne produit plus d'images.": "The demo test pattern stopped producing frames.",
    "Langue changée. Language switched.": "Language switched. Langue changée.",
    "Diffusion plein écran ouverte — Échap ou F11 pour revenir à la fenêtre.":
        "Fullscreen projector open — Esc or F11 to return to the window.",
    "Diffusion plein écran fermée — le flux continue dans l'aperçu.":
        "Fullscreen projector closed — the stream keeps playing in the preview.",
    "Impossible d'enregistrer la configuration.": "Could not save the configuration.",
    "Cadrage réinitialisé.": "Framing reset.",
    "Écoute audio activée.": "Audio monitoring on.",
    "Écoute audio désactivée (muet).": "Audio monitoring off (mute).",
    "Langue changée.": "Language changed.",
    # ---------------------------------------------------------------- gabarits dynamiques
    "{} · {} i/s mesurés": "{} · {} fps measured",
    "{}×{} · format décodé {}": "{}×{} · decoded format {}",
    " · échec={}": " · failed={}",
    "{} source(s), {} sortie(s)": "{} source(s), {} output(s)",
    "{} · {} · pilote {}\n": "{} · {} · driver {}\n",
    "USB {} — {}": "USB {} — {}",
    " — n° série {}": " — serial {}",
    " · série {}": " · serial {}",
    " · miroir H": " · mirror H", " · miroir V": " · mirror V",
    " · {}°": " · {}°",
    "Source {sw}×{sh} · fenêtre recadrée {cw}×{ch} à ({cx}, {cy}) · zoom {zoom} % · décalage {ox:+.0f} / {oy:+.0f} %{rot}{mir}":
        "Source {sw}×{sh} · crop window {cw}×{ch} at ({cx}, {cy}) · zoom {zoom} % · offset {ox:+.0f} / {oy:+.0f} %{rot}{mir}",
    "{}×{} · zoom {} % · {}°": "{}×{} · zoom {} % · {}°",
    "Rotation 90/270 : le canevas reste 16:9, l'image est tournée dans le cadre.":
        "Rotation 90/270: the canvas stays 16:9, the picture rotates inside it.",
    "Recadrage : l'image entière est affichée, tirez un bord orange pour retirer de la matière.":
        "Cropping: the whole picture is shown, drag an orange edge to remove material.",
    "Crête d'entrée mesurée : {} dBFS · marge : +{:.0f} dB · gain appliqué : {} %":
        "Input peak measured: {} dBFS · headroom: +{:.0f} dB · gain applied: {} %",
    "Gain optimisé : {} % (crête {} dBFS → −3 dBFS). ": "Gain optimized: {} % (peak {} dBFS → −3 dBFS). ",
    "Gain maximal atteint (600 %) : le signal reste faible, montez le volume de la source HDMI.":
        "Maximum gain reached (600 %): the signal is still weak, raise the HDMI source volume.",
    "RMS {} dBFS · crête {} dBFS": "RMS {} dBFS · peak {} dBFS",
    "Démo · {}×{} · 30 i/s cible": "Demo · {}×{} · 30 fps target",
    " + son": " + audio",
    "{} {}×{} · {:.1f}/{} i/s{}": "{} {}×{} · {:.1f}/{} fps{}",
    "{} · {}×{} · {}/{} i/s": "{} · {}×{} · {}/{} fps",
    "La diffusion s'ouvrira en plein écran sur « {} »": "The projector will open fullscreen on « {} »",
    " ({}×{})": " ({}×{})",
    ". L'autre écran garde l'aperçu et les réglages.": ". The other monitor keeps the preview and the controls.",
    "Un seul écran détecté : la diffusion l'occupe entièrement (Échap pour revenir). Branchez l'écran HDMI pour l'y envoyer en plein écran pendant que vous réglez sur cet écran.":
        "A single monitor detected: the projector takes it over entirely (Esc to return). Plug the HDMI monitor to send the picture there fullscreen while you adjust on this screen.",
    "Démo : la source est une tonalité de test 330 Hz (le choix de source est ignoré).":
        "Demo: the source is a 330 Hz test tone (the source choice is ignored).",
    "Son désactivé : aucune branche audio n'est créée dans le pipeline.":
        "Audio off: no audio branch is created in the pipeline.",
    "Aucune source audio détectée (pactl indisponible ou PipeWire/PulseAudio arrêté).":
        "No audio source detected (pactl unavailable or PipeWire/PulseAudio stopped).",
    "Aucune source choisie : le flux sera muet. Sélectionnez la source USB du dongle si elle apparaît.":
        "No source chosen: the stream will be mute. Select the dongle's USB source if it appears.",
    "Source USB détectée automatiquement : c'est l'audio HDMI véhiculé par le dongle de capture.":
        "USB source auto-detected: this is the HDMI audio carried by the capture dongle.",
    "Source choisie manuellement (l'audio du dongle apparaît généralement en USB après branchement).":
        "Source chosen manually (the dongle's audio usually appears as USB once plugged).",
    "Monitoring actif : le son est envoyé vers la sortie d'écoute (comme OBS « Monitor and Output »).":
        "Monitoring on: the sound is sent to the listening output (like OBS « Monitor and Output »).",
    "Muet : l'audio est analysé par le VU-mètre mais rien n'est envoyé à la sortie (comme OBS « Monitor Off »).":
        "Muted: audio is analyzed by the VU meter but nothing is sent to the output (like OBS « Monitor Off »).",
    # ---------------------------------------------------------------- projecteur
    "HDMI Cast — Diffusion": "HDMI Cast — Projector",
    "HDMI Cast · Diffusion": "HDMI Cast · Projector",
    "Prêt": "Ready",
    "Échap : quitter · F11 : revenir à la fenêtre": "Esc: quit · F11: back to the window",
    "Quitter": "Quit",
    # ---------------------------------------------------------------- à propos
    "Diffusion d'une clé HDMI (Firestick) branchée sur un dongle de capture USB, avec cadrage, gestion du son et plein écran sur l'écran HDMI.":
        "Display an HDMI stick (Fire Stick) plugged into a USB capture dongle, with framing, audio control and fullscreen on the HDMI monitor.",
    "Raccourcis clavier :\nF5 : démarrer / arrêter le flux\nF11 : ouvrir / fermer l'écran de diffusion (Échap pour quitter le plein écran)\nCtrl+P : capture d'écran PNG\nCtrl+M : couper / rétablir l'écoute audio\nCtrl+G : afficher / masquer les guides\nCtrl+0 : recentrer (zoom 100 %) · Ctrl+Plus / Ctrl+Moins : zoom\nCtrl+R : réinitialiser tout le cadrage\nCtrl+S : enregistrer la configuration":
        "Keyboard shortcuts:\nF5: start / stop the stream\nF11: open / close the projector (Esc leaves fullscreen)\nCtrl+P: PNG screenshot\nCtrl+M: mute / unmute monitoring\nCtrl+G: toggle guides\nCtrl+0: recenter (100 % zoom) · Ctrl+Plus / Ctrl+Minus: zoom\nCtrl+R: reset the whole framing\nCtrl+S: save configuration",
    # ---------------------------------------------------------------- moteur / démonstration
    "DÉMO Firestick · {}×{} @ {} i/s": "Fire Stick DEMO · {}×{} @ {} fps",
    # ---------------------------------------------------------------- CLI (app.py)
    "démarrer sur la source de démonstration (mire + tonalité)":
        "start with the demo source (test pattern + tone)",
    "choisir le dongle de capture (ex. /dev/video0 ou clé USB)":
        "choose the capture dongle (e.g. /dev/video0 or USB key)",
    "ouvrir la fenêtre principale en plein écran": "open the main window fullscreen",
    "ouvrir directement l'écran de diffusion plein écran": "open the fullscreen projector directly",
    "démarrer le flux dès l'ouverture": "start the stream on launch",
    "onglet initial : source, cadrage, audio, diagnostic ou 0-3":
        "initial tab: source, cadrage, audio, diagnostic or 0-3",
    "utiliser un fichier de configuration alternatif": "use an alternate configuration file",
    "afficher le diagnostic complet en texte et quitter": "print the full text diagnostic and exit",
    "lister les dongles de capture détectés et quitter": "list detected capture dongles and exit",
    "capture PNG : un fichier .png (fenêtre) ou un dossier (série QA complète) puis quitter":
        "PNG capture: a .png file (window) or a folder (full QA series) then exit",
    # ---------------------------------------------------------------- périphériques (devices.py)
    "aucune résolution annoncée": "no resolution advertised",
    "{} max · {}": "{} max · {}",
    "dongle USB 2.0 : MJPEG recommandé pour la Full HD (le flux brut saturerait le bus)":
        "USB 2.0 dongle: MJPEG recommended for Full HD (raw would saturate the bus)",
    "dongle USB 2.0 : mode brut disponible à cette cadence":
        "USB 2.0 dongle: raw mode available at this framerate",
    "lien USB 3 : aucun format brut à cette cadence, MJPEG retenu":
        "USB 3 link: no raw format at this framerate, MJPEG selected",
    "lien USB 3 : flux brut privilégié (pas de décodage, latence minimale)":
        "USB 3 link: raw stream preferred (no decoding, minimal latency)",
    "meilleur mode annoncé par le périphérique": "best mode advertised by the device",
    # ---------------------------------------------------------------- conseils (diagnose.py)
    "Source de démonstration : mire SMPTE 1280×720 à 30 i/s + tonalité 330 Hz, sans matériel.":
        "Demo source: SMPTE pattern 1280×720 at 30 fps + 330 Hz tone, no hardware needed.",
    "Pour la clé Firestick : débranchez la démo, choisissez le dongle USB puis « Mode optimal ».":
        "For a Fire Stick: turn the demo off, pick the USB dongle then « Optimal mode ».",
    "Aucun dongle de capture détecté. Branchez le dongle USB (HDMI → USB) puis actualisez.":
        "No capture dongle detected. Plug the USB dongle (HDMI → USB) then rescan.",
    "Le cadrage et le son se règlent une fois le dongle branché et le flux lancé.":
        "Framing and sound are tuned once the dongle is plugged in and the stream started.",
    "Débit USB inconnu (périphérique interne ou virtuel) : le mode retenu est celui annoncé par le pilote.":
        "Unknown USB speed (internal or virtual device): the advertised mode is used.",
    "Lien {} : MJPEG est le bon choix — le dongle compresse en matériel et GStreamer décode (jpegdec).":
        "{} link: MJPEG is the right choice — the dongle compresses in hardware and GStreamer decodes (jpegdec).",
    "Full HD 1080p en MJPEG sur USB 2.0 : c'est le réglage recommandé pour un Firestick.":
        "Full HD 1080p MJPEG over USB 2.0: the recommended setting for a Fire Stick.",
    "Lien {} avec un format brut ({}) : au-delà de 720p le bus sature (images perdues, latence).":
        "{} link with a raw format ({}): beyond 720p the bus saturates (dropped frames, latency).",
    "Cliquez sur « Mode optimal » : MJPEG 1080p sera proposé si le dongle l'annonce.":
        "Click « Optimal mode »: 1080p MJPEG will be offered if the dongle advertises it.",
    "Lien {} : flux brut {} privilégié, aucun décodage → latence minimale.":
        "{} link: raw {} stream preferred, no decoding → minimal latency.",
    "Lien {} : MJPEG retenu (le dongle n'annonce pas de format brut à cette résolution/cadence).":
        "{} link: MJPEG selected (the dongle advertises no raw format at this resolution/framerate).",
    "Branchez le dongle sur un port USB 3 bleu et vérifiez qu'un câble USB 3 est utilisé pour débloquer le flux brut.":
        "Plug the dongle into a blue USB 3 port and check that a USB 3 cable is used to unlock the raw stream.",
    "4K (2160p) : très exigeant. Sur USB 2.0 c'est impossible ; sur USB 3, surveillez les images perdues.":
        "4K (2160p): very demanding. Impossible on USB 2.0; on USB 3, watch for dropped frames.",
    "1080p60 : parfait pour une Firestick réglée en 1080p 60 Hz (Réglages → Affichage → Résolution).":
        "1080p60: perfect for a Fire Stick set to 1080p 60 Hz (Settings → Display → Resolution).",
    "Le 1080p n'est pas annoncé par le dongle : 720p est le maximum de ce périphérique en MJPEG.":
        "1080p is not advertised by the dongle: 720p is this device's MJPEG maximum.",
    "Astuce : sur USB 2.0, préférez le port arrière (direct carte mère) et évitez les concentrateurs USB.":
        "Tip: on USB 2.0, prefer a rear port (direct motherboard) and avoid USB hubs.",
    "Évitez les contenus protégés HDCP (Netflix, Prime Video…) : un dongle non HDCP affichera un écran noir.":
        "Avoid HDCP-protected content (Netflix, Prime Video…): a non-HDCP dongle will show a black screen.",
    "Son désactivé : la vidéo est diffusée sans audio (aucun pipeline audio créé, latence minimale).":
        "Audio off: the video plays without audio (no audio pipeline created, minimal latency).",
    "Démo : tonalité 330 Hz à faible niveau, envoyée vers la sortie choisie.":
        "Demo: low-level 330 Hz tone, sent to the chosen output.",
    "Aucune source audio sélectionnée : la vidéo sera muette. Choisissez la source USB du dongle si elle existe.":
        "No audio source selected: the video will be mute. Pick the dongle's USB source if it exists.",
    "Source audio : {}.": "Audio source: {}.",
    "Source USB détectée : c'est l'audio HDMI embarqué dans le flux du dongle.":
        "USB source detected: this is the HDMI audio embedded in the dongle's stream.",
    "L'indicateur « micro » de GNOME s'allume pendant la lecture : c'est la captation "
    "de l'audio HDMI du dongle (entrée USB), nécessaire pour l'entendre — pas le micro du portable.":
        "GNOME's “microphone” indicator lights up while playing: this is the capture of "
        "the dongle's HDMI audio (a USB input), needed to hear it — not your laptop's microphone.",
    "Écoute active (type OBS « Monitor and Output ») vers la sortie : {}.":
        "Monitoring on (OBS-style « Monitor and Output ») to the output: {}.",
    "sortie par défaut": "default output",
    "Décochez « Écouter sur la sortie » pour couper le son sans arrêter le pipeline (type OBS « Monitor Off »).":
        "Uncheck « Monitor on the output » to mute without stopping the pipeline (OBS-style « Monitor Off »).",
    "Mode muet (type OBS « Monitor Off ») : l'audio est analysé mais pas envoyé à la sortie.":
        "Mute mode (OBS-style « Monitor Off »): the audio is analyzed but not sent to the output.",
    "retarde l'audio": "delays the audio",
    "avance l'audio": "advances the audio",
    "Délai A/V : {:+d} ms ({}) via identity ts-offset.": "A/V delay: {:+d} ms ({}) via identity ts-offset.",
    "Délai A/V à 0 ms. Si le son est en avance/retard sur l'image, ajustez par pas de 10 ms.":
        "A/V delay at 0 ms. If sound leads or lags the picture, adjust in 10 ms steps.",
    # ---------------------------------------------------------------- rapport texte (--diagnose)
    "HDMI Cast — diagnostic": "HDMI Cast — diagnostics",
    "Python          : {} ({})": "Python          : {} ({})",
    "Système         : {}": "System          : {}",
    "Session         : {} / {}": "Session         : {} / {}",
    "Wayland/X11     : WAYLAND_DISPLAY={} DISPLAY={}": "Wayland/X11     : WAYLAND_DISPLAY={} DISPLAY={}",
    "GTK             : {}": "GTK             : {}",
    "GStreamer       : {}": "GStreamer       : {}",
    "Configuration   : {}": "Configuration   : {}",
    "— GStreamer : éléments requis —": "— GStreamer: required elements —",
    "  ✖ Manquants : {}": "  ✖ Missing: {}",
    "  ✔ Tous présents ({} éléments) : {}": "  ✔ All present ({} elements): {}",
    "— Enregistrement (MKV vidéo JPEG + audio Vorbis) —": "— Recording (MKV JPEG video + Vorbis audio) —",
    "  ✖ Indisponible — manquants : {}": "  ✖ Unavailable — missing: {}",
    "      installez gstreamer1-plugins-base et gstreamer1-plugins-good": "      install gstreamer1-plugins-base and gstreamer1-plugins-good",
    "  ✔ Disponible ({} éléments) : {}": "  ✔ Available ({} elements): {}",
    "— Périphériques de capture V4L2 (/dev/video*) —": "— V4L2 capture devices (/dev/video*) —",
    "  • Aucun périphérique de capture détecté (normal si le dongle n'est pas branché).":
        "  • No capture device detected (normal if the dongle is not plugged).",
    "  • {} : {}": "  • {}: {}",
    "      pilote={} carte={} bus={}": "      driver={} card={} bus={}",
    "      USB={} {} clé={}": "      USB={} {} key={}",
    "      format {} ({}) : {} résolutions — {}": "      format {} ({}): {} resolutions — {}",
    "      aucun format lisible": "      no readable format",
    "      mode optimal : {}": "      optimal mode: {}",
    "— Audio (PulseAudio / PipeWire via pactl) —": "— Audio (PulseAudio / PipeWire via pactl) —",
    "  pactl : {}": "  pactl: {}",
    "ABSENT": "ABSENT",
    "  • Aucune source audio.": "  • No audio source.",
    "  source : {} — {}": "  source: {} — {}",
    "  • Aucune sortie audio.": "  • No audio output.",
    "  sortie : {} — {}": "  output: {} — {}",
    "  source devinée pour le dongle : {}": "  guessed source for the dongle: {}",
    "  sortie par défaut : {}": "  default output: {}",
    "— Utilitaires —": "— Utilities —",
    "  {:18s} : {}": "  {:18s} : {}",
    "absent": "absent",
    "— Configuration actuelle —": "— Current configuration —",
    "  démo={} appareil={}": "  demo={} device={}",
    "  mode={}": "  mode={}",
    "  audio: activé={} source={} sortie={} écoute={} volume={} délai={} ms":
        "  audio: enabled={} source={} output={} monitoring={} volume={} delay={} ms",
    "— Complément —": "— Extra —",
    # ---------------------------------------------------------------- audio.py (description de devinette)
    "flux brut": "raw stream",
    # ---------------------------------------------------------------- messages dynamiques (préfixes)
    " périphérique(s) de capture détecté(s).": " capture device(s) detected.",
    # ---------------------------------------------------------------- divers (app.py / boutons)
    "  identité : {}": "  identity: {}",
    "  source audio probable : {} ({})": "  likely audio source: {} ({})",
    "{} : {} — USB {} ({})": "{}: {} — USB {} ({})",
    "  format {} ({}) : {}": "  format {} ({}): {}",
    "  mode optimal : {} — {}": "  optimal mode: {} — {}",
    "■ Arrêter l'enregistrement ({})": "■ Stop recording ({})",
    "Arrêter": "Stop",
    "Annuler": "Cancel",
    "Recherche du dongle de capture…": "Searching for the capture dongle…",
    "Initialisation du flux…": "Initializing the stream…",
    "Démonstration": "Demo",
    " + audio": " + audio",
    "HDMI Cast : CSS non chargé ({})": "HDMI Cast: CSS not loaded ({})",
    "Aucun dongle de capture V4L2 détecté.": "No V4L2 capture dongle detected.",
    "Branchez le dongle (HDMI → USB) puis relancez, ou utilisez --demo pour la mire de démonstration.":
        "Plug the dongle (HDMI → USB) and retry, or use --demo for the test pattern.",
    "HDMI Cast — diffusez une clé HDMI (Firestick) branchée sur un dongle de capture USB, avec cadrage, son et plein écran sur l'écran HDMI.":
        "HDMI Cast — display an HDMI stick (Fire Stick) plugged into a USB capture dongle, with framing, audio and fullscreen on the HDMI monitor.",
    "CHEMIN|CLÉ": "PATH|KEY",
    "FICHIER": "FILE",
    "ONGLET": "TAB",
    "CHEMIN": "PATH",
}

# Préfixes pour les messages composés dynamiquement (statut, listes, etc.)
_FR_EN_PREFIX: list[tuple[str, str]] = [
    ("Mode optimal : ", "Optimal mode: "),
    ("Audio : ", "Audio: "),
    ("Flux démarré (", "Stream started ("),
    ("Enregistrement en cours → ", "Recording to "),
    ("Enregistrement terminé : ", "Recording finished: "),
    ("Enregistrement enregistré : ", "Recording saved: "),
    ("Audio indisponible : ", "Audio unavailable: "),
    ("Erreur du pipeline de démonstration : ", "Demo pipeline error: "),
    ("Flux interrompu : ", "Stream interrupted: "),
    ("Flux interrompu (", "Stream interrupted ("),
    ("Dongle retrouvé sur ", "Dongle found on "),
    ("Configuration enregistrée (", "Configuration saved ("),
    ("Capture enregistrée : ", "Screenshot saved: "),
    ("Échec de la capture PNG : ", "PNG capture failed: "),
    ("Recadrage « ", "Crop preset \""),
    ("Capture : ", "Capture: "),
    ("ÉCHEC capture : ", "Capture FAILED: "),
    ("Échec de la capture : ", "Capture failed: "),
    ("Aucun dongle de capture V4L2 détecté.", "No V4L2 capture dongle detected."),
]

# Fragments remplaçables où qu'ils apparaissent (après le préfixe)
_FR_EN_FRAGMENTS: list[tuple[str, str]] = [
    (" » appliqué (", "\" applied ("),
    (" px).", " px)."),
    (" Mo)", " MB)"),
    (" i/s", " fps"),
]

# Sous-chaînes longues : motifs composés qui apparaissent en fin de message
_FR_EN_SUBSTRINGS: list[tuple[str, str]] = [
    ("dongle USB 2.0 : MJPEG recommandé pour la Full HD (le flux brut saturerait le bus)",
     "USB 2.0 dongle: MJPEG recommended for Full HD (raw would saturate the bus)"),
    ("dongle USB 2.0 : mode brut disponible à cette cadence",
     "USB 2.0 dongle: raw mode available at this framerate"),
    ("lien USB 3 : aucun format brut à cette cadence, MJPEG retenu",
     "USB 3 link: no raw format at this framerate, MJPEG selected"),
    ("lien USB 3 : flux brut privilégié (pas de décodage, latence minimale)",
     "USB 3 link: raw stream preferred (no decoding, minimal latency)"),
    ("meilleur mode annoncé par le périphérique",
     "best mode advertised by the device"),
    (" — redémarrage du flux.", " — restarting the stream."),
    (" — reconnexion automatique en cours…", " — automatic reconnection in progress…"),
    ("Reconnexion automatique désactivée.", "Automatic reconnection disabled."),
    ("Reconnexion automatique en cours…", "Automatic reconnection in progress…"),
]
_FR_EN_SUBSTRINGS.sort(key=lambda p: -len(p[0]))

# Suffixes pour les messages finissant par une partie dynamique déjà traduite
_FR_EN_SUFFIX: list[tuple[str, str]] = [
    (" périphérique(s) de capture détecté(s).", " capture device(s) detected."),
    (" sortie(s) détectée(s).", " output(s) detected."),
    (" source(s), ", " source(s), "),
]

_EN_FR: dict[str, str] = {v: k for k, v in _FR_EN.items()}
_EN_FR_PREFIX = [(en, fr) for fr, en in _FR_EN_PREFIX]
_EN_FR_FRAGMENTS = [(en, fr) for fr, en in _FR_EN_FRAGMENTS]
_EN_FR_SUFFIX = [(en, fr) for fr, en in _FR_EN_SUFFIX]
_EN_FR_SUBSTRINGS = sorted(((en, fr) for fr, en in _FR_EN_SUBSTRINGS), key=lambda p: -len(p[0]))

# langue courante : "fr" ou "en"
_lang = "fr"


def system_language() -> str:
    """Langue du système : français si `fr_*`, sinon anglais."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var, "")
        if value:
            return "fr" if value.lower().startswith("fr") else "en"
    return "en"


def resolve_language(setting: str | None) -> str:
    """Résout le réglage de configuration (« auto », « fr », « en »)."""
    setting = (setting or "auto").strip().lower()
    if setting in ("fr", "en"):
        return setting
    return system_language()


def set_language(lang: str) -> None:
    """Change la langue courante (« fr » ou « en »)."""
    global _lang
    _lang = "fr" if str(lang).lower().startswith("fr") else "en"


def get_language() -> str:
    return _lang


def _translate(text: str, exact: dict, prefixes: list, fragments: list, suffixes: list,
                substrings: list | None = None) -> str:
    out = exact.get(text, None)
    if out is not None:
        return out
    for fr, en in prefixes:
        if text.startswith(fr):
            text = en + text[len(fr):]
            break  # le reste passe par sous-chaînes / fragments / suffixes
    if substrings:
        for fr, en in substrings:
            if fr in text:
                text = text.replace(fr, en)
    for fr, en in fragments:
        text = text.replace(fr, en)
    for fr, en in suffixes:
        if text.endswith(fr):
            text = text[: -len(fr)] + en
            break
    return text


def tr(text: str) -> str:
    """Traduit un texte FR⇄EN selon la langue courante (inconnu → inchangé)."""
    if not text:
        return text
    if _lang == "en":
        return _translate(text, _FR_EN, _FR_EN_PREFIX, _FR_EN_FRAGMENTS, _FR_EN_SUFFIX, _FR_EN_SUBSTRINGS)
    return _translate(text, _EN_FR, _EN_FR_PREFIX, _EN_FR_FRAGMENTS, _EN_FR_SUFFIX, _EN_FR_SUBSTRINGS)


# ---------------------------------------------------------------------------
# Traduction des textes statiques de l'arbre de widgets
def _widgets(root):
    """Itère un widget et tous ses descendants."""
    yield root
    child = root.get_first_child() if isinstance(root, Gtk.Widget) else None
    while child is not None:
        yield from _widgets(child)
        child = child.get_next_sibling()


def translate_tree(root) -> None:
    """Traduit libellés, boutons, listes déroulantes et infobulles.

    Les textes déjà dans la langue cible (ou inconnus) restent inchangés,
    ce qui rend l'opération répétable : appeler après chaque bascule.
    """
    try:
        for widget in _widgets(root):
            try:
                if isinstance(widget, Gtk.Label):
                    current = widget.get_label() or ""
                    if current and "<" not in current:
                        new = tr(current)
                        if new != current:
                            widget.set_label(new)
                elif isinstance(widget, (Gtk.Button, Gtk.ToggleButton)):
                    current = widget.get_label()
                    if current:
                        new = tr(current)
                        if new != current:
                            widget.set_label(new)
                tooltip = widget.get_tooltip_text()
                if tooltip:
                    new = tr(tooltip)
                    if new != tooltip:
                        widget.set_tooltip_text(new)
            except Exception:
                continue
        # les DropDown affichent un modèle Gtk.StringList : on traduit en place
        for widget in _widgets(root):
            try:
                model = widget.get_model() if isinstance(widget, Gtk.DropDown) else None
                if model is not None and hasattr(model, "set_string"):
                    for i in range(model.get_n_items()):
                        item = model.get_item(i)
                        s = item.get_string() if hasattr(item, "get_string") else ""
                        t = tr(s)
                        if t != s and s:
                            model.set_string(i, t)
            except Exception:
                continue
    except Exception:
        pass


__all__ = ["tr", "set_language", "get_language", "system_language", "resolve_language", "translate_tree"]
