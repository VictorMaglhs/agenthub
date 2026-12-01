"""Leitura incremental dos .jsonl do Claude Code e montagem do grafo de sessões e subagentes."""
import collections
import datetime as dt
import json
import re
import time
from functools import lru_cache
from itertools import chain
from pathlib import Path

from .config import ACTIVE_S, HOME, KEEP_DAYS, MAX_SESSIONS, PROJECTS
from .store import MARKERS, ROOTS, in_ws, load_arq, load_forks, load_hidden, load_names, prefs, proj_of, project_dirs
from .theme import proj_color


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


APP_CMDS = {"/compact": "resume a conversa e libera contexto", "/clear": "começa uma conversa nova neste painel",
            "/model": "troca o modelo das próximas mensagens (ex.: /model sonnet)",
            "/effort": "esforço das próximas mensagens: low, medium, high, xhigh, max (vazio = padrão)",
            "/usage": "abre ⚙ → Uso (tokens de hoje, cache, saída)"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# do Claude Code no terminal; a lista real da versão instalada chega no início de cada resposta (prefs "cli_cmds")
CLI_CMDS = {"/context": "uso do contexto", "/cost": "custo da sessão", "/init": "cria o CLAUDE.md do projeto",
            "/review": "revisa um PR", "/security-review": "revisão de segurança das mudanças",
            "/pr-comments": "comentários do PR", "/release-notes": "novidades da versão", "/memory": "memória (CLAUDE.md)",
            "/agents": "subagentes", "/mcp": "servidores MCP", "/hooks": "hooks", "/permissions": "regras de permissão",
            "/config": "configurações", "/status": "versão, modelo e conta", "/doctor": "diagnóstico da instalação",
            "/help": "ajuda", "/export": "exporta a conversa", "/add-dir": "adiciona pasta de trabalho",
            "/plugin": "plugins", "/resume": "retoma sessão", "/rewind": "volta a um ponto da conversa",
            "/todos": "lista de tarefas", "/statusline": "linha de status", "/login": "entrar", "/logout": "sair"}


def _desc(f):
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[:15]:
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip().strip('"')[:90]
    return ""


def slash_cmds(cwd):
    """Comandos de /: os do Claude Code (lista da versão instalada), os do app, skills e comandos do usuário,
    do projeto e de plugins."""
    out = {"/" + k.lstrip("/"): "comando do Claude Code" for k in prefs().get("cli_cmds", [])}
    out.update(CLI_CMDS)
    out.update(APP_CMDS)
    for base in [HOME / ".claude"] + ([Path(cwd) / ".claude"] if cwd else []):
        for f in base.glob("skills/*/SKILL.md"):
            out["/" + f.parent.name] = _desc(f)
        for f in base.glob("commands/*.md"):
            out["/" + f.stem] = _desc(f)
    for f in (HOME / ".claude/plugins/cache").glob("*/*/*/skills/*/SKILL.md"):
        out[f"/{f.parents[3].name}:{f.parent.name}"] = _desc(f)
    return out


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
        arq, names, hidden = load_arq(), load_names(), load_hidden()
        cand = sorted((a for a in self.agents.values() if not a.sub and
                        not (a.sid in arq and a.mtime <= arq[a.sid].get("t", 0) + 5) and
                        in_ws(a.cwd) and proj_of(a.cwd) not in hidden),  # projeto desmarcado leva as sessões junto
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
        if p == HOME:  # ~/.claude/agents são os globais, não do projeto
            break
        if (p / ".claude/agents").is_dir():
            out.update(_defs_in(str(p / ".claude/agents")))
            break
    return out


def project_desc(d):
    stack = sorted({v for k, v in MARKERS.items() if (d / k).exists()})
    try:
        head = (d / ".git/HEAD").read_text().strip()
        git = "branch " + head.rsplit("/", 1)[-1] if head.startswith("ref:") else "HEAD solto"
    except OSError:
        git = "sem git na raiz"
    return f"{d} · {git}" + (f" · {', '.join(stack)}" if stack else "")
