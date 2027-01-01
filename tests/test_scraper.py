import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.extraction import scraper as s


class Landing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = self.root / "stores.yaml"
        self.cfg.write_text("""
marcas: [nike]
tiendas:
  - {nombre: Dígital Sport, url: https://a.invalid, plataforma: vtex}
  - {nombre: Opensports, url: https://b.invalid, plataforma: vtex}
""", encoding="utf8")
        self.p = s.product("Test", None, "$ 1.000", None, True, "https://a.invalid/p")
        fake = patch.object(s, "try_vtex", return_value=[self.p, self.p])
        self.fetch = fake.start()
        self.addCleanup(fake.stop)
        self.out = self.root / "configurable"

    def ejecutar(self, **kw):
        return s.run(self.cfg, 1, False, False, 0, self.out, **kw)

    def test_lotes(self):
        uno = self.ejecutar()
        archivos = list(self.out.rglob("*.jsonl"))
        historial = {p: p.read_bytes() for p in archivos}
        self.assertEqual(len(historial), 2)
        self.assertNotEqual(uno["id_lote"], self.ejecutar()["id_lote"])
        self.assertEqual(len(list(self.out.rglob("*.jsonl"))), 4)
        self.assertEqual(len({t["id_ejecucion"] for t in uno["tiendas"]}), 2)
        for t in uno["tiendas"]:
            p = Path(t["archivo"])
            self.assertEqual(historial[p], p.read_bytes())
            self.assertEqual(p.stem, t["id_ejecucion"])
            self.assertTrue(p.stem.endswith("_" + uno["id_lote"]))
            self.assertEqual(p.parent.name, "fecha=" + t["inicio"][:10])
            self.assertTrue(t["inicio"].endswith("-03:00"))
            filas = p.read_text(encoding="utf8").splitlines()
            self.assertEqual(len(filas), 2)
            fila = json.loads(filas[0])
            self.assertEqual(set(fila), set("corrida_id fecha_ingesta tienda url_tienda plataforma fuente consulta url nombre marca precio_raw precio_lista_raw disponible raw detalle".split()))
            self.assertEqual(fila["precio_raw"], "$ 1.000")
            self.assertEqual(fila["corrida_id"], uno["corrida_id"])

    def test_parcial(self):
        self.fetch.side_effect = [[self.p], TimeoutError(), [], [self.p]]
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.ejecutar()["estado"], "error_parcial")
        archivos = list(self.out.rglob("*.jsonl"))
        self.assertEqual(len(archivos), 1)
        self.assertTrue(archivos[0].name.startswith("opensports_"))

    def test_colision(self):
        with patch.object(s, "ahora", return_value=s.ahora()), patch.object(s, "uuid4") as uid:
            uid.return_value.hex = "abc12345"
            self.ejecutar(tiendas="digitalsport")
            path, = self.out.rglob("*.jsonl")
            anterior = path.read_bytes()
            with self.assertLogs(level="ERROR"), self.assertRaises(FileExistsError):
                self.ejecutar(tiendas="digitalsport")
            self.assertEqual(path.read_bytes(), anterior)

    def test_solo_control(self):
        self.fetch.side_effect = [[self.p], [], [self.p], []]
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.ejecutar()["estado"], "error_total")
        self.assertFalse(list(self.out.rglob("*.jsonl")))

    def test_cambio_de_dia(self):
        from datetime import datetime, timedelta
        noche = datetime(2027, 1, 1, 23, 59, 59, tzinfo=s.ZONA)
        dia = noche + timedelta(seconds=1)
        with patch.object(s, "ahora", side_effect=[noche, noche, dia, dia, dia, dia]):
            meta = self.ejecutar()
        self.assertEqual([Path(t["archivo"]).parent.name for t in meta["tiendas"]],
                         ["fecha=2027-01-01", "fecha=2027-01-02"])

    def test_volume(self):
        files = Mock()
        datos = {}

        def upload(ruta, fichero, overwrite):
            self.assertFalse(overwrite)
            datos[ruta] = fichero.read()

        files.upload.side_effect = upload
        files.get_metadata.side_effect = lambda ruta: Mock(content_length=len(datos[ruta]))
        self.assertEqual(self.ejecutar(remoto=(files, s.VOLUME))["estado"], "ok")
        self.assertEqual(sum(k.endswith(".ready") for k in datos), 2)
        self.assertTrue(all(k.startswith(s.VOLUME + "/") for k in datos))

    def test_volume_incompleto(self):
        files = Mock()
        files.get_metadata.return_value.content_length = 0
        with self.assertRaises(IOError):
            s.publicar(self.out, (files, s.VOLUME), Path("test.jsonl"), lambda f: f.write("{}"))
        self.assertEqual(files.upload.call_count, 1)

    def test_paginacion(self):
        session = Mock()
        session.get.side_effect = [Mock(status_code=200, json=lambda: [{}]*50), Mock(status_code=503)]
        with patch.object(s.time, "sleep"), self.assertRaises(RuntimeError):
            s._vtex_legacy(session, "https://a.invalid", "a", 0)
