param(
  [Parameter(Mandatory=$true)][string]$GitHubUser,
  [string]$RepoName = "Offline-Chess-Assistant"
)

function Write-File($Path, $Content) {
  # Lấy thư mục cha, có thể rỗng nếu file ở root
  $dir = Split-Path -Path $Path -Parent
  if (-not [string]::IsNullOrWhiteSpace($dir) -and -not (Test-Path $dir)) {
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
  }
  $Content | Out-File -FilePath $Path -Encoding utf8 -Force
}

Write-Host "==> Kiểm tra main_v2.py và template_wizard.py..." -ForegroundColor Cyan
if (-not (Test-Path "main_v2.py")) {
  Write-Host "Chưa có main_v2.py. Sẽ mở Notepad để bạn dán code." -ForegroundColor Yellow
  "" | Out-File "main_v2.py" -Encoding utf8
  Start-Process notepad "main_v2.py" -Wait
}
if (-not (Test-Path "template_wizard.py")) {
  Write-Host "Chưa có template_wizard.py. Sẽ mở Notepad để bạn dán code." -ForegroundColor Yellow
  "" | Out-File "template_wizard.py" -Encoding utf8
  Start-Process notepad "template_wizard.py" -Wait
}

Write-Host "==> Tạo thư mục..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path "assets/templates/lichess" | Out-Null
New-Item -ItemType Directory -Force -Path "assets/templates/chesscom" | Out-Null
New-Item -ItemType Directory -Force -Path "tools" | Out-Null
New-Item -ItemType Directory -Force -Path "licenses" | Out-Null
New-Item -ItemType Directory -Force -Path ".github/workflows" | Out-Null
New-Item -ItemType Directory -Force -Path "stockfish" | Out-Null

Write-Host "==> Ghi file cấu hình/dốc..." -ForegroundColor Cyan

$gitignore = @"
__pycache__/
*.pyc
.venv/
.env/
build/
dist/
*.spec
.vscode/
.idea/
*.log
"@
Write-File ".gitignore" $gitignore

$req = @"
pyqt6
mss
opencv-python
Pillow
python-chess
requests
cairosvg
pyinstaller
"@
Write-File "requirements.txt" $req

$readme = @"
# Offline Chess Assistant 2.0 (Windows + PyQt6)

- Calibration ROI A8–H1, theo dõi move bằng diff + python-chess
- Stockfish async, Top-N moves, Eval, Depth
- Advanced: SelDepth, Nodes, NPS, Time, PV đầy đủ
- Player Side Toggle, Auto-Resync FEN
- Template Wizard + Built-in Lichess templates (cburnett)

Dev run: run.bat
Build EXE: build.bat
"@
Write-File "README.md" $readme

$changelog = @"
# Changelog

## 2.0
- PyQt6 UI, Calibration ROI
- Move-detect by diff + python-chess
- Async Stockfish, MultiPV, Advanced stats, PV
- Player Side Toggle, Auto-Resync
- Template Wizard + Lichess templates
- PyInstaller spec + CI workflow
"@
Write-File "CHANGELOG.md" $changelog

$license = @"
MIT License

Copyright (c) $(Get-Date -Format yyyy)
"@
Write-File "LICENSE" $license

$cburnett = @"
Cburnett chess pieces (Lichess piece set)
License: CC BY-SA 3.0
https://creativecommons.org/licenses/by-sa/3.0/
© Cburnett.
"@
Write-File "licenses/LICENSE_cburnett.txt" $cburnett

$runbat = @"
@echo off
setlocal
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate
pip install -r requirements.txt
python main_v2.py
"@
Write-File "run.bat" $runbat

$buildbat = @"
@echo off
setlocal
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
python tools\fetch_lichess_templates.py
pyinstaller -y offline_chess_assistant.spec
echo DONE. dist\OfflineChessAssistant\OfflineChessAssistant.exe
pause
"@
Write-File "build.bat" $buildbat

$fetch = @"
import os, requests, cairosvg
OUT = os.path.join('assets','templates','lichess')
os.makedirs(OUT, exist_ok=True)
PIECES = {
 'wP':'white_pawn.png','wN':'white_knight.png','wB':'white_bishop.png',
 'wR':'white_rook.png','wQ':'white_queen.png','wK':'white_king.png',
 'bP':'black_pawn.png','bN':'black_knight.png','bB':'black_bishop.png',
 'bR':'black_rook.png','bQ':'black_queen.png','bK':'black_king.png'}
