"""Ponto de entrada: janela, autoteste (--selftest) ou abertura solta para o comando /agenthub (--launch)."""
import subprocess
import sys
import time
from pathlib import Path

from . import i18n
from .collectors import total
from .config import WIN
from .theme import fmt
from .transcripts import Transcripts, tool_label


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


def launch():
    """Abre a janela num processo solto, sem console, e devolve o terminal na hora."""
    exe = Path(sys.executable)
    gui = exe.with_name("pythonw.exe") if WIN else exe
    flags = 0x00000008 | 0x00000200 if WIN else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(gui if gui.exists() else exe), str(Path(__file__).resolve().parent.parent / "agenthub.pyw")],
                     creationflags=flags, start_new_session=not WIN,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("AgentHub aberto numa janela separada.")


def main():
    a = sys.argv
    if "--lang" in a and a.index("--lang") + 1 < len(a):  # --lang en: usa e guarda como escolha
        i18n.save(i18n.pick(a[a.index("--lang") + 1]))
    i18n.load(i18n.pick())
    if "--selftest" in sys.argv:
        selftest()
    elif "--launch" in sys.argv:
        launch()
    else:
        from .ui.app import App
        from .ui.widgets import install_i18n
        install_i18n()
        App().root.mainloop()


if __name__ == "__main__":
    main()
