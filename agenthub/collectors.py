"""Coletores lentos: Headroom, RTK, sessões abertas, settings e dicas de consumo."""
import json
import os
import subprocess
import time
import urllib.request

from .config import CLAUDE, HEADROOM_URL, HOME, NOWIN, PLUGINS, RTK
from .theme import fmt


# ---------- coletores lentos ----------
def headroom(fresh=False):
    """fresh: pede ao Headroom uma leitura nova do uso do plano (API de uso, não gasta token; ele limita a 1/min)."""
    try:
        if fresh:
            urllib.request.urlopen(HEADROOM_URL + "/subscription-window", timeout=5).close()
        with urllib.request.urlopen(HEADROOM_URL + "/stats", timeout=3) as r:
            full = json.load(r)
        s = full["summary"]
        c, cost = s.get("compression", {}), s.get("cost", {})
        plan = ((full.get("subscription_window") or {}).get("latest")) or {}
        return dict(up=True, req=s.get("api_requests", 0), saved=c.get("total_tokens_saved_all_layers", 0),
                    usd=cost.get("total_saved_usd", 0), pct=cost.get("savings_pct", 0),
                    five=plan.get("five_hour"), week=plan.get("seven_day"), polled=plan.get("polled_at"))
    except Exception:
        return dict(up=False)


def latest_version():
    """Versão publicada no GitHub (branch main). Só lê um arquivo público; não gasta token."""
    try:
        # API, não raw.githubusercontent: o raw fica ~5 min em cache e mostrava a versão anterior
        url = "https://api.github.com/repos/VictorMaglhs/agenthub/contents/.claude-plugin/plugin.json"
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github.raw+json"})
        with urllib.request.urlopen(req, timeout=4) as r:
            return json.load(r).get("version")
    except Exception:
        return None


def rtk():
    if not RTK.exists():
        return None
    try:
        out = subprocess.run([str(RTK), "gain", "-f", "json"], capture_output=True, text=True,
                             timeout=10, creationflags=NOWIN).stdout
        return json.loads(out)["summary"]
    except Exception:
        return None


def open_sessions():
    """Sessões abertas agora (VS Code, terminal, app): {sessionId: {name, status, pid...}}. Não gasta tokens."""
    try:
        out = subprocess.run([CLAUDE, "agents", "--json"], capture_output=True, text=True, timeout=15,
                             creationflags=NOWIN, encoding="utf-8", errors="replace").stdout
        return {s["sessionId"]: s for s in json.loads(out) if s.get("sessionId")}
    except Exception:
        return {}


def settings():
    try:
        return json.loads((HOME / ".claude/settings.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


_FILES = {}
_SKIP = {".git", "node_modules", "vendor", "__pycache__", ".venv", "venv", "dist", "build", ".idea", ".next"}


def project_files(cwd):
    """Arquivos e pastas do projeto para o @ do chat (pastas terminam em /). Respeita o .gitignore; lê só o disco."""
    hit = _FILES.get(cwd)
    if hit and time.time() - hit[0] < 15:
        return hit[1]
    files = []
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=cwd, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=8, creationflags=NOWIN)
        files = out.stdout.splitlines() if out.returncode == 0 else []
    except Exception:
        pass
    if not files:  # sem git: percorre o disco pulando as pastas pesadas
        # shortcut: 20 mil arquivos no máximo, sem .gitignore fora de repositório git
        for root, dirs, fs in os.walk(cwd):
            dirs[:] = [d for d in dirs if d not in _SKIP]
            files += [os.path.relpath(os.path.join(root, f), cwd).replace("\\", "/") for f in fs]
            if len(files) > 20_000:
                break
    dirs = {"/".join(f.split("/")[:k]) + "/" for f in files for k in range(1, len(f.split("/")))}
    _FILES[cwd] = (time.time(), sorted(dirs) + files)
    return _FILES[cwd][1]


def plugins():
    return {"context-mode": (PLUGINS / "context-mode").exists(), "ponytail": (PLUGINS / "ponytail").exists(),
            "graphify": (HOME / ".claude/skills/graphify/SKILL.md").exists()}


def total(tok):
    return tok["inp"] + tok["cw"] + tok["cr"] + tok["out"]


def tips(n):
    """Dicas de redução de consumo, só quando a condição é real."""
    out, t = [], n["tok"]
    if n["ctx"] > 150_000 and n["st"] != "done":
        out.append(f"contexto em {fmt(n['ctx'])}: cada resposta relê tudo isso. /compact ou /clear reduz.")
    cached = t["cr"] + t["cw"] + t["inp"]
    if cached > 300_000 and t["cr"] / cached < 0.6:
        out.append(f"só {t['cr'] / cached:.0%} veio do cache: pausas longas expiram o cache e regravam o contexto.")
    return out
