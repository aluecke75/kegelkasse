#!/bin/bash

echo
echo "========================================="
echo "   Kegelkasse Git Backup"
echo "========================================="
echo

git status

echo

if git diff-index --quiet HEAD --; then
    echo "Keine Änderungen vorhanden."
    exit 0
fi

echo
read -p "Commit-Nachricht [Backup]: " MESSAGE

if [ -z "$MESSAGE" ]; then
    MESSAGE="Backup $(date '+%Y-%m-%d %H:%M')"
fi

echo
echo "Änderungen übernehmen..."
# Nur bereits versionierte Dateien automatisch aufnehmen. Neue Dateien nur nach Rückfrage, damit nie
# versehentlich etwas Internes oder Echtes in das öffentliche Repository gelangt.
git add -u

NEUE_DATEIEN="$(git ls-files --others --exclude-standard)"
if [ -n "$NEUE_DATEIEN" ]; then
    echo
    echo "Neue, noch nicht versionierte Dateien (nicht durch .gitignore ausgeschlossen):"
    echo "$NEUE_DATEIEN"
    read -p "Diese neuen Dateien ebenfalls aufnehmen? [j/N]: " NEU_JA
    if [ "$NEU_JA" = "j" ] || [ "$NEU_JA" = "J" ]; then
        git ls-files --others --exclude-standard -z | xargs -0 git add --
    fi
fi

echo
echo "Commit erstellen..."
git commit -m "$MESSAGE"

if [ $? -ne 0 ]; then
    echo
    echo "Kein Commit erstellt."
    exit 1
fi

echo
echo "Push zu GitHub..."
git push origin main

if [ $? -ne 0 ]; then
    echo
    echo "FEHLER beim Push zu GitHub!"
    exit 1
fi

echo
echo "Push zu Gitea..."
git push gitea main

if [ $? -ne 0 ]; then
    echo
    echo "FEHLER beim Push zu Gitea!"
    exit 1
fi

echo
echo "========================================="
echo "Backup erfolgreich."
echo "========================================="
echo

git log --oneline -5