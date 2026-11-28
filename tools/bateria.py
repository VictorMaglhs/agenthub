"""Bateria completa do AgentHub. Uso: python tools/bateria.py [--sem-janela] [--home C:\\demo\\voce] [--prints PASTA]

1. testes unitários (python -m unittest)
2. pyflakes (se instalado)
3. autoteste lendo as SUAS sessões reais (só leitura, não gasta tokens)
4. validação do plugin (claude plugin validate .)
5. janela de verdade sobre uma pasta pessoal falsa (tools/demo_gui.py): estados, alertas, workspaces,
   atalhos, layout, gasto zero de tokens e os 4 prints do README

--home: pasta da demonstração. Para prints que vão para o README use um caminho neutro (ex.: C:\\demo\\voce),
        porque o caminho aparece no cartão da sessão. Sem --home usa uma pasta temporária e apaga no fim.
--prints: onde salvar os prints (padrão: pasta temporária). Para atualizar o README: --prints docs/screenshots"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("--sem-janela", action="store_true", help="pula o passo 5 (CI, servidor sem tela)")
ap.add_argument("--home")
ap.add_argument("--prints")
args = ap.parse_args()
env = dict(os.environ, PYTHONIOENCODING="utf-8")
res = []


def step(name, cmd, env_=env, ok_codes=(0,)):
    print(f"\n=== {name} ===", flush=True)
    try:  # passo travado (ex.: janela esperando clique) vira falha em vez de prender a bateria
        p = subprocess.run(cmd, cwd=ROOT, env=env_, timeout=180)
        res.append((name, p.returncode in ok_codes))
    except subprocess.TimeoutExpired:
        print("travou: passou de 180 s e foi encerrado", flush=True)
        res.append((name + " (travou)", False))


step("testes unitários", [sys.executable, "-m", "unittest", "-v"])
if subprocess.run([sys.executable, "-c", "import pyflakes"], capture_output=True).returncode == 0:
    step("pyflakes", [sys.executable, "-m", "pyflakes", "agenthub", "tools", "tests"])
else:
    print("\n(pyflakes não instalado: pip install pyflakes)")
step("autoteste com as sessões reais", [sys.executable, "agenthub.pyw", "--selftest"])
claude = shutil.which("claude")
if claude:
    step("plugin validate", [claude, "plugin", "validate", "."])
else:
    print("\n(claude não está no PATH: pulei a validação do plugin)")

if not args.sem_janela:
    home = Path(args.home) if args.home else Path(tempfile.mkdtemp(prefix="agenthub-demo-"))
    prints = Path(args.prints).resolve() if args.prints else Path(tempfile.mkdtemp(prefix="agenthub-prints-"))
    sids = Path(tempfile.gettempdir()) / "agenthub-demo-sids.json"
    g = subprocess.run([sys.executable, str(ROOT / "tools/demo_home.py"), str(home)], env=env,
                       capture_output=True, text=True, encoding="utf-8")
    if g.returncode:
        print(g.stdout, g.stderr)
        res.append(("pasta de demonstração", False))
    else:
        sids.write_text(g.stdout, encoding="utf-8")
        demo_env = dict(env, USERPROFILE=str(home), HOME=str(home))
        step("janela sobre dados de demonstração", [sys.executable, str(ROOT / "tools/demo_gui.py"), str(sids), str(prints)],
             demo_env)
    if not args.home:
        shutil.rmtree(home, ignore_errors=True)

print("\n=== resumo ===")
for name, ok in res:
    print(("ok    " if ok else "FALHA ") + name)
sys.exit(0 if all(ok for _, ok in res) else 1)
