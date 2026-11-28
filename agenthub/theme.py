"""Paleta, fontes, rótulos de estado e formatação de números/horas."""
import colorsys
import datetime as dt
from functools import lru_cache

from .config import MAC, WIN


# paleta
BG, PANEL, LINE = "#07090e", "#11141b", "#232834"
TEXT, MUTED, FAINT = "#eef1f6", "#9aa3b2", "#5f6878"
OK, WARN, BAD = "#3ddc84", "#f5c451", "#ff6b6b"
C_HUB, C_ACTIVE, C_WAIT, C_DONE, C_TOOL, C_MCP = "#a78bfa", "#56d4ff", "#7aa2f7", "#6f7889", "#7c8597", "#f5c451"
C_GLOBAL = "#f472b6"
C_PROJ = "#2dd4bf"  # célula "projetos"
C_ALERT = "#ff2d55"  # contexto grande: precisa compactar
CTX_ALERT = 150_000
PROJ_PALETTE = ["#f59e0b", "#84cc16", "#38bdf8", "#8b5cf6", "#facc15", "#10b981", "#fb923c", "#818cf8",
                "#d946ef", "#2dd4bf", "#a3e635", "#60a5fa"]
TOOL_COL = {"Bash": "#fb923c", "PowerShell": "#60a5fa", "Read": "#38bdf8", "Edit": "#a3e635", "Write": "#4ade80",
            "Grep": "#facc15", "Glob": "#fde047", "Agent": "#c084fc", "Task": "#c084fc", "Skill": "#f472b6",
            "WebFetch": "#22d3ee", "WebSearch": "#22d3ee", "TodoWrite": "#2dd4bf", "NotebookEdit": "#34d399"}


def tool_color(name):
    """Cor fixa para as ferramentas comuns; as outras ganham um matiz estável pelo nome."""
    if name in TOOL_COL:
        return TOOL_COL[name]
    r, g, b = colorsys.hls_to_rgb((sum(map(ord, name)) * 0.618034) % 1, 0.65, 0.7)
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


def proj_color(i):
    """Cor única por projeto: paleta fixa e, se acabar, matizes pelo ângulo áureo."""
    if i < len(PROJ_PALETTE):
        return PROJ_PALETTE[i]
    r, g, b = colorsys.hls_to_rgb((i * 0.618034) % 1, 0.62, 0.75)
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


def heavy(n):
    return n.get("kind", "hub" if not n.get("sub") else "agent") in ("hub", "agent") and n.get("ctx", 0) > CTX_ALERT \
        and n.get("st") not in ("done", "idle")  # agentes de ~/.claude/agents (valem em todo projeto)


STATE = {"active": ("TRABALHANDO", C_ACTIVE), "wait": ("ABERTA, ESPERANDO VOCÊ", C_WAIT), "closed": ("FECHADA", "#5b6478"),
         "done": ("CONCLUÍDO", C_DONE), "err": ("ERRO", BAD), "idle": ("DISPONÍVEL", "#4a5263")}
F_UI = "Segoe UI" if WIN else ("Helvetica Neue" if MAC else "DejaVu Sans")
F_MONO = "Consolas" if WIN else ("Menlo" if MAC else "DejaVu Sans Mono")
MODES = {"manual": ("✋  pede permissão", "#334155"), "acceptEdits": ("✎  aceita edições", "#facc15"),
         "plan": ("◇  só planeja", "#38bdf8"), "auto": ("⚡  automático", "#fb923c")}


def fmt(n):
    n = float(n or 0)
    for unit, d in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if abs(n) >= d:
            return f"{n / d:.1f}{unit}".replace(".", ",")
    return f"{int(n)}"


def hhmm(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S") if ts else "--:--:--"


@lru_cache(maxsize=512)
def mix(c1, c2, t):
    """Cor entre c1 (t=0) e c2 (t=1): faz o brilho sem transparência no Canvas."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))
