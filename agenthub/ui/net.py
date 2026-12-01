"""Rede (grafo de força) desenhada no Canvas."""
import math
import random
import time

from ..collectors import total
from ..config import FLOW_S, TOOL_RECENT_S
from ..store import prefs, proj_of
from ..theme import BAD, BG, C_ALERT, C_GLOBAL, C_HUB, C_MCP, C_PROJ, FAINT, F_UI, MUTED, STATE, TEXT, fmt, heavy, mix, tool_color
from ..ui.widgets import bind_wheel, wheel_up


# ---------- rede ----------
_rng = random.Random(7)
STARS = [(_rng.random(), _rng.random(), _rng.choice((0, 0, 1, 2)), _rng.random() * 6.28) for _ in range(170)]
NEBULA = [(0.18, 0.25, 0.55, "#4c2a85"), (0.82, 0.7, 0.6, "#0e5f6b"), (0.55, 0.95, 0.4, "#6b2150")]  # x, y, raio, cor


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
        self.all_tools, self.no_agents, self.hide_agents = False, False, set()  # globais; o nó em expanded/hide_agents inverte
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
        gone, mudou = set(), True
        while mudou:  # agentes escondidos (geral ou neste nó) levam os filhos junto
            mudou = False
            for n in data:
                if n["id"] not in gone and n["sub"] and n["id"] != root and not n["id"].startswith("#") and (
                        n["parent"] in gone or (n["parent"] in self.hide_agents) != self.no_agents):
                    gone.add(n["id"])
                    mudou = True
        data = [n for n in data if n["id"] not in gone]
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
                if (n["id"] in self.expanded) != self.all_tools or recent:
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

    def _bg(self, t):
        """Fundo: névoas coloridas, anéis de órbita no centro do layout e estrelas com paralaxe (acompanham o arrasto)."""
        cv, W, H = self.cv, self.cv.winfo_width(), self.cv.winfo_height()
        for nx, ny, nr, col in NEBULA:
            cx, cy, R = (nx * W + self.ox * 0.05) % W, (ny * H + self.oy * 0.05) % H, nr * max(W, H) / 2
            for k in range(24):
                r = R * (1 - k / 24)
                cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=mix(BG, col, 0.01 + 0.13 * (k / 24) ** 1.5), outline="")
        for rad in (280, 560, 840):  # os raios do layout radial: projetos, sessões e o que sobra
            r = rad * self.z
            cv.create_oval(self.ox - r, self.oy - r, self.ox + r, self.oy + r, outline=mix(BG, "#8aa0ff", 0.09), dash=(2, 8))
        for u, v, layer, ph in STARS:
            par = (0.03, 0.08, 0.15)[layer]
            x, y = (u * W + self.ox * par) % W, (v * H + self.oy * par) % H
            b = 0.25 + 0.2 * layer + 0.25 * math.sin(t * (0.8 + layer * 0.4) + ph)
            r = 0.7 + 0.5 * layer
            cv.create_oval(x - r, y - r, x + r, y + r, fill=mix(BG, "#c9d6ff", max(0.05, min(1, b))), outline="")

    def draw(self, t):
        cv = self.cv
        if self.ox is None:
            self.ox, self.oy = cv.winfo_width() / 2, cv.winfo_height() / 2
        cv.delete("all")
        self._bg(t)
        if not self.nodes:
            cv.create_text(cv.winfo_width() / 2, cv.winfo_height() / 2, fill=FAINT, font=(F_UI, 11),
                           text="Nenhuma sessão do Claude Code hoje.")
            return
        for a, b, kind, flow in self.edges:
            (x1, y1), (x2, y2) = self._s(self.pos[a]), self._s(self.pos[b])
            col = self.color(self.nodes[b])
            mx, my = (x1 + x2) / 2 - (y2 - y1) * 0.12, (y1 + y2) / 2 + (x2 - x1) * 0.12
            cv.create_line(x1, y1, mx, my, x2, y2, smooth=True, fill=mix(col, BG, 0.4 if kind == "fork" else 0.62 if flow else 0.55 if kind == "proj" else 0.78),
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
