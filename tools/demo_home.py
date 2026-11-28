"""Monta uma pasta pessoal falsa com projetos e sessões do Claude Code inventadas (bateria de testes e prints do README).

Uso: python tools/demo_home.py <pasta>   -> imprime o JSON com os ids das sessões
Nada aqui toca a sua pasta pessoal real; a pasta indicada é apagada e recriada."""
import json, os, re, shutil, sys, time, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

H = Path(sys.argv[1])
if H.exists() and any(H.iterdir()):
    if not (H / ".agenthub-demo").exists():  # só apaga pasta que este script criou
        sys.exit(f"{H} já tem arquivos e não foi criada por este script; escolha uma pasta nova")
    shutil.rmtree(H)
H.mkdir(parents=True, exist_ok=True)
(H / ".agenthub-demo").write_text("pasta de demonstração do AgentHub; pode apagar\n")
PJ = H / "Projects"
now = datetime.now(timezone.utc)


def ts(min_ago):
    return (now - timedelta(minutes=min_ago)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def proj(name, files, branch="main"):
    d = PJ / name
    (d / ".git").mkdir(parents=True, exist_ok=True)
    (d / ".git/HEAD").write_text(f"ref: refs/heads/{branch}\n")
    for f in files:
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text("{}\n")
    return d


def agent_md(folder, name, desc, model="sonnet", tools="Read, Grep, Glob"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.md").write_text(f"---\nname: {name}\ndescription: {desc}\nmodel: {model}\ntools: {tools}\n---\nInstruções.\n",
                                       encoding="utf-8")


class Sess:
    def __init__(self, cwd, sid=None):
        self.cwd, self.sid = str(cwd), sid or str(uuid.uuid4())
        self.lines = []
        enc = re.sub("[^A-Za-z0-9]", "-", self.cwd)
        self.dir = H / ".claude/projects" / enc
        self.dir.mkdir(parents=True, exist_ok=True)

    def _base(self, typ, m):
        return dict(type=typ, uuid=str(uuid.uuid4()), timestamp=ts(m), cwd=self.cwd, sessionId=self.sid)

    def user(self, m, text):
        self.lines.append(dict(self._base("user", m), message=dict(role="user", content=text)))

    def bot(self, m, text="", tools=(), inp=3, cw=1800, cr=42000, out=900, model="claude-opus-5-5"):
        content = ([dict(type="text", text=text)] if text else []) + [
            dict(type="tool_use", id=tid, name=nm, input=ip) for tid, nm, ip in tools]
        self.lines.append(dict(self._base("assistant", m), message=dict(
            id="msg_" + uuid.uuid4().hex[:20], model=model, role="assistant", content=content,
            usage=dict(input_tokens=inp, cache_creation_input_tokens=cw, cache_read_input_tokens=cr, output_tokens=out,
                       cache_creation=dict(ephemeral_1h_input_tokens=cw)))))
        if tools:
            self.lines.append(dict(self._base("user", m), message=dict(role="user", content=[
                dict(type="tool_result", tool_use_id=tid, content="ok") for tid, _, _ in tools])))

    def save(self, idle_min):
        f = self.dir / f"{self.sid}.jsonl"
        f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in self.lines) + "\n", encoding="utf-8")
        t = time.time() - idle_min * 60
        os.utime(f, (t, t))
        return f

    def sub(self, tool_id, kind, desc, steps, finished, idle_min):
        aid = uuid.uuid4().hex[:16]
        d = self.dir / self.sid / "subagents"
        d.mkdir(parents=True, exist_ok=True)
        s = Sess(self.cwd, self.sid)
        s.user(steps[0][0] + 1, desc)
        for m, txt, tools, cr in steps:
            s.bot(m, txt, tools, cr=cr, cw=900, out=600, model="claude-sonnet-5-5")
        f = d / f"agent-{aid}.jsonl"
        f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in s.lines) + "\n", encoding="utf-8")
        f.with_suffix(".meta.json").write_text(json.dumps(dict(agentType=kind, description=desc, toolUseId=tool_id,
                                                               finished=finished)), encoding="utf-8")
        t = time.time() - idle_min * 60
        os.utime(f, (t, t))


def tu(name, **inp):
    return ("toolu_" + uuid.uuid4().hex[:18], name, inp)


loja = proj("loja-online", ["package.json", "CLAUDE.md", "src/carrinho.ts"])
api = proj("api-pagamentos", ["go.mod", "docker-compose.yml"], "feat/pix")
site = proj("site-pessoal", ["package.json"])
proj("app-financas", ["pyproject.toml"])
proj("blog-receitas", ["package.json"])
agent_md(loja / ".claude/agents", "testador", "Escreve e roda testes do carrinho e do checkout.")
agent_md(H / ".claude/agents", "revisor", "Revisa diffs procurando bugs e falhas de segurança.", "opus")
agent_md(H / ".claude/agents", "documentador", "Mantém README e docs alinhados com o código.", "haiku")
agent_md(H / ".claude/agents", "investigador", "Mapeia onde fica cada coisa no código, só leitura.", "haiku")

# 1) loja-online: trabalhando agora, com subagentes
s = Sess(loja)
s.user(42, "O cupom de desconto está sendo aplicado duas vezes no carrinho. Encontra a causa e corrige.")
s.bot(41, "Vou procurar onde o cupom é aplicado.",
      [tu("Grep", pattern="aplicarCupom", path="src"), tu("Read", file_path=str(loja / "src/carrinho.ts"))], cr=38000)
