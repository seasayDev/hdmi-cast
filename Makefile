# HDMI Cast — raccourcis de développement et d'installation.
# Le lanceur utilise explicitement /usr/bin/python3 (PyGObject système).
PYTHON ?= /usr/bin/python3
APP    := ./hdmi-cast
QA_DIR ?= /tmp/opencode/qa-hdmicast

.PHONY: help run demo projector diagnose devices test qa appimage install autostart uninstall compile clean

help:
	@printf '%s\n' \
	  'Cibles disponibles :' \
	  '  make run         lancer HDMI Cast' \
	  '  make demo        lancer en mode démonstration (mire + tonalité)' \
	  '  make projector   lancer directement en plein écran (--projector --autostart)' \
	  '  make diagnose    rapport de diagnostic texte' \
	  '  make devices     lister les dongles V4L2 détectés' \
	  '  make test        exécuter les tests unitaires et d'\''intégration' \
	  '  make qa          série de 6 captures dans $$(QA_DIR)' \
	  '  make appimage    construire dist/HDMI_Cast-<version>-x86_64.AppImage (podman, Debian 13)' \
	  '  make install     installer le lanceur GNOME et l'\''icône (menu Activités)' \
	  '  make autostart   comme install, plus le démarrage automatique de session' \
	  '  make uninstall   retirer lanceur, icône et autostart' \
	  '  make compile     vérifier la syntaxe Python (py_compile)' \
	  '  make clean       retirer __pycache__ et les fichiers .pyc'

run:
	$(APP)

demo:
	$(APP) --demo

projector:
	$(APP) --projector --autostart

diagnose:
	$(APP) --diagnose

devices:
	$(APP) --list-devices

test:
	$(PYTHON) -m unittest discover -s tests -v

qa:
	rm -rf "$(QA_DIR)" "$(QA_DIR).config.json"
	$(APP) --config "$(QA_DIR).config.json" --demo --snapshot "$(QA_DIR)/"
	@echo "Captures QA dans $(QA_DIR) :"
	@ls -1 "$(QA_DIR)"

appimage:
	./packaging/appimage/build.sh

install:
	./install.sh

autostart:
	./install.sh --autostart

uninstall:
	./install.sh --uninstall

compile:
	$(PYTHON) -m py_compile hdmi-cast hdmicast/*.py tests/*.py

clean:
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
	find . -name '*.pyc' -delete
