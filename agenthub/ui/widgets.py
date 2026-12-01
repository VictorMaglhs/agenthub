"""Widgets Tkinter arredondados, abas, roda do mouse e markdown básico no Text."""
import re

from ..i18n import tr
from ..theme import BG, C_HUB, F_UI, LINE, MUTED, PANEL, TEXT, mix


def wheel_up(e):
    """Roda para cima: delta > 0 (Windows/macOS) ou Button-4 (Linux)."""
    return getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0


def bind_wheel(w, f, all_=False):
    for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        (w.bind_all(ev, f, add="+") if all_ else w.bind(ev, f))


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
        text = tr(text)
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
        if text is not None and tr(text) != self.text:
            self.text = tr(text)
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


def install_i18n():
    """Traduz na hora de desenhar: opção text= de qualquer widget e item de Canvas (_options devolve uma tupla
    plana ('-text', valor, ...)) e Text.insert."""
    import tkinter as tk
    _opt, _ins = tk.Misc._options, tk.Text.insert

    def options(self, cnf, kw=None):
        o = list(_opt(self, cnf, kw))
        for i in range(len(o) - 1):
            if o[i] == "-text":
                o[i + 1] = tr(o[i + 1])
        return tuple(o)

    def insert(self, index, chars, *tags):
        return _ins(self, index, tr(chars), *tags)
    tk.Misc._options, tk.Text.insert = options, insert
