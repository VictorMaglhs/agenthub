"""Janela principal: rede, painel lateral, chat e painel de configurações."""
import base64
import collections
import ctypes
import datetime as dt
import json
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from .. import __version__, i18n
from ..collectors import headroom, latest_version, open_sessions, plugins, project_files, rtk, settings, tips, total
from ..config import CLAUDE, HEADROOM_URL, MAC, NOWIN, PROJECTS, SCAN_S, SLOW_S, WIN, kill_tree
from ..store import AVUL, AVULSAS, IMG_DIR, ROOTS, STATE_FILE, cur_ws, load_arq, load_hidden, load_names, load_roots, load_state, prefs, project_dirs, save_arq, save_fork, save_hidden, save_name, utc_now, workspaces, ws_set
from ..theme import BAD, BG, C_ACTIVE, C_ALERT, C_HUB, C_PROJ, FAINT, F_MONO, F_UI, LINE, MODES, MUTED, OK, PANEL, STATE, TEXT, WARN, fmt, heavy, hhmm, mix, tool_color
from ..transcripts import EFFORTS, Transcripts, _defs_in, epoch, last_compact, old_sessions, slash_cmds, target, tool_label, turns_of
from ..ui.net import Net
from ..ui.widgets import RoundBox, RoundButton, Tabs, bind_wheel, md_insert, rounded, wheel_up

# ajustes que o popup do / mostra com controle deslizante: (chave, rótulo, o que digitado faz aparecer)
SLASH_SETS = (("effort", "Esforço", ("/effort", "/esforço")), ("model", "Modelo", ("/model", "/modelo")),
              ("mode", "Permissão", ("/permissions", "/permissão", "/mode", "/modo")))


try:  # texto nítido em telas com escala (125%, 150%...)
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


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


