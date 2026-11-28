# AgentHub

Monitor desktop (Python + Tkinter, sem dependência obrigatória) que desenha ao vivo as sessões, subagentes e
ferramentas do Claude Code como uma rede, com consumo de tokens e chat por sessão. Distribuído como plugin do
Claude Code (`/agenthub`). Interface, comentários e commits em português.

**Regra de ouro: olhar não gasta token.** O app só lê arquivos locais (`~/.claude/projects/**/*.jsonl`). Token só
é gasto quando o usuário envia mensagem pelo chat (`claude -p` em `App._dispatch`/`App._run`, `agenthub/ui/app.py`).
Toda mudança tem que manter isso; a bateria confere.

## Estrutura (camadas: config → theme/store → transcripts/collectors → ui)

| Arquivo | Papel |
|---|---|
| `agenthub/config.py` | plataforma, caminhos (`PROJECTS`, `CLAUDE`, `APP_DIR=~/.agenthub`), tempos (`SCAN_S=2`, `SLOW_S=15`, `ACTIVE_S=45`), `MAX_SESSIONS=5`, `KEEP_DAYS=3` |
| `agenthub/theme.py` | cores, fontes, `STATE` (rótulos dos estados), `CTX_ALERT=150_000`, `heavy()`, `fmt()` |
| `agenthub/store.py` | prefs e workspaces em `~/.agenthub`, `ROOTS`, `is_project`, `proj_of`, `in_ws`, `project_dirs`, nomes, ramificações, arquivo |
| `agenthub/transcripts.py` | `Transcripts.scan()` lê os .jsonl de forma incremental; `graph()` monta os nós; `agent_defs` |
| `agenthub/collectors.py` | Headroom (`127.0.0.1:8787/stats`), `rtk gain`, `claude agents --json` (sessões abertas, não gasta token), `tips()` |
| `agenthub/ui/widgets.py` | botões arredondados, abas (`Tabs`), markdown no Text |
| `agenthub/ui/net.py` | `Net`: grafo de força no Canvas (layout radial em volta do nó "projetos") |
| `agenthub/ui/app.py` | `App`: janela, cartão da sessão (abas Conversa/Resumo/Atividade), painel ⚙, chat, atalhos (`_key`), menu (`_menu`) |
| `agenthub/__main__.py` | entrada: janela, `--selftest`, `--launch` (processo solto usado pelo `/agenthub`) |
| `.claude-plugin/`, `commands/agenthub.md` | manifesto do plugin, marketplace e o comando `/agenthub` |
| `tools/` | `bateria.py`, `demo_home.py` (pasta pessoal falsa), `demo_gui.py` (testa a janela) |

Nada fora de `ui/` importa Tkinter. Atalho com limite conhecido leva comentário `shortcut: <limite>, <quando trocar>`.

## Rodar

```bash
python agenthub.pyw                 # janela (Windows sem console: pythonw agenthub.pyw)
python agenthub.pyw --selftest      # lê as sessões reais sem abrir janela
python tools/bateria.py             # TUDO (~1 min); abre uma janela por ~25 s, não mexa no mouse
python tools/bateria.py --sem-janela
```

A bateria roda: unittest → pyflakes → selftest real → `claude plugin validate .` → `tools/demo_gui.py`.
O validate mostra o aviso `ICON_MISSING` (falta `.claude-plugin/icon.png`, PNG quadrado ≥ 512 px): esperado, não reprova.
O `demo_gui.py` aponta `USERPROFILE`/`HOME` para uma pasta falsa criada por `tools/demo_home.py`
(5 projetos, sessões trabalhando/esperando/fechada, subagentes, uma sessão com contexto de 165k, sessões fora das
workspaces) e confere:

