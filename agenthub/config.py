"""Plataforma, caminhos do Claude Code e tempos de leitura."""
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path


WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
HOME = Path.home()
APP_DIR = HOME / ".agenthub"  # estado do app (prefs, conversas, nomes, imagens coladas)
APP_DIR.mkdir(parents=True, exist_ok=True)
LOCAL = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData/Local"))
RTK = Path(shutil.which("rtk") or LOCAL / "Microsoft/WinGet/Packages/rtk-ai.rtk_Microsoft.Winget.Source_8wekyb3d8bbwe/rtk.exe")
HEADROOM_URL = "http://127.0.0.1:8787"
PROJECTS = HOME / ".claude/projects"
PLUGINS = HOME / ".claude/plugins/cache"
PROJ_DIR = next((d for d in (Path("C:/Projects"), HOME / "Projects", HOME / "projects") if d.is_dir()), HOME)
CLAUDE = shutil.which("claude") or str(HOME / (".local/bin/claude.exe" if WIN else ".local/bin/claude"))
SCAN_S, SLOW_S = 2, 15          # transcripts a cada 2 s; Headroom/RTK a cada 15 s
ACTIVE_S = 45                   # arquivo gravado há menos disso = agente trabalhando
TOOL_RECENT_S = 90              # ferramenta usada há menos disso aparece ligada ao agente ativo
FLOW_S = 10                     # pulso na conexão da ferramenta usada há menos disso
MAX_SESSIONS = 5
KEEP_DAYS = 3                  # a rede mostra sessões mexidas nestes dias; o uso continua contando só hoje
NOWIN = 0x08000000 if WIN else 0  # CREATE_NO_WINDOW (só existe no Windows)


def kill_tree(pid):
    """Encerra o processo e os filhos (taskkill no Windows; SIGTERM nos outros)."""
    if WIN:
        return subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except (OSError, ProcessLookupError):
        pass
