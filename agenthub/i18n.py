"""Idiomas. O texto original é o português: o pacote (agenthub/lang/<código>.json, ou ~/.agenthub/lang/<código>.json
do usuário, que vence) mapeia "texto em português" → tradução. O que não está no pacote aparece em português."""
import json
import locale
import os
import re
import sys

from .config import APP_DIR

PACKS = [__import__("pathlib").Path(__file__).parent / "lang", APP_DIR / "lang"]
_dict, code = {}, "pt"
_split = re.compile(r"^([\W_]*)(.*?)(\s*)$", re.S)  # preserva ícone/espaços/quebras em volta do texto


def available():
    return sorted({"pt"} | {p.stem for d in PACKS if d.is_dir() for p in d.glob("*.json")})


def pick(arg=None):
    """Ordem: --lang → AGENTHUB_LANG → escolha salva (~/.agenthub/lang.txt) → idioma do sistema → pt."""
    f = APP_DIR / "lang.txt"
    saved = f.read_text(encoding="utf-8").strip() if f.exists() else ""
    sys_lang = (locale.getlocale()[0] or "").lower()
    sys_lang = {"portuguese": "pt", "english": "en", "spanish": "es", "french": "fr", "german": "de"}.get(sys_lang.split("_")[0], sys_lang[:2])
    for c in (arg, os.environ.get("AGENTHUB_LANG"), saved, sys_lang):
        c = (c or "").strip().lower().replace("_", "-")
        if c in available() or c.split("-")[0] in available():
            return c if c in available() else c.split("-")[0]
    return "pt"


def load(c):
    global _dict, code
    code, _dict = c, {}
    for d in PACKS:
        p = d / f"{c}.json"
        if p.exists():
            try:
                _dict.update(json.loads(p.read_text(encoding="utf-8")))
            except Exception as e:  # pacote quebrado não pode derrubar o app
                print(f"agenthub: pacote {p} ignorado: {e}", file=sys.stderr)


def save(c):
    (APP_DIR / "lang.txt").write_text(c, encoding="utf-8")


def tr(s):
    if not _dict or not isinstance(s, str) or not s:
        return s
    if s in _dict:
        return _dict[s]
    a, mid, b = _split.match(s).groups()
    return a + _dict[mid] + b if mid in _dict else s
