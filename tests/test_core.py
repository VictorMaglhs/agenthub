"""Funções puras do núcleo (sem janela). Rodar: python -m unittest"""
import unittest

from agenthub.collectors import total
from agenthub.theme import fmt, mix, tool_color
from agenthub.transcripts import epoch, target, tool_label


class Core(unittest.TestCase):
    def test_fmt(self):
        self.assertEqual(fmt(999), "999")
        self.assertEqual(fmt(1500), "1,5k")
        self.assertEqual(fmt(3_300_000), "3,3M")

    def test_tool_label(self):
        self.assertEqual(tool_label("mcp__plugin_context-mode_context-mode__ctx_execute", {}), ("context-mode", "mcp"))
        self.assertEqual(tool_label("Skill", {"skill": "graphify"}), ("skill graphify", "mcp"))
        self.assertEqual(tool_label("Read", {}), ("Read", "tool"))

    def test_target(self):
        self.assertEqual(target({"file_path": "a.py", "command": "ls"}), "a.py")
        self.assertEqual(target({"x": "  um   texto "}), "um texto")

    def test_cores_e_tempo(self):
        self.assertEqual(mix("#000000", "#ffffff", 0.5), "#808080")
        self.assertEqual(tool_color("XYZ"), tool_color("XYZ"))
        self.assertGreater(epoch("2026-01-01T00:00:00.000Z"), 0)
        self.assertEqual(epoch("lixo"), 0)
        self.assertEqual(total(dict(inp=1, cw=2, cr=3, out=4)), 10)


if __name__ == "__main__":
    unittest.main()
