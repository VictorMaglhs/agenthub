"""Bateria da interface sobre uma pasta pessoal falsa: estados, alertas, workspaces, atalhos, layout, tokens e prints.

Rode pelo tools/bateria.py (ele cria a pasta falsa e aponta USERPROFILE/HOME para ela).
Direto: USERPROFILE=<pasta> HOME=<pasta> python tools/demo_gui.py <sids.json> <pasta dos prints>"""
import time
import datetime as dt
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sids, out = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
if not (Path.home() / ".agenthub-demo").exists():
    sys.exit("recusado: a pasta pessoal precisa ser a de demonstração (tools/demo_home.py), nunca a real")

from PIL import ImageGrab  # noqa: E402

from agenthub import collectors, store  # noqa: E402
from agenthub.theme import CTX_ALERT, heavy  # noqa: E402
from agenthub.ui import app as appmod  # noqa: E402

# --- sem rede e sem tokens: tudo que sairia da máquina é simulado ou registrado ---
spawned = []
_Popen = appmod.subprocess.Popen


def spy(cmd, *a, **k):
    spawned.append(list(map(str, cmd)))
    return _Popen(cmd, *a, **k)


appmod.subprocess.Popen = spy
appmod.open_sessions = lambda: {sids["api"]: {}, sids["site"]: {}}  # duas "abertas, esperando você"
now = dt.datetime.now(dt.timezone.utc)
appmod.headroom = lambda fresh=False: dict(up=True, req=0, saved=0, usd=0, pct=0, polled=now.isoformat(),
                               five=dict(utilization_pct=38, resets_at=(now + dt.timedelta(hours=2.6)).isoformat()),
                               week=dict(utilization_pct=64, resets_at=(now + dt.timedelta(hours=80)).isoformat()))
appmod.rtk = lambda: None
jsonl = list((Path.home() / ".claude/projects").rglob("*.jsonl"))
lines_before = {f: f.read_bytes().count(b"\n") for f in jsonl}

from agenthub import i18n  # noqa: E402
from agenthub.ui.widgets import install_i18n  # noqa: E402
i18n.load(i18n.pick(os.environ.get("AGENTHUB_LANG", "pt")))  # AGENTHUB_LANG=en gera os prints em inglês
install_i18n()
a = appmod.App()
r = a.root
r.geometry("1400x860+40+40")
r.attributes("-topmost", True)
a.net.cv.winfo_pointerx = lambda: -10_000  # atalhos agem no nó selecionado, não no que estiver sob o mouse real
alive = [f for f in jsonl if sids["loja"] in str(f) and
         (f.stem == sids["loja"] or not json.loads(f.with_suffix(".meta.json").read_text()).get("finished"))]
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))


def keep_alive():
    for f in alive:
        os.utime(f)
    r.after(10_000, keep_alive)


def shot(name):
    r.update()
    x, y = r.winfo_rootx(), r.winfo_rooty()
    ImageGrab.grab((x, y, x + r.winfo_width(), y + r.winfo_height()), all_screens=True).save(out / name)


def key(k, state=0):
    return a._key(SimpleNamespace(widget=a.net.cv, state=state, keysym=k))


def node_event(i):
    x, y = a.net._s(a.net.pos[i])
    cv = a.net.cv
    return SimpleNamespace(x=int(x), y=int(y), x_root=cv.winfo_rootx() + int(x), y_root=cv.winfo_rooty() + int(y), widget=cv)


def inside(w):
    r.update()
    return (w.winfo_x() >= 0 and w.winfo_y() >= 0 and w.winfo_x() + w.winfo_width() <= r.winfo_width()
            and w.winfo_y() + w.winfo_height() <= r.winfo_height())


