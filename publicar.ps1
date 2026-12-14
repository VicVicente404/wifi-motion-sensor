# Publica o projeto no GitHub (Windows / PowerShell).
# Uso (dentro da pasta do projeto):
#   .\publicar.ps1 -Repo https://github.com/SEU_USUARIO/SEU_REPO.git
#   .\publicar.ps1 -Msg "mensagem do commit"      # nas proximas vezes
param(
  [string]$Repo = "",
  [string]$Msg = "Atualiza projeto CSI espectrograma"
)

if (-not (Test-Path .git)) {
  git init
  git branch -M main
}

if ($Repo -ne "") {
  git remote remove origin 2>$null
  git remote add origin $Repo
}

git add .
git diff --cached --quiet
if ($LASTEXITCODE -eq 0) {
  Write-Host "Nada novo para commitar."
} else {
  git commit -m $Msg
}

git push -u origin main
