"""Raiz que já é um projeto e sessões avulsas restritas à workspace Avulsas."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agenthub import store


class Workspaces(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pasta = self.tmp / "Projects"        # pasta de projetos comum
        (self.pasta / "loja" / "src").mkdir(parents=True)
        self.app = self.pasta / "app"             # um projeto escolhido direto como raiz
        (self.app / "docs").mkdir(parents=True)
        (self.app / ".git").mkdir()
        self.solta = self.tmp / "Downloads"        # fora de qualquer workspace
        self.solta.mkdir()
        self.roots = list(store.ROOTS)

    def tearDown(self):
        store.ROOTS[:] = self.roots

    def test_raiz_que_e_projeto_vira_um_projeto_so(self):
        store.ROOTS[:] = [self.app]
        self.assertEqual([d.name for _, d in store.project_dirs()], ["app"])
        self.assertEqual(store.proj_of(self.app / "docs"), "app")
        self.assertEqual(store.proj_of(self.app), "app")

    def test_pasta_comum_lista_as_subpastas(self):
        store.ROOTS[:] = [self.pasta]
        self.assertEqual(sorted(d.name for _, d in store.project_dirs()), ["app", "loja"])
        self.assertEqual(store.proj_of(self.pasta / "loja" / "src"), "loja")

    def test_sessao_fora_das_raizes_so_aparece_em_avulsas(self):
        ws = {"Trabalho": dict(roots=[str(self.pasta)]), store.AVUL: dict(roots=[str(store.AVULSAS)])}
        with mock.patch.object(store, "workspaces", return_value=ws):
            with mock.patch.object(store, "cur_ws", return_value="Trabalho"):
                store.ROOTS[:] = [self.pasta]
                self.assertTrue(store.in_ws(self.pasta / "loja"))
                self.assertFalse(store.in_ws(self.solta))
                self.assertFalse(store.in_ws(store.AVULSAS))
            with mock.patch.object(store, "cur_ws", return_value=store.AVUL):
                store.ROOTS[:] = [store.AVULSAS]
                self.assertTrue(store.in_ws(self.solta))
                self.assertTrue(store.in_ws(store.AVULSAS))
                self.assertFalse(store.in_ws(self.pasta / "loja"))


if __name__ == "__main__":
    unittest.main()