- estados: trabalhando (gravou há < 45 s), esperando você (aberta), fechada (sem janela), subagente ligado a quem delegou;
- avisos: nó vermelho acima de `CTX_ALERT` e dica de `/compact` (`tips`);
- workspaces: projeto desmarcado some com as sessões; sessão fora das raízes só em Avulsas; Ctrl+número troca;
- atalhos T, F, Shift+F, P, C, Esc; cartão, painel ⚙ e menu abrem;
- layout: cartão e painel inteiros dentro da janela; gera `rede.png`, `chat.png`, `painel-uso.png`, `menu.png`;
- tokens: nenhuma linha nova nos .jsonl e nenhum `claude -p` disparado.

Se mudar a interface, rode a bateria e **olhe os prints** (o caminho sai no fim) — layout quebrado não vira falha.
Ao criar recurso novo, acrescente o teste no `demo_gui.py` (passos em `steps`, verificação com `check`).

## O que a bateria não cobre (testar à mão)

Esses gastam token ou abrem diálogo. Faça na workspace **Avulsas**, com `/model haiku` e mensagem curta:

- **Criar sessão:** botão 💬 (chat avulso) → mensagem → nasce uma sessão em `~/.claude/avulsas` e aparece na rede.
- **Continuar sessão:** clique numa sessão → aba Conversa → Ctrl+Enter. Sessão aberta em outro app segue numa
  cópia (`--fork-session`) e avisa isso no chat.
- **Ramificar (R / Shift+R):** diálogo para escolher trechos ou a conversa inteira; a cópia aparece ligada à original.
- **Renomear (F2), Arquivar (A / Shift+A)** e voltar pelo ⚙ → Arquivo.
- **Shift+Tab** troca o modo de permissão; ferramenta negada pergunta se libera e continua.
- **/compact** pelo chat; colar imagem (Ctrl+V, precisa de pillow).
- **`/agenthub`** no Claude Code com o plugin instalado.

Lista completa de atalhos: README (seção Atalhos) e `App._key`. A legenda no canto da janela mostra os que valem.

## Consumo de tokens (verificar)

- Leitura: `Transcripts.scan` relê só os bytes novos de cada .jsonl (`releitura incremental` no selftest deve ficar em ms).
- Lentos a cada 15 s: Headroom, `rtk gain`, `claude agents --json` — nenhum gasta token.
- Só `_dispatch`/`_run` podem chamar `claude -p`. Não adicione `claude -p` em outro lugar (resumo automático, títulos etc.).
- Para medir uma conversa: painel ⚙ → Uso (tokens de hoje, cache lido, saída) e o cartão da sessão (contexto).

## Workspaces (regras)

- Cada workspace tem pastas raiz. Raiz comum (ex.: `C:\Projects`) → cada subpasta é um projeto. Raiz que já é um
  projeto (`.git` ou arquivo de `MARKERS`) → um projeto só.
- Sessão aparece na workspace se o `cwd` está sob uma raiz dela (`store.in_ws`). Avulsas fica com
  `~/.claude/avulsas` e tudo que não cai em nenhuma raiz das outras.
- Projeto desmarcado em ⚙ → Projetos esconde o nó e as sessões dele.

## Privacidade

- Prints e testes **só com a pasta falsa**. O `demo_gui.py` se recusa a rodar sem `.agenthub-demo` na home.
- Para atualizar os prints do README use caminho neutro (ele aparece no cartão):
  `python tools/bateria.py --home C:\demo\voce --prints docs/screenshots` — e confira as imagens antes do commit.
- Nunca commitar dados de `~/.agenthub`, nomes de clientes ou caminhos com o usuário real.

## Publicar versão

1. Suba a versão em `.claude-plugin/plugin.json` e `agenthub/__init__.py` (sem isso o `plugin update` não vê mudança).
2. `python tools/bateria.py` verde.
3. Commit (conventional, curto, em português) e push em `main` (repo: github.com/VictorMaglhs/agenthub).
4. `claude plugin marketplace update agenthub && claude plugin update agenthub@agenthub` e reiniciar o Claude Code.
