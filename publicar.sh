#!/usr/bin/env bash
# Publica o projeto no GitHub (Linux / Mac).
# Uso: ./publicar.sh https://github.com/SEU_USUARIO/SEU_REPO.git "mensagem"
set -e
REPO="$1"
MSG="${2:-Atualiza projeto CSI espectrograma}"

if [ ! -d .git ]; then git init; git branch -M main; fi
if [ -n "$REPO" ]; then
  git remote remove origin 2>/dev/null || true
  git remote add origin "$REPO"
fi

git add .
if git diff --cached --quiet; then
  echo "Nada novo para commitar."
else
  git commit -m "$MSG"
fi
git push -u origin main