def t_rede():
    n = a.net.nodes
    st = {k: v["st"] for k, v in n.items()}
    check("estado: sessão gravando agora = trabalhando", st.get(sids["loja"]) == "active", st.get(sids["loja"]))
    check("estado: aberta e parada = esperando você", st.get(sids["api"]) == "wait" and st.get(sids["site"]) == "wait",
          (st.get(sids["api"]), st.get(sids["site"]), sorted(a.slow.get("open", {}))))
    fechadas = [k for k, v in n.items() if v["st"] == "closed"]
    check("estado: sem janela aberta = fechada", len(fechadas) == 1, fechadas)
    check("subagentes ligados a quem delegou", all(v.get("parent") for v in n.values() if v.get("sub") and not k_proj(v)))
    api = n.get(sids["api"], {})
    check(f"alerta de contexto > {CTX_ALERT // 1000}k (nó vermelho)", heavy(api), api.get("ctx"))
    check("dica de /compact no contexto grande", any("compact" in t for t in collectors.tips(api)))
    check("workspace: projeto desmarcado não aparece", "#proj#blog-receitas" not in n)
    check("workspace: sessão fora das raízes não aparece", sids["solta"] not in n and sids["avulsa"] not in n)
    shot("rede.png")


def k_proj(v):
    return v["id"].startswith("#")


def t_chat():
    a.net.sel = sids["api"]
    a.show_details()
    a.ctabs.select("Conversa")


def t_chat_check():
    check("cartão abre ao clicar na sessão", a.card.winfo_manager() == "place" and a._card_id == sids["api"])
    check("layout: cartão inteiro dentro da janela", inside(a.card))
    log = a.chats.get(a.cur["key"], {}).get("log", [])
    check("chat traz o histórico do .jsonl", any("webhook" in str(x) for x in log), len(log))
    shot("chat.png")
    a.inp.insert("1.0", "/eff")
    a._slash_update()


def t_slash_check():
    it = a._slash_items
    check("popup do /: ajuste Esforço em cima e /effort nos comandos",
          a.slash.winfo_manager() == "place" and it[:1] == [("set", "effort")] and ("cmd", "/effort") in it, it[:4])
    check("layout: popup do / inteiro dentro da janela", inside(a.slash))
    shot("slash.png")
    a._slash_adjust(1)
    ch = a.chats[a.cur["key"]]
    check("popup do /: → muda o esforço na hora", ch.get("effort") == "low", ch.get("effort"))
    a._slash_pick()
    check("popup do /: Enter no ajuste fecha e limpa", a.slash.winfo_manager() != "place" and not a.inp.get("1.0", "end").strip())
    ch["effort"] = None


def t_painel():
    a.net.sel = None
    a.show_details()
    a._toggle_panel(True)
    a.ptabs.select("Uso")


def t_painel_check():
    check("painel ⚙ abre na aba Uso", a.panel.winfo_manager() == "place")
    check("layout: painel inteiro dentro da janela", inside(a.panel))
    shot("painel-uso.png")
    a.ptabs.select("Ações")
    r.update()
    shot("painel-acoes.png")
    a._toggle_panel(False)
    a._menu(node_event(sids["api"]))


def t_menu_check():
    check("menu do botão direito abre", a._pop is not None and a._pop.winfo_exists())
    a._pop.deiconify()
    a._pop.lift()
    a._pop.update()
    a._pop.attributes("-topmost", True)
    a._pop.focus_force()  # sem foco o menu se fecha (FocusOut) antes do print
    for _ in range(10):  # deixa o Windows pintar o menu antes do print
        r.update()
        time.sleep(0.05)
    shot("menu.png")
    a._pop.destroy()
    a._pop = None


def t_atalhos():
    i = sids["loja"]
    a.net.sel = i
    a.show_details()
    key("t")
    check("atalho T mostra as ferramentas", i in a.net.expanded)
    key("t")
    check("atalho T de novo esconde", i not in a.net.expanded)
    key("f")
    check("atalho F fixa o nó", i in a.net.pinned)
    key("F")
    check("atalho Shift+F solta todos", not a.net.pinned)
    fis = a.net.physics
    key("p")
    check("atalho P liga/desliga a física", a.net.physics != fis)
    key("p")
    key("c")
    check("atalho C centraliza (sem erro)", True)
    a._esc()
    check("Esc fecha o cartão", a.card.winfo_manager() != "place")
    ws = list(store.workspaces())
    key(str(ws.index(store.AVUL) + 1), state=4)
    check("Ctrl+número troca para a workspace Avulsas", store.cur_ws() == store.AVUL)


