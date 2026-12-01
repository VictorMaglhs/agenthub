---
argument-hint: "[--lang en]"
description: Abre o AgentHub (rede ao vivo de sessões, subagentes e tokens) numa janela separada
allowed-tools: Bash(python3:*), Bash(python:*)
---
Rode este comando com a ferramenta Bash e responda apenas com uma linha dizendo se a janela abriu:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/agenthub.pyw" --launch $ARGUMENTS 2>/dev/null || python "${CLAUDE_PLUGIN_ROOT}/agenthub.pyw" --launch $ARGUMENTS
```

Se falhar com `No module named tkinter`, diga para instalar o Tk do sistema (veja o README do AgentHub).
