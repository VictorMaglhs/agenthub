<div align="center">

# 🧠 AgentHub

**Veja seus agentes do Claude Code trabalhando — ao vivo, como uma rede neural.**

Sessões, subagentes, ferramentas e consumo de tokens em uma única janela, com chat por sessão.
Gratuito, open source e roda no **Windows, macOS e Linux**.

![AgentHub em ação](docs/screenshots/rede.png)

</div>

---

## ✨ O que ele faz

| | |
|---|---|
| 🕸️ **Rede viva** | Cada projeto, sessão, subagente e ferramenta vira um nó. Quem está trabalhando pulsa; as conexões acendem quando uma ferramenta é usada. |
| 📊 **Consumo de tokens** | Quanto cada sessão e cada agente gastou hoje, tamanho do contexto e alerta quando passa de 150k (hora de compactar). |
| 💬 **Chat por sessão** | Clique numa sessão e continue a conversa dali mesmo — com modo de permissão, modelo e contexto à vista. |
| ⌨️ **Comandos e arquivos** | `/` abre os comandos do Claude Code (os do seu terminal, inclusive de versões novas) com ajustes deslizantes de esforço, modelo e permissão; `@` completa arquivos e pastas do projeto, respeitando o `.gitignore`. |
| ✎ **Editar mensagens** | Corrija uma mensagem enviada: a conversa continua dali, numa sessão nova com o contexto anterior. |
| 🔄 **Atualiza sozinho** | Aberto pelo plugin, confere o GitHub a cada 30 min e reabre na versão nova quando nenhuma conversa está andando. |
| ⑂ **Ramificar conversas** | Crie uma cópia de uma conversa para testar outro caminho sem perder a original. |
| 🗂️ **Workspaces** | Separe grupos de pastas (trabalho, pessoal…) e alterne com `Ctrl+1..9`. |
| 📦 **Arquivo** | Esconda conversas antigas sem apagar nada; elas voltam sozinhas se forem usadas de novo. |
| 💡 **Economia** | Se você usa [Headroom](https://github.com/chopratejas/headroom) ou [RTK](https://github.com/rtk-ai/rtk), mostra quantos tokens eles economizaram. |

> **Olhar não custa nada.** O AgentHub só lê arquivos locais do Claude Code (`~/.claude/projects`).
> Tokens só são gastos quando você **envia uma mensagem** pelo chat.

---

## 📸 Telas

| Rede de agentes | Chat da sessão |
|---|---|
| ![Rede](docs/screenshots/rede.png) | ![Chat](docs/screenshots/chat.png) |

| Painel de uso | Menu de ações |
|---|---|
| ![Uso](docs/screenshots/painel-uso.png) | ![Menu](docs/screenshots/menu.png) |

| Comandos com `/` |
|---|
| ![Comandos](docs/screenshots/slash.png) |

---

## 🚀 Instalação

### Pré-requisitos

1. **Python 3.10+** com Tkinter (já vem junto na maioria das instalações).
2. **[Claude Code](https://docs.anthropic.com/claude-code)** instalado e usado pelo menos uma vez (o comando `claude` precisa estar no PATH).

### Como plugin do Claude Code (recomendado)

Dentro do Claude Code:

```
/plugin marketplace add VictorMaglhs/agenthub
/plugin install agenthub@agenthub
```

Depois é só digitar `/agenthub`: a janela abre separada e o terminal fica livre.
Os pré-requisitos acima continuam valendo (Python com Tkinter).

### Windows (manual)

```powershell
git clone https://github.com/VictorMaglhs/agenthub.git
cd agenthub
pip install -r requirements.txt   # opcional: colar imagens no chat
pythonw agenthub.pyw              # abre sem janela de console
```

> Dica: crie um atalho na área de trabalho com o destino `pythonw.exe "C:/caminho/AgentHub/agenthub.pyw"`.

### macOS (manual)

```bash
brew install python-tk            # se o Python veio do Homebrew
git clone https://github.com/VictorMaglhs/agenthub.git
cd agenthub
pip3 install -r requirements.txt
python3 agenthub.pyw
```

### Linux (manual)

```bash
sudo apt install python3-tk       # Debian/Ubuntu (Fedora: sudo dnf install python3-tkinter)
git clone https://github.com/VictorMaglhs/agenthub.git
cd agenthub
pip3 install -r requirements.txt
python3 agenthub.pyw
```

### Conferindo se está tudo certo

```bash
python agenthub.pyw --selftest
```

Ele lê suas sessões sem abrir janela e mostra algo como `ok: 7 sessões, 38 subagentes, 3,3M tokens hoje`.

---

## 🌍 Idiomas

O AgentHub vem em **português** (padrão) e **inglês**. Na primeira abertura ele usa o idioma do sistema, se houver pacote; senão, português.

| Como | Exemplo |
|---|---|
| No plugin | `/agenthub --lang en` (fica salvo para as próximas aberturas) |
| Pela linha de comando | `python agenthub.pyw --lang en` |
| Variável de ambiente | `AGENTHUB_LANG=en python agenthub.pyw` |
| Na janela | ⚙ → **Ações** → **Idioma / Language** (reabre sozinho no idioma escolhido) |

Ordem de escolha: `--lang` → `AGENTHUB_LANG` → última escolha → idioma do sistema → português.

**Outro idioma?** Copie `agenthub/lang/en.json` para `agenthub/lang/<código>.json` (ex.: `es.json`) e traduza só os valores à direita
(a chave é o texto original em português). Para uso pessoal, ponha o arquivo em `~/.agenthub/lang/` (vale sem mexer no plugin).
O que não estiver no pacote aparece em português, então dá para traduzir aos poucos. Pull requests com novos idiomas são bem-vindos.

> Limite atual: os textos fixos da interface (menus, abas, botões, atalhos, estados, comandos `/`) estão traduzidos; algumas mensagens
> montadas na hora (avisos, confirmações, dicas com números) ainda saem em português. O conteúdo das conversas nunca é traduzido.

![Painel Ações em inglês](docs/screenshots/en/painel-acoes.png)

---

## 🧭 Como usar

### Na rede

| Ação | Como |
|---|---|
| Zoom | roda do mouse |
| Mover a visão | arrastar o fundo |
| Ver detalhes / conversar | clique no nó |
| Mostrar as ferramentas de um agente | duplo clique (ou `T`) |
| Mover um nó | arrastar (ele fica onde você soltar) |
| Menu de ações | botão direito |

### Cores e estados

- 🔵 **Trabalhando** — o agente está escrevendo agora.
- 🔷 **Esperando você** — sessão aberta aguardando resposta.
- ⚪ **Concluído / fechada** — terminou.
- 🔴 **Contexto grande** — passou de 150k tokens; vale compactar.

### Atalhos (com o mouse sobre um nó)

| Tecla | Faz |
|---|---|
| `Enter` / `Espaço` | abrir |
| `F` | fixar / soltar o nó |
| `F2` | renomear |
| `R` | ramificar a conversa |
| `A` | arquivar |
| `T` | mostrar / esconder ferramentas do nó |
| `G` | mostrar / esconder os agentes do nó |
| `Shift+T` / `Shift+G` | ferramentas / agentes de todos os nós (com nós marcados, só neles) |
| `P` | ligar / desligar a física |
| `C` | centralizar a visão |
| `Shift` + botão direito | marcar vários nós |
| `Shift+R` / `Shift+A` | ramificar / arquivar os marcados |
| `Shift+F` | soltar todos |
| `Shift+Tab` | trocar o modo de permissão do chat |
| `Ctrl+R` | atualizar agora |
| `Ctrl+1..9` | trocar de workspace |
| `Ctrl+Enter` (`⌘+Enter` no Mac) | enviar mensagem no chat |
| `Esc` | fechar / limpar marcas |

Os atalhos também ficam fixos no canto da janela — segure `Shift` ou `Ctrl` para ver quais valem naquele momento.

### Modos de permissão do chat

| Modo | O que o Claude pode fazer |
|---|---|
| ✋ pede permissão | nada sem você aprovar (ferramentas negadas) |
| ✎ aceita edições | editar arquivos sozinho |
| ◇ só planeja | apenas planejar, sem mexer em nada |
| ⚡ automático | tudo, sem perguntar |

### Painel ⚙

- **Uso** — tokens de hoje por sessão e por modelo.
- **Economia** — ganhos do Headroom / RTK (se instalados).
- **Projetos** — quais pastas entram na rede, por workspace. Uma pasta com várias subpastas vira uma lista de projetos; uma pasta que já é um projeto (tem `.git`, `package.json`, `CLAUDE.md`…) entra como um projeto só. Sessões abertas fora das pastas de todas as workspaces ficam só em **Avulsas**.
- **Conversas** — lista de todas as conversas.
- **Arquivo** — conversas arquivadas.
- **Ações** — atualizar, manter a janela na frente, física etc.

---

## 🔒 Privacidade

- Tudo roda **na sua máquina**. Não existe servidor do AgentHub.
- As preferências ficam em `~/.agenthub/` (layout, nomes que você deu às sessões, conversas abertas).
- O chat usa o seu próprio `claude` instalado, com a sua conta.

---

## ❓ Problemas comuns

| Sintoma | Solução |
|---|---|
| A rede aparece vazia | Use o Claude Code pelo menos uma vez e confira se existe `~/.claude/projects`. Em **⚙ → Projetos**, adicione a pasta onde ficam seus projetos. |
| `No module named tkinter` | Instale o Tk do seu sistema (veja Instalação). |
| O chat não responde | Rode `claude --version` no terminal; o comando precisa estar no PATH. |
| Colar imagem não funciona | `pip install pillow` (no Linux, também `sudo apt install xclip`). |

---

## 🤝 Contribuindo

Pull requests são bem-vindos! O app é Python + Tkinter, sem dependências obrigatórias.

```
AgentHub/
├── .claude-plugin/
│   ├── plugin.json        # manifesto do plugin
│   └── marketplace.json   # permite /plugin marketplace add
├── commands/
│   └── agenthub.md        # comando /agenthub (abre a janela solta)
├── agenthub/              # o app
│   ├── __main__.py        # entrada: janela, --selftest, --launch
│   ├── config.py          # plataforma, caminhos do Claude Code, tempos
│   ├── theme.py           # cores, fontes, estados, formatação
│   ├── i18n.py            # idiomas: pacote JSON "texto em português" → tradução
│   ├── lang/              # pacotes de idioma (en.json)
│   ├── store.py           # estado em ~/.agenthub (prefs, workspaces, nomes, arquivo)
│   ├── transcripts.py     # leitura dos .jsonl e montagem do grafo
│   ├── collectors.py      # Headroom, RTK, sessões abertas, dicas
│   └── ui/
│       ├── widgets.py     # botões arredondados, abas, markdown
│       ├── net.py         # a rede (Canvas)
│       └── app.py         # janela, painel, chat, ⚙
├── agenthub.pyw           # atalho: duplo clique / pythonw
├── tests/                 # python -m unittest
├── tools/                 # bateria.py, dados de demonstração, teste da janela
└── CLAUDE.md              # contexto para quem desenvolve com o Claude Code
```

Regra das camadas: `config` → `theme`/`store` → `transcripts`/`collectors` → `ui`. Nada fora de `ui/` importa Tkinter.

1. Faça um fork e crie uma branch.
2. Rode `python tools/bateria.py` antes de abrir o PR (testes, autoteste, plugin e a janela com dados de demonstração).
3. Descreva o que mudou e, se for visual, anexe um print.

---

## 📄 Licença

[MIT](LICENSE) — use, modifique e distribua à vontade.

> AgentHub é um projeto independente da comunidade, sem vínculo com a Anthropic.
> "Claude" e "Claude Code" são marcas da Anthropic.
