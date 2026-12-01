"""AgentHub: rede neural viva dos agentes do Claude Code + consumo de tokens.

Abrir:  python agenthub.pyw   (Windows sem console: pythonw agenthub.pyw)  ou  python -m agenthub
Autoteste sem janela:  python agenthub.pyw --selftest
Só lê arquivos locais (.jsonl do Claude Code, proxy do Headroom, rtk): não gasta nenhum token.

Rede: roda do mouse = zoom · arrastar o fundo = mover · clique = detalhes · duplo clique = expandir ferramentas.
Painel: clique num agente ou sessão para ver o que faz e conversar (Ctrl+Enter envia; isso sim gasta tokens).
Botão direito = menu."""
__version__ = "0.1.15"
