"""AgentHub — rede neural viva dos agentes do Claude Code + consumo de tokens.

Abrir:  python agenthub.pyw   (Windows sem console: pythonw agenthub.pyw)
Autoteste sem janela:  python agenthub.pyw --selftest
Só lê arquivos locais (.jsonl do Claude Code, proxy do Headroom, rtk): não gasta nenhum token.

Rede: roda do mouse = zoom · arrastar o fundo = mover · clique = detalhes · duplo clique = expandir ferramentas.
Painel: clique num agente ou sessão para ver o que faz e conversar (Ctrl+Enter envia; isso sim gasta tokens).
Botão direito = menu."""
import json, os, sys, re, base64, math, random, shutil, colorsys, subprocess, threading, time, urllib.request, datetime as dt, ctypes, collections, signal, webbrowser
from functools import lru_cache
from itertools import chain
from pathlib import Path

try:  # texto nítido em telas com escala (125%, 150%...)
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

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


def wheel_up(e):
    """Roda para cima: delta > 0 (Windows/macOS) ou Button-4 (Linux)."""
    return getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0


def bind_wheel(w, f, all_=False):
    for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        (w.bind_all(ev, f, add="+") if all_ else w.bind(ev, f))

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


def proj_of(cwd):
    try:
        c = Path(cwd).resolve()
    except OSError:
        return None
    for r in ROOTS:
        try:
            return c.relative_to(r.resolve()).parts[0]
        except (ValueError, IndexError, OSError):
            continue
    return None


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


def turns_of(sid, limit=30):
    """Pedidos do usuário e a última resposta de texto a cada um, para escolher o que levar numa ramificação."""
    f = next(PROJECTS.glob(f"*/{sid}.jsonl"), None)
    out = []
    if not f:
        return out
    with open(f, encoding="utf-8", errors="replace") as h:
        for line in h:
            try:
                d = json.loads(line)
            except Exception:
                continue
            c = (d.get("message") or {}).get("content")
            if d.get("type") == "user" and not d.get("isMeta") and not d.get("isCompactSummary"):
                txt = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if b.get("type") == "text")
                if txt.strip() and not txt.lstrip().startswith(("<", "[Request interrupted")):
                    out.append(dict(t=d.get("timestamp", ""), ask=txt.strip(), ans=""))
            elif d.get("type") == "assistant" and out and isinstance(c, list):
                txt = " ".join(b.get("text", "") for b in c if b.get("type") == "text").strip()
                if txt:
                    out[-1]["ans"] = txt
    return out[-limit:]


def old_sessions(proj, skip, limit=25):
    """Sessões de um projeto que estão fora da rede (antigas ou além das MAX_SESSIONS), da mais recente para a mais velha."""
    enc = re.sub("[^A-Za-z0-9]", "-", str(proj)).lower()
    fs = [f for d in PROJECTS.iterdir() if d.name.lower() == enc or d.name.lower().startswith(enc + "-")
          for f in d.glob("*.jsonl")]
    out = []
    for f in sorted(fs, key=lambda f: -f.stat().st_mtime):
        if len(out) >= limit:
            break
        if f.stem in skip:
            continue
        cwd = title = ""
        with open(f, encoding="utf-8", errors="replace") as h:
            for i, line in enumerate(h):
                if i > 300 or (cwd and title):
                    break
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                cwd = cwd or d.get("cwd", "")
                c = (d.get("message") or {}).get("content")
                if not title and d.get("type") == "user" and not d.get("isMeta") and not d.get("isCompactSummary"):
                    t = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if b.get("type") == "text")
                    if t.strip() and not t.lstrip().startswith(("<", "[Request interrupted")):
                        title = " ".join(t.split())[:90]
        if title and proj_of(cwd) == Path(proj).name:  # a pasta codificada pode bater com um projeto vizinho
            out.append((f.stem, f.stat().st_mtime, title))
    return out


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


def other_roots():
    """Pastas raiz das outras workspaces: sessões lá dentro não aparecem nesta."""
    me = {str(r) for r in ROOTS}
    return [Path(r) for n, w in workspaces().items() if n != cur_ws() for r in w.get("roots", []) if r not in me]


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
APP_CMDS = {"/compact": "resume a conversa e libera contexto", "/clear": "começa uma conversa nova neste painel",
            "/model": "troca o modelo das próximas mensagens (ex.: /model sonnet)"}


def _desc(f):
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[:15]:
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip().strip('"')[:90]
    return ""


def slash_cmds(cwd):
    """Comandos de / que funcionam no modo sem tela: os do app + skills e comandos do usuário, do projeto e de plugins."""
    out = dict(APP_CMDS)
    for base in [HOME / ".claude"] + ([Path(cwd) / ".claude"] if cwd else []):
        for f in base.glob("skills/*/SKILL.md"):
            out["/" + f.parent.name] = _desc(f)
        for f in base.glob("commands/*.md"):
            out["/" + f.stem] = _desc(f)
    for f in (HOME / ".claude/plugins/cache").glob("*/*/*/skills/*/SKILL.md"):
        out[f"/{f.parents[3].name}:{f.parent.name}"] = _desc(f)
    return out


MD_INLINE = re.compile(r"(\*\*[^*\n]+\*\*|`[^`\n]+`)")


def md_insert(t, text, tag):
    """Markdown básico no Text: títulos, listas, **negrito**, `código` e blocos ```."""
    code = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            code = not code
            if not code:  # fim do bloco: link que copia o bloco de cima
                t.insert("end", "⧉ copiar", (tag, "copiar"))
                t.insert("end", "\n", (tag,))
            continue
        if code:
            t.insert("end", line + "\n", (tag, "codebloco"))
            continue
        tags = (tag,)
        h = re.match(r"#{1,6}\s+", line)
        if h:
            line, tags = line[h.end():], (tag, "titulo")
        line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        for part in MD_INLINE.split(line):
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                t.insert("end", part[2:-2], tags + ("negrito",))
            elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                t.insert("end", part[1:-1], tags + ("codigo",))
            elif part:
                t.insert("end", part, tags)
        t.insert("end", "\n", tags)


def last_compact(sid):
    """Último compact_boundary gravado no transcript da sessão (ou None)."""
    for f in (HOME / ".claude/projects").glob(f"*/{sid}.jsonl") if sid else ():
        for line in reversed(f.read_text(encoding="utf-8", errors="replace").splitlines()):
            if '"compact_boundary"' in line:
                return json.loads(line)
    return None


def epoch(ts):
    try:
        return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0