def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or ""))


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
        self._tab_of = {}  # última aba aberta em cada nó: voltar a ele reabre nela

        def on_tab(nm):
            if getattr(self, "_card_id", None):
                self._tab_of[self._card_id] = nm
            if nm == "Conversa" and hasattr(self, "inp"):
                self.inp.focus_set()
        self.ctabs = Tabs(side, ["Conversa", "Resumo", "Atividade"], on_tab)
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
                            "cmd": dict(font=(F_MONO, 8), foreground=TEXT, background=BG, lmargin1=10, lmargin2=10,
                                        rmargin=10, spacing1=2, spacing3=10),
                            "cmdt": dict(foreground=FAINT, font=(F_UI, 7), spacing1=4),
                            "hts": dict(foreground=FAINT, font=(F_MONO, 8)),
                            "hfile": dict(foreground=TEXT, font=(F_MONO, 8, "bold")),
                            "hcmd": dict(foreground=MUTED, font=(F_MONO, 8)),
                            "hrow": dict(spacing1=3, spacing3=3),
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
        tk.Label(self.ptabs.pages["Ações"], text="Idioma / Language", bg=PANEL, fg=MUTED,
                 font=(F_UI, 8, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        lg = tk.Frame(self.ptabs.pages["Ações"], bg=PANEL)
        lg.pack(fill="x", padx=12)
        for c in i18n.available():
            RoundButton(lg, c.upper(), lambda c=c: self._set_lang(c), C_HUB if c == i18n.code else LINE,
                        fg=BG if c == i18n.code else TEXT, h=24, padx=10, font=(F_UI, 8, "bold")).pack(side="left", padx=(4, 0))
        tk.Label(self.ptabs.pages["Ações"], text="Perguntar antes de", bg=PANEL, fg=MUTED,
                 font=(F_UI, 8, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        self._confirm_vars = {}
        cfs = tk.Frame(self.ptabs.pages["Ações"], bg=PANEL)
        cfs.pack(fill="x", padx=12)
        for i, (key, label) in enumerate((("arquivar", "Arquivar conversa"), ("compactar_fechada", "Compactar"),
                                          ("compactar", "Fechar a janela para compactar"),
                           ("contexto", "Enviar com contexto grande"), ("excluir_ws", "Excluir workspace"))):
            v = self._confirm_vars[key] = tk.BooleanVar(value=key not in prefs().get("confirm", {}))

            def toggle(key=key, v=v):  # desmarcar sem resposta salva = segue sem perguntar (Sim)
                cf = prefs().get("confirm", {})
                cf.pop(key, None) if v.get() else cf.setdefault(key, True)
                prefs(confirm=cf)
            tk.Checkbutton(cfs, text=label, variable=v, command=toggle, bg=PANEL, fg=TEXT,
                           selectcolor=BG, activebackground=PANEL, activeforeground=TEXT, font=(F_UI, 9), bd=0,
                           highlightthickness=0).grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 12))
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
        self.ver_btn = RoundButton(r, "", self._self_update, C_HUB, fg=BG, h=30, padx=14, font=(F_UI, 9, "bold"))
        self.ver_btn.cv.config(bg=BG)
        self.chk_btn = RoundButton(r, "", self._manual_check, LINE, fg=MUTED, h=24, padx=10, font=(F_UI, 8))
        self.chk_btn.cv.config(bg=BG)
        self._chk_label()
        self.chk_btn.place(relx=1, rely=1, x=-10, y=-8, anchor="se")
        threading.Thread(target=self._check_version, daemon=True).start()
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
                             height=min(500, max(260, self.root.winfo_height() - 80)))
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
                node.append(("◇", "Mostrar agentes deste nó" if (i in self.net.hide_agents) != self.net.no_agents
                             else "Esconder agentes deste nó",
                             lambda: (self.net.hide_agents.symmetric_difference_update({i}), self.rebuild()), None, "G"))
                node.append(("⋯", "Esconder ferramentas" if (i in self.net.expanded) != self.net.all_tools
                             else "Mostrar ferramentas usadas",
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
            threading.Thread(target=self._dispatch_then_next, args=(ch, c, msg, self.mode), daemon=True).start()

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
                                                         expanded=sorted(net.expanded), focus=net.focus,
                                                         all_tools=net.all_tools, no_agents=net.no_agents,
                                                         hide_agents=sorted(net.hide_agents))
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
            if k.startswith("p:") and ch.get("sid"):  # versões antigas conversavam no próprio projeto: vai para a sessão
                k = f"s:{ch['sid']}"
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
        net.all_tools, net.no_agents = bool(lay.get("all_tools")), bool(lay.get("no_agents"))
        net.hide_agents = set(lay.get("hide_agents") or [])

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
        if c == AVUL or len([k for k in ws if k != AVUL]) < 2 or not self._confirm("Excluir workspace", f"Excluir a workspace {c}?\n\nSó a configuração "
                                             "(pastas e projetos visíveis) é apagada; sessões e arquivos ficam.",
                                             key="excluir_ws", icon="!"):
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

    def _confirm(self, title, text, key=None, buttons=(("Sim", True), ("Não", False)), icon="?"):
        """Confirmação no visual do monitor. Com key: oferece "não perguntar de novo" (⚙ → Ações volta a perguntar).
        Fechar/Esc devolve None."""
        if key and key in prefs().get("confirm", {}):
            return prefs()["confirm"][key]
        tk, out = self.tk, {}
        w = tk.Toplevel(self.root, bg=PANEL)
        w.title(title)
        w.transient(self.root)
        w.resizable(False, False)
        head = tk.Frame(w, bg=PANEL)
        head.pack(fill="x", padx=18, pady=(16, 4))
        ic = tk.Canvas(head, width=30, height=30, bg=PANEL, highlightthickness=0)
        ic.create_oval(1, 1, 29, 29, fill=WARN if icon == "!" else C_HUB, outline="")
        ic.create_text(15, 15, text=icon, fill=BG, font=(F_UI, 12, "bold"))
        ic.pack(side="left", padx=(0, 10))
        first, _, rest = text.partition("\n\n")
        tk.Label(head, text=first, bg=PANEL, fg=TEXT, font=(F_UI, 11, "bold"), anchor="w", justify="left",
                 wraplength=360).pack(side="left", fill="x")
        if rest:
            tk.Label(w, text=rest, bg=PANEL, fg=MUTED, font=(F_UI, 9), anchor="w", justify="left",
                     wraplength=380).pack(fill="x", padx=(58, 18))
        skip = tk.BooleanVar(value=False)
        if key:
            tk.Checkbutton(w, text="Não perguntar de novo", variable=skip, bg=PANEL, fg=MUTED, selectcolor=BG,
                           activebackground=PANEL, activeforeground=TEXT, font=(F_UI, 8), bd=0,
                           highlightthickness=0).pack(anchor="w", padx=(54, 18), pady=(12, 0))
        bar = tk.Frame(w, bg=PANEL)
        bar.pack(fill="x", padx=16, pady=14)

        def pick(v):
            out["v"] = v
            if key and skip.get():
                prefs(confirm={**prefs().get("confirm", {}), key: v})
                if key in getattr(self, "_confirm_vars", {}):
                    self._confirm_vars[key].set(False)
            w.destroy()
        self._dlg_pick = pick  # o demo_gui responde por aqui
        for i, (label, v) in enumerate(buttons):  # o primeiro é o principal; Enter escolhe ele
            RoundButton(bar, label, lambda v=v: pick(v), C_HUB if i == 0 else LINE, fg=BG if i == 0 else TEXT, h=30,
                        padx=18, font=(F_UI, 9, "bold" if i == 0 else "normal")).pack(side="right", padx=(8, 0))
        w.bind("<Return>", lambda _: pick(buttons[0][1]))
        w.bind("<Escape>", lambda _: w.destroy())
        w.update_idletasks()
        self._center(w, 460, w.winfo_reqheight())
        w.focus_set()
        w.grab_set()
        w.wait_window()
        return out.get("v")

    def _check_version(self):
        """Aberto pelo plugin: de 30 em 30 min olha o GitHub. Versão nova: mostra o botão e atualiza sozinho
        (só com nenhuma conversa andando; senão o botão fica e a próxima rodada tenta de novo)."""
        if "cache" not in Path(__file__).parts:  # rodando da pasta do projeto: já é o código mais novo
            return
        try:
            v = latest_version()
            if v and _ver(v) > _ver(__version__):
                self._new_ver = v
                self.root.after(0, self._offer_update, v)
        finally:
            self.root.after(0, lambda: self.root.after(30 * 60_000, threading.Thread(target=self._check_version, daemon=True).start))

    def _chk_label(self, extra=None):
        self.chk_btn.config(text=extra or f"v{__version__} · {i18n.tr('buscar atualizações')}")

    def _set_lang(self, c):
        """Grava o idioma e reabre o app (os textos são montados na abertura)."""
        if c == i18n.code or any(ch.get("busy") for ch in self.chats.values()):
            return
        i18n.save(c)
        self._save_state(True)
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().parents[2] / "agenthub.pyw"), "--launch"], creationflags=NOWIN)
        self.root.destroy()

    def _manual_check(self):
        """Botão do canto: olha o GitHub agora; versão nova → atualiza e reabre, senão avisa um instante e volta."""
        if getattr(self, "_updating", False) or getattr(self, "_checking", False):
            return
        self._checking = True
        self._chk_label("buscando…")

        def run():
            v = latest_version()

            def done():
                self._checking = False
                if v and _ver(v) > _ver(__version__):
                    self._new_ver = v
                    self._chk_label(f"{i18n.tr('atualizando para')} v{v}…")
                    return self._self_update()
                self._chk_label(f"✔ v{__version__} {i18n.tr('já é a última')}" if v else "✖ sem conexão com o GitHub")
                self.root.after(3000, self._chk_label)
            self.root.after(0, done)
        threading.Thread(target=run, daemon=True).start()

    def _offer_update(self, v):
        if getattr(self, "_updating", False):
            return
        self.ver_btn.config(text=f"⬆  {i18n.tr('Versão')} {v} {i18n.tr('disponível · atualizar')}")
        self.ver_btn.place(relx=0.5, y=16, anchor="n")
        if getattr(self, "_auto_tried", None) != v and not any(ch.get("busy") for ch in self.chats.values()):
            self._auto_tried = v  # uma tentativa automática por versão; falhou, fica o botão
            self._self_update()

    def _self_update(self):
        """claude plugin update (não gasta token) e reabre na versão nova, se nenhuma conversa estiver andando."""
        if getattr(self, "_updating", False):
            return
        self._updating = True
        self.ver_btn.config(text="⬆  Atualizando…")

        def run():
            ok = all(subprocess.run([CLAUDE, "plugin", *a], capture_output=True, timeout=180,
                                    creationflags=NOWIN).returncode == 0
                     for a in (["marketplace", "update", "agenthub"], ["update", "agenthub@agenthub"]))
            new = PROJECTS.parent / "plugins/cache/agenthub/agenthub" / self._new_ver / "agenthub.pyw"  # vale também rodando da pasta do projeto
            self.root.after(0, done, ok, new)

        def done(ok, new):
            self._updating = False
            if not ok:
                return self.ver_btn.config(text="✖  Não atualizou: claude plugin update agenthub@agenthub")
            if not new.exists() or any(ch.get("busy") for ch in self.chats.values()):
                return self.ver_btn.config(text="✔  Atualizado: feche e abra o /agenthub")
            self._save_state(True)  # antes de abrir a nova: ela já lê janela, nó e aba de agora
            subprocess.Popen([sys.executable, str(new), "--launch"], creationflags=NOWIN)
            self.root.destroy()
        threading.Thread(target=run, daemon=True).start()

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
                "g": lambda: (net.hide_agents.symmetric_difference_update({i}), self.rebuild()),
                "t": lambda: (net.expanded.symmetric_difference_update({i}), self.rebuild())
                if n["kind"] in ("hub", "agent") else None}
        mk = [m for m in net.marked if m in net.nodes]
        if mk and k in ("R", "A", "F", "T", "G"):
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
            elif k == "G":
                net.hide_agents.symmetric_difference_update(mk)
                self.rebuild()
            else:
                net.expanded.symmetric_difference_update({m for m in mk if net.nodes[m]["kind"] in ("hub", "agent")})
                self.rebuild()
            if k in ("R", "A") and convs:
                net.marked.clear()
            net.draw(time.time())
            self._keys_draw()
            return "break"
        glob_ = {"T": lambda: self._flip("all_tools"), "G": lambda: self._flip("no_agents"), "F": self._unpin_all, "p": self._toggle_physics, "c": net.reset_view}
        if k in glob_:
            glob_[k]()
        elif n and k in acts:
            acts[k]()
        else:
            return
        return "break"

    def _flip(self, attr):
        setattr(self.net, attr, not getattr(self.net, attr))
        self.net.expanded.clear() if attr == "all_tools" else self.net.hide_agents.clear()  # exceções valiam para o estado antigo
        self.rebuild()
        self._keys_draw()

    def _keys_draw(self):
        """Atalhos fixos à esquerda. Com Shift/Ctrl segurado, só acendem os desse modificador que valem agora."""
        cv, net = getattr(self, "keys_cv", None), self.net
        if cv is None:
            return
        mk = [m for m in net.marked if m in net.nodes]
        convm = any(net.nodes[m]["kind"] == "hub" and not m.startswith("#") for m in mk)
        rows = [("Enter", "abrir", None, True), ("F", "fixar / soltar", None, True), ("F2", "renomear", None, True),
                ("R", "ramificar", None, True), ("A", "arquivar", None, True), ("T", "ferramentas do nó", None, True),
                ("G", "agentes do nó", None, True),
                ("P", "física", None, True), ("C", "centralizar", None, True),
                ("Shift+Tab", "trocar permissão", "Shift", bool(self.cur)),
                ("Shift+botão dir.", "marcar nó", "Shift", True),
                ("Shift+R / A", "ramificar / arquivar marcados", "Shift", convm),
                ("Shift+F/T/G", "marcados: fixar/ferram./agentes", "Shift", bool(mk)),
                ("Shift+T", "ferramentas de todos", "Shift", not mk),
                ("Shift+G", "agentes de todos", "Shift", not mk),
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
                                      sid=None, model=ch.get("model"), effort=ch.get("effort"))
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
            self.panel.place_configure(height=min(500, max(260, H - 80)))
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
        self.log.tag_configure("editar", foreground=FAINT, font=(F_UI, 8))
        self.log.tag_bind("editar", "<Enter>", lambda e: self.log.config(cursor="hand2"))
        self.log.tag_bind("editar", "<Leave>", lambda e: self.log.config(cursor="arrow"))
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
        self.mode = prefs().get("mode") if prefs().get("mode") in MODES else "manual"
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
        for k, d in (("<Left>", -1), ("<Right>", 1)):
            self.inp.bind(k, lambda e, d=d: self._slash_adjust(d))
        self.inp.bind("<Tab>", lambda e: self._slash_pick())
        self.inp.bind("<Shift-Tab>", self._cycle_mode)
        # popup do /, como no app do Claude: ajustes com controle deslizante em cima, comandos embaixo
        self.slash = tk.Canvas(cf, bg=PANEL, highlightthickness=0, bd=0, height=10)
        self.slash.bind("<Motion>", lambda e: self._slash_hit(e, False))
        self.slash.bind("<ButtonRelease-1>", lambda e: self._slash_hit(e, True))
        bind_wheel(self.slash, lambda e: self._slash_move(-1 if wheel_up(e) else 1))
        self._slash_items, self._slash_i, self._slash_top, self._slash_hits, self._slash_dots = [], 0, 0, [], []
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
        """Shift+Tab, como no Claude Code: pede permissão → aceita edições → só planeja → automático.
        Vale para todas as conversas (fila, sessão nova, ramificação) e fica salvo para a próxima abertura."""
        ks = list(MODES)
        self.mode = ks[(ks.index(self.mode) + 1) % len(ks)]
        prefs(mode=self.mode)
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
        dm, de = self._defaults()
        self.model_btn.config(text=f"{ch.get('model') or dm or 'modelo padrão'}"
                                   f"{' · ' + (ch.get('effort') or de) if ch.get('effort') or de else ''}  ▾")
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
        for i, (tag, text) in enumerate(ch["log"]):
            if tag == "agente":
                md_insert(self.log, text, tag)
            else:
                self.log.insert("end", ("você: " if tag == "você" else "você (na fila): " if tag == "fila" else "→ " if tag == "ferramenta" else "") + text, tag)
                if tag == "você":
                    et = f"ed{i}"
                    self.log.insert("end", "  ✎ editar", ("editar", et))
                    self.log.tag_bind(et, "<ButtonRelease-1>", lambda e, i=i: self._edit_msg(i))
                self.log.insert("end", "\n", tag)
        self.log.config(state="disabled")
        self.log.see("end")

    def _edit_msg(self, i):
        """✎: devolve a mensagem para a caixa e corta a conversa ali. O claude -p não volta atrás numa sessão,
        então o reenvio abre uma sessão nova com as trocas anteriores resumidas na mensagem."""
        c = self.cur
        ch = self.chats.get(c["key"]) if c else None
        if not ch or ch["busy"] or i >= len(ch["log"]):
            return
        antes = ch["log"][:i]
        pares, ask = [], None
        for tag, t in antes:
            if tag == "você":
                ask = t
            elif tag == "agente" and ask:
                pares.append((ask, t))
                ask = None
        ch["prefix"] = ("Contexto da conversa até aqui (resumido):" + "".join(
            f"\n- Pedido: {' '.join(a.split())[:1500]}\n  Resposta: {' '.join(r.split())[:2500]}" for a, r in pares[-12:])
            + "\n\n---\n") if pares else None
        ch["sid"], ch["fork"] = None, ("pick" if c["hub"] else None)
        text = ch["log"][i][1]
        del ch["log"][i:]
        self._say(ch, "dica", "✎ Editando: ao enviar, segue numa sessão nova com o contexto anterior." if pares
                  else "✎ Editando: ao enviar, começa uma sessão nova.")
        self.inp.delete("1.0", "end")
        self.inp.insert("1.0", text)
        self.inp.focus_set()

    def _compact(self):
        """Janela aberta não recebe comando de fora: fecha o processo dela (conversa fica salva) e compacta a original."""
        c = self.cur
        s = self.slow.get("open", {}).get(c["hub"]) if c else None
        if s:
            if s.get("status") == "busy":
                return self._confirm("Compactar", f"{s.get('name')} está trabalhando agora.\n\n"
                                                  "Espere terminar e clique de novo.", buttons=(("Ok", True),), icon="!")
            if not self._confirm("Compactar", f"Fechar a janela de {s.get('name')} e compactar?\n\nA conversa fica "
                                 "salva: depois reabra pelo histórico de sessões (ou claude --resume) e ela volta "
                                 "resumida.", key="compactar"):
                return
        elif not c or not self._confirm("Compactar", f"Compactar {c['name']}?\n\nO Claude relê a conversa inteira "
                                        "para resumir: numa sessão grande isso custa caro (já passou de US$ 7).",
                                        key="compactar_fechada", icon="!"):
            return
        self._close_pid = s.get("pid") if s else None
        self.inp.delete("1.0", "end")
        self.inp.insert("1.0", "/compact")
        self._send()

    def _on_enter(self, e):
        if self.slash.winfo_manager():  # ajuste: fecha; comando: completa (se já é o nome, envia)
            kind, k = self._slash_items[self._slash_i]
            if kind != "cmd" or k != self.inp.get("1.0", "end").strip():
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
        if e is not None and e.keysym in ("Up", "Down", "Left", "Right", "Return", "Tab", "Escape", "Shift_L",
                                          "Shift_R", "Control_L", "Control_R", "ISO_Left_Tab"):
            return
        t = self.inp.get("1.0", "end").strip()
        at = re.search(r"(?:^|\s)@(\S*)$", self.inp.get("insert linestart", "insert"))  # shortcut: caminho com espaço não completa
        if at:
            return self._file_update(at.group(1))
        self._files = False
        if not t.startswith("/") or " " in t or "\n" in t:
            return self._slash_hide()
        q = t.lower()
        cmds = slash_cmds(self.cur["cwd"] if self.cur else "")
        hits = [k for k in sorted(cmds) if k.lower().startswith(q)] or [k for k in sorted(cmds) if q[1:] in k.lower()]
        sets = [k for k, _, keys in SLASH_SETS if any(x.startswith(q) for x in keys)]
        self._slash_items = [("set", k) for k in sets] + [("cmd", k) for k in hits[:80]]
        self._slash_desc, self._slash_i, self._slash_top = cmds, 0, 0
        if not self._slash_items:
            return self._slash_hide()
        self._slash_draw()
        if not self.slash.winfo_manager():
            self.slash.place(in_=self.inpbox.cv, x=0, y=-6, relwidth=1, anchor="sw")
            self.slash.tk.call("raise", self.slash._w)  # Canvas.lift() é o raise de itens, não da janela

    def _file_update(self, q):
        """@ no texto: arquivos e pastas do projeto no mesmo popup do /; Tab/Enter completam o caminho."""
        ql = q.lower()

        def rank(p):
            base = p.rstrip("/").rsplit("/", 1)[-1].lower()
            return (0 if base.startswith(ql) else 1 if ql in base else 2, not p.endswith("/"), len(p))
        hits = sorted((p for p in project_files(self.cur["cwd"] if self.cur else str(AVULSAS)) if ql in p.lower()), key=rank)
        self._slash_items = [("file", p) for p in hits[:80]]
        self._files, self._slash_i, self._slash_top = True, 0, 0
        if not self._slash_items:
            return self._slash_hide()
        self._slash_draw()
        if not self.slash.winfo_manager():
            self.slash.place(in_=self.inpbox.cv, x=0, y=-6, relwidth=1, anchor="sw")
            self.slash.tk.call("raise", self.slash._w)

    def _defaults(self):
        """Modelo e esforço que o Claude Code usa sem pedir nada (settings.json), como o app mostra ao abrir sessão nova."""
        s = settings()
        return str(s.get("model") or "").removeprefix("claude-") or None, s.get("effortLevel")

    def _setting(self, k):
        """(valores, nomes, índice atual) de um ajuste do popup do /."""
        ch = self.chats.get(self.cur["key"], {}) if self.cur else {}
        dm, de = self._defaults()
        if k == "effort":
            vals, names = (None,) + EFFORTS, (f"Padrão · {de}" if de else "Padrão", "Baixo", "Médio", "Alto", "Extra alto", "Máximo")
        elif k == "model":
            vals, names = (None, "haiku", "sonnet", "opus"), (f"Padrão · {dm}" if dm else "Padrão", "Haiku", "Sonnet", "Opus")
        else:
            vals, names = tuple(MODES), ("Pede permissão", "Aceita edições", "Só planeja", "Automático")
        cur = self.mode if k == "mode" else ch.get(k)
        return vals, names, vals.index(cur) if cur in vals else 0  # shortcut: /model com nome completo aparece como Padrão

    def _setting_set(self, k, i):
        v = self._setting(k)[0][i]
        if k == "mode":
            self.mode = v
            prefs(mode=v)
            self._mode_label()
        elif self.cur:
            self.chats.setdefault(self.cur["key"], dict(log=[], busy=False, sid=None))[k] = v
            self._chat_draw()
        self._slash_draw()
        return "break"

    def _slash_draw(self):
        import tkinter.font as tkf
        cv, items, vis = self.slash, self._slash_items, 7
        sets = [k for kind, k in items if kind == "set"]
        cmds = [k for kind, k in items if kind in ("cmd", "file")]
        ci = self._slash_i - len(sets)  # rolagem: a linha escolhida sempre à vista
        if ci >= 0:
            self._slash_top = min(max(self._slash_top, ci - vis + 1), ci)
        self._slash_top = max(0, min(self._slash_top, len(cmds) - vis))
        w = max(240, self.inpbox.cv.winfo_width())
        h = 16 + (26 + 34 * len(sets) if sets else 0) + (9 if sets and cmds else 0) + \
            (26 + 30 * min(vis, len(cmds)) if cmds else 0)
        cv.config(height=h)
        cv.delete("all")
        rounded(cv, 1, 1, w - 1, h - 1, 12, fill="#161a22", outline=LINE)
        self._slash_hits, self._slash_dots, y = [], [], 8

        def row(y, rh, idx):
            if idx == self._slash_i:
                rounded(cv, 6, y + 1, w - 6, y + rh - 1, 8, fill=LINE, outline="")
            self._slash_hits.append((y, y + rh, idx))

        if sets:
            cv.create_text(16, y + 13, text="Modelo", anchor="w", fill=FAINT, font=(F_UI, 9))
            y += 26
            for j, k in enumerate(sets):
                row(y, 34, j)
                vals, names, i = self._setting(k)
                t1 = cv.create_text(16, y + 17, text=dict((a, b) for a, b, _ in SLASH_SETS)[k], anchor="w",
                                    fill=TEXT, font=(F_UI, 10))
                cv.create_text(cv.bbox(t1)[2] + 5, y + 17, text=f"({names[i]})", anchor="w", fill=MUTED, font=(F_UI, 10))
                accent = MODES[self.mode][1] if k == "mode" and self.mode != "manual" else \
                    C_HUB if k == "model" else "#fb923c"
                gap, cy = 15, y + 17
                x0 = w - 26 - gap * (len(vals) - 1)
                for end, col in ((len(vals) - 1, "#0d1017"), (i, mix(accent, PANEL, 0.55))):  # trilho e parte cheia
                    x2 = x0 + gap * end
                    cv.create_oval(x0 - 10, cy - 10, x0 + 10, cy + 10, fill=col, outline="")
                    cv.create_oval(x2 - 10, cy - 10, x2 + 10, cy + 10, fill=col, outline="")
                    cv.create_rectangle(x0, cy - 10, x2, cy + 10, fill=col, outline="")
                for n in range(len(vals)):
                    px = x0 + gap * n
                    r = 7 if n == i else 2
                    cv.create_oval(px - r, cy - r, px + r, cy + r, outline="",
                                   fill="#d6d9e0" if n == i else mix(MUTED, PANEL, 0.4))
                    self._slash_dots.append((px, cy, j, n))
                y += 34
        if sets and cmds:
            cv.create_line(12, y + 4, w - 12, y + 4, fill=LINE)
            y += 9
        if cmds:
            cv.create_text(16, y + 13, text="Arquivos" if getattr(self, "_files", False) else "Comandos", anchor="w", fill=FAINT, font=(F_UI, 9))
            y += 26
            f = tkf.Font(font=(F_UI, 9))
            for n, name in enumerate(cmds[self._slash_top:self._slash_top + vis]):
                row(y, 30, len(sets) + self._slash_top + n)
                if getattr(self, "_files", False):
                    base = name.rstrip("/").rsplit("/", 1)[-1] + ("/" if name.endswith("/") else "")
                    label, d = base, name[:len(name) - len(base)]
                else:
                    label, d = name, self._slash_desc.get(name, "")
                t1 = cv.create_text(16, y + 15, text=label, anchor="w", fill=TEXT, font=(F_UI, 10))
                x = cv.bbox(t1)[2] + 12
                if f.measure(d) > w - 20 - x:
                    while d and f.measure(d + "…") > w - 20 - x:
                        d = d[:-1]
                    d += "…"
                cv.create_text(x, y + 15, text=d, anchor="w", fill=FAINT, font=(F_UI, 9))
                y += 30

    def _slash_hit(self, e, click):
        """Mouse no popup: passar destaca a linha; clique no ponto escolhe o valor, no ajuste avança, no comando completa."""
        if click:
            for px, py, idx, n in self._slash_dots:
                if abs(e.x - px) <= 8 and abs(e.y - py) <= 10:
                    self._slash_i = idx
                    return self._setting_set(self._slash_items[idx][1], n)
        for y1, y2, idx in self._slash_hits:
            if y1 <= e.y < y2:
                if not click:
                    if idx != self._slash_i:
                        self._slash_i = idx
                        self._slash_draw()
                    return
                self._slash_i = idx
                kind, k = self._slash_items[idx]
                if kind == "set":
                    vals, _, i = self._setting(k)
                    return self._setting_set(k, (i + 1) % len(vals))
                return self._slash_pick()

    def _slash_hide(self):
        if self.slash.winfo_manager():
            self.slash.place_forget()

    def _slash_move(self, d):
        if not self.slash.winfo_manager():
            return None
        self._slash_i = max(0, min(len(self._slash_items) - 1, self._slash_i + d))
        self._slash_draw()
        return "break"

    def _slash_adjust(self, d):
        """← → num ajuste do popup: muda o valor na hora (como o controle deslizante do app do Claude)."""
        if not self.slash.winfo_manager() or self._slash_items[self._slash_i][0] != "set":
            return None
        k = self._slash_items[self._slash_i][1]
        vals, _, i = self._setting(k)
        return self._setting_set(k, max(0, min(len(vals) - 1, i + d)))

    def _slash_pick(self):
        if not self.slash.winfo_manager():
            return None
        kind, k = self._slash_items[self._slash_i]
        if kind == "file":
            at = re.search(r"@\S*$", self.inp.get("insert linestart", "insert"))
            self.inp.delete(f"insert - {len(at.group(0))} chars", "insert")
            self.inp.insert("insert", "@" + k + ("" if k.endswith("/") else " "))
            self._slash_update()  # pasta: segue listando o que tem dentro
            self.inp.focus_set()
            return "break"
        self.inp.delete("1.0", "end")
        if kind == "cmd":
            self.inp.insert("1.0", k + " ")
        self._slash_hide()  # ajuste já valeu ao mexer: só fecha e limpa o que foi digitado
        self.inp.focus_set()
        return "break"

    def _ask(self, title, text):
        """Pergunta sim/não na thread da interface e espera a resposta (chamado pela thread do agente)."""
        box, ev = {}, threading.Event()
        self.root.after(0, lambda: (box.update(v=self._confirm(title, text, icon="!")), ev.set()))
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
            r = self._confirm(
                "Contexto grande", f"{c['name']} tem {fmt(ctx)} tokens de contexto.\n\nCom {ch.get('model') or 'o modelo padrão'}, "
                "cada passo do agente relê tudo isso: com desconto de cache, mas soma rápido no limite de 5 h.\n\n"
                "Enviar aqui: segue nesta sessão (não pergunto de novo por 30 min)\n"
                "Sessão nova: mesmo projeto, sem esse contexto, ligada a esta na rede\n"
                "Esc: voltar e editar", key="contexto", icon="!",
                buttons=(("Enviar aqui", True), ("Sessão nova", False)))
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
        if word == "/effort":
            v = msg.split()[1].lower() if len(msg.split()) > 1 else None
            if v and v not in EFFORTS:
                return self._say(ch, "erro", f"Esforço inválido: {v}. Use {', '.join(EFFORTS)} (ou só /effort para o padrão).")
            ch["effort"] = v
            return self._say(ch, "dica", f"Esforço das próximas mensagens: {v or 'padrão do Claude Code'}.")
        if word == "/usage":
            self._toggle_panel(True)
            self.ptabs.select("Uso")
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
        threading.Thread(target=self._dispatch_then_next, args=(ch, c, msg, self.mode, imgs),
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
        if ch.get("prefix"):
            msg, ch["prefix"] = ch["prefix"] + msg, None
        mode = ["--permission-mode", edits] if edits != "manual" else []
        cmd += mode
        extra = (["--model", ch["model"]] if ch.get("model") else []) + (["--effort", ch["effort"]] if ch.get("effort") else [])
        cmd += extra
        if ch.get("allow"):
            cmd += ["--allowedTools", ",".join(sorted(ch["allow"]))]
        t0 = time.time()
        den = self._run(ch, cmd, c["cwd"], msg, imgs)
        if den and ch["sid"] and self._ask("Permissão", f"O agente tentou usar {', '.join(den)} e foi bloqueado.\n\n"
                                                         "Liberar nesta conversa e continuar de onde parou?"):
            ch.setdefault("allow", set()).update(den)
            ch["busy"] = True
            self._say(ch, "ok", f"Liberado: {', '.join(den)}. Continuando…")
            # no automático o classificador ignora --allowedTools e bloqueia de novo: a continuação liberada roda em acceptEdits
            mode2 = ["--permission-mode", "acceptEdits"] if edits == "auto" else mode
            cmd = [CLAUDE, "-p", "--output-format", "stream-json", "--verbose", "--resume", ch["sid"],
                   "--allowedTools", ",".join(sorted(ch["allow"]))] + mode2 + extra
            self._run(ch, cmd, c["cwd"], f"Liberei {', '.join(den)}. Continue a tarefa de onde parou.")
        ch["seen"] = utc_now()  # o que o monitor mandou já está no log: não repetir como "fora do monitor"
        if c.get("proj") and ch["sid"] and self.chats.get(c["key"]) is ch:
            # o projeto é pai das sessões: a conversa passa para a sessão criada e o projeto fica livre para outra
            self.chats[f"s:{ch['sid']}"] = ch
            self.chats[c["key"]] = dict(log=[], busy=False, sid=None)
            self._say(ch, "ok", f"✔ Sessão {ch['sid'][:8]} criada: a conversa continua nela.")
            self._goto = ch["sid"]
            self.root.after(0, self._kick)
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
                if d.get("subtype") == "init" and d.get("slash_commands") and d["slash_commands"] != prefs().get("cli_cmds"):
                    prefs(cli_cmds=d["slash_commands"])  # comandos da versão instalada: o / mostra os novos sozinho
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
            self._last_slow, self._fresh = 0, True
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
                fresh, self._fresh = getattr(self, "_fresh", False), False
                self.slow = dict(hr=headroom(fresh), rtk=rtk(), pl=plugins(), open=open_sessions())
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
        try:  # a % vem da Anthropic via Headroom; ⟳/Ctrl+R pede leitura nova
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
        # aba que você deixou neste nó; nó novo segue a última aba usada (lido antes do show(), que dispara on_tab)
        want = self._tab_of.get(n["id"]) or self.ctabs.cur
        self.ctabs.show(["Resumo"] if tool else ["Resumo", "Atividade"] + (["Conversa"] if self.cur else []))
        if not same:
            self.ctabs.select(want if want in self.ctabs.visible else "Conversa" if self.cur else "Resumo", force=True)
        tops = {t: t.yview()[0] if same else 0 for t in (self.txt, self.hist)}
        for t in tops:
            t.config(state="normal")
            t.delete("1.0", "end")
            for c in t.winfo_children():  # badges embutidos não somem com o delete
                c.destroy()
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
        if not self._confirm("Arquivar", q + "\n\nSai da rede com os agentes e ferramentas. "
                                         "Nada é apagado; dá para restaurar no ⚙ → Arquivo.", key="arquivar"):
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
            import tkinter as tk
            w(("FERRAMENTAS USADAS\n", "h"))
            for name, c, _, _ in n["tools"]:  # pílula arredondada: nome na cor da ferramenta + contagem
                col, cnt = tool_color(name), f"{c}"
                wn, wc = self._kfont.measure(name), self._kfont.measure(cnt)
                cv = tk.Canvas(self.hist, width=wn + wc + 32, height=24, bg=PANEL, highlightthickness=0)
                rounded(cv, 1, 2, wn + wc + 31, 22, 10, fill=mix(PANEL, col, .14), outline=mix(PANEL, col, .4))
                cv.create_oval(9, 9, 15, 15, fill=col, outline="")
                cv.create_text(19, 12, text=name, anchor="w", fill=col, font=(F_UI, 8, "bold"))
                cv.create_text(wn + 25, 12, text=cnt, anchor="w", fill=MUTED, font=(F_UI, 8, "bold"))
                self.hist.window_create("end", window=cv, padx=2, pady=2)
            w(("\n", ""))
        if n["hist"]:
            w(("O QUE FEZ POR ÚLTIMO\n", "h"))
            wide = max(len(h[1]) for h in n["hist"])
            for ts, name, tg in n["hist"]:
                tag = "k" + name
                self.hist.tag_configure(tag, foreground=tool_color(name), font=(F_MONO, 8, "bold"),
                                        background=mix(PANEL, tool_color(name), .14))
                tg = " ".join((tg or "").split())
                head, tail = "", tg
                if name in ("Read", "Edit", "Write", "NotebookEdit") and ("\\" in tg or "/" in tg):
                    cut = max(tg.rfind("\\"), tg.rfind("/")) + 1  # arquivo em destaque, pasta apagada
                    head, tail = tg[cut:], "  " + tg[:cut]
                # shortcut: corta em 70 caracteres fixos, medir a largura do Text se o cartão ficar bem mais largo
                tail = tail if len(head + tail) <= 70 else tail[:max(0, 69 - len(head))] + "…"
                w((hhmm(ts) + "  ", ("hts", "hrow")),(f" {name:<{wide}} ", tag), ("  ", ""),
                  (head, "hfile"), (tail, "hcmd"), ("\n", "hrow"))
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
            for ts, _, tg in hist:  # hora em cima, comando num bloco de código com recuo: lê como um console
                w((hhmm(ts) + "\n", "cmdt"), (" " + " ".join((tg or "—").split()) + " \n", "cmd"))