def t_avulsas_check():
    n = a.net.nodes
    check("Avulsas mostra a sessão fora das raízes e a avulsa", sids["solta"] in n and sids["avulsa"] in n,
          sorted(k[:8] for k in n if not k.startswith("#")))
    check("Avulsas não mostra sessões de projetos", sids["loja"] not in n and sids["api"] not in n)
    key(str(list(store.workspaces()).index("Pessoal") + 1), state=4)


def t_aba():
    for i, tab in ((sids["api"], "Atividade"), (sids["loja"], None), (sids["api"], None)):
        a.net.sel = i
        a.show_details()
        if tab:
            a.ctabs.select(tab)
    check("voltar a uma sessão reabre a aba que estava", a.ctabs.cur == "Atividade", a.ctabs.cur)
    p = next(k for k in a.net.nodes if k.startswith("#proj#"))
    for i, tab in ((p, "Conversa"), (sids["api"], None), (None, None), (p, None)):  # None = clique no vazio
        a.net.sel = i
        a.show_details()
        if tab:
            a.ctabs.select(tab)
    check("voltar a um projeto reabre a aba Conversa", a.ctabs.cur == "Conversa", a.ctabs.cur)
    q = [k for k in a.net.nodes if k.startswith("#proj#") and k != p and k not in a._tab_of][0]
    a.net.sel = q
    a.show_details()
    check("projeto nunca aberto segue a última aba (Conversa)", a.ctabs.cur == "Conversa", a.ctabs.cur)
    a._esc()


def t_alerta():
    def answer():
        w = [x for x in r.winfo_children() if x.winfo_class() == "Toplevel"][-1]
        shot("alerta.png")
        next(c for c in w.winfo_children() if c.winfo_class() == "Checkbutton").invoke()
        a._dlg_pick(True)  # sem tecla simulada: ela segue o foco do Windows e travava com você usando o PC
        r.after(1500, lambda: w.winfo_exists() and w.destroy())  # se mesmo assim não fechar, falha em vez de travar
    r.after(1200, answer)
    v = a._confirm("Arquivar", "Arquivar teste?\n\nTexto de apoio.", key="teste")
    check("alerta: Sim com 'não perguntar de novo' grava a resposta",
          v is True and store.prefs().get("confirm", {}).get("teste") is True, store.prefs().get("confirm"))
    check("alerta: com resposta gravada não pergunta", a._confirm("x", "y", key="teste") is True)
    store.prefs(confirm={})


def t_fim():
    novas = {f.name: f.read_bytes().count(b"\n") - c for f, c in lines_before.items() if f.read_bytes().count(b"\n") != c}
    check("tokens: nenhuma linha nova nos .jsonl (olhar não gastou nada)", not novas, novas)
    check("tokens: nenhum `claude -p` disparado", not [c for c in spawned if "-p" in c], spawned)
    r.destroy()


steps = [(9000, t_rede), (300, t_chat), (2500, t_chat_check), (800, t_slash_check), (300, t_painel), (2000, t_painel_check),
         (1200, t_menu_check), (500, t_atalhos), (4000, t_avulsas_check), (1500, t_aba), (500, t_alerta),
         (3000, t_fim)]


def run(k=0):
    if k < len(steps):
        wait, fn = steps[k]

        def go():
            try:
                fn()
            except Exception as e:  # um passo quebrado vira falha, não trava a janela
                check(f"passo {fn.__name__} sem exceção", False, repr(e))
            run(k + 1)
        r.after(wait, go)


keep_alive()
run()
r.mainloop()
for name, ok, detail in results:
    print(("ok    " if ok else "FALHA ") + name + ("" if ok or detail == "" else f"  -> {detail}"))
print(f"prints em {out}")
sys.exit(0 if results and all(ok for _, ok, _ in results) else 1)