def hhmm(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S") if ts else "--:--:--"


@lru_cache(maxsize=512)
def mix(c1, c2, t):
    """Cor entre c1 (t=0) e c2 (t=1): faz o brilho sem transparência no Canvas."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def tool_label(name, inp):
    """Nome do nó da ferramenta e o tipo: 'mcp' (plugin/MCP/skill) ou 'tool'."""
    if name.startswith("mcp__"):
        srv = name.split("__")[1]
        if srv.startswith("plugin_"):
            srv = srv[7:].split("_")[0]
        elif srv.startswith("claude_ai_"):
            srv = srv[10:].replace("_", " ")
        return srv, "mcp"
    if name == "Skill":
        return f"skill {inp.get('skill', '')}".strip(), "mcp"
    return name, "tool"


def target(inp):
    for k in ("file_path", "notebook_path", "path", "url", "pattern", "command", "description", "query", "code", "prompt"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            return " ".join(v.split())[:70]
    v = next((v for v in inp.values() if isinstance(v, str) and v.strip()), "")  # MCP com campos próprios
    return " ".join(v.split())[:70]


# ---------- Claude Code (transcripts) ----------
class Agent:
    """Estado de um .jsonl: sessão principal ou subagente."""

    def __init__(self, sid, aid=None):
        self.sid, self.id, self.sub = sid, aid or sid, aid is not None
        self.off = 0
        self.mtime = 0
        self.tok = dict(inp=0, cw=0, cr=0, out=0)
        self.ctx = 0
        self.ttl = 300  # validade do cache do prompt (5 min, ou 1 h quando a resposta gravou no cache de 1 h)
        self.tools, self.kinds, self.tool_at = collections.Counter(), {}, {}
        self.hist = collections.deque(maxlen=12)
        self.file = self.task = self.cwd = self.model = ""
        self.err = False
        self.meta = {}
        self.first, self.born = None, 0  # primeira mensagem e criação do arquivo, para achar de onde ramificou


class Transcripts:
    """Lê os .jsonl de forma incremental (só o que foi acrescentado) e monta a rede de agentes."""

    def __init__(self):
        self.agents, self.seen, self.spawn = {}, set(), {}  # spawn: id da chamada Agent -> quem delegou
        self.uuids = collections.defaultdict(set)  # uuid da mensagem -> sessões que a têm
        self.day, self.tot = None, {}

    def scan(self):
        today = dt.date.today()
        if self.day != today:
            self.day = today
            self.agents.clear(); self.seen.clear(); self.spawn.clear(); self.uuids.clear()
            self.tot = dict(inp=0, cw=0, cr=0, out=0, msgs=0)
        start = dt.datetime.combine(today, dt.time()).timestamp()
        kept = set(prefs().get("kept", []))  # sessões antigas trazidas de volta pelo cartão do projeto
        for f in chain(PROJECTS.glob("*/*.jsonl"), PROJECTS.glob("*/*/subagents/*.jsonl")):
            try:
                st = f.stat()
            except OSError:
                continue
            if st.st_mtime < start - KEEP_DAYS * 86400 and (f.parent.parent.name if f.parent.name == "subagents" else f.stem) not in kept:
                continue
            a = self.agents.get(f)
            if a is None:
                sub = f.parent.name == "subagents"
                a = self.agents[f] = Agent(f.parent.parent.name if sub else f.stem, f.stem[6:] if sub else None)
                a.born = getattr(st, "st_birthtime", st.st_ctime)
            if a.sub and st.st_mtime != a.mtime:
                try:
                    a.meta = json.loads(f.with_suffix(".meta.json").read_text(encoding="utf-8"))
                except Exception:
                    pass
            a.mtime = st.st_mtime
            if st.st_size <= a.off:
                continue
            with open(f, "rb") as fh:
                fh.seek(a.off)
                data = fh.read()
            cut = data.rfind(b"\n") + 1
            a.off += cut
            for line in data[:cut].splitlines():
                try:
                    self._line(a, json.loads(line), start)
                except Exception:
                    continue

    def _line(self, a, d, start):
        m = d.get("message") or {}
        c = m.get("content")
        blocks = c if isinstance(c, list) else []
        ts = epoch(d.get("timestamp", ""))
        a.cwd = d.get("cwd") or a.cwd
        if not a.sub and d.get("uuid"):
            self.uuids[d["uuid"]].add(a.sid)
            a.first = a.first or d["uuid"]
        if d.get("type") == "assistant":
            u, key = m.get("usage"), m.get("id") or d.get("uuid")
            if u and key not in self.seen:  # a mesma resposta vem em várias linhas (uma por bloco)
                self.seen.add(key)
                n = dict(inp=u.get("input_tokens", 0), cw=u.get("cache_creation_input_tokens", 0),
                         cr=u.get("cache_read_input_tokens", 0), out=u.get("output_tokens", 0))
                for k, v in n.items():
                    a.tok[k] += v
                a.ctx = n["inp"] + n["cw"] + n["cr"]
                cc = u.get("cache_creation") or {}
                a.ttl = 3600 if cc.get("ephemeral_1h_input_tokens") else 300 if cc.get("ephemeral_5m_input_tokens") else a.ttl
                a.model = m.get("model") or a.model
                if ts >= start:
                    for k, v in n.items():
                        self.tot[k] += v
                    self.tot["msgs"] += 1
            for b in blocks:
                if b.get("type") != "tool_use":
                    continue
                inp = b.get("input") or {}
                name, kind = tool_label(b.get("name", ""), inp)
                a.tools[name] += 1
                a.kinds[name], a.tool_at[name] = kind, ts
                a.file = inp.get("file_path") or inp.get("notebook_path") or a.file
                tg = (inp.get("args") or "carregou as instruções da skill") if b.get("name") == "Skill" else target(inp)
                a.hist.append((ts, name, tg))
                if b.get("name") in ("Agent", "Task"):
                    self.spawn[b.get("id")] = a.id
        elif d.get("subtype") == "compact_boundary":  # contexto cai já, sem esperar a próxima resposta
            a.ctx = (d.get("compactMetadata") or {}).get("postTokens") or 0
        elif d.get("type") == "user" and not d.get("isMeta"):
            for b in blocks:
                if b.get("type") == "tool_result":
                    a.err = bool(b.get("is_error"))
            texts = [c] if isinstance(c, str) else [b.get("text", "") for b in blocks if b.get("type") == "text"]
            t = next((x for x in texts if x.strip() and not x.lstrip().startswith("<")), None)
            if t:
                a.task = " ".join(t.split())[:200]

    def origin(self, a, sids):
        """Sessão de onde `a` ramificou: a mais recente, criada antes dela, que já tinha a 1ª mensagem dela."""
        born = {b.sid: b.born for b in self.agents.values() if not b.sub}
        cands = [x for x in self.uuids.get(a.first, ()) if x != a.sid and x in sids and born.get(x, 1e18) < a.born]
        return max(cands, key=born.get) if cands else None

    def graph(self):
        """Nós reais: sessões recentes de hoje e os subagentes delas, ligados a quem os delegou."""
        now = time.time()
        arq, others, names = load_arq(), other_roots(), load_names()
        cand = sorted((a for a in self.agents.values() if not a.sub and
                        not (a.sid in arq and a.mtime <= arq[a.sid].get("t", 0) + 5) and
                        (under(a.cwd, [AVULSAS]) if cur_ws() == AVUL else (proj_of(a.cwd) or not under(a.cwd, others)))),
                       key=lambda a: -a.mtime)
        kept = set(prefs().get("kept", []))
        mains = cand[:MAX_SESSIONS] + [a for a in cand[MAX_SESSIONS:] if a.sid in kept]
        sids = {a.sid for a in mains}
        out, gdefs = [], _defs_in(str(HOME / ".claude/agents"))
        pairs = project_dirs()
        projs = [d for _, d in pairs]
        root_of = {d.name: r for r, d in pairs}
        many = len(ROOTS) > 1
        pcol = {d.name: proj_color(i) for i, d in enumerate(projs)}  # cor pela lista completa: ocultar não troca cores
        hidden = load_hidden()
        projs = [d for d in projs if d.name not in hidden]
        ran = {b.meta.get("agentType") for b in self.agents.values() if b.sub and b.sid in sids}
        for a in list(self.agents.values()):
            if a.sid not in sids:
                continue
            live = now - a.mtime < ACTIVE_S
            if a.sub:
                st = "done" if a.meta.get("finished") else "active" if live else "wait"
                parent = self.spawn.get(a.meta.get("toolUseId"), a.sid)
                name, task = a.meta.get("agentType") or "subagente", a.meta.get("description") or a.task
                glob = name in gdefs and name not in agent_defs(a.cwd)
                info, agent = {**gdefs, **agent_defs(a.cwd)}.get(name), name
            else:
                fk = load_forks().get(a.sid)
                glob, info, agent, fork = False, None, None, fk if fk in sids else self.origin(a, sids)
                st, parent = ("active" if live else "wait"), None
                name, task = names.get(a.sid) or f"{Path(a.cwd).name or 'sessão'} · {a.sid[:4]}", a.task
            if a.err and st != "done":
                st = "err"
            if not a.sub:  # agentes definidos no projeto que ainda não rodaram nesta sessão
                ran_here = {b.meta.get("agentType") for b in self.agents.values() if b.sub and b.sid == a.sid}
                for dname, info_ in agent_defs(a.cwd).items():
                    if dname not in ran_here:
                        out.append(dict(id=f"{a.id}#{dname}", parent=a.id, name=dname, sub=True, st="idle",
                                        info=info_, agent=dname, cwd=a.cwd, task="", file="", model="", tok=dict(inp=0, cw=0, cr=0, out=0), ctx=0,
                                        mtime=0, tools=[], hist=[]))
            out.append(dict(id=a.id, parent=parent, fork=None if a.sub else fork, name=name, sub=a.sub, st=st, glob=glob, pcol=None if a.sub else pcol.get(proj_of(a.cwd)), info=info, agent=agent, cwd=a.cwd, task=task, file=a.file,
                            model=a.meta.get("model") or a.model, tok=dict(a.tok), ctx=a.ctx, ttl=a.ttl, mtime=a.mtime,
                            tools=[(n, c, a.kinds[n], a.tool_at.get(n, 0)) for n, c in a.tools.most_common()],
                            hist=list(a.hist)[::-1]))
        z = dict(cwd=mains[0].cwd if mains else "", file="", model="", tok=dict(inp=0, cw=0, cr=0, out=0), ctx=0,
                 mtime=0, tools=[], hist=[])
        # o nó "projetos" aparece sempre: é por ele (e pelo ⚙ → Projetos) que se escolhe o que mostrar
        out.append(dict(z, id="#projetos", parent=None, name="projetos", sub=False, st="idle", proj=True, agent=None,
                        task="", info=dict(description="Pastas vigiadas: " + ", ".join(str(r) for r in ROOTS) +
                                           ". Marque acima o que aparece; pastas raiz em ⚙ → Projetos.")))
        if many:  # uma célula por pasta raiz, com os projetos dela
            out += [dict(z, id=f"#grupo#{r}", parent="#projetos", name=r.name or str(r), sub=True, st="idle",
                         proj=True, pcol=proj_color(len(pcol) + k), agent=None, task="",
                         info=dict(description=f"Pasta raiz {r}" + ("" if any(q == r for q, _ in pairs) else
                                   " · sem subpastas: cada subpasta dela vira um projeto")))
                    for k, r in enumerate(ROOTS)]
        out += [dict(z, id=f"#proj#{d.name}", parent=f"#grupo#{root_of[d.name]}" if many else "#projetos", name=d.name,
                     sub=True, st="idle", proj=True, pcol=pcol[d.name],
                     agent=None, cwd=str(d), task="", info=dict(description=project_desc(d))) for d in projs]
        if out and gdefs:  # célula dos globais: os que estão rodando aparecem ligados a quem delegou
            z = dict(cwd=mains[0].cwd if mains else "", file="", model="", tok=dict(inp=0, cw=0, cr=0, out=0), ctx=0, mtime=0, tools=[], hist=[])
            out.append(dict(z, id="#globais", parent=None, name="agentes globais", sub=False, st="idle", glob=True,
                            info=dict(description="Agentes de ~/.claude/agents: valem em todos os projetos."),
                            agent=None, task=""))
            out += [dict(z, id=f"#globais#{g}", parent="#globais", name=g, sub=True, st="idle", glob=True,
                         info=d, agent=g, task="") for g, d in gdefs.items() if g not in ran]
        return out


@lru_cache(maxsize=32)
def _defs_in(folder):
    out = {}
    for f in Path(folder).glob("*.md"):
        try:
            head = f.read_text(encoding="utf-8").split("---")[1]
        except Exception:
            continue
        meta = dict(l.split(":", 1) for l in head.splitlines() if ":" in l)
        out[meta.get("name", f.stem).strip()] = {k: meta.get(k, "").strip() for k in ("description", "model", "tools")}
    return out


def agent_defs(cwd):
    """Agentes do .claude/agents do projeto (sobe a partir do cwd); os globais ficam na célula própria."""
    out = {}
    for p in chain([Path(cwd)], Path(cwd).parents) if cwd else []:
        if (p / ".claude/agents").is_dir():
            out.update(_defs_in(str(p / ".claude/agents")))
            break
    return out


MARKERS = {"composer.json": "PHP", "package.json": "Node", "requirements.txt": "Python", "pyproject.toml": "Python",
           "go.mod": "Go", "docker-compose.yml": "Docker", "graphify-out": "graphify", "CLAUDE.md": "CLAUDE.md",
           ".claude/agents": "agentes próprios"}


def project_desc(d):
    stack = sorted({v for k, v in MARKERS.items() if (d / k).exists()})
    try:
        head = (d / ".git/HEAD").read_text().strip()
        git = "branch " + head.rsplit("/", 1)[-1] if head.startswith("ref:") else "HEAD solto"
    except OSError:
        git = "sem git na raiz"
    return f"{d} · {git}" + (f" · {', '.join(stack)}" if stack else "")


# ---------- coletores lentos ----------
def headroom():
    try:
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


# ---------- rede ----------
class Net:
    """Grafo de força no Canvas: sessões no centro, subagentes ligados a quem delegou, ferramentas sob demanda."""

    def __init__(self, app, parent):
        import tkinter as tk
        self.app = app
        self.cv = tk.Canvas(parent, bg=BG, highlightthickness=0)
        self.nodes, self.edges, self.pos, self.vel = {}, [], {}, {}
        self.z, self.ox, self.oy = 1.0, None, None
        self.sel, self.expanded, self.settle, self.drawn, self.focus = None, set(), 0, [], None
        self.moved, self._group = {}, []  # deslocamento que o usuário deu a nós com âncora
        self.pinned = {}  # nó -> casa fixada (F / botão direito); a física continua, mas segura ele firme lá
        self.dragging, self.marked = set(), set()  # marked: Shift + botão direito; Shift+R/A/F/T agem neles
        self._press, self.autofit = None, True
        self.physics, self.initial = prefs().get("physics", True), True  # desligada: só monta o layout inicial
        cv = self.cv
        cv.bind("<ButtonPress-1>", self._down)
        cv.bind("<B1-Motion>", self._move)
        cv.bind("<ButtonRelease-1>", self._up)
        cv.bind("<Double-Button-1>", self._double)
        bind_wheel(cv, self._wheel)
        cv.bind("<Shift-Button-3>", self._mark)

    def _mark(self, e):
        i = self.hit(e.x, e.y)
        if i:
            self.marked.symmetric_difference_update({i})
            self.draw(time.time())
            self.app._keys_draw()
        return "break"  # sem Shift o botão direito segue abrindo o menu

    # ----- dados -> nós -----
    def set_graph(self, data):
        now = time.time()
        nodes, edges = {}, []
        root = f"#proj#{self.focus}" if self.focus else None
        if root:
            data = [dict(n) for n in data if n["id"] == root or
                    (not n["id"].startswith("#") and proj_of(n["cwd"]) == self.focus)]
        ids = {n["id"] for n in data}
        for n in data:
            n.pop("anchor", None)
        home = {} if root else {n["id"]: f"#proj#{proj_of(n['cwd'])}" for n in data
                                if not n["sub"] and not n["id"].startswith("#") and n.get("fork") not in ids}
        home = {k: v for k, v in home.items() if v in ids}
        busy = set(home.values())
        hubs = sorted((n for n in data if not n["sub"] and n.get("fork") not in ids and n["id"] not in home
                       and n["id"] != "#projetos"), key=lambda n: -n["mtime"])
        if not root and "#projetos" in ids:
            # árvore radial: projetos no centro, cada projeto com uma fatia do círculo e as sessões dele na borda da fatia;
            # globais e sessões fora de C:\Projects ganham fatias próprias
            byid, kids = {n["id"]: n for n in data}, {}
            for k, v in home.items():
                kids.setdefault(v, []).append(k)
            byid["#projetos"]["anchor"] = (0, 0)
            items = [(n, 1 + 2 * len(kids[n["id"]]) if n["id"] in kids else 0.7)
                     for n in data if n["id"].startswith("#proj#")] + [(n, 2.5) for n in hubs]
            tot, a0 = sum(w for _, w in items) or 1, -math.pi / 2
            for n, w in items:
                span = 2 * math.pi * w / tot
                mid = a0 + span / 2
                if n["id"] in kids:
                    ks = sorted(kids[n["id"]], key=lambda k: -byid[k]["mtime"])
                    for jj, k in enumerate(ks):
                        ang = a0 + span * (jj + 0.5) / len(ks)
                        byid[k]["anchor"] = (560 * math.cos(ang), 560 * math.sin(ang))
                r_ = 280 if n["id"] in kids else 210 if n["id"].startswith("#proj#") else 560
                n["anchor"] = (r_ * math.cos(mid), r_ * math.sin(mid))
                a0 += span
            for g in (n for n in data if n["id"].startswith("#grupo#")):
                ch_ = [n["anchor"] for n in data if n.get("parent") == g["id"] and "anchor" in n]
                if ch_:
                    g["anchor"] = (sum(x for x, _ in ch_) / len(ch_) * 0.5, sum(y for _, y in ch_) / len(ch_) * 0.5)
            hubs = []
        for i, n in enumerate(hubs):
            ang = 2 * math.pi * i / max(len(hubs), 1)
            rad = 240 if root else 300
            n["anchor"] = (0, 0) if len(hubs) == 1 and not root else (rad * math.cos(ang), rad * math.sin(ang))
        ids = {n["id"] for n in data}
        for n in data:
            T = total(n["tok"])
            base = 20 if n["id"] == "#projetos" else 13 if not n["sub"] else 10 if n["id"] in busy else 7
            if n["id"] == root:
                n["anchor"], base = (0, 0), 18
            nodes[n["id"]] = dict(n, kind="hub" if not n["sub"] or n["id"] == root else "agent",
                                  r=base + min(16, 3.2 * math.log10(1 + T / 1e4)))
            if root and not n["sub"] and n.get("fork") not in ids:
                edges.append((root, n["id"], "deleg", n["st"] == "active"))
            if n.get("fork") in ids:
                edges.append((n["fork"], n["id"], "fork", n["st"] == "active"))
            if n["id"] in home:
                edges.append((home[n["id"]], n["id"], "proj", n["st"] == "active"))
            if n["sub"] and n["id"] != root:
                p = n["parent"] if n["parent"] in ids else None
                if p:
                    kind = "trunk" if n["id"] in busy else "avail" if n["st"] == "idle" else "deleg"
                    edges.append((p, n["id"], kind, n["st"] == "active"))
            for name, cnt, kind, at in n["tools"]:
                recent = n["st"] == "active" and now - at < TOOL_RECENT_S
                if n["id"] in self.expanded or recent:
                    tid = f"{n['id']}|{name}"
                    nodes[tid] = dict(id=tid, kind=kind, name=name, cnt=cnt, at=at, owner=n["id"],
                                      r=4 + min(4, math.log2(1 + cnt)), st="tool")
                    edges.append((n["id"], tid, "tool", now - at < FLOW_S))
        for i, x in nodes.items():
            if i in self.moved:
                if "anchor" in x:
                    x["anchor"] = (x["anchor"][0] + self.moved[i][0], x["anchor"][1] + self.moved[i][1])
                elif i in self.pos:  # agente arrastado: fica onde foi solto
                    x["anchor"] = tuple(self.pos[i])
        changed = set(nodes) != set(self.nodes)
        for i in list(self.pos):
            if i not in nodes:
                self.pos.pop(i); self.vel.pop(i, None)
        for i, n in nodes.items():
            if i not in self.pos:
                src = n.get("owner") or n.get("parent") or n.get("fork")
                bx, by = self.pos.get(src, n.get("anchor", (0, 0)))
                self.pos[i] = [bx + random.uniform(-40, 40), by + random.uniform(-40, 40)]
                self.vel[i] = [0.0, 0.0]
        self.nodes, self.edges = nodes, edges
        if self.sel not in nodes:
            self.sel = None
        if changed:
            self.settle = 180

    # ----- física -----
    def step(self):
        P, V, ids = self.pos, self.vel, list(self.nodes)
        F = {i: [0.0, 0.0] for i in ids}
        for k, a in enumerate(ids):
            ax, ay = P[a]
            for b in ids[k + 1:]:
                dx, dy = ax - P[b][0], ay - P[b][1]
                d2 = dx * dx + dy * dy + 0.01
                if d2 > 360_000:
                    continue
                d = math.sqrt(d2)
                f = (9000 if self.nodes[a]["kind"] == self.nodes[b]["kind"] == "hub" else 2200) / d2
                F[a][0] += f * dx / d; F[a][1] += f * dy / d
                F[b][0] -= f * dx / d; F[b][1] -= f * dy / d
        for a, b, kind, _ in self.edges:
            dx, dy = P[b][0] - P[a][0], P[b][1] - P[a][1]
            d = math.hypot(dx, dy) or 0.01
            f = 0.03 * (d - {"tool": 60, "fork": 200, "proj": 280, "trunk": 260}.get(kind, 150))
            F[a][0] += f * dx / d; F[a][1] += f * dy / d
            F[b][0] -= f * dx / d; F[b][1] -= f * dy / d
        top = 0.0
        for i in ids:
            n = self.nodes[i]
            if i in self.dragging:  # quem está na mão não sofre física
                V[i][0] = V[i][1] = 0.0
                continue
            ax, ay = n.get("anchor", (0, 0))
            if i in self.pinned:
                ax, ay = self.pinned[i]
            g = 0.25 if i in self.pinned else 0.15 if i in self.moved else 0.05 if "anchor" in n else 0.002
            F[i][0] += (ax - P[i][0]) * g; F[i][1] += (ay - P[i][1]) * g
            v = V[i]
            v[0] = max(-20, min(20, (v[0] + F[i][0]) * 0.8))
            v[1] = max(-20, min(20, (v[1] + F[i][1]) * 0.8))
            P[i][0] += v[0]; P[i][1] += v[1]
            top = max(top, abs(v[0]) + abs(v[1]))
        return top

    # ----- desenho -----
    def color(self, n):
        if heavy(n):
            return C_ALERT
        if n.get("pcol"):
            return n["pcol"]
        if n.get("proj"):
            return C_PROJ
        if n.get("glob"):
            return C_GLOBAL
        if n["kind"] == "mcp":
            return C_MCP
        if n["kind"] == "tool":
            return tool_color(n["name"])
        if n["kind"] == "hub" and n["st"] in ("active", "wait"):
            return C_HUB
        return STATE[n["st"]][1]

    def animate(self):
        # a física roda sempre (antes parava ao assentar e a rede "congelava" até um nó novo aparecer)
        run = self.physics or (self.initial and self.settle > 0)
        moving = bool(self.nodes) and run and self.step() >= 0.08
        if self.settle > 0:
            self.settle = self.settle - 1 if moving else 0
            if self.autofit:  # a câmera acompanha a rede até ela assentar, já centralizada
                self.fit()
                self.autofit = self.settle > 0
        if self.nodes and self.settle == 0:
            self.initial = False
        busy = moving or self.settle > 0 or any(e[3] for e in self.edges) or any(
            n["st"] == "active" for n in self.nodes.values())
        self.draw(time.time())
        return busy

    def _s(self, p):
        return p[0] * self.z + self.ox, p[1] * self.z + self.oy

    def draw(self, t):
        cv = self.cv
        if self.ox is None:
            self.ox, self.oy = cv.winfo_width() / 2, cv.winfo_height() / 2
        cv.delete("all")
        if not self.nodes:
            cv.create_text(cv.winfo_width() / 2, cv.winfo_height() / 2, fill=FAINT, font=(F_UI, 11),
                           text="Nenhuma sessão do Claude Code hoje.")
            return
        for a, b, kind, flow in self.edges:
            (x1, y1), (x2, y2) = self._s(self.pos[a]), self._s(self.pos[b])
            col = self.color(self.nodes[b])
            mx, my = (x1 + x2) / 2 - (y2 - y1) * 0.12, (y1 + y2) / 2 + (x2 - x1) * 0.12
            cv.create_line(x1, y1, mx, my, x2, y2, smooth=True, fill=mix(col, BG, 0.4 if kind == "fork" else 0.62 if flow else 0.78),
                           width=2 if kind in ("fork", "proj", "trunk") else 1.4 if kind == "deleg" else 1,
                           dash=(2, 4) if kind == "avail" else (7, 4) if kind == "fork" else ())
            if flow:  # pulsos percorrendo a conexão, de quem delega/usa para o destino
                for k in range(3):
                    u = (t * (0.45 if kind == "deleg" else 0.8) + k / 3) % 1
                    px = (1 - u) ** 2 * x1 + 2 * (1 - u) * u * mx + u * u * x2
                    py = (1 - u) ** 2 * y1 + 2 * (1 - u) * u * my + u * u * y2
                    cv.create_oval(px - 4, py - 4, px + 4, py + 4, fill=mix(col, BG, 0.7), outline="")
                    cv.create_oval(px - 1.8, py - 1.8, px + 1.8, py + 1.8, fill=col, outline="")
        self.drawn = []
        order = sorted(self.nodes.values(), key=lambda n: (n["id"] == self.sel, n["kind"] in ("hub", "agent")))
        for n in order:
            x, y = self._s(self.pos[n["id"]])
            r = n["r"] * max(0.6, min(self.z, 1.6))
            col = self.color(n)
            if n["kind"] in ("hub", "agent"):
                if n["st"] not in ("done", "idle", "closed"):
                    for m, a in ((2.7, 0.9), (1.8, 0.78)):
                        cv.create_oval(x - r * m, y - r * m, x + r * m, y + r * m, fill=mix(col, BG, a), outline="")
                if n["st"] == "active":
                    pr = r * (1.55 + 0.35 * math.sin(t * 3.2))
                    cv.create_oval(x - pr, y - pr, x + pr, y + pr, outline=mix(col, BG, 0.45), width=1)
                fill = {"done": mix(col, BG, 0.55), "wait": mix(col, BG, 0.3), "closed": mix(col, BG, 0.5)}.get(n["st"], col)
                cv.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline=mix(col, "#ffffff", 0.3) if n["st"] == "active" else "")
                if n["st"] == "done":
                    cv.create_oval(x - r * 0.45, y - r * 0.45, x + r * 0.45, y + r * 0.45, fill=BG, outline="")
                if n["st"] == "err":
                    cv.create_oval(x - r - 4, y - r - 4, x + r + 4, y + r + 4, outline=BAD, width=2)
                if heavy(n):
                    ar = r + 6 + (3 * math.sin(t * 5) if n["st"] == "active" else 0)
                    cv.create_oval(x - ar, y - ar, x + ar, y + ar, outline=C_ALERT, width=2)
            else:
                cv.create_oval(x - r * 1.8, y - r * 1.8, x + r * 1.8, y + r * 1.8, fill=mix(col, BG, 0.86), outline="")
                cv.create_oval(x - r, y - r, x + r, y + r, fill=mix(col, BG, 0.25), outline="")
            if n["id"] in self.pinned:
                px, py = x + r * 0.75, y - r * 0.75
                cv.create_oval(px - 3.5, py - 3.5, px + 3.5, py + 3.5, fill=TEXT, outline=BG, width=1.5)
            if n["id"] in self.marked:
                cv.create_oval(x - r - 3, y - r - 3, x + r + 3, y + r + 3, outline=C_HUB, width=2)
            if n["id"] == self.sel:
                cv.create_oval(x - r - 7, y - r - 7, x + r + 7, y + r + 7, outline=TEXT, width=1, dash=(3, 3))
            if n["kind"] in ("hub", "agent") or self.z > 0.85 or n["id"] == self.sel:
                main = n["kind"] in ("hub", "agent")
                cv.create_text(x, y + r + 9, text=n["name"], anchor="n", fill=TEXT if main else MUTED,
                               font=(F_UI, 9 if main else 8, "bold" if n["kind"] == "hub" else "normal"))
                sub = fmt(total(n["tok"])) + " tokens" if main else f"×{n['cnt']}"
                cv.create_text(x, y + r + 25, text=sub, anchor="n", fill=FAINT, font=(F_UI, 8))
            self.drawn.append((n["id"], x, y, r))

    # ----- interação -----
    def hit(self, x, y):
        for i, nx, ny, r in reversed(self.drawn):
            if (x - nx) ** 2 + (y - ny) ** 2 <= (r + 6) ** 2:
                return i
        return None

    def _subtree(self, i):
        kids = {}
        for a, b, _, _ in self.edges:
            kids.setdefault(a, []).append(b)
        out, stack, seen = [], [i], {i}
        while stack:
            for y in kids.get(stack.pop(), []):
                if y not in seen:
                    seen.add(y); out.append(y); stack.append(y)
        return out

    def _down(self, e):
        i = self.hit(e.x, e.y)
        self._press = (e.x, e.y, self.ox, self.oy, i, False, time.time())
        self._group = self._subtree(i) if i else []
        # estado no início do arrasto: cada movimento parte daqui (antes somava o recuo da física e o nó "fugia")
        self._drag0 = {k: (tuple(self.pos[k]), self.moved.get(k, (0, 0)), (self.nodes.get(k) or {}).get("anchor"),
                           self.pinned.get(k)) for k in ([i] + self._group if i else []) if k in self.pos}

    def _move(self, e):
        x0, y0, ox, oy, i, _, t0 = self._press
        if abs(e.x - x0) + abs(e.y - y0) > 3:
            if i:  # arrasta o nó e tudo o que pende dele, sem deformar
                dx, dy = (e.x - x0) / self.z, (e.y - y0) / self.z
                for k, (p0, m0, a0, pin0) in self._drag0.items():
                    if k not in self.pos:
                        continue
                    self.pos[k] = [p0[0] + dx, p0[1] + dy]
                    self.vel[k] = [0.0, 0.0]
                    self.moved[k] = (m0[0] + dx, m0[1] + dy)
                    n = self.nodes.get(k)
                    if n:  # sem âncora (agentes): ganha uma onde foi solto, para não voltar sozinho
                        n["anchor"] = (a0[0] + dx, a0[1] + dy) if a0 else tuple(self.pos[k])
                    if pin0:
                        self.pinned[k] = (pin0[0] + dx, pin0[1] + dy)
                self.dragging = set(self._drag0)
                self.autofit = False
            else:
                self.ox, self.oy, self.autofit = ox + e.x - x0, oy + e.y - y0, False
            self._press = (x0, y0, ox, oy, i, True, t0)
            self.draw(time.time())

    def _up(self, e):
        if not self._press:
            return
        _, _, _, _, i, moved, t0 = self._press
        self.dragging = set()
        if not moved and time.time() - t0 < 0.35 and (i or self.sel):  # clique rápido: abre/fecha
            self.sel = i
            self.app.show_details()
            self.app._keys_draw()
            self.cv.after_idle(self.cv.focus_set)  # atalhos ativos; para digitar, clique na caixa

    def _double(self, e):
        i = self.hit(e.x, e.y)
        if i and i.startswith("#proj#") and not self.focus:
            return self.app._focus(i[6:])
        if i and self.nodes[i]["kind"] in ("hub", "agent"):
            self.expanded.symmetric_difference_update({i})
            self.app.rebuild()

    def _wheel(self, e):
        f = 1.12 if wheel_up(e) else 1 / 1.12
        nz, self.autofit = max(0.25, min(3.0, self.z * f)), False
        f = nz / self.z
        self.ox, self.oy, self.z = e.x - (e.x - self.ox) * f, e.y - (e.y - self.oy) * f, nz
        self.draw(time.time())

    def fit(self):
        """Centraliza a rede e ajusta o zoom para caber tudo na tela."""
        W, H = self.cv.winfo_width(), self.cv.winfo_height()
        if W < 50 or not self.pos:
            return
        xs, ys = [p[0] for p in self.pos.values()], [p[1] for p in self.pos.values()]
        bw, bh = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        self.z = max(0.35, min(1.2, (W - 200) / bw, (H - 180) / bh))
        self.ox = W / 2 - (max(xs) + min(xs)) / 2 * self.z
        self.oy = H / 2 - (max(ys) + min(ys)) / 2 * self.z

    def reset_view(self):
        self.initial = True
        self.autofit, self.settle = True, max(self.settle, 1)
        self.fit()


# ---------- widgets arredondados ----------
def rounded(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2, x1, y2,
           x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


class RoundButton:
    """Botão em pílula: hover clareia, desabilitado esmaece. Aceita pack/pack_forget como um widget."""

    def __init__(self, parent, text, command, color, fg=BG, h=30, padx=16, font=(F_UI, 9, "bold")):
        import tkinter as tk, tkinter.font as tkf
        self.cv = tk.Canvas(parent, height=h, bg=PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.text, self.cmd, self.color, self.fg, self.h, self.font = text, command, color, fg, h, font
        self.state, self.hover, self._f, self.padx = "normal", False, tkf.Font(font=font), padx
        self._fit()
        for ev, fn in (("<Enter>", lambda e: self._hov(True)), ("<Leave>", lambda e: self._hov(False)),
                       ("<Configure>", lambda e: self.draw()), ("<ButtonRelease-1>", self._click)):
            self.cv.bind(ev, fn)

    def __getattr__(self, k):  # pack, pack_forget, winfo_manager...
        return getattr(self.cv, k)

    def _fit(self):
        self.cv.config(width=self._f.measure(self.text) + 2 * self.padx)

    def _hov(self, v):
        self.hover = v
        self.draw()

    def _click(self, e):
        if self.state == "normal" and self.cmd:
            self.cmd()

    def config(self, state=None, text=None, color=None):
        if text is not None and text != self.text:
            self.text = text
            self._fit()
        self.state, self.color = state or self.state, color or self.color
        self.draw()

    def draw(self):
        cv = self.cv
        cv.delete("all")
        w, h = max(cv.winfo_width(), int(cv["width"]) if cv.winfo_width() < 2 else 0), self.h
        off = self.state != "normal"
        col = mix(self.color, PANEL, 0.6) if off else mix(self.color, "#ffffff", 0.18) if self.hover else self.color
        rounded(cv, 1, 1, w - 1, h - 1, h / 2 - 1, fill=col, outline="")
        cv.create_text(w / 2, h / 2, text=self.text, fill=mix(self.fg, col, 0.5) if off else self.fg, font=self.font)
        cv.config(cursor="arrow" if off else "hand2")


class RoundBox:
    """Caixa de cantos arredondados em volta de um widget (Text); a borda acende com o foco."""

    def __init__(self, parent, make, height, r=12, pad=9):
        import tkinter as tk
        self.cv = cv = tk.Canvas(parent, height=height, bg=PANEL, highlightthickness=0, bd=0)
        self.r, self.pad, self.border = r, pad, LINE
        self.w = make(cv)
        self.win = cv.create_window(pad, pad, window=self.w, anchor="nw")
        cv.bind("<Configure>", lambda e: self.draw())
        self.w.bind("<FocusIn>", lambda e: self.set_border(C_HUB), add="+")
        self.w.bind("<FocusOut>", lambda e: self.set_border(LINE), add="+")

    def __getattr__(self, k):
        return getattr(self.cv, k)

    def set_border(self, c):
        self.border = c
        self.draw()

    def draw(self):
        cv, w, h = self.cv, self.cv.winfo_width(), self.cv.winfo_height()
        cv.delete("box")
        rounded(cv, 1, 1, w - 1, h - 1, self.r, fill=BG, outline=self.border, width=1, tags="box")
        cv.tag_lower("box")
        cv.itemconfig(self.win, width=max(1, w - 2 * self.pad), height=max(1, h - 2 * self.pad))


class Tabs:
    """Abas em pílula: só a página ativa aparece; com uma aba só, a barra some."""

    def __init__(self, parent, names, on_change=None):
        import tkinter as tk
        self.bar, self.body = tk.Frame(parent, bg=PANEL), tk.Frame(parent, bg=PANEL)
        self.pages, self.btns, self.cur, self.visible, self.on_change = {}, {}, None, None, on_change
        for nm in names:
            self.pages[nm] = tk.Frame(self.body, bg=PANEL)
            self.btns[nm] = RoundButton(self.bar, nm, lambda nm=nm: self.select(nm), PANEL, fg=MUTED, h=26,
                                        padx=12, font=(F_UI, 8, "bold"))
        self.show(names)

    def show(self, names):
        vis = [n for n in self.btns if n in names]
        if vis == self.visible:
            return
        self.visible = vis
        for b in self.btns.values():
            b.pack_forget()
        for nm in vis if len(vis) > 1 else ():
            self.btns[nm].pack(side="left", padx=(0, 2))
        self.select(self.cur if self.cur in vis else vis[0], force=True)

    def select(self, nm, force=False):
        if nm == self.cur and not force:
            return
        self.cur = nm
        for k, b in self.btns.items():
            b.fg = TEXT if k == nm else MUTED
            b.config(color=LINE if k == nm else PANEL)
            if k != nm:
                self.pages[k].pack_forget()
        self.pages[nm].pack(fill="both", expand=True)
        if self.on_change:
            self.on_change(nm)


# ---------- painel lateral ----------
def resets(iso):
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    except Exception:
        return ""
    mins = int((t - dt.datetime.now().astimezone()).total_seconds() // 60)
    if mins < 0:
        return "renovando"
    if mins < 60 * 24:
        return f"renova em {mins // 60}h{mins % 60:02d} ({t:%H:%M})"
    dias = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"][t.weekday()]
    return f"renova {dias} {t:%d/%m %H:%M}"


class App:
    def __init__(self):
        load_roots()
        import tkinter as tk
        self.tk = tk
        self.tr = Transcripts()
        self.data, self.slow, self.st, self._busy, self._last_slow = [], dict(hr=dict(up=False), rtk=None, pl={}), {}, False, 0
        self.root = r = tk.Tk()
        r.title("AgentHub")
        r.configure(bg=BG)
        r.geometry("1200x740")
        r.minsize(760, 480)

        self.net = Net(self, r)
        self.net.cv.pack(fill="both", expand=True)

        # cartão flutuante do nó: cabeçalho + abas Resumo / Atividade / Conversa
        self.card = side = tk.Frame(r, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        head = tk.Frame(side, bg=PANEL, cursor="fleur")
        head.pack(fill="x", padx=(16, 10), pady=(10, 0))
        self.card_kind = tk.Label(head, text="", bg=PANEL, fg=FAINT, font=(F_UI, 7, "bold"), anchor="w", cursor="fleur")
        self.card_kind.pack(side="left", fill="x", expand=True)
        x_btn = tk.Label(head, text="✕", bg=PANEL, fg=MUTED, font=(F_UI, 10), cursor="hand2")
        x_btn.pack(side="right")
        x_btn.bind("<Button-1>", lambda e: self._close_card())
        x_btn.bind("<Enter>", lambda e: x_btn.config(fg=TEXT))
        x_btn.bind("<Leave>", lambda e: x_btn.config(fg=MUTED))
        self.card_icons, self._kind_txt = [], ""
        for ic, tip, fn in (("✎", "renomear", lambda: self._rename()), ("🗄", "arquivar", lambda: self._archive()),
                            ("⑂", "ramificar", lambda: self._fork())):
            b = tk.Label(head, text=ic, bg=PANEL, fg=MUTED, font=(F_UI, 10), cursor="hand2")
            b.bind("<Button-1>", lambda e, fn=fn: fn())
            b.bind("<Enter>", lambda e, b=b, tip=tip: (b.config(fg=TEXT), self.card_kind.config(text=tip.upper())))
            b.bind("<Leave>", lambda e, b=b: (b.config(fg=MUTED), self.card_kind.config(text=self._kind_txt)))
            self.card_icons.append(b)
        self.card_title = tk.Label(side, text="", bg=PANEL, fg=TEXT, font=(F_UI, 12, "bold"), anchor="w", cursor="fleur")
        self.card_title.pack(fill="x", padx=16)
        sub = tk.Frame(side, bg=PANEL)
        sub.pack(fill="x", padx=16, pady=(0, 8))
        self.card_state = tk.Label(sub, text="", bg=PANEL, font=(F_UI, 8, "bold"))
        self.card_state.pack(side="left")
        self.card_sub = tk.Label(sub, text="", bg=PANEL, fg=MUTED, font=(F_UI, 8), anchor="w")
        self.card_sub.pack(side="left", fill="x", expand=True)
        self._card_subf = sub
        self.card_info = tk.Label(side, text="", bg=PANEL, fg=FAINT, font=(F_UI, 8), anchor="w", justify="left",
                                  wraplength=340)
        self.av_links = tk.Frame(sub, bg=PANEL)
        for txt_, fn in (("＋ nova pergunta", lambda: self._avulso_new()), ("ver na rede", lambda: self._avulso_goto())):
            l_ = tk.Label(self.av_links, text=txt_, bg=PANEL, fg=C_HUB, font=(F_UI, 8, "bold"), cursor="hand2")
            l_.pack(side="left", padx=(10, 0))
            l_.bind("<Button-1>", lambda e, fn=fn: fn())
        for w_ in (head, self.card_kind, self.card_title):
            w_.bind("<ButtonPress-1>", lambda e: setattr(self, "_grab", (e.x_root - side.winfo_x(), e.y_root - side.winfo_y())))
            w_.bind("<B1-Motion>", lambda e: side.place_configure(x=max(0, e.x_root - self._grab[0]),
                                                                  y=max(0, e.y_root - self._grab[1])))
        self.ctabs = Tabs(side, ["Conversa", "Resumo", "Atividade"],
                          lambda nm: self.inp.focus_set() if nm == "Conversa" and hasattr(self, "inp") else None)
        self.ctabs.bar.pack(fill="x", padx=12, pady=(0, 4))
        tk.Frame(side, bg=LINE, height=1).pack(fill="x")
        self.ctabs.body.pack(fill="both", expand=True, pady=(0, 12))

        def text_(parent):
            t = tk.Text(parent, height=4, bg=PANEL, fg=TEXT, bd=0, highlightthickness=0, wrap="word", padx=16, pady=6,
                        font=(F_UI, 9), cursor="arrow", spacing1=1)
            t.pack(fill="both", expand=True)
            return t
        self.txt, self.hist = text_(self.ctabs.pages["Resumo"]), text_(self.ctabs.pages["Atividade"])
        grip = tk.Label(side, text="◢", bg=PANEL, fg=FAINT, font=(F_UI, 8), cursor="size_nw_se")
        grip.place(relx=1, rely=1, anchor="se", x=-2, y=0)
        grip.bind("<B1-Motion>", lambda e: side.place_configure(width=max(320, e.x_root - side.winfo_rootx()),
                                                                height=max(300, e.y_root - side.winfo_rooty())))
        self._card_geom = None

        # botão ⚙ e painel geral, em abas: Uso / Economia / Conversas / Ações
        self.gear = tk.Canvas(r, width=40, height=40, bg=BG, highlightthickness=0, cursor="hand2")
        self.gear.place(relx=1, x=-16, y=16, anchor="ne")
        self._gear_hover = False
        self.gear.bind("<Enter>", lambda e: (setattr(self, "_gear_hover", True), self._gear_btn()))
        self.gear.bind("<Leave>", lambda e: (setattr(self, "_gear_hover", False), self._gear_btn()))
        self.gear.bind("<ButtonRelease-1>", lambda e: self._toggle_panel())
        self._avulso = False
        self.chat_ic = tk.Canvas(r, width=40, height=40, bg=BG, highlightthickness=0, cursor="hand2")
        self.chat_ic.place(relx=1, x=-64, y=16, anchor="ne")
        self.chat_ic.bind("<ButtonRelease-1>", lambda e: self._avulso_toggle())
        self.panel = gp = tk.Frame(r, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        self.ptabs = Tabs(gp, ["Uso", "Economia", "Projetos", "Conversas", "Arquivo", "Ações"],
                          lambda nm: self._fill_projects(self.proj_tab) if nm == "Projetos" and hasattr(self, "proj_tab") else None)
        self.ptabs.bar.pack(fill="x", padx=12, pady=(12, 6))
        tk.Frame(gp, bg=LINE, height=1).pack(fill="x")
        self.foot = tk.Label(gp, text="", bg=PANEL, fg=FAINT, font=(F_UI, 7), anchor="w")
        self.foot.pack(side="bottom", fill="x", padx=16, pady=(0, 10))
        self.ptabs.body.pack(fill="both", expand=True, pady=(6, 4))
        uso = self.ptabs.pages["Uso"]
        hero = tk.Frame(uso, bg=PANEL)
        hero.pack(fill="x", padx=16, pady=(6, 10))
        tk.Label(hero, text="Seu uso hoje", bg=PANEL, fg=MUTED, font=(F_UI, 8, "bold")).pack(anchor="w")
        self.total = tk.Label(hero, text="—", bg=PANEL, fg=TEXT, font=(F_UI, 20, "bold"))
        self.total.pack(anchor="w")
        self.sub = tk.Label(hero, text="", bg=PANEL, fg=MUTED, font=(F_UI, 8))
        self.sub.pack(anchor="w")
        self.meters = [self._meter(uso, "Limite das próximas 5 horas"), self._meter(uso, "Limite da semana")]
        self.g_eco, self.g_act = text_(self.ptabs.pages["Economia"]), text_(self.ptabs.pages["Conversas"])
        self.g_arq = text_(self.ptabs.pages["Arquivo"])
        pcv = tk.Canvas(self.ptabs.pages["Projetos"], bg=PANEL, highlightthickness=0, bd=0)
        pcv.pack(fill="both", expand=True)
        self.proj_tab = tk.Frame(pcv, bg=PANEL)
        win = pcv.create_window(16, 6, window=self.proj_tab, anchor="nw")
        self.proj_tab.bind("<Configure>", lambda e: pcv.config(scrollregion=pcv.bbox("all")))
        pcv.bind("<Configure>", lambda e: pcv.itemconfig(win, width=e.width - 32))
        bind_wheel(pcv, lambda e: pcv.yview_scroll(-1 if wheel_up(e) else 1, "units")
                     if str(e.widget).startswith(str(pcv)) else None, all_=True)
        for t_ in (self.txt, self.hist, self.g_eco, self.g_act, self.g_arq):
            for tag, kw in {"h": dict(font=(F_UI, 8, "bold"), foreground=FAINT, spacing1=10, spacing3=3),
                            "title": dict(font=(F_UI, 13, "bold")), "m": dict(foreground=MUTED),
                            "f": dict(foreground=FAINT, font=(F_UI, 8)), "b": dict(font=(F_UI, 9, "bold")),
                            "ok": dict(foreground=OK), "alert": dict(foreground=C_ALERT, font=(F_UI, 9, "bold")),
                            "warn": dict(foreground=WARN), "bad": dict(foreground=BAD),
                            **{k: dict(foreground=c, font=(F_UI, 8, "bold")) for k, (_, c) in STATE.items()}}.items():
                t_.tag_configure(tag, **kw)
        self._out = self.txt
        acts = tk.Frame(self.ptabs.pages["Ações"], bg=PANEL)
        acts.pack(fill="x", padx=16, pady=(8, 0))
        acts.columnconfigure((0, 1), weight=1, uniform="a")
        top_btn = []
        self.phys_btn = None
        for i, (txt_, fn, col) in enumerate((
                ("⟳  Atualizar", lambda: self._kick(True), C_HUB),
                ("◎  Centralizar", self.net.reset_view, LINE),
                ("⌕  Projetos novos", self._rescan, C_PROJ),
                ("↗  Headroom", lambda: webbrowser.open(HEADROOM_URL + "/dashboard"), LINE),
                ("📌  Manter na frente", lambda: self._topmost(top_btn[0]), LINE),
                ("⏸  Pausar física", self._toggle_physics, LINE),
                ("⏻  Fechar", self._quit, LINE))):
            b = RoundButton(acts, txt_, fn, col, fg=BG if col != LINE else TEXT, h=30, padx=10, font=(F_UI, 8))
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0 if i % 2 else 0, 6 if i % 2 == 0 else 0), pady=3)
            if txt_.startswith("📌"):
                top_btn.append(b)
                self._top_btn = b
            if "física" in txt_:
                self.phys_btn = b
            if txt_.startswith("⟳"):
                self.upd_btn = b
        tk.Label(self.ptabs.pages["Ações"], text="Dica: o botão direito do mouse abre estas ações em qualquer lugar. "
                 "Os atalhos ficam à esquerda da rede; segure Shift ou Ctrl para ver os que valem agora.", bg=PANEL, fg=FAINT, font=(F_UI, 8), wraplength=280,
                 justify="left").pack(anchor="w", padx=16, pady=(10, 0))
        r.bind("<Button-3>", self._menu)
        if MAC:  # no Tk do macOS o botão direito pode chegar como Button-2
            r.bind("<Button-2>", self._menu)
        self.root.after(60, self._phys_label)
        r.bind("<Escape>", self._esc)
        r.bind("<Configure>", lambda e: self._fit_floats() if e.widget is r else None)

        self._chat_ui(self.ctabs.pages["Conversa"])
        self.hide_btn = RoundButton(self.ctabs.pages["Resumo"], "🙈  Ocultar este projeto da rede",
                                    lambda: self._set_hidden(self.net.sel[6:], True), LINE, fg=TEXT, h=28, padx=12,
                                    font=(F_UI, 8))
        self.proj_pick = tk.Frame(self.ctabs.pages["Resumo"], bg=PANEL)
        self.arq_btn = RoundButton(self.ctabs.pages["Resumo"], "🗄  Arquivar", self._archive, LINE, fg=TEXT,
                                   h=28, padx=12, font=(F_UI, 8))
        self.fork_btn = RoundButton(self.ctabs.pages["Resumo"], "⑂  Ramificar esta conversa", self._fork, C_HUB,
                                    h=28, padx=12, font=(F_UI, 8, "bold"))
        self.focus_btn = RoundButton(self.ctabs.pages["Resumo"], "◉  Abrir a rede deste projeto",
                                     lambda: self._focus(self.net.sel[6:]), C_HUB, h=28, padx=12, font=(F_UI, 8, "bold"))
        self.back_btn = RoundButton(r, "←  Todos os projetos", lambda: self._focus(None), LINE, fg=TEXT, h=30, padx=14,
                                    font=(F_UI, 9, "bold"))
        self.back_btn.cv.config(bg=BG)
        self.ws_btn = RoundButton(r, "", self._ws_menu, LINE, fg=TEXT, h=30, padx=14, font=(F_UI, 9, "bold"))
        self.ws_btn.cv.config(bg=BG)
        self._ws_label()
        self.ws_btn.place(x=16, y=16)
        import tkinter.font as tkf
        self._kfont, self._mods = tkf.Font(font=(F_UI, 8, "bold")), set()
        self.keys_cv = tk.Canvas(r, width=270, height=10, bg=BG, highlightthickness=0)
        self.keys_cv.place(x=16, y=54)
        for ks in ("Shift_L", "Shift_R", "Control_L", "Control_R"):
            r.bind_all(f"<KeyPress-{ks}>", lambda e, m=ks[:-2]: (self._mods.add(m), self._keys_draw()), add="+")
            r.bind_all(f"<KeyRelease-{ks}>", lambda e, m=ks[:-2]: (self._mods.discard(m), self._keys_draw()), add="+")
        r.bind("<FocusOut>", lambda e: (self._mods.clear(), self._keys_draw()) if e.widget is r else None, add="+")
        self.root.after(80, lambda: self.tk.Misc.lift(self.ws_btn.cv))
        r.bind("<KeyPress>", self._key)
        self.card_title.bind("<Double-Button-1>", lambda e: self._rename())
        self.rescan_btn = RoundButton(self.ctabs.pages["Resumo"], "⌕  Procurar projetos novos", self._rescan, C_PROJ,
                                      h=28, padx=12, font=(F_UI, 8))
        self.root.after(50, self._gear_btn)

        r.protocol("WM_DELETE_WINDOW", self._quit)
        self._restore_state()
        self.refresh()
        self.tick()

    # ----- janelas flutuantes -----
    def _gear_btn(self):
        cv, on = self.gear, self.panel.winfo_manager() or self._gear_hover
        cv.delete("all")
        cv.create_oval(2, 2, 38, 38, fill=mix(C_HUB, PANEL, 0.25) if on else PANEL,
                       outline=C_HUB if on else LINE, width=1)
        cv.create_text(20, 20, text="⚙", fill=BG if on else TEXT, font=(F_UI, 14))
        cv, on = self.chat_ic, self._avulso
        cv.delete("all")
        cv.create_oval(2, 2, 38, 38, fill=mix(C_HUB, PANEL, 0.25) if on else PANEL, outline=C_HUB if on else LINE, width=1)
        cv.create_text(20, 21, text="💬", fill=TEXT, font=(F_UI, 12))

    def _toggle_panel(self, show=None):
        show = not self.panel.winfo_manager() if show is None else show
        if show:
            self.panel.place(relx=1, x=-16, y=64, anchor="ne", width=460,
                             height=min(350, max(260, self.root.winfo_height() - 80)))
            self.panel.lift()
            self.tk.Misc.lift(self.gear)  # Canvas.lift mexe nos itens, não no widget
            self._gear_draw()
        else:
            self.panel.place_forget()
        self._gear_btn()

    def _wake(self):
        self.net.settle = max(self.net.settle, 120)

    def _toggle_physics(self):
        self.net.physics = not self.net.physics
        prefs(physics=self.net.physics)
        self._phys_label()

    def _phys_label(self):
        on = self.net.physics
        if self.phys_btn:
            self.phys_btn.config(text="⏸  Pausar física" if on else "▶  Ligar física", color=LINE if on else WARN)
            self.phys_btn.fg = TEXT if on else BG
            self.phys_btn.draw()

    def _menu(self, e):
        """Menu do botão direito: ações do nó clicado (se houver) e as ações gerais do monitor."""
        tk = self.tk
        if getattr(self, "_pop", None):
            self._pop.destroy()
        i = self.net.hit(e.x, e.y) if e.widget is self.net.cv else None
        n = self.net.nodes.get(i) if i else None

        def on_node(fn):
            def go():
                self.net.sel = i
                self.show_details()
                fn()
            return go
        groups = []
        if n:
            node = [("◉", "Abrir detalhes e conversa", on_node(lambda: None), None, "Enter")]
            if n["kind"] == "hub" and not i.startswith("#"):
                node += [("✎", "Renomear", lambda: self._rename(i), None, "F2"),
                         ("⑂", "Ramificar esta conversa", lambda: self._fork(self._chat_target(n)), None, "R"),
                         ("🗄", "Arquivar", on_node(self._archive), None, "A")]
            if i.startswith("#proj#"):
                node += [("◎", "Abrir a rede deste projeto", lambda: self._focus(i[6:]), None),
                         ("🙈", "Ocultar da rede", lambda: self._set_hidden(i[6:], True), None)]
            if n["kind"] in ("hub", "agent"):
                node.append(("⋯", "Esconder ferramentas" if i in self.net.expanded else "Mostrar ferramentas usadas",
                             lambda: (self.net.expanded.symmetric_difference_update({i}), self.rebuild()), None, "T"))
            node.append(("📍", "Soltar (a rede volta a organizar)", lambda: self._pin(i), None, "F")
                        if i in self.net.pinned else ("📌", "Fixar aqui", lambda: self._pin(i), None, "F"))
            groups.append((n["name"], node))
        top = bool(self.root.attributes("-topmost"))
        groups.append(("Monitor", [
            ("⟳", "Atualizar agora", lambda: self._kick(True), None, "Ctrl+R"),
            ("◎", "Centralizar a rede", self.net.reset_view, None, "C"),
            *([("📍", ("Soltar o nó fixado" if len(self.net.pinned) == 1 else f"Soltar os {len(self.net.pinned)} nós fixados"), self._unpin_all, None, "Shift+F")]
              if self.net.pinned else []),
            ("⌕", "Procurar projetos novos", self._rescan, None),
            ("⏸" if self.net.physics else "▶", "Física", self._toggle_physics, "ligada" if self.net.physics else "pausada", "P"),
            ("📌", "Manter na frente", lambda: self._topmost(self._top_btn), "ligado" if top else None),
            ("↗", "Painel do Headroom", lambda: webbrowser.open(HEADROOM_URL + "/dashboard"), None),
            ("⚙", "Uso, economia e projetos", lambda: self._toggle_panel(True), None)]))
        if self.net.focus:
            groups[-1][1].insert(0, ("←", "Voltar para todos os projetos", lambda: self._focus(None), None))
        groups.append((None, [("⏻", "Fechar o monitor", self._quit, "danger")]))

        self._popup(groups, e.x_root, e.y_root)

    def _popup(self, groups, x0, y0):
        """Menu flutuante: grupos de (ícone, texto, ação, estado[, atalho])."""
        tk = self.tk
        if getattr(self, "_pop", None):
            self._pop.destroy()
        w = self._pop = tk.Toplevel(self.root, bg=LINE)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        box = tk.Frame(w, bg=PANEL)
        box.pack(padx=1, pady=1)
        for gi, (title, items) in enumerate(groups):
            if gi:
                tk.Frame(box, bg=LINE, height=1).pack(fill="x", padx=8, pady=4)
            if title:
                tk.Label(box, text=title.upper()[:34], bg=PANEL, fg=FAINT, font=(F_UI, 7, "bold"),
                         anchor="w").pack(fill="x", padx=14, pady=(6 if gi == 0 else 2, 2))
            for icon, label, fn, state, *key in items:
                danger = state == "danger"
                row = tk.Frame(box, bg=PANEL, cursor="hand2")
                row.pack(fill="x", padx=6)
                parts = [tk.Label(row, text=icon, bg=PANEL, fg=BAD if danger else MUTED, font=(F_UI, 10), width=3),
                         tk.Label(row, text=label, bg=PANEL, fg=BAD if danger else TEXT, font=(F_UI, 9), anchor="w")]
                parts[0].pack(side="left", pady=4)
                parts[1].pack(side="left", fill="x", expand=True, padx=(0, 18))
                if state and not danger:
                    parts.append(tk.Label(row, text=state, bg=PANEL, font=(F_UI, 8, "bold"),
                                          fg=OK if state in ("ligada", "ligado") else WARN))
                    parts[-1].pack(side="right", padx=(0, 10))
                if key and key[0]:
                    parts.append(tk.Label(row, text=key[0], bg=PANEL, fg=FAINT, font=(F_UI, 8)))
                    parts[-1].pack(side="right", padx=(0, 10))

                def hover(on, row=row, parts=parts, danger=danger):
                    c = mix(BAD, PANEL, 0.82) if danger and on else LINE if on else PANEL
                    for x in [row] + parts:
                        x.config(bg=c)

                def click(e, fn=fn):
                    w.destroy()
                    self._pop = None
                    fn()
                for x in [row] + parts:
                    x.bind("<Enter>", lambda e, h=hover: h(True))
                    x.bind("<Leave>", lambda e, h=hover: h(False))
                    x.bind("<ButtonRelease-1>", click)
        tk.Frame(box, bg=PANEL, height=4).pack()
        w.update_idletasks()
        x = min(x0, w.winfo_screenwidth() - w.winfo_reqwidth() - 8)
        y = min(y0, w.winfo_screenheight() - w.winfo_reqheight() - 40)
        w.geometry(f"+{x}+{y}")
        w.focus_force()
        w.bind("<FocusOut>", lambda e: (w.destroy(), setattr(self, "_pop", None)))
        w.bind("<Escape>", lambda e: (w.destroy(), setattr(self, "_pop", None)))

    def _topmost(self, b):
        on = not self.root.attributes("-topmost")
        self.root.attributes("-topmost", on)
        b.config(text="📌  Na frente: ligado" if on else "📌  Manter na frente", color=WARN if on else LINE)
        b.fg = BG if on else TEXT
        b.draw()

    def _show_card(self, nid):
        """Encaixa a janela ao lado do nó: à direita se couber, senão à esquerda."""
        W, H = self.root.winfo_width(), self.root.winfo_height()
        g = self._card_geom or {}
        w, h = g.get("width", 380), min(g.get("height", 540), max(300, H - 32))
        x, y = self.net._s(self.net.pos.get(nid, (0, 0)))
        gap = self.net.nodes[nid]["r"] * max(0.6, min(self.net.z, 1.6)) + 28
        cx = x + gap if x + gap + w <= W - 16 else max(16, x - gap - w)
        cy = min(max(16, y - 90), max(16, H - 16 - h))
        self.card.place(x=int(cx), y=int(cy), width=w, height=h)
        self.card.lift()

    def _fork(self, c=None):
        """Ramificar: escolhe quais trechos levar (sessão nova só com eles) ou a conversa inteira (--fork-session)."""
        tk, c = self.tk, c or self.cur
        if not c or not c["hub"]:
            return
        if (self.chats.get(c["key"]) or {}).get("busy"):
            return
        turns = turns_of(c["hub"])
        w = tk.Toplevel(self.root, bg=PANEL)
        w.title("Ramificar")
        self._center(w, 640, 660)
        w.transient(self.root)
        w.grab_set()
        tk.Label(w, text=f"⑂  Ramificar {c['name']}", bg=PANEL, fg=TEXT, font=(F_UI, 12, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(w, text="A conversa original fica intacta. Escolha o que a ramificação precisa saber.",
                 bg=PANEL, fg=MUTED, font=(F_UI, 8), anchor="w").pack(fill="x", padx=18)
        seg = tk.Frame(w, bg=PANEL)
        seg.pack(fill="x", padx=16, pady=(12, 6))
        mode = tk.StringVar(value="pick")
        lst = tk.Frame(w, bg=PANEL)
        hint = tk.Label(w, text="", bg=PANEL, fg=FAINT, font=(F_UI, 8), anchor="w", justify="left", wraplength=520)
        btns = {}

        def set_mode(m):
            mode.set(m)
            for k, b in btns.items():
                b.fg = TEXT if k == m else MUTED
                b.config(color=LINE if k == m else PANEL)
            if m == "pick":
                hint.pack_forget()
                lst.pack(fill="both", expand=True, padx=16, before=ask_lbl)
            else:
                lst.pack_forget()
                hint.config(text="Leva tudo o que já foi dito. Use quando o assunto continua o mesmo: assuntos "
                                 "antigos vêm junto e a primeira resposta relê o contexto inteiro (mais caro).")
                hint.pack(fill="x", padx=18, pady=(4, 8), before=ask_lbl)
        for k, label in (("pick", "Só o que eu escolher"), ("full", "Conversa inteira")):
            btns[k] = RoundButton(seg, label, lambda k=k: set_mode(k), PANEL, fg=MUTED, h=28, padx=14,
                                  font=(F_UI, 8, "bold"))
            btns[k].pack(side="left", padx=(0, 4))

        top_ = tk.Frame(lst, bg=PANEL)
        top_.pack(fill="x", padx=2, pady=(2, 6))
        tk.Label(top_, text="Clique nos pedidos que a ramificação precisa saber", bg=PANEL, fg=FAINT,
                 font=(F_UI, 8), anchor="w").pack(side="left")
        sc = tk.Canvas(lst, bg=BG, highlightthickness=1, highlightbackground=LINE, bd=0)
        sc.pack(fill="both", expand=True)
        rows = tk.Frame(sc, bg=BG)
        win_ = sc.create_window(0, 0, window=rows, anchor="nw")
        rows.bind("<Configure>", lambda e: sc.config(scrollregion=sc.bbox("all")))
        sc.bind("<Configure>", lambda e: sc.itemconfig(win_, width=e.width - 2))

        def wheel(e):
            sc.yview_scroll(-1 if wheel_up(e) else 1, "units")
            return "break"
        bind_wheel(sc, wheel)
        picks = []
        cnt = tk.Label(top_, bg=PANEL, fg=MUTED, font=(F_UI, 8, "bold"))

        def count():
            cnt.config(text=f"{sum(v.get() for v, *_ in picks)} de {len(picks)}")
        for txt_, val in (("nenhum", False), ("todos", True)):
            l_ = tk.Label(top_, text=txt_, bg=PANEL, fg=C_HUB, font=(F_UI, 8, "bold"), cursor="hand2")
            l_.pack(side="right", padx=(10, 0))
            l_.bind("<Button-1>", lambda e, val=val: ([v.set(val) or p() for v, _, p in picks], count()))
        cnt.pack(side="right", padx=(10, 0))

        def row(k, tn):
            v = tk.BooleanVar(value=k >= len(turns) - 2)  # os dois últimos já vêm marcados
            f = tk.Frame(rows, bg=BG, cursor="hand2")
            f.pack(fill="x")
            chk = tk.Label(f, bg=BG, font=(F_UI, 12), width=2, cursor="hand2")
            chk.pack(side="left", anchor="n", padx=(8, 2), pady=6)
            body = tk.Frame(f, bg=BG, cursor="hand2")
            body.pack(side="left", fill="x", expand=True, padx=(0, 12), pady=7)
            ask_ = tk.Label(body, text=" ".join(tn["ask"].split())[:260], bg=BG, fg=TEXT, font=(F_UI, 9),
                            anchor="w", justify="left", wraplength=520, cursor="hand2")
            hora = hhmm(epoch(tn["t"])) if tn["t"] else ""
            ans = " ".join(tn["ans"].split())
            resumo = (ans[:160] + ("…" if len(ans) > 160 else "")) if ans else "sem resposta"
            meta = tk.Label(body, text=hora + "  ·  " + resumo, bg=BG, fg=FAINT, font=(F_UI, 8), anchor="w",
                            justify="left", wraplength=520, cursor="hand2")
            ask_.pack(fill="x")
            meta.pack(fill="x", pady=(2, 0))
            parts = [f, chk, body, ask_, meta]

            def paint(h=False):
                on = v.get()
                bg = mix(C_HUB, BG, 0.82) if on else LINE if h else BG
                chk.config(text="☑" if on else "☐", fg=C_HUB if on else MUTED)
                for x in parts:
                    x.config(bg=bg)

            def toggle(e):
                v.set(not v.get())
                paint(True)
                count()
            for x in parts:
                x.bind("<Button-1>", toggle)
                bind_wheel(x, wheel)
                x.bind("<Enter>", lambda e: paint(True))
                x.bind("<Leave>", lambda e: paint(False))
            tk.Frame(rows, bg=LINE, height=1).pack(fill="x")
            paint()
            picks.append((v, tn, paint))
        for k, tn in enumerate(turns):
            row(k, tn)
        if not turns:
            tk.Label(rows, text="Não achei mensagens nesta conversa.", bg=BG, fg=FAINT, font=(F_UI, 9)).pack(pady=12)
        count()
        sc.after(80, lambda: sc.yview_moveto(1))  # os mais recentes ficam embaixo

        ask_lbl = tk.Label(w, text="O que você quer fazer na ramificação?", bg=PANEL, fg=MUTED,
                           font=(F_UI, 8, "bold"), anchor="w")
        ask_lbl.pack(fill="x", padx=18, pady=(10, 4))
        ask = tk.Text(w, height=4, bg=BG, fg=TEXT, insertbackground=TEXT, bd=0, highlightthickness=1,
                      highlightbackground=LINE, highlightcolor=C_HUB, wrap="word", font=(F_UI, 9), padx=8, pady=6)
        ask.pack(fill="x", padx=16)
        bar = tk.Frame(w, bg=PANEL)
        bar.pack(fill="x", padx=16, pady=14)

        def criar():
            pedido = ask.get("1.0", "end").strip()
            escolhidos = [tn for v, tn, _ in picks if v.get()]
            if mode.get() == "pick":
                if not escolhidos and not pedido:
                    return hint.config(text="Marque algum trecho ou escreva o que quer fazer.") or hint.pack(fill="x", padx=18)
                partes = [f"Esta conversa é uma ramificação de \"{c['name']}\". Contexto trazido de lá:"]
                for tn in escolhidos:
                    ans = " ".join(tn["ans"].split())
                    partes.append(f"\n- Pedido: {' '.join(tn['ask'].split())[:1500]}"
                                  + (f"\n  Resposta: {ans[:2500]}" if ans else ""))
                partes.append("\n---\n" + (pedido or "Confirme em uma frase o que entendeu e aguarde meu pedido."))
                msg, show = "\n".join(partes), (pedido or "(sem pedido)") + f"   · {len(escolhidos)} trecho(s) da original"
            else:
                msg = show = pedido or "Resuma em 3 linhas onde paramos e aguarde meu próximo pedido."
            w.destroy()
            ch = self.chats[c["key"]] = dict(log=[], busy=True, sid=None, fork=mode.get(), t0=time.time())
            self._shown = None
            self.net.sel = c["hub"]  # abre o cartão da original para mostrar o progresso
            self.show_details()
            self.ctabs.select("Conversa")
            self._say(ch, "aviso", f"⑂ Criando a ramificação ({'trechos escolhidos' if mode.get() == 'pick' else 'conversa inteira'})…")
            self._say(ch, "você", show)
            threading.Thread(target=self._dispatch_then_next, args=(ch, c, msg, ch.get("mode", "manual")),
                             daemon=True).start()

        RoundButton(bar, "⑂  Criar ramificação", criar, C_HUB, h=30, padx=16, font=(F_UI, 9, "bold")).pack(side="right")
        RoundButton(bar, "Cancelar", w.destroy, LINE, fg=TEXT, h=30, padx=16, font=(F_UI, 9)).pack(side="right", padx=8)
        w.bind("<Escape>", lambda e: w.destroy())
        set_mode("pick")
        ask.focus_set()
        return w

    def _focus(self, name):
        """Abre a rede só daquele projeto (None volta para a visão geral)."""
        net = self.net
        net.focus, net.sel = name, None
        net.pos.clear(); net.vel.clear(); net.moved.clear(); net.pinned.clear()
        net.reset_view()
        if name:
            self.back_btn.config(text=f"←  Todos os projetos   ·   {name}")
            self.back_btn.place(x=16, y=54)
            self.tk.Misc.lift(self.back_btn.cv)
        else:
            self.back_btn.place_forget()
        if hasattr(self, "keys_cv"):
            self.keys_cv.place_configure(y=92 if name else 54)
        self.rebuild()

    # ----- estado que sobrevive ao reabrir -----
    def _save_state(self, force=False):
        try:
            self._keep_draft()
            net, st = self.net, load_state()
            st["chats"] = {k: {x: v for x, v in ch.items()
                               if not x.startswith("_") and x not in ("proc", "busy", "stopped", "result", "queue")}
                           for k, ch in self.chats.items() if ch.get("log") or ch.get("draft")}
            for k, ch in self.chats.items():  # fila não sobrevive ao reabrir: volta para o rascunho
                if ch.get("queue") and k in st["chats"]:
                    st["chats"][k]["draft"] = "\n\n".join([m for m, _ in ch["queue"]] + [ch.get("draft") or ""]).strip()
            st.setdefault("layout", {})[cur_ws()] = dict(pinned=net.pinned, moved=net.moved,
                                                         expanded=sorted(net.expanded), focus=net.focus)
            zoom = self.root.state() == "zoomed"  # maximizada: guarda o tamanho normal, não o da tela
            st["win"] = dict(geometry=(st.get("win") or {}).get("geometry") if zoom else self.root.geometry(),
                             zoomed=zoom, top=bool(self.root.attributes("-topmost")),
                             card=self._card_geom, sel=net.sel, tab=self.ctabs.cur)
            txt = json.dumps(st, ensure_ascii=False, indent=1, default=sorted)  # default: sets (ex.: allow)
            if force or txt != getattr(self, "_state_txt", None):
                STATE_FILE.write_text(txt, encoding="utf-8")
                self._state_txt = txt
        except Exception as ex:
            self.foot.config(text=f"não salvou o estado: {ex}"[:90], fg=BAD)

    def _restore_state(self):
        st = load_state()
        for k, ch in (st.get("chats") or {}).items():
            ch["busy"], ch["log"] = False, [tuple(x) for x in ch.get("log", [])]
            if "allow" in ch:
                ch["allow"] = set(ch["allow"])
            self.chats[k] = ch
        w = st.get("win") or {}
        m = re.match(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", w.get("geometry") or "")
        if m:
            W, H, X, Y = (int(x.replace("+-", "-").lstrip("+")) for x in m.groups())
            try:  # área de todos os monitores; fora dela (monitor desligado, geometria de maximizada) centraliza
                vx, vy, vw, vh = (ctypes.windll.user32.GetSystemMetrics(k) for k in (76, 77, 78, 79))
            except Exception:
                vx, vy, vw, vh = 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            if not (vx <= X and vy <= Y and X + W <= vx + vw + 8 and Y + H <= vy + vh + 8):
                sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
                W, H = min(W, sw - 80), min(H, sh - 120)
                X, Y = (sw - W) // 2, max(0, (sh - H) // 2 - 20)
            self.root.geometry(f"{W}x{H}+{X}+{Y}")
        if w.get("zoomed"):
            self.root.state("zoomed")
        if w.get("top") and getattr(self, "_top_btn", None):
            self._topmost(self._top_btn)
        if w.get("card"):
            self._card_geom = w["card"]
        self._restore_sel = (w.get("sel"), w.get("tab"))
        self._apply_layout()

    def _apply_layout(self):
        """Nós fixados, arrastados, ferramentas abertas e foco: por workspace."""
        lay = (load_state().get("layout") or {}).get(cur_ws()) or {}
        f = lay.get("focus")
        self._focus(f if f in {d.name for _, d in project_dirs()} else None)
        net = self.net
        net.pinned = {k: tuple(v) for k, v in (lay.get("pinned") or {}).items()}
        net.moved = {k: tuple(v) for k, v in (lay.get("moved") or {}).items()}
        net.expanded = set(lay.get("expanded") or [])

    def _quit(self):
        self._save_state(True)
        self.root.destroy()

    def _keep_draft(self):
        k = getattr(self, "_draft_key", None)
        if k and hasattr(self, "inp"):
            t = self.inp.get("1.0", "end-1c")
            if t.strip() or k in self.chats:
                self.chats.setdefault(k, dict(log=[], busy=False, sid=None))["draft"] = t

    def _swap_draft(self):
        """Cada conversa tem o próprio rascunho: trocar de nó não apaga o que você estava escrevendo."""
        k = self.cur["key"] if self.cur else None
        if k == getattr(self, "_draft_key", None) or not hasattr(self, "inp"):
            return
        self._keep_draft()
        self.inp.delete("1.0", "end")
        if k:
            self.inp.insert("1.0", (self.chats.get(k) or {}).get("draft", ""))
        self._draft_key = k

    def _sync_hist(self, ch, sid):
        """Traz do arquivo da sessão o que foi dito fora do monitor (VS Code, terminal): nada se perde ao reabrir."""
        if not sid or ch.get("busy"):
            return
        if ch.get("_fsid") != sid:
            ch["_fsid"], ch["_f"], ch["_mt"] = sid, next(PROJECTS.glob(f"*/{sid}.jsonl"), None), None
        f = ch.get("_f")
        try:
            mt = f.stat().st_mtime if f else None
        except OSError:
            return
        if not mt or mt == ch.get("_mt") or time.time() - mt < 8:  # ainda escrevendo: espera a resposta terminar
            return
        ch["_mt"] = mt
        turns = [t for t in turns_of(sid, 8) if t["ans"]]
        if not turns:
            return
        if ch.get("seen") is None:
            ch["seen"] = turns[-1]["t"]
            if ch["log"]:
                return
            ch["log"].append(("dica", f"Histórico da sessão {sid[:8]} (últimas trocas):"))
            new = turns[-3:]
        else:
            new = [t for t in turns if t["t"] > ch["seen"]]
            if not new:
                return
            ch["seen"] = new[-1]["t"]
            ch["log"].append(("dica", "Continuou fora do monitor:"))
        for t in new:
            ch["log"] += [("você", t["ask"]), ("agente", t["ans"])]

    # ----- workspaces -----
    def _ws_label(self):
        self.ws_btn.config(text=f"▣   {cur_ws()}   ▾")

    def _ws_menu(self):
        ws, c = list(workspaces()), cur_ws()
        items = [("●" if n == c else "○", n, lambda n=n: self._ws_switch(n), None, f"Ctrl+{k + 1}" if k < 9 else None)
                 for k, n in enumerate(ws)]
        acts = [("＋", "Nova workspace…", self._ws_new, None)]
        if c != AVUL:  # Avulsas é fixa: sem renomear, excluir nem pastas
            acts += [("✎", "Renomear esta workspace", self._ws_rename, None),
                     ("📁", "Pastas e projetos desta workspace",
                      lambda: (self._toggle_panel(True), self.ptabs.select("Projetos")), None)]
            if len([k for k in ws if k != AVUL]) > 1:
                acts.append(("🗑", "Excluir esta workspace", self._ws_del, "danger"))
        b = self.ws_btn.cv
        self._popup([("Workspaces", items), (None, acts)], b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 4)

    def _ws_switch(self, name):
        if name == prefs().get("ws"):
            return
        self._save_state()  # guarda o layout da workspace que está saindo
        prefs(ws=name)
        load_roots()
        self._ws_label()
        self._apply_layout()
        if hasattr(self, "proj_tab"):
            self._fill_projects(self.proj_tab)
        self._rescan()
        self.foot.config(text=f"Workspace {name}", fg=C_PROJ)

    def _ws_new(self):
        from tkinter import filedialog
        name = (self._prompt("Nova workspace", "Nome (ex.: a empresa):") or "").strip()
        ws = workspaces()
        if not name or name in ws:
            return
        d = filedialog.askdirectory(parent=self.root, title=f"Pasta onde ficam os projetos de {name}")
        ws[name] = dict(roots=[str(Path(d))] if d else [], hidden=[])
        prefs(workspaces=ws)
        self._ws_switch(name)

    def _ws_rename(self):
        c = cur_ws()
        if c == AVUL:
            return
        name = (self._prompt("Renomear workspace", "Novo nome:", c) or "").strip()
        if not name or name == c or name in workspaces():
            return
        prefs(workspaces={(name if k == c else k): v for k, v in workspaces().items()}, ws=name)
        self._ws_label()

    def _ws_del(self):
        c, ws = cur_ws(), workspaces()
        if c == AVUL or len([k for k in ws if k != AVUL]) < 2 or not self._ask_now("Excluir workspace", f"Excluir a workspace {c}?\n\nSó a configuração "
                                             "(pastas e projetos visíveis) é apagada; sessões e arquivos ficam."):
            return
        ws.pop(c)
        prefs(workspaces=ws)
        self._ws_switch(next(iter(ws)))

    # ----- renomear, fixar, atalhos -----
    def _rename(self, i=None):
        i = i or self.net.sel
        n = self.net.nodes.get(i)
        if not n or n["kind"] != "hub" or i.startswith("#"):
            return
        v = self._prompt("Renomear conversa", f"Sessão {i[:8]}. Vazio volta ao nome automático.",
                         load_names().get(i, n["name"]))
        if v is not None:
            save_name(i, v.strip())
            self._kick()

    def _center(self, w, W, H):
        r = self.root
        w.geometry(f"{W}x{H}+{r.winfo_rootx() + max(0, (r.winfo_width() - W) // 2)}"
                   f"+{r.winfo_rooty() + max(0, (r.winfo_height() - H) // 3)}")

    def _prompt(self, title, label, initial=""):
        """Pede um texto no visual do monitor (o simpledialog do Tk destoa). None = cancelou."""
        tk, out = self.tk, {}
        w = tk.Toplevel(self.root, bg=PANEL)
        w.title(title)
        w.transient(self.root)
        w.resizable(False, False)
        tk.Label(w, text=title, bg=PANEL, fg=TEXT, font=(F_UI, 12, "bold"), anchor="w").pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(w, text=label, bg=PANEL, fg=MUTED, font=(F_UI, 8), anchor="w", justify="left",
                 wraplength=380).pack(fill="x", padx=18)
        e = tk.Entry(w, bg=BG, fg=TEXT, insertbackground=TEXT, bd=0, relief="flat", highlightthickness=1,
                     highlightbackground=LINE, highlightcolor=C_HUB, font=(F_UI, 10), selectbackground=C_HUB,
                     selectforeground=BG)
        e.pack(fill="x", padx=18, pady=(10, 0), ipady=6)
        e.insert(0, initial)
        e.select_range(0, "end")
        bar = tk.Frame(w, bg=PANEL)
        bar.pack(fill="x", padx=16, pady=14)

        def ok(_=None):
            out["v"] = e.get()
            w.destroy()
        RoundButton(bar, "Salvar", ok, C_HUB, h=30, padx=18, font=(F_UI, 9, "bold")).pack(side="right")
        RoundButton(bar, "Cancelar", w.destroy, LINE, fg=TEXT, h=30, padx=16, font=(F_UI, 9)).pack(side="right", padx=8)
        w.bind("<Return>", ok)
        w.bind("<Escape>", lambda _: w.destroy())
        w.update_idletasks()
        self._center(w, 420, w.winfo_reqheight())
        e.focus_set()
        w.grab_set()
        w.wait_window()
        return out.get("v")

    def _pin(self, i):
        net = self.net
        if i in net.pinned:  # soltar: volta para o lugar que a rede escolhe
            net.pinned.pop(i)
            net.moved.pop(i, None)
        elif i in net.pos:
            net.pinned[i] = tuple(net.pos[i])
        self._wake()
        net.draw(time.time())

    def _unpin_all(self):
        for i in list(self.net.pinned):
            self.net.moved.pop(i, None)
        self.net.pinned.clear()
        self._wake()

    def _key(self, e):
        """Atalhos: valem para o nó sob o mouse (ou o selecionado). Não disparam enquanto você digita."""
        if e.widget.winfo_class() in ("Text", "Entry", "TEntry", "Spinbox"):
            return
        ctrl, k = e.state & 4, e.keysym
        if k in ("Tab", "ISO_Left_Tab") and e.state & 1 and self.cur:
            return self._cycle_mode()
        if ctrl:
            if k.lower() == "r":
                self._kick(True)
            elif k.isdigit() and k != "0":
                ws = list(workspaces())
                if int(k) <= len(ws):
                    self._ws_switch(ws[int(k) - 1])
            return
        net = self.net
        x, y = net.cv.winfo_pointerx() - net.cv.winfo_rootx(), net.cv.winfo_pointery() - net.cv.winfo_rooty()
        i = (net.hit(x, y) if 0 <= x < net.cv.winfo_width() and 0 <= y < net.cv.winfo_height() else None) or net.sel
        n = net.nodes.get(i) if i else None
        conv = n and n["kind"] == "hub" and not i.startswith("#")

        def open_():
            net.sel = i
            self.show_details()
        acts = {"Return": open_, "space": open_, "F2": lambda: self._rename(i), "f": lambda: self._pin(i),
                "r": lambda: self._fork(self._chat_target(n)) if conv else None,
                "a": lambda: (open_(), self._archive()) if conv else None,
                "t": lambda: (net.expanded.symmetric_difference_update({i}), self.rebuild())
                if n["kind"] in ("hub", "agent") else None}
        mk = [m for m in net.marked if m in net.nodes]
        if mk and k in ("R", "A", "F", "T"):
            convs = [m for m in mk if net.nodes[m]["kind"] == "hub" and not m.startswith("#")]
            if k == "R":
                for m in convs:
                    w = self._fork(self._chat_target(net.nodes[m]))
                    if w:
                        self.root.wait_window(w)
            elif k == "A":
                self._archive(convs)
            elif k == "F":
                for m in mk:
                    self._pin(m)
            else:
                net.expanded.symmetric_difference_update({m for m in mk if net.nodes[m]["kind"] in ("hub", "agent")})
                self.rebuild()
            if k in ("R", "A") and convs:
                net.marked.clear()
            net.draw(time.time())
            self._keys_draw()
            return "break"
        glob_ = {"F": self._unpin_all, "p": self._toggle_physics, "c": net.reset_view}
        if k in glob_:
            glob_[k]()
        elif n and k in acts:
            acts[k]()
        else:
            return
        return "break"

    def _keys_draw(self):
        """Atalhos fixos à esquerda. Com Shift/Ctrl segurado, só acendem os desse modificador que valem agora."""
        cv, net = getattr(self, "keys_cv", None), self.net
        if cv is None:
            return
        mk = [m for m in net.marked if m in net.nodes]
        convm = any(net.nodes[m]["kind"] == "hub" and not m.startswith("#") for m in mk)
        rows = [("Enter", "abrir", None, True), ("F", "fixar / soltar", None, True), ("F2", "renomear", None, True),
                ("R", "ramificar", None, True), ("A", "arquivar", None, True), ("T", "ferramentas", None, True),
                ("P", "física", None, True), ("C", "centralizar", None, True),
                ("Shift+Tab", "trocar permissão", "Shift", bool(self.cur)),
                ("Shift+botão dir.", "marcar nó", "Shift", True),
                ("Shift+R / A", "ramificar / arquivar marcados", "Shift", convm),
                ("Shift+F / T", "fixar / ferramentas marcados", "Shift", bool(mk)),
                ("Shift+F", "soltar todos", "Shift", not mk and bool(net.pinned)),
                ("Ctrl+R", "atualizar", "Control", True),
                ("Ctrl+1..9", "trocar workspace", "Control", len(workspaces()) > 1),
                ("Esc", "limpar marcas" if mk else "fechar", None, True)]
        held = "Shift" if "Shift" in self._mods else "Control" if "Control" in self._mods else None
        cv.delete("all")
        y = 2
        if mk:
            cv.create_text(2, y, text=f"{len(mk)} MARCADO{'S' if len(mk) > 1 else ''}", anchor="nw", fill=C_HUB,
                           font=(F_UI, 8, "bold"))
            y += 20
        kw = max(self._kfont.measure(r_[0]) for r_ in rows)
        for key, label, mod, valid in rows:
            lit, dim = held and mod == held and valid, held and not (mod == held and valid)
            w = self._kfont.measure(key)
            rounded(cv, 0, y, w + 14, y + 18, 8, fill=C_HUB if lit else mix(LINE, BG, 0.5) if dim else LINE, outline="")
            cv.create_text(7, y + 9, text=key, anchor="w", font=self._kfont,
                           fill=BG if lit else mix(FAINT, BG, 0.5) if dim else MUTED)
            cv.create_text(kw + 24, y + 9, text=label, anchor="w", font=(F_UI, 8),
                           fill=TEXT if lit else mix(FAINT, BG, 0.5) if dim else FAINT)
            y += 22
        cv.config(height=y)

    def _esc(self, e=None):
        if self.net.marked:  # primeiro limpa as marcas
            self.net.marked.clear()
            self.net.draw(time.time())
            self._keys_draw()
        elif self.card.winfo_manager():
            self._close_card()
        else:
            self._toggle_panel(False)

    # ----- chat avulso (pergunta solta, workspace Avulsas) -----
    def _avulso_toggle(self):
        self._avulso = not self._avulso
        if self._avulso:
            self.net.sel = None
        self._card_id = None
        self.show_details()
        self._gear_btn()

    def _avulso_card(self):
        """O mini chat é o próprio cartão, só com a aba Conversa: mesmo envio, fila, modo e modelo."""
        self.cur = dict(key="a:avulso", name="o Claude (pergunta avulsa)", agent=None, hub=None, cwd=str(AVULSAS))
        self._swap_draft()
        if getattr(self, "_card_id", None) != "a:avulso" or not self.card.winfo_manager():
            self._card_id = "a:avulso"
            W, H = self.root.winfo_width(), self.root.winfo_height()
            w, h = 440, min(600, max(320, H - 88))
            self.card.place(x=W - 16 - w, y=64, width=w, height=h)
            self.card.lift()
            self.ctabs.show(["Conversa"])
            self.ctabs.select("Conversa", force=True)
        self._kind_txt = "CHAT AVULSO  ·  WORKSPACE AVULSAS"
        self.card_kind.config(text=self._kind_txt)
        self.card_title.config(text="Pergunta avulsa")
        self.card_state.config(text="")
        sid = (self.chats.get("a:avulso") or {}).get("sid")
        self.card_sub.config(text=f"sessão {sid[:8]}" if sid else "sessão nova a cada pergunta nova")
        for b in self.card_icons:
            b.pack_forget()
        self.card_info.pack_forget()
        if not self.av_links.winfo_manager():
            self.av_links.pack(side="right")
        self._chat_draw()

    def _avulso_new(self):
        ch = self.chats.get("a:avulso") or {}
        if ch.get("busy"):
            return
        self.chats["a:avulso"] = dict(log=[("dica", "Pergunta nova: sessão nova em ~/.claude/avulsas.")], busy=False,
                                      sid=None, mode=ch.get("mode", "manual"), model=ch.get("model"))
        self._shown = None
        self.show_details()
        self.inp.focus_set()

    def _avulso_goto(self):
        """Troca para a workspace Avulsas e seleciona o nó desta conversa (aparece na próxima leitura)."""
        sid = (self.chats.get("a:avulso") or {}).get("sid")
        if cur_ws() != AVUL:
            self._ws_switch(AVUL)
        self._avulso, self._goto = False, sid
        self.net.sel = sid if sid in self.net.nodes else None
        self.show_details()
        self._gear_btn()

    def _close_card(self):
        self.net.sel, self._avulso = None, False
        self._gear_btn()
        self.show_details()

    def _fit_floats(self):
        H = self.root.winfo_height()
        if self.panel.winfo_manager():
            self.panel.place_configure(height=min(350, max(260, H - 80)))
        if self.card.winfo_manager():
            i = self.card.place_info()
            if int(i["y"]) + int(i["height"]) > H - 8:
                self.card.place_configure(height=max(280, H - 8 - int(i["y"])))

    def _gear_draw(self):
        for g, fn in ((self.g_eco, self._economy), (self.g_act, self._summary), (self.g_arq, self._archived)):
            y = g.yview()[0]
            g.config(state="normal")
            g.delete("1.0", "end")
            self._out = g
            try:
                fn()
            finally:
                self._out = self.txt
            g.config(state="disabled")
            g.yview_moveto(y)

    # ----- conversa com agentes (claude -p em segundo plano) -----
    def _chat_ui(self, side):
        tk = self.tk
        self.chats, self.cur, self._shown = {}, None, None
        self.cf = cf = tk.Frame(side, bg=PANEL)
        self.chat_title = tk.Label(cf, text="", bg=PANEL, fg=FAINT, font=(F_UI, 8, "bold"), anchor="w")

        self.logbox = RoundBox(cf, lambda p: tk.Text(p, bg=BG, fg=TEXT, bd=0, highlightthickness=0, wrap="word",
                                                     font=(F_UI, 9), state="disabled", cursor="arrow"), 120)
        self.log = self.logbox.w
        for tag, kw in {"você": dict(foreground=C_ACTIVE, font=(F_UI, 9, "bold"), spacing1=8),
                        "agente": dict(foreground=TEXT, spacing1=4, lmargin1=2),
                        "ferramenta": dict(foreground=FAINT, font=(F_UI, 8), lmargin1=8, lmargin2=8),
                        "erro": dict(foreground=BAD, spacing1=4), "ok": dict(foreground=OK, spacing1=4), "aviso": dict(foreground=WARN, spacing1=4),
                        "dica": dict(foreground=FAINT, spacing1=2),
                        "fila": dict(foreground=MUTED, font=(F_UI, 9, "bold"), spacing1=8),
                        "titulo": dict(font=(F_UI, 10, "bold"), spacing1=6),
                        "negrito": dict(font=(F_UI, 9, "bold")),
                        "codigo": dict(font=(F_MONO, 9), background=LINE, foreground="#e2e8f0"),
                        "codebloco": dict(font=(F_MONO, 9), background="#0b1220", foreground="#cbd5e1",
                                          lmargin1=10, lmargin2=10)}.items():
            self.log.tag_configure(tag, **kw)
        self.log.tag_configure("copiar", foreground=C_HUB, font=(F_UI, 8, "bold"), lmargin1=10)
        self.log.tag_raise("sel")  # senão o fundo dos blocos de código esconde a seleção
        self.log.tag_bind("copiar", "<Enter>", lambda e: self.log.config(cursor="hand2"))
        self.log.tag_bind("copiar", "<Leave>", lambda e: self.log.config(cursor="arrow"))
        self.log.tag_bind("copiar", "<ButtonRelease-1>", self._copy_block)
        # Text desabilitado não pega foco sozinho: sem isso o Ctrl+C ia para a caixa de digitar
        self.log.bind("<ButtonPress-1>", lambda e: self.log.focus_set(), add="+")

        def make_inp(p):
            f = tk.Frame(p, bg=BG)
            self.inp = tk.Text(f, height=2, bg=BG, fg=TEXT, insertbackground=TEXT, bd=0, highlightthickness=0,
                               wrap="word", font=(F_UI, 9))
            self.inp.pack(fill="both", expand=True)
            self.tbar = tk.Frame(f, bg=BG)
            self.tbar.pack(fill="x", side="bottom", pady=(4, 0))
            return f
        self.inpbox = RoundBox(cf, make_inp, 98, pad=10)
        self.inp.bind("<FocusIn>", lambda e: self.inpbox.set_border(C_HUB), add="+")
        self.inp.bind("<FocusOut>", lambda e: self.inpbox.set_border(LINE), add="+")

        def tool_btn(text, fn, color=BG, fg=MUTED, font=(F_UI, 10), padx=8, side="left"):
            b = RoundButton(self.tbar, text, fn, color, fg=fg, h=26, padx=padx, font=font)
            b.cv.config(bg=BG)
            b.pack(side=side, padx=(0, 2) if side == "left" else (4, 0))
            return b
        tool_btn("+", self._attach, font=(F_UI, 12))
        tool_btn("/", self._slash_open, font=(F_UI, 10, "bold"))
        self.mode = "manual"
        self.chat_bar = bar = tk.Frame(cf, bg=PANEL)
        self.edit_btn = RoundButton(bar, MODES["manual"][0], self._cycle_mode, MODES["manual"][1], fg=TEXT, h=28,
                                    padx=12, font=(F_UI, 9, "bold"))
        self.edit_btn.pack(side="left", padx=(0, 4))
        self.model_menu = tk.Menu(cf, tearoff=0, bg=PANEL, fg=TEXT, activebackground=LINE, activeforeground=TEXT, bd=0)
        for label, val in (("Modelo padrão", None), ("Opus", "opus"), ("Sonnet", "sonnet"), ("Haiku", "haiku")):
            self.model_menu.add_command(label=label, command=lambda v=val: self._set_model(v))
        self.model_btn = RoundButton(bar, "padrão  ▾", lambda: self.model_menu.tk_popup(
            self.model_btn.winfo_rootx(), self.model_btn.winfo_rooty() + 30), LINE, fg=TEXT, h=28, padx=12,
            font=(F_UI, 9, "bold"))
        self.model_btn.pack(side="left", padx=(0, 6))
        self.ctx_lbl = tk.Label(bar, text="", bg=PANEL, fg=MUTED, font=(F_UI, 8, "bold"))
        self.ctx_lbl.pack(side="left")
        self.send_btn = tool_btn("↑", self._send_or_stop, C_HUB, BG, (F_UI, 11, "bold"), 9, "right")
        self.compact_btn = RoundButton(bar, "⇣  Compactar", self._compact, C_ALERT, fg=TEXT, h=28, padx=12,
                                       font=(F_UI, 8, "bold"))
        self.imgs = {}  # "[Imagem #n]" -> arquivo png
        self.inp.bind("<Return>", self._on_enter)
        self.inp.bind("<Shift-Return>", lambda e: None)  # Shift+Enter quebra linha
        self.inp.bind("<Control-Return>", lambda e: (self._send(now=True), "break")[1])
        if MAC:
            self.inp.bind("<Command-Return>", lambda e: (self._send(now=True), "break")[1])
        self.inp.bind("<Control-v>", self._paste)
        self.inp.bind("<Control-V>", self._paste)
        self.inp.bind("<KeyRelease>", self._slash_update, add="+")
        self.inp.bind("<Escape>", self._inp_esc)
        for k, d in (("<Down>", 1), ("<Up>", -1)):
            self.inp.bind(k, lambda e, d=d: self._slash_move(d))
        self.inp.bind("<Tab>", lambda e: self._slash_pick())
        self.inp.bind("<Shift-Tab>", self._cycle_mode)
        self.slash = tk.Listbox(cf, bg=BG, fg=TEXT, selectbackground=C_HUB, selectforeground=BG, bd=0,
                                highlightthickness=1, highlightbackground=LINE, font=(F_UI, 9), height=6,
                                activestyle="none")
        self.slash.bind("<ButtonRelease-1>", lambda e: self._slash_pick())
        self.cache_lbl = tk.Label(cf, text="", bg=PANEL, fg=WARN, font=(F_UI, 8), anchor="w", justify="left")

        self.chat_bar.pack(side="top", fill="x", pady=(0, 8))
        self._mode_label()
        self.inpbox.pack(side="bottom", fill="x", pady=(8, 0))
        self.logbox.pack(side="bottom", fill="both", expand=True)

    def _inp_esc(self, e=None):
        if self.slash.winfo_manager():
            return self._slash_hide()
        if not self._stop():
            self.net.cv.focus_set()  # Esc de novo fecha o cartão
        return "break"

    def _set_model(self, v):
        ch = self.chats.setdefault(self.cur["key"], dict(log=[], busy=False, sid=None)) if self.cur else None
        if ch is not None:
            ch["model"] = v
        self._chat_draw()

    def _attach(self):
        from tkinter import filedialog
        fs = filedialog.askopenfilenames(parent=self.root, title="Anexar imagem",
                                         filetypes=[("Imagens", "*.png *.jpg *.jpeg *.gif *.webp")])
        self._add_imgs([Path(f) for f in fs])
        self.inp.focus_set()

    def _slash_open(self):
        if not self.inp.get("1.0", "end").strip():
            self.inp.insert("1.0", "/")
        self.inp.focus_set()
        self._slash_update()

    def _send_or_stop(self):
        ch = self.chats.get(self.cur["key"]) if self.cur else None
        self._stop() if ch and ch["busy"] else self._send()

    def _stop(self):
        """Interrompe a resposta em andamento (como o Esc do Claude Code)."""
        ch = self.chats.get(self.cur["key"]) if self.cur else None
        p_ = ch and ch.get("proc")
        if not ch or not ch["busy"] or not p_:
            return None
        ch["stopped"] = True
        kill_tree(p_.pid)
        return "break"

    def _cycle_mode(self, e=None):
        """Shift+Tab, como no Claude Code: pede permissão → aceita edições → só planeja → automático. Fica salvo na conversa."""
        ks = list(MODES)
        self.mode = ks[(ks.index(self.mode) + 1) % len(ks)]
        if self.cur:
            self.chats.setdefault(self.cur["key"], dict(log=[], busy=False, sid=None))["mode"] = self.mode
        self._mode_label()
        return "break"

    def _mode_label(self):
        label, col = MODES[self.mode]
        self.edit_btn.config(text=label + "  ⇆", color=col)
        self.edit_btn.fg = TEXT if self.mode == "manual" else BG
        self.edit_btn.draw()

    def _chat_ctx(self, c, ch):
        """Contexto que a próxima mensagem relê (0 = sessão nova)."""
        if ch.get("fork") == "pick" or not (c.get("hub") or ch.get("sid")):
            return 0
        nodes = self.net.nodes
        return (nodes.get(ch.get("sid")) or nodes.get(c.get("hub") or "") or {}).get("ctx", 0)

    def _rescan(self):
        """Relê C:\\Projects e as definições de agentes (a lista de agentes fica em cache)."""
        _defs_in.cache_clear()
        self._kick()
        self.foot.config(text=f"Projetos e agentes reescaneados às {time.strftime('%H:%M:%S')}", fg=C_PROJ)

    def _chat_target(self, n):
        """Com quem o chat fala. Sempre uma sessão comum: agente de projeto/global é acionado pela sessão que o tem,
        nunca vira sessão própria (com --agent ela perde o contexto do orquestrador e a ferramenta Agent)."""
        if not n or n["kind"] not in ("hub", "agent") or n["id"] in ("#globais", "#projetos"):
            return None
        if n.get("proj"):
            return dict(key=f"p:{n['cwd']}", name=f"{n['name']} · nova sessão", agent=None, hub=None,
                        cwd=n["cwd"], proj=True)
        hub = n
        while hub and hub.get("sub"):  # sobe até a sessão principal que delegou (ou que tem o agente)
            hub = self.net.nodes.get(hub.get("parent"))
        if not hub or hub["id"].startswith("#"):
            return None
        return dict(key=f"s:{hub['id']}", name=hub["name"], agent=None, hub=hub["id"], cwd=hub["cwd"],
                    via=n.get("agent") if n is not hub else None)

    def _copy_block(self, e):
        r = self.log.tag_prevrange("codebloco", self.log.index(f"@{e.x},{e.y}"))
        if r:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.log.get(*r).rstrip("\n"))
            self.foot.config(text="Bloco copiado", fg=OK)

    def _chat_draw(self):
        c = self.cur
        if not c:
            self.cf.pack_forget()
            return
        if not self.cf.winfo_manager():
            self.cf.pack(fill="both", expand=True, padx=14, pady=(8, 0))
        ch = self.chats.setdefault(c["key"], dict(log=[], busy=False, sid=None))
        self._sync_hist(ch, ch.get("sid") or c.get("hub"))
        self.ctabs.btns["Conversa"].config(text="Conversa  ●" if ch["busy"] else "Conversa")
        self.send_btn.config(text="■" if ch["busy"] else "↑", color=BAD if ch["busy"] else C_HUB)
        self.model_btn.config(text=f"{ch.get('model') or 'modelo padrão'}  ▾")
        if self.mode != ch.get("mode", "manual"):
            self.mode = ch.get("mode", "manual")
            self._mode_label()
        ctx = self._chat_ctx(c, ch)
        if ch["busy"]:  # mostra se está andando ou travado
            now = time.time()
            el, qu = int(now - ch.get("t0", now)), int(now - ch.get("last_out", ch.get("t0", now)))
            self.ctx_lbl.config(text=f"● {el // 60}:{el % 60:02d} · " + (
                f"sem resposta há {qu}s, ■ interrompe" if qu > 90 else f"última saída há {qu}s")
                + (f" · {len(ch['queue'])} na fila" if ch.get("queue") else ""), fg=WARN if qu > 90 else C_ACTIVE)
            if not getattr(self, "_busy_after", None):
                self._busy_after = self.root.after(1000, lambda: (setattr(self, "_busy_after", None), self._chat_draw()))
        else:
            self.ctx_lbl.config(text=f"contexto {fmt(ctx)}" if ctx else "sessão nova",
                                fg=BAD if ctx > 150_000 else WARN if ctx > 80_000 else MUTED)
        n = self.net.nodes.get(self.net.sel) or {}
        aviso = ""
        last, ttl = ch.get("t") or n.get("mtime") or 0, n.get("ttl", 300)
        if (c["hub"] or ch["sid"]) and last and n.get("ctx"):
            idle = time.time() - last
            if idle > ttl:
                aviso = (f"⚠ Cache do prompt expirou há {int((idle - ttl) // 60)} min: a próxima mensagem relê "
                         f"{fmt(n['ctx'])} tokens sem desconto. /compact reduz.")
            elif ttl - idle < 120:
                aviso = f"⏱ Cache do prompt expira em {int(ttl - idle)} s."
        self.cache_lbl.config(text=aviso, fg=WARN if aviso.startswith("⚠") else FAINT)
        if aviso and not self.cache_lbl.winfo_manager():
            self.cache_lbl.pack(side="bottom", fill="x", pady=(6, 0), after=self.inpbox.cv)
        elif not aviso and self.cache_lbl.winfo_manager():
            self.cache_lbl.pack_forget()
        if c["hub"] and ctx > 30_000:
            if not self.compact_btn.winfo_manager():
                self.compact_btn.pack(side="right")
        elif self.compact_btn.winfo_manager():
            self.compact_btn.pack_forget()
        if self._shown == (c["key"], len(ch["log"])):
            return
        self._shown = (c["key"], len(ch["log"]))
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        if not ch["log"]:
            self.log.insert("end", (f"Pedidos daqui vão para {c['name']}, que aciona o agente {c['via']} com o "
                                    "contexto dela.\n\n" if c.get("via") else f"Fale com {c['name']}.\n\n") +
                            "Enter envia  ·  Shift+Enter quebra linha\n/ mostra os comandos  ·  Ctrl+V cola imagem\n"
                            "Shift+Tab troca o modo  ·  Esc ou ■ interrompe", "dica")
        for tag, text in ch["log"]:
            if tag == "agente":
                md_insert(self.log, text, tag)
            else:
                self.log.insert("end", ("você: " if tag == "você" else "você (na fila): " if tag == "fila" else "→ " if tag == "ferramenta" else "") + text + "\n", tag)
        self.log.config(state="disabled")
        self.log.see("end")

    def _compact(self):
        """Janela aberta não recebe comando de fora: fecha o processo dela (conversa fica salva) e compacta a original."""
        from tkinter import messagebox
        c = self.cur
        s = self.slow.get("open", {}).get(c["hub"]) if c else None
        if s:
            if s.get("status") == "busy":
                return messagebox.showwarning("Compactar", f"{s.get('name')} está trabalhando agora. "
                                                           "Espere terminar e clique de novo.")
            if not messagebox.askyesno("Compactar", f"A sessão {s.get('name')} está aberta.\n\nFechar a janela dela "
                                       "e compactar? A conversa fica salva: depois reabra pelo histórico de sessões "
                                       "(ou claude --resume) e ela volta resumida."):
                return
        self._close_pid = s.get("pid") if s else None
        self.inp.delete("1.0", "end")
        self.inp.insert("1.0", "/compact")
        self._send()

    def _on_enter(self, e):
        sel = self.slash.curselection() if self.slash.winfo_manager() else ()
        if sel and self._slash_items[sel[0]] != self.inp.get("1.0", "end").strip():  # completa; se já é o nome, envia
            return self._slash_pick()
        self._send()
        return "break"

    def _paste(self, e):
        """Ctrl+V: imagem (print ou arquivo copiado) vira [Imagem #n]; texto segue o colar normal."""
        try:
            from PIL import ImageGrab
            got = ImageGrab.grabclipboard()
        except Exception:
            got = None
        files = []
        if got is not None and hasattr(got, "save"):
            IMG_DIR.mkdir(parents=True, exist_ok=True)
            f = IMG_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{len(self.imgs) + 1}.png"
            got.save(f)
            files = [f]
        elif isinstance(got, list):
            files = [Path(x) for x in got if Path(x).suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp")]
        if not files:
            return None
        self._add_imgs(files)
        return "break"

    def _add_imgs(self, files):
        for f in files:
            tag = f"[Imagem #{len(self.imgs) + 1}]"
            self.imgs[tag] = f
            self.inp.insert("insert", tag + " ")

    def _slash_update(self, e=None):
        if e is not None and e.keysym in ("Up", "Down", "Return", "Tab", "Escape"):
            return
        t = self.inp.get("1.0", "end").strip()
        if not t.startswith("/") or " " in t or "\n" in t:
            return self._slash_hide()
        cmds = slash_cmds(self.cur["cwd"] if self.cur else "")
        hits = [k for k in sorted(cmds) if k.lower().startswith(t.lower())] or \
               [k for k in sorted(cmds) if t[1:].lower() in k.lower()]
        self._slash_items = hits[:40]
        if not hits:
            return self._slash_hide()
        self.slash.delete(0, "end")
        for k in self._slash_items:
            self.slash.insert("end", f"{k}   {cmds[k]}")
        self.slash.selection_clear(0, "end")
        self.slash.selection_set(0)
        self.slash.config(height=min(6, len(hits)))
        if not self.slash.winfo_manager():
            self.slash.pack(side="bottom", fill="x", pady=(4, 0), after=self.inpbox.cv)

    def _slash_hide(self):
        if self.slash.winfo_manager():
            self.slash.pack_forget()

    def _slash_move(self, d):
        if not self.slash.winfo_manager():
            return None
        i = max(0, min(self.slash.size() - 1, (self.slash.curselection() or (0,))[0] + d))
        self.slash.selection_clear(0, "end")
        self.slash.selection_set(i)
        self.slash.see(i)
        return "break"

    def _slash_pick(self):
        if not self.slash.winfo_manager():
            return None
        sel = self.slash.curselection()
        if sel:
            self.inp.delete("1.0", "end")
            self.inp.insert("1.0", self._slash_items[sel[0]] + " ")
        self._slash_hide()
        self.inp.focus_set()
        return "break"

    def _ask(self, title, text):
        """Pergunta sim/não na thread da interface e espera a resposta (chamado pela thread do agente)."""
        from tkinter import messagebox
        box, ev = {}, threading.Event()
        self.root.after(0, lambda: (box.update(v=messagebox.askyesno(title, text, parent=self.root)), ev.set()))
        ev.wait()
        return box["v"]

    def _say(self, ch, tag, text):
        ch["log"].append((tag, text))
        ch["last_out"] = time.time()
        self.root.after(0, self._chat_draw)

    def _send(self, now=False):
        """Enter: envia (ocupada: entra na fila). Ctrl+Enter com ela ocupada: interrompe e envia já."""
        c, msg = self.cur, self.inp.get("1.0", "end").strip()
        ch = self.chats.setdefault(c["key"], dict(log=[], busy=False, sid=None)) if c else None
        if ch and not msg and not ch["busy"] and ch.get("queue"):  # fila parada pelo ■: Enter solta a próxima
            ch["stopped"] = False
            return self._next_in_queue(ch, c)
        if not ch or not msg:
            return
        ctx = self._chat_ctx(c, ch)
        if ctx > 80_000 and not msg.startswith("/") and time.time() - ch.get("big_ok", 0) > 1800:
            from tkinter import messagebox
            r = messagebox.askyesnocancel(
                "Contexto grande", f"{c['name']} tem {fmt(ctx)} tokens de contexto, com {ch.get('model') or 'o modelo padrão'}. "
                "Cada passo do agente relê tudo isso: com desconto de cache, mas soma rápido no limite de 5 h.\n\n"
                "Sim: enviar nesta sessão (não pergunto de novo por 30 min)\n"
                "Não: começar uma sessão nova no mesmo projeto, sem esse contexto, ligada a esta na rede\n"
                "Cancelar: voltar e editar", parent=self.root)
            if r is None:
                return
            if r:
                ch["big_ok"] = time.time()
            else:
                ch["sid"], ch["fork"] = None, "pick"
                self._say(ch, "aviso", "⑂ Sessão nova, sem o contexto desta: ela aparece ligada a esta na rede.")
        self.inp.delete("1.0", "end")
        self._slash_hide()
        word = msg.split()[0]
        if word == "/clear":  # conversa nova: esquece a sessão deste painel
            self.chats[c["key"]] = dict(log=[("dica", "Conversa nova.")], busy=False, sid=None, seen=utc_now())
            return self._chat_draw()
        if word == "/model":
            ch["model"] = msg.split()[1] if len(msg.split()) > 1 else None
            self._say(ch, "dica", f"Modelo das próximas mensagens: {ch['model'] or 'padrão do agente'}.")
            return
        imgs = [f for tag, f in self.imgs.items() if tag in msg]
        self.imgs = {}
        if ch["busy"]:
            q = ch.setdefault("queue", [])
            if now:
                q.insert(0, (msg, [str(f) for f in imgs]))
                ch["_now"] = True
                self._stop()
            else:
                q.append((msg, [str(f) for f in imgs]))
            return self._say(ch, "fila", msg)
        self._submit(c, ch, msg, imgs)

    def _submit(self, c, ch, msg, imgs, said=False):
        ch["busy"], ch["t0"] = True, time.time()
        if not said:
            self._say(ch, "você", msg)
        threading.Thread(target=self._dispatch_then_next, args=(ch, c, msg, ch.get("mode", "manual"), imgs),
                         daemon=True).start()

    def _dispatch_then_next(self, ch, c, *a):
        try:
            self._dispatch(ch, c, *a)
        finally:
            self.root.after(0, self._next_in_queue, ch, c)

    def _next_in_queue(self, ch, c):
        q = ch.get("queue")
        if not q or ch["busy"]:
            return
        if ch.get("stopped") and not ch.pop("_now", False):  # ■/Esc: não dispara sozinho o que você quis parar
            return self._say(ch, "aviso", f"{len(q)} na fila; Enter envia a próxima.")
        msg, imgs = q.pop(0)
        self._say(ch, "dica", f"▶ Da fila: {msg[:80]}")
        self._submit(c, ch, msg, [Path(f) for f in imgs], said=True)

    def _dispatch(self, ch, c, msg, edits, imgs=()):
        cmd = [CLAUDE, "-p", "--output-format", "stream-json", "--verbose"]
        if ch["sid"]:
            cmd += ["--resume", ch["sid"]]
        elif c["hub"] and ch.get("fork") == "pick":
            pass  # sessão nova no mesmo projeto, só com os trechos escolhidos (vão na própria mensagem)
        elif c["hub"]:
            aberta = open_sessions().get(c["hub"])
            pid, self._close_pid = getattr(self, "_close_pid", None), None
            if aberta and msg.strip() == "/compact":
                if not pid or aberta.get("pid") != pid:
                    self._say(ch, "erro", "A sessão mudou desde a confirmação; clique em Compactar de novo.")
                    ch["busy"] = False
                    return self.root.after(0, self._chat_draw)
                kill_tree(pid)
                for _ in range(20):  # espera o registro da sessão sumir
                    if c["hub"] not in open_sessions():
                        break
                    time.sleep(0.5)
                self._say(ch, "aviso", f"Janela {aberta.get('name')} fechada; compactando a sessão original…")
                aberta = None
            # aberta: conversa numa cópia para não disputar o arquivo com a janela; fechada: continua a original
            cmd += ["--resume", c["hub"]] + (["--fork-session"] if aberta or ch.get("fork") else [])
            if aberta:
                self._say(ch, "aviso", "Sessão aberta no app: esta conversa segue numa cópia com o mesmo contexto.")
        if c.get("via") and not msg.startswith("/"):  # a sessão delega ao agente e mantém o contexto
            msg = f"Delegue ao subagente {c['via']} (ferramenta Agent) e me traga a resposta dele: {msg}"
        mode = ["--permission-mode", edits] if edits != "manual" else []
        cmd += mode
        if ch.get("model"):
            cmd += ["--model", ch["model"]]
        if ch.get("allow"):
            cmd += ["--allowedTools", ",".join(sorted(ch["allow"]))]
        t0 = time.time()
        den = self._run(ch, cmd, c["cwd"], msg, imgs)
        if den and ch["sid"] and self._ask("Permissão", f"O agente tentou usar {', '.join(den)} e foi bloqueado.\n\n"
                                                         "Liberar nesta conversa e continuar de onde parou?"):
            ch.setdefault("allow", set()).update(den)
            ch["busy"] = True
            self._say(ch, "ok", f"Liberado: {', '.join(den)}. Continuando…")
            cmd = [CLAUDE, "-p", "--output-format", "stream-json", "--verbose", "--resume", ch["sid"],
                   "--allowedTools", ",".join(sorted(ch["allow"]))] + mode + (["--model", ch["model"]] if ch.get("model") else [])
            self._run(ch, cmd, c["cwd"], f"Liberei {', '.join(den)}. Continue a tarefa de onde parou.")
        ch["seen"] = utc_now()  # o que o monitor mandou já está no log: não repetir como "fora do monitor"
        if ch.get("stopped"):
            return
        if ch.get("fork") and c["hub"]:
            if ch["sid"] and ch["sid"] != c["hub"]:
                save_fork(ch["sid"], c["hub"])
                ch.pop("fork")
                self.chats[f"s:{ch['sid']}"] = ch
                self.chats[c["key"]] = dict(log=[], busy=False, sid=None)
                self._say(ch, "ok", "✔ Ramificação criada: ela aparece na rede ligada à original.")
                self._goto = ch["sid"]
                self.root.after(0, self._kick)
            return
        if msg.strip() == "/compact":  # confere no arquivo da sessão, não na resposta do claude
            got = None
            for sid in dict.fromkeys(x for x in (c["hub"], ch["sid"]) if x):
                b = last_compact(sid)
                if b and epoch(b.get("timestamp", "")) >= t0 - 5:
                    got = (sid, b)
            if got:
                sid, b = got
                md = b.get("compactMetadata") or {}
                antes_depois = (f"contexto {fmt(md.get('preTokens', 0))} → "
                                f"{fmt(md.get('postTokens', 0)) if md.get('postTokens') else 'resumo'}")
                if c["hub"] and sid != c["hub"]:
                    save_fork(sid, c["hub"])
                    self._say(ch, "aviso", f"✔ Compactou ({antes_depois}), mas o Claude Code salvou como sessão nova "
                              f"({sid[:4]}), ligada à original na rede. Continue por ela (claude --resume {sid}); "
                              "a original segue pesada e pode ser arquivada.")
                else:
                    self._say(ch, "ok", f"✔ Compactada: {antes_depois}. Ao reabrir (claude --resume) ela já vem resumida.")
            else:
                motivo = (ch.get("result") or "").strip()
                self._say(ch, "erro", "✖ Não compactou: nenhum resumo novo foi gravado na sessão."
                          + (f"\nO Claude Code respondeu: {motivo}" if motivo else
                             "\nO Claude Code não explicou o motivo; tente de novo pelo próprio Claude Code (/compact)."))

    def _run(self, ch, cmd, cwd, msg, imgs=()):
        tail, got, den = collections.deque(maxlen=5), False, []
        if imgs:  # igual ao app: a imagem vai junto da mensagem como bloco base64
            cmd = cmd + ["--input-format", "stream-json"]
            kind = {".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}
            blocks = [dict(type="image", source=dict(type="base64", media_type="image/" + kind.get(f.suffix.lower(), "png"),
                                                     data=base64.b64encode(f.read_bytes()).decode())) for f in imgs]
            msg = json.dumps(dict(type="user", message=dict(role="user", content=blocks + [dict(type="text", text=msg)])))
        try:
            p = subprocess.Popen(cmd, cwd=cwd if cwd and Path(cwd).is_dir() else None, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NOWIN, start_new_session=not WIN,
                                 text=True, encoding="utf-8", errors="replace")
            ch["proc"], ch["stopped"] = p, False
            def feed(data=msg + ("\n" if imgs else "")):
                # em thread: imagem em base64 passa do buffer do pipe; escrever e só depois ler stdout travava os dois lados
                try:
                    p.stdin.write(data)
                    p.stdin.close()
                except OSError:
                    pass  # o claude saiu ou foi interrompido: o erro aparece pela saída dele
            threading.Thread(target=feed, daemon=True).start()
            for line in p.stdout:
                try:
                    d = json.loads(line)
                except Exception:
                    if line.strip():
                        tail.append(line.strip())
                    continue
                ch["sid"] = d.get("session_id") or ch["sid"]
                if d.get("type") == "assistant":
                    for b in (d.get("message") or {}).get("content") or []:
                        if b.get("type") == "text" and b.get("text", "").strip():
                            self._say(ch, "agente", b["text"].strip())
                        elif b.get("type") == "tool_use":
                            inp = b.get("input") or {}
                            self._say(ch, "ferramenta", f"{tool_label(b.get('name', ''), inp)[0]}  {target(inp)}".strip())
                elif d.get("type") == "result":
                    got = True
                    ch["result"] = str(d.get("result") or "")[:400]
                    ch["t"] = time.time()
                    if d.get("is_error") or d.get("subtype") != "success":
                        self._say(ch, "erro", str(d.get("result") or d.get("subtype")))
                    u = d.get("usage") or {}
                    cr, cw = u.get("cache_read_input_tokens", 0), u.get("cache_creation_input_tokens", 0)
                    self._say(ch, "dica", f"{fmt(cr)} do cache · {fmt(cw)} gravados no cache · "
                                          f"US$ {d.get('total_cost_usd') or 0:.2f}")
                    if cw > max(cr, 20_000):
                        self._say(ch, "aviso", f"⚠ Cache do prompt recriado: {fmt(cw)} tokens pagos sem desconto.")
                    den = sorted({x.get("tool_name", "?") for x in d.get("permission_denials") or []})
                    if den:
                        self._say(ch, "aviso", f"Bloqueado por permissão: {', '.join(den)}.")
            p.wait()
            if ch.get("stopped"):
                self._say(ch, "aviso", "⏹ Interrompido por você.")
                return []
            if not got:
                self._say(ch, "erro", " ".join(tail) or f"claude saiu com código {p.returncode}")
        except Exception as ex:
            if ch.get("stopped"):  # o taskkill fechou o pipe no meio da escrita
                self._say(ch, "aviso", "⏹ Interrompido por você.")
            elif isinstance(ex, BrokenPipeError):
                self._say(ch, "erro", "O Claude Code fechou antes de receber a mensagem.")
            else:
                self._say(ch, "erro", str(ex))
        finally:
            ch["busy"] = False
            self.root.after(0, self._chat_draw)
        return den

    def _meter(self, parent, label):
        tk = self.tk
        f = tk.Frame(parent, bg=PANEL)
        f.pack(fill="x", padx=16, pady=(0, 8))
        top = tk.Frame(f, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=label, bg=PANEL, fg=MUTED, font=(F_UI, 9)).pack(side="left")
        pct = tk.Label(top, text="—", bg=PANEL, fg=TEXT, font=(F_UI, 10, "bold"))
        pct.pack(side="right")
        track = tk.Frame(f, bg=LINE, height=6)
        track.pack(fill="x", pady=(3, 2))
        fill = tk.Frame(track, bg=OK, height=6)
        fill.place(x=0, y=0, relheight=1, relwidth=0)
        note = tk.Label(f, text="", bg=PANEL, fg=FAINT, font=(F_UI, 8))
        note.pack(anchor="w")
        return pct, fill, note

    # ----- ciclo -----
    def tick(self):
        busy = self.net.animate()
        self.root.after(33 if busy else 120, self.tick)  # parada, confere a física 8x/s; em movimento, 30 quadros/s

    def refresh(self):
        self._kick()
        self.root.after(SCAN_S * 1000, self.refresh)

    def _kick(self, force=False):
        if force:  # pedido do usuário: relê também o uso do plano (normalmente a cada SLOW_S)
            self._last_slow = 0
            self.foot.config(text="⟳ Atualizando…", fg=C_HUB)
            self.upd_btn.config(text="⟳  Atualizando…")
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._collect, daemon=True).start()

    def _collect(self):
        try:
            self.tr.scan()
            data, tot = self.tr.graph(), dict(self.tr.tot)
            if time.time() - self._last_slow > SLOW_S:
                self._last_slow = time.time()
                self.slow = dict(hr=headroom(), rtk=rtk(), pl=plugins(), open=open_sessions())
                self.st = settings()
            d = dict(data=data, tot=tot)
        except Exception as ex:
            d = dict(err=str(ex))
        self.root.after(0, self.render, d)

    def rebuild(self):
        self.net.set_graph(self.data)
        self.show_details()

    def render(self, d):
        self._busy = False
        if "err" in d:
            self.foot.config(text=f"erro: {d['err'][:60]}", fg=BAD)
            return
        self.data, t = d["data"], d["tot"]
        if not getattr(self, "_fitted", False):  # 1ª leitura: centraliza (a câmera nascia com a janela ainda sem tamanho)
            self._fitted = True
            self.root.after(500, self.net.reset_view)
        opn = self.slow.get("open", {})
        for n in self.data:  # sem atividade e sem janela aberta: fechada, não "aguardando"
            if not n["sub"] and n["st"] == "wait" and not n["id"].startswith("#") and n["id"] not in opn:
                n["st"] = "closed"
        self.net.set_graph(self.data)
        goto = getattr(self, "_goto", None)
        if goto and goto in self.net.nodes:  # ramificação recém-criada: abre a janela dela
            self.net.sel, self._goto = goto, None
        rs, self._restore_sel = getattr(self, "_restore_sel", None), None
        if rs and rs[0] in self.net.nodes:  # reabriu: volta para o nó e a aba que estavam abertos
            self.net.sel = rs[0]
            if rs[1]:
                self.root.after(200, lambda t=rs[1]: self.ctabs.select(t) if t in self.ctabs.pages else None)
        self.total.config(text=fmt(total(t)))
        self.sub.config(text=f"{t['msgs']} respostas · cache lido {fmt(t['cr'])} · saída {fmt(t['out'])}")
        hr, age = self.slow["hr"], None
        try:  # a % vem da Anthropic via Headroom; o monitor não força nova leitura
            pol = dt.datetime.fromisoformat(hr["polled"].replace("Z", "+00:00")).astimezone()
            age = int((dt.datetime.now(dt.timezone.utc) - pol).total_seconds() // 60)
        except Exception:
            pass
        for (pct, fill, note), win in zip(self.meters, (hr.get("five"), hr.get("week"))):
            if not win or win.get("utilization_pct") is None:
                pct.config(text="—", fg=MUTED); fill.place_configure(relwidth=0)
                note.config(text="sem dados (Headroom fora do ar?)")
                continue
            p = float(win["utilization_pct"])
            col = OK if p < 60 else WARN if p < 85 else BAD
            pct.config(text=f"{p:.0f}%", fg=col); fill.config(bg=col)
            fill.place_configure(relwidth=min(p, 100) / 100)
            rs = resets(win.get("resets_at") or "")
            if rs == "renovando":
                rs = "janela renovada, aguardando nova leitura"
            if age is not None:
                rs += f"  ·  lido às {pol:%H:%M}" + (f" (há {age} min, pode estar defasada)" if age > 5 else "")
            note.config(text=rs, fg=WARN if age is not None and age > 5 else FAINT)
        self.show_details()
        self._keys_draw()
        self.foot.config(text=f"Atualizado às {time.strftime('%H:%M:%S')}"
                         + (f" · uso lido há {age} min" if age is not None else ""), fg=FAINT)
        self.upd_btn.config(text="⟳  Atualizar")
        self._save_state()

    # ----- textos do painel -----
    def _w(self, *parts):
        for text, tag in parts:
            self._out.insert("end", text, tag)

    def show_details(self):
        if self.panel.winfo_manager():
            self._gear_draw()
        if self.net.sel and self._avulso:  # clicou num nó: sai do chat avulso
            self._avulso = False
            self._gear_btn()
        if self._avulso:
            return self._avulso_card()
        if self.av_links.winfo_manager():
            self.av_links.pack_forget()
        n = self.net.nodes.get(self.net.sel)
        if not n:
            if self.card.winfo_manager():
                if getattr(self, "_card_id", None) != "a:avulso":
                    self._card_geom = {k: int(v) for k, v in self.card.place_info().items() if k in ("x", "y", "width", "height")}
                self.card.place_forget()
            self._card_id = None
            self.cur = None
            self._swap_draft()
            return self._chat_draw()
        same = getattr(self, "_card_id", None) == n["id"]
        self._card_id = n["id"]
        if not same or not self.card.winfo_manager():
            if self.card.winfo_manager():
                self._card_geom = {k: int(v) for k, v in self.card.place_info().items() if k in ("width", "height")}
            self._show_card(n["id"])
        tool = n["kind"] not in ("hub", "agent")
        self.card_kind.config(text=("PLUGIN" if n["kind"] == "mcp" else "FERRAMENTA") if tool
                              else "GRUPO DE PROJETOS" if n["id"].startswith("#grupo#")
                              else ("PROJETO" if n["sub"] else "SEUS PROJETOS") if n.get("proj")
                              else ("AGENTE GLOBAL" if n["sub"] else "AGENTES GLOBAIS") if n.get("glob")
                              else "AGENTE" if n["sub"] else f"CONVERSA  ·  {n['id'][:8]}")
        self._kind_txt = self.card_kind.cget("text")
        self.card_title.config(text=n["name"])
        self.cur = self._chat_target(n)
        self._swap_draft()
        self.ctabs.show(["Resumo"] if tool else ["Resumo", "Atividade"] + (["Conversa"] if self.cur else []))
        if not same:  # conversa abre direto no chat; o resumo virou a linha de infos do cabeçalho
            self.ctabs.select("Conversa" if self.cur and not n.get("proj") else "Resumo")
        tops = {t: t.yview()[0] if same else 0 for t in (self.txt, self.hist)}
        for t in tops:
            t.config(state="normal")
            t.delete("1.0", "end")
        try:
            self._tool(n) if tool else self._agent(n)
        finally:
            self._out = self.txt
        for t, y in tops.items():
            t.config(state="disabled")
            t.yview_moveto(y)
        self._chat_draw()
        conv = n["kind"] == "hub" and not n["id"].startswith("#")
        if conv and not self.card_icons[0].winfo_manager():
            for b in self.card_icons:
                b.pack(side="right", padx=(0, 10))
        elif not conv and self.card_icons[0].winfo_manager():
            for b in self.card_icons:
                b.pack_forget()
        info = []
        if n["kind"] in ("hub", "agent") and not n["id"].startswith("#"):
            info = [f"contexto {fmt(n['ctx'])}"] if n.get("ctx") else []
            info += [f"{fmt(total(n['tok']))} tokens"] + ([str(n["cwd"])] if n.get("cwd") else [])
        self.card_info.config(text="  ·  ".join(info))
        if info and not self.card_info.winfo_manager():
            self.card_info.pack(fill="x", padx=16, pady=(0, 6), after=self._card_subf)
        elif not info and self.card_info.winfo_manager():
            self.card_info.pack_forget()
        if n["id"].startswith("#proj#") and not self.net.focus:
            if not self.focus_btn.winfo_manager():
                self.focus_btn.pack(padx=16, pady=(0, 4), anchor="w")
        elif self.focus_btn.winfo_manager():
            self.focus_btn.pack_forget()
        self._proj_picker(n["id"] == "#projetos" and not same)
        if n["id"].startswith("#proj#"):
            if not self.hide_btn.winfo_manager():
                self.hide_btn.pack(padx=16, pady=(0, 4), anchor="w")
        elif self.hide_btn.winfo_manager():
            self.hide_btn.pack_forget()
        if n["id"] in ("#projetos", "#globais"):
            if not self.rescan_btn.winfo_manager():
                self.rescan_btn.pack(padx=16, pady=(0, 4), anchor="w")
        elif self.rescan_btn.winfo_manager():
            self.rescan_btn.pack_forget()

    def _archived(self):
        arq, g = load_arq(), self._out
        if not arq:
            return self._w(("Nenhuma sessão arquivada.\n\n", "m"),
                           ("Arquive uma conversa que não usa mais pelo botão 🗄 na janela dela: ela some da rede com "
                            "os agentes e ferramentas. Se você voltar a usá-la no Claude Code, ela reaparece sozinha.\n", "f"))
        self._w(("SESSÕES ARQUIVADAS\n", "h"))
        for sid, v in sorted(arq.items(), key=lambda kv: -kv[1].get("t", 0)):
            tag = "r" + sid
            g.tag_configure(tag, foreground=C_HUB, font=(F_UI, 8, "bold"))
            g.tag_bind(tag, "<Button-1>", lambda e, sid=sid: self._unarchive(sid))
            g.tag_bind(tag, "<Enter>", lambda e: g.config(cursor="hand2"))
            g.tag_bind(tag, "<Leave>", lambda e: g.config(cursor="arrow"))
            self._w((v.get("name", sid[:8]), "b"), (f"  {time.strftime('%d/%m %H:%M', time.localtime(v.get('t', 0)))}  ", "f"),
                    ("↺ restaurar\n", tag))

    def _olds_list(self, n):
        cache = self.__dict__.setdefault("_olds", {})
        t, lst = cache.get(n["cwd"], (0, []))
        if time.time() - t > 30:  # render roda a cada 2 s; ler os arquivos só de vez em quando
            lst = old_sessions(n["cwd"], ())
            cache[n["cwd"]] = (time.time(), lst)
        lst = [x for x in lst if x[0] not in self.net.nodes]
        if not lst:
            return
        g, names = self._out, load_names()
        self._w(("SESSÕES ANTERIORES\n", "h"), ("Clique para trazer de volta à rede e continuar a conversa.\n", "f"))
        for sid, mt, title in lst:
            tag = "o" + sid
            g.tag_configure(tag, foreground=C_HUB)
            g.tag_bind(tag, "<Button-1>", lambda e, sid=sid: self._bring(sid))
            g.tag_bind(tag, "<Enter>", lambda e: g.config(cursor="hand2"))
            g.tag_bind(tag, "<Leave>", lambda e: g.config(cursor="arrow"))
            self._w((time.strftime("%d/%m %H:%M  ", time.localtime(mt)), "f"), (names.get(sid) or title, tag), ("\n", ""))

    def _bring(self, sid):
        k = prefs().get("kept", [])
        if sid not in k:
            prefs(kept=k + [sid])
        self._goto = sid
        self.foot.config(text="Trazendo a sessão para a rede…", fg=C_HUB)
        self._kick()

    def _set_hidden(self, name, hide):
        h = load_hidden()
        (h.add if hide else h.discard)(name)
        save_hidden(h)
        if hide and self.net.sel == f"#proj#{name}":
            self.net.sel = None
        self._kick()

    def _proj_picker(self, show):
        """No cartão "projetos": marque quais projetos aparecem na rede."""
        f = self.proj_pick
        if self.net.sel != "#projetos":
            return f.pack_forget()
        if not show and f.winfo_manager():
            return
        self._fill_projects(f, roots=False)
        if not f.winfo_manager():
            f.pack(fill="x", padx=16, pady=(0, 6), before=self.txt)

    def _fill_projects(self, f, roots=True):
        """Pastas raiz (adicionar/remover) e, por raiz, caixas de marcar dos projetos que aparecem."""
        tk = self.tk
        for w_ in f.winfo_children():
            w_.destroy()
        hidden = load_hidden()
        f._vars = []  # o Tk perde o valor das caixas se a variável for coletada pelo Python
        if roots:
            tk.Label(f, text="PASTAS ONDE PROCURAR PROJETOS", bg=PANEL, fg=FAINT, font=(F_UI, 8, "bold"),
                     anchor="w").pack(fill="x", pady=(0, 4))
            for r in ROOTS:
                row = tk.Frame(f, bg=PANEL)
                row.pack(fill="x", pady=1)
                tk.Label(row, text="📁  " + str(r), bg=PANEL, fg=TEXT, font=(F_UI, 9), anchor="w").pack(side="left")
                if len(ROOTS) > 1:
                    x = tk.Label(row, text="remover", bg=PANEL, fg=MUTED, font=(F_UI, 8), cursor="hand2")
                    x.pack(side="right")
                    x.bind("<Button-1>", lambda e, r=r: self._set_roots([q for q in ROOTS if q != r]))
                    x.bind("<Enter>", lambda e, x=x: x.config(fg=BAD))
                    x.bind("<Leave>", lambda e, x=x: x.config(fg=MUTED))
            b = RoundButton(f, "＋  Adicionar pasta", self._add_root, LINE, fg=TEXT, h=26, padx=12, font=(F_UI, 8))
            b.pack(anchor="w", pady=(6, 10))
        tk.Label(f, text="MOSTRAR NA REDE", bg=PANEL, fg=FAINT, font=(F_UI, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        last = None
        for r, d in project_dirs():
            if len(ROOTS) > 1 and r != last:
                tk.Label(f, text=r.name or str(r), bg=PANEL, fg=MUTED, font=(F_UI, 8, "bold"),
                         anchor="w").pack(fill="x", pady=(6, 0))
                last = r
            v = tk.BooleanVar(value=d.name not in hidden)
            f._vars.append(v)
            tk.Checkbutton(f, text=d.name, variable=v, bg=PANEL, fg=TEXT, selectcolor=BG, activebackground=PANEL,
                           activeforeground=TEXT, anchor="w", font=(F_UI, 9), bd=0, highlightthickness=0,
                           command=lambda nm=d.name, v=v: self._set_hidden(nm, not v.get())).pack(fill="x")
        if not project_dirs():
            tk.Label(f, text="Nenhuma pasta de projeto encontrada.", bg=PANEL, fg=FAINT, font=(F_UI, 8),
                     anchor="w").pack(fill="x")

    def _add_root(self):
        from tkinter import filedialog
        d = filedialog.askdirectory(parent=self.root, title="Pasta onde ficam seus projetos")
        if d and Path(d) not in ROOTS:
            self._set_roots(ROOTS + [Path(d)])

    def _set_roots(self, rs):
        ws_set(roots=[str(r) for r in rs])
        load_roots()
        self._fill_projects(self.proj_tab)
        self._rescan()

    def _archive(self, ids=None):
        ns = [self.net.nodes[i] for i in ([self.net.sel] if ids is None else ids) if i in self.net.nodes]
        if not ns:
            return
        q = f"Arquivar {ns[0]['name']}?" if len(ns) == 1 else f"Arquivar {len(ns)} conversas?"
        if not self._ask_now("Arquivar", q + "\n\nSai da rede com os agentes e ferramentas. "
                                         "Nada é apagado; dá para restaurar no ⚙ → Arquivo."):
            return
        arq = load_arq()
        for n in ns:
            arq[n["id"]] = dict(name=n["name"], t=time.time())
        save_arq(arq)
        if self.net.sel in {n["id"] for n in ns}:
            self.net.sel = None
        self.foot.config(text=f"{ns[0]['name']} arquivada" if len(ns) == 1 else f"{len(ns)} conversas arquivadas",
                         fg=C_PROJ)
        self._kick()

    def _unarchive(self, sid):
        arq = load_arq()
        arq.pop(sid, None)
        save_arq(arq)
        self._kick()

    def _ask_now(self, title, text):
        from tkinter import messagebox
        return messagebox.askyesno(title, text, parent=self.root)

    def _economy(self):
        w, hr, r, st = self._w, self.slow["hr"], self.slow["rtk"], self.st
        w(("Quanto você economizou\n", "h"))
        routed = (st.get("env") or {}).get("ANTHROPIC_BASE_URL", "").endswith(":8787")
        if hr["up"]:
            w(("Headroom  ", "m"), (f"{fmt(hr['saved'])} tokens", "ok"),
              (f" · US$ {hr['usd']:.2f} · {hr['pct']:.1f}%".replace(".", ","), ""),
              ("\n" if routed else "  (não roteado)\n", "" if routed else "warn"))
        else:
            w(("Headroom  ", "m"), ("parado", "bad"), ("  headroom deploy --no-docker\n", "f"))
        if r:
            hook = "rtk hook claude" in json.dumps(st.get("hooks", {}))
            w(("RTK  ", "m"), (f"{fmt(r['total_saved'])} tokens", "ok"),
              (f" · {r['total_commands']} comandos · {r['avg_savings_pct']:.0f}%\n", ""))
            if not hook:
                w(("  sem hook no settings.json\n", "warn"))
        else:
            w(("RTK  ", "m"), ("ausente\n", "bad"))
        pl = self.slow["pl"]
        if pl:
            w(("Plugins  ", "m"))
            for k, ok in pl.items():
                w((f"{k} ", ""), ("✓  " if ok else "✗  ", "ok" if ok else "bad"))
            w(("\n", ""))
        w(("\n", ""))

    def _summary(self):
        agents = [n for n in self.data if n["st"] != "idle"]
        w = self._w
        projs = [n for n in self.data if n.get("proj") and n.get("pcol")]
        if projs:
            w(("Seus projetos\n", "h"))
            for n in projs:
                self._out.tag_configure("c" + n["pcol"], foreground=n["pcol"])
                w(("● ", "c" + n["pcol"]), (n["name"] + "   ", "m"))
            w(("\n", ""))
        alertas = [n for n in agents if heavy(n)]
        if alertas:
            w(("Conversas pesadas (vale compactar)\n", "h"))
            for n in alertas:
                w(("● ", "alert"), (n["name"], "b"), (f"  contexto {fmt(n['ctx'])}\n", "alert"))
        top = sorted(agents, key=lambda n: -total(n["tok"]))[:6]
        if top:
            w(("Quem mais gastou hoje\n", "h"))
            for n in top:
                w(("● ", n["st"]), (n["name"], "b"), (f"  {fmt(total(n['tok']))}", "m"),
                  (f" · ctx {fmt(n['ctx'])}\n", "f"))
        dicas = [(n["name"], d) for n in agents for d in tips(n)]
        if dicas:
            w(("Dicas para gastar menos\n", "h"))
            for name, d in dicas[:6]:
                w((f"{name}: ", "b"), (d + "\n", "warn"))
        w(("\nClique numa bolinha para abrir os detalhes e conversar. Dois cliques mostram as ferramentas que ela usou.\n", "f"))

    def _agent(self, n):
        w, t = self._w, n["tok"]
        label, col = STATE[n["st"]]
        kind = (("projeto" if n["sub"] else "todos os projetos") if n.get("proj") else
                ("agente global" if n["sub"] else "todos os agentes globais") if n.get("glob") else
                "subagente" if n["sub"] else "conversa principal")
        self.card_state.config(text="● " + label.capitalize(), fg=col)
        src = self.net.nodes.get(n.get("fork") or "", {}).get("name")
        self.card_sub.config(text=f"  ·  {'ramificação de ' + src if src else kind}" + (f" · {n['model']}" if n["model"] else ""))
        if n["st"] == "err":
            w(("✖ A última ferramenta deu erro.\n", "bad"))
        if heavy(n):
            w(("▲ Conversa pesada: " + ("vale compactar na aba Conversa." if not n["sub"] else
                                          "ela encerra sozinha ao terminar.") + "\n", "alert"))
        for d in tips(n):
            w(("▲ " + d + "\n", "warn"))
        if n["st"] != "idle":
            w(("FAZENDO AGORA\n", "h"), ((n["task"] or "—") + "\n", ""))
        if n["file"]:
            w(("ARQUIVO\n", "h"), (n["file"] + "\n", "m"))
        cached = t["cr"] + t["cw"] + t["inp"]
        w(("TOKENS\n", "h"), (fmt(total(t)), "b"), (f" no total  ·  contexto {fmt(n['ctx'])}", "m"),
          (f"  ·  {t['cr'] / cached:.0%} veio do cache\n" if cached else "\n", "m"),
          (f"entrada {fmt(t['inp'])} · saída {fmt(t['out'])} · cache lido {fmt(t['cr'])} · gravado {fmt(t['cw'])}\n", "f"))
        info = n.get("info")
        w(("SOBRE\n", "h"))
        if info:
            w((info["description"] + "\n", "m"))
            extra = " · ".join(x for x in (info.get("model") and "modelo " + info["model"],
                                           info.get("tools") and "ferramentas: " + info["tools"]) if x)
            if extra:
                w((extra + "\n", "f"))
        elif n["sub"]:
            w(("Agente embutido do Claude Code.\n", "m"))
        else:
            s = self.slow.get("open", {}).get(n["id"])
            w(("Aberta no Claude Code: o chat daqui conversa numa cópia, e compactar fecha a janela antes.\n" if s else
               "Fechada: o chat e o Compactar daqui agem direto nesta conversa.\n", "warn" if s else "ok"))
        if n["id"].startswith("#proj#"):
            self._olds_list(n)
        self._out = self.hist
        if n["tools"]:
            w(("FERRAMENTAS USADAS\n", "h"))
            for name, c, _, _ in n["tools"]:
                self.hist.tag_configure("t" + name, foreground=tool_color(name), font=(F_UI, 9, "bold"))
                w(("● ", "t" + name), (name, ""), (f"  ×{c}\n", "f"))
        if n["hist"]:
            w(("O QUE FEZ POR ÚLTIMO\n", "h"))
            for ts, name, tg in n["hist"]:
                w((hhmm(ts) + "  ", "f"), (name, "b"), (("  " + tg) if tg else "", "m"), ("\n", ""))
        if not n["tools"] and not n["hist"]:
            w(("Nada por aqui ainda.\n", "f"))

    def _tool(self, n):
        w = self._w
        owner = self.net.nodes.get(n["owner"], {})
        self.card_state.config(text=f"● usada {n['cnt']}×", fg=tool_color(n["name"]))
        self.card_sub.config(text=f"  ·  última às {hhmm(n['at'])}")
        w(("QUEM USOU\n", "h"), (owner.get("name", "?") + "\n", "b"))
        hist = [h for h in owner.get("hist", []) if h[1] == n["name"]]
        if hist:
            w(("ÚLTIMAS VEZES\n", "h"))
            for ts, _, tg in hist:
                w((hhmm(ts) + "  ", "f"), (tg or "—", "m"), ("\n", ""))


def selftest():
    tr = Transcripts()
    t0 = time.time()
    tr.scan()
    g = tr.graph()
    subs = [n for n in g if n["sub"]]
    assert all(n["parent"] for n in subs), "subagente sem pai"
    assert tr.tot["msgs"] >= 0 and all(total(n["tok"]) >= 0 for n in g)
    assert tool_label("mcp__plugin_context-mode_context-mode__ctx_execute", {})[0] == "context-mode"
    print(f"ok: {len(g) - len(subs)} sessões, {len(subs)} subagentes, {fmt(total(tr.tot))} tokens hoje, "
          f"leitura em {time.time() - t0:.2f}s")
    for n in g:
        print(f"  {n['st']:6} {n['name'][:30]:30} pai={str(n['parent'])[:10]:10} {fmt(total(n['tok']))}")
    t1 = time.time(); tr.scan()
    print(f"releitura incremental em {time.time() - t1:.3f}s")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        App().root.mainloop()
