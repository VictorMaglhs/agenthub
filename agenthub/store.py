"""Estado do app em ~/.agenthub: preferências, workspaces, pastas raiz, nomes, ramificações e arquivo."""
import datetime as dt
import json
from pathlib import Path

from .config import APP_DIR, HOME, PROJ_DIR


MARKERS = {"composer.json": "PHP", "package.json": "Node", "requirements.txt": "Python", "pyproject.toml": "Python",
           "go.mod": "Go", "docker-compose.yml": "Docker", "graphify-out": "graphify", "CLAUDE.md": "CLAUDE.md",
           ".claude/agents": "agentes próprios"}


def is_project(d):
    """Pasta que já é um projeto (git ou arquivo de stack): escolhida como raiz, vira um projeto só."""
    return any((d / k).exists() for k in (".git", *MARKERS))


def proj_of(cwd):
    try:
        c = Path(cwd).resolve()
    except OSError:
        return None
    for r in ROOTS:
        try:
            rel = c.relative_to(r.resolve())
            return r.name if is_project(r) else rel.parts[0]
        except (ValueError, IndexError, OSError):
            continue
    return None


IMG_DIR = APP_DIR / "imagens"
# workspace fixa do chat avulso; a pasta fica fora do AgentHub para o CLAUDE.md dele não entrar nas perguntas
AVUL, AVULSAS = "Avulsas", HOME / ".claude/avulsas"
ARQ_FILE = APP_DIR / "arquivadas.json"  # {sid: {"name", "t"}}; volta sozinha se a sessão for usada de novo
FORKS_FILE = APP_DIR / "ramificacoes.json"  # {sid novo: sid de origem}


def load_forks():
    try:
        return json.loads(FORKS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_fork(new, origin):
    d = load_forks()
    d[new] = origin
    FORKS_FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")


HIDDEN_FILE = APP_DIR / "projetos_ocultos.json"  # pastas de C:\Projects fora da rede


def load_hidden():
    return set(workspaces()[cur_ws()].get("hidden", []))


def save_hidden(names):
    ws_set(hidden=sorted(names))


def workspaces():
    """{nome: {"roots": [...], "hidden": [...]}}: cada workspace tem as próprias pastas raiz e projetos visíveis."""
    p = prefs()
    if not p.get("workspaces"):  # migra a configuração antiga (uma só) para a workspace "Principal"
        try:
            old = json.loads(HIDDEN_FILE.read_text(encoding="utf-8"))
        except Exception:
            old = []
        p = prefs(workspaces={"Principal": dict(roots=p.get("roots") or [str(PROJ_DIR)], hidden=sorted(old))},
                  ws="Principal")
    if AVUL not in p["workspaces"]:
        AVULSAS.mkdir(parents=True, exist_ok=True)
        p = prefs(workspaces={**p["workspaces"], AVUL: dict(roots=[str(AVULSAS)], hidden=[])})
    return p["workspaces"]


def cur_ws():
    ws = workspaces()
    c = prefs().get("ws")
    return c if c in ws else next(iter(ws))


def ws_set(**upd):
    ws = workspaces()
    ws[cur_ws()].update(upd)
    prefs(workspaces=ws)


NAMES_FILE = APP_DIR / "nomes.json"  # {sid: nome dado pelo usuário}


def load_names():
    try:
        return json.loads(NAMES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_name(sid, name):
    d = load_names()
    if name:
        d[sid] = name
    else:
        d.pop(sid, None)
    NAMES_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


STATE_FILE = APP_DIR / "estado.json"  # conversas, rascunhos, layout e janela: sobrevivem ao reabrir


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def utc_now():
    """No mesmo formato dos timestamps dos arquivos de sessão (comparáveis como texto)."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


PREFS_FILE = APP_DIR / "prefs.json"


def prefs(**upd):
    try:
        d = json.loads(PREFS_FILE.read_text(encoding="utf-8"))
    except Exception:
        d = {}
    if upd:
        d.update(upd)
        PREFS_FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
    return d


ROOTS = []  # pastas onde ficam os projetos; configuráveis no ⚙ → Projetos


def load_roots():
    ROOTS[:] = [Path(x) for x in workspaces()[cur_ws()].get("roots", [str(PROJ_DIR)])]
    return ROOTS


def all_roots():
    """Pastas raiz de todas as workspaces (menos Avulsas): sessão fora delas é avulsa."""
    return [Path(r) for n, w in workspaces().items() if n != AVUL for r in w.get("roots", [])]


def in_ws(cwd):
    """A sessão pertence à workspace atual? Avulsas fica com o que não cai em nenhuma raiz das outras."""
    if cur_ws() == AVUL:
        return under(cwd, [AVULSAS]) or not under(cwd, all_roots())
    return under(cwd, ROOTS)


def under(cwd, roots):
    try:
        c = Path(cwd).resolve()
        return any(c.is_relative_to(r.resolve()) for r in roots)
    except OSError:
        return False


load_roots()


def project_dirs():
    """(pasta raiz, projeto) de todas as raízes. shortcut: projetos com o mesmo nome em raízes diferentes se
    confundem (o id é o nome); se isso acontecer, trocar o id para incluir a raiz."""
    out = []
    for r in ROOTS:
        if is_project(r):
            out.append((r, r))
            continue
        try:
            out += [(r, d) for d in sorted(r.glob("*"), key=lambda x: x.name.lower())
                    if d.is_dir() and not d.name.startswith(".")]
        except OSError:
            pass
    return out


def load_arq():
    try:
        return json.loads(ARQ_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_arq(d):
    ARQ_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