ag = tu("Agent", subagent_type="investigador", description="Mapear chamadas de aplicarCupom")
s.bot(39, "", [ag], cr=52000)
s.bot(30, "A causa: `aplicarCupom` roda no `onChange` e de novo no `submit`.",
      [tu("Edit", file_path=str(loja / "src/carrinho.ts"))], cr=61000)
te = tu("Agent", subagent_type="testador", description="Testes do cupom no carrinho")
s.bot(12, "", [te], cr=70000)
s.bot(1, "Rodando a suíte do checkout.", [tu("Bash", command="npm test -- checkout"), tu("TodoWrite", todos=[])],
      cr=88000, out=1500)
s.sub(ag[0], "investigador", "Mapear chamadas de aplicarCupom",
      [(38, "", [tu("Grep", pattern="aplicarCupom"), tu("Glob", pattern="src/**/*.ts")], 12000),
       (35, "Duas chamadas: CarrinhoForm.tsx:88 e checkout.ts:41.", [], 15000)], True, 34)
s.sub(te[0], "testador", "Testes do cupom no carrinho",
      [(11, "", [tu("Write", file_path=str(loja / "src/carrinho.test.ts"))], 14000),
       (0.3, "", [tu("Bash", command="npm test -- carrinho")], 19000)], False, 0)
s.save(0)
SID_LOJA = s.sid

# 2) api-pagamentos: aberta, esperando o usuário, contexto grande
s = Sess(api)
s.user(95, "Adiciona o pagamento por Pix na API, com webhook de confirmação.")
s.bot(94, "Vou ler a estrutura dos handlers primeiro.",
      [tu("Read", file_path=str(api / "internal/handlers/pagamento.go")), tu("Glob", pattern="internal/**/*.go")], cr=45000)
s.bot(80, "", [tu("Write", file_path=str(api / "internal/pix/webhook.go")),
               tu("Edit", file_path=str(api / "cmd/api/main.go"))], cr=90000)
rv = tu("Agent", subagent_type="revisor", description="Revisar o webhook do Pix")
s.bot(60, "", [rv], cr=120000)
s.user(25, "Ficou bom. E se o webhook chegar duplicado?")
s.bot(24, "Boa pergunta. Hoje ele confirmaria o pagamento duas vezes. Proponho:\n\n"
          "- guardar o `txid` de cada evento já processado\n"
          "- responder **200** sem reprocessar quando o `txid` já existe\n\n"
          "Quer que eu implemente com uma tabela `pix_eventos` e um índice único?",
      [tu("Read", file_path=str(api / "internal/pix/webhook.go"))], cr=164000, out=700)
s.sub(rv[0], "revisor", "Revisar o webhook do Pix",
      [(59, "", [tu("Read", file_path=str(api / "internal/pix/webhook.go"))], 22000),
       (55, "Falta validar a assinatura do webhook.", [], 26000)], True, 55)
s.save(24)
SID_API = s.sid

# 3) site-pessoal: aberta, esperando
s = Sess(site)
s.user(130, "Cria uma página de contato com formulário e validação.")
s.bot(129, "", [tu("Write", file_path=str(site / "src/pages/contato.tsx")),
                tu("WebFetch", url="https://developer.mozilla.org/docs/Web/HTML/Constraint_validation")], cr=30000)
s.user(110, "Agora deixa o formulário acessível para leitor de tela.")
s.bot(108, "Pronto: cada campo ganhou `label`, as mensagens de erro usam `aria-live` e o foco vai para o primeiro erro.",
      [tu("Edit", file_path=str(site / "src/pages/contato.tsx"))], cr=36000)
s.save(105)
SID_SITE = s.sid

# 4) loja-online: segunda sessão, mais antiga
s = Sess(loja)
s.user(300, "Explica como o frete é calculado hoje.")
s.bot(298, "O frete vem de `calcularFrete` em `src/frete.ts`, por faixa de CEP.",
      [tu("Read", file_path=str(loja / "src/frete.ts"))], cr=20000)
dc = tu("Agent", subagent_type="documentador", description="Documentar o cálculo de frete")
s.bot(290, "", [dc], cr=26000)
s.sub(dc[0], "documentador", "Documentar o cálculo de frete",
      [(289, "", [tu("Edit", file_path=str(loja / "README.md"))], 8000)], True, 288)
s.save(285)

# 5) sessões fora de qualquer workspace: só podem aparecer em Avulsas
s = Sess(H / "Downloads")
s.user(50, "Converte este CSV de gastos para uma tabela em markdown.")
s.bot(49, "Pronto, a tabela tem 12 linhas e o total no fim.", cr=9000)
s.save(48)
SID_SOLTA = s.sid
s = Sess(H / ".claude/avulsas")
s.user(70, "Qual a diferença entre rebase e merge?")
s.bot(69, "Merge junta os históricos com um commit novo; rebase reaplica os seus commits por cima.", cr=7000)
s.save(68)
SID_AVULSA = s.sid

(H / ".agenthub").mkdir(parents=True, exist_ok=True)
(H / ".claude/avulsas").mkdir(parents=True, exist_ok=True)
(H / ".agenthub/prefs.json").write_text(json.dumps(dict(
    ws="Pessoal", physics=True,
    workspaces={"Pessoal": dict(roots=[str(PJ)], hidden=["blog-receitas"]),
                "Avulsas": dict(roots=[str(H / ".claude/avulsas")], hidden=[])})), encoding="utf-8")
print(json.dumps(dict(loja=SID_LOJA, api=SID_API, site=SID_SITE, solta=SID_SOLTA, avulsa=SID_AVULSA)))