def fetch(code):
  u=f'https://raw.githubusercontent.com/lichess-org/pieces/master/pieces/cburnett/{code}.svg'
  r=requests.get(u,timeout=20); r.raise_for_status(); return r.content
def main():
  for code,fname in PIECES.items():
    svg=fetch(code); out=os.path.join(OUT,fname)
    cairosvg.svg2png(bytestring=svg, write_to=out, output_width=160, output_height=160, background_color=None)
    print('Saved', out)
  print('DONE. CC BY-SA 3.0 (Cburnett).')
if __name__=='__main__': main()
"@
Write-File "tools/fetch_lichess_templates.py" $fetch

$spec_full = @"
import os
from PyInstaller.utils.hooks import collect_submodules
project_dir = os.path.abspath(os.path.dirname(__file__))
datas = [
 (os.path.join(project_dir,'assets','templates','lichess'),'assets/templates/lichess'),
 (os.path.join(project_dir,'assets','templates','chesscom'),'assets/templates/chesscom'),
 (os.path.join(project_dir,'licenses'),'licenses'),
]
binaries = [(os.path.join(project_dir,'stockfish','stockfish.exe'),'stockfish')]
hiddenimports = collect_submodules('PIL') + collect_submodules('PyQt6')
a = Analysis(['main_v2.py'], pathex=[project_dir], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports, hookspath=[], runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(a.pure, a.zipped_data)
exe = EXE(pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [], name='OfflineChessAssistant',
          console=False, debug=False)
"@
Write-File "offline_chess_assistant.spec" $spec_full

$spec_nostock = @"
import os
from PyInstaller.utils.hooks import collect_submodules
project_dir = os.path.abspath(os.path.dirname(__file__))
datas = [
 (os.path.join(project_dir,'assets','templates','lichess'),'assets/templates/lichess'),
 (os.path.join(project_dir,'assets','templates','chesscom'),'assets/templates/chesscom'),
 (os.path.join(project_dir,'licenses'),'licenses'),
]
binaries = []
hiddenimports = collect_submodules('PIL') + collect_submodules('PyQt6')
a = Analysis(['main_v2.py'], pathex=[project_dir], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports, hookspath=[], runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(a.pure, a.zipped_data)
exe = EXE(pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [], name='OfflineChessAssistant',
          console=False, debug=False)
"@
Write-File "offline_chess_assistant_nostockfish.spec" $spec_nostock

$workflow = @"
name: Build Windows EXE
on:
  push:
    tags: ['v*.*.*']
  workflow_dispatch:
jobs:
  build:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.11' }
      - run: pip install -r requirements.txt
      - run: python tools/fetch_lichess_templates.py
      - run: pip install pyinstaller
      - run: pyinstaller -y offline_chess_assistant_nostockfish.spec
      - uses: actions/upload-artifact@v4
        with: { name: OfflineChessAssistant-win64, path: dist/OfflineChessAssistant/* }
"@
Write-File ".github/workflows/build.yml" $workflow

Write-Host "==> Thiết lập venv + cài dependencies + fetch templates..." -ForegroundColor Cyan
python -m venv .venv
.\.venv\Scripts\pip install --upgrade pip | Out-Null
.\.venv\Scripts\pip install -r requirements.txt | Out-Null
.\.venv\Scripts\python tools\fetch_lichess_templates.py

Write-Host "==> Git init + commit..." -ForegroundColor Cyan
git init
git add .
git commit -m "feat: initial commit (PyQt6 app, TemplateWizard, Lichess templates, spec, docs)"

Write-Host "==> Tạo repo public trên GitHub + push (gh CLI)..." -ForegroundColor Cyan
$repoUrl = "https://github.com/$GitHubUser/$RepoName.git"
if (Get-Command gh -ErrorAction SilentlyContinue) {
  gh repo create "$GitHubUser/$RepoName" --public -y
  git remote add origin $repoUrl
  git branch -M main
  git push -u origin main
  Write-Host "`nDONE! Repo link:" -ForegroundColor Green
  Write-Host $repoUrl -ForegroundColor Yellow
} else {
  Write-Warning "Chưa có gh CLI. Tạo repo thủ công rồi chạy:"
  Write-Host "git remote add origin $repoUrl"
  Write-Host "git branch -M main"
  Write-Host "git push -u origin main"
}