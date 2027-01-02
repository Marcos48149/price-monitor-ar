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

    def test_control_magento_vacio(self):
        self.cfg.write_text(self.cfg.read_text(encoding="utf8").replace("vtex", "magento"), encoding="utf8")
        with patch.object(s, "try_magento", side_effect=[[], [self.p]]), patch.object(s, "Renderer") as browser:
            meta = self.ejecutar(tiendas="opensports")
            browser.assert_not_called()
            self.assertEqual(meta["total"], 1)

    def test_browser_con_loop_activo(self):
        import asyncio

        def sin_loop(*args):
            with self.assertRaises(RuntimeError):
                asyncio.get_running_loop()
            return Mock()

        async def tarea():
            return self.ejecutar(tiendas="opensports")

        self.cfg.write_text(self.cfg.read_text(encoding="utf8").replace("vtex", "magento"), encoding="utf8")
        with patch.object(s, "try_magento", return_value=[]), patch.object(s, "Renderer", side_effect=sin_loop) as browser, patch.object(s, "scrape_generic", return_value=[self.p]):
            self.assertEqual(asyncio.run(tarea())["estado"], "ok")
            browser.assert_called_once()

    def test_ocho_tiendas(self):
        self.cfg = Path(s.__file__).with_name("stores.yaml")
        html = '<a href="/uno" class="product"><h3>Uno</h3><span class="precio">$10</span></a>'
        with patch.object(s, "try_magento", return_value=[self.p]), \
             patch.object(s, "try_sfcc", return_value=[self.p]), \
             patch.object(s.requests.Session, "get", return_value=Mock(text=html)), \
             patch.object(s, "Renderer") as browser:
            meta = self.ejecutar(job_run_id="123")
        browser.assert_not_called()
        self.assertEqual(meta["estado"], "ok")
        self.assertEqual(meta["job_run_id"], "123")
        paths = list(self.out.rglob("*.jsonl"))
        self.assertEqual(len(paths), 8)
        self.assertEqual({p.parent.parent.name for p in paths},
                         set("opensports dash dexter digitalsport solodeportes sporting sportline stockcenter".split()))
        self.assertTrue(all(p.stem.endswith(meta["id_lote"]) for p in paths))

    def test_sfcc_control_vacio_sin_search(self):
        sesion = Mock()
        sesion.get.side_effect = [
            Mock(text="/on/demandware.store/Sites-Test/es_AR/"),
            Mock(status_code=200, text="<html></html>"),
        ]
        self.assertEqual(s.try_sfcc(sesion, "https://test.invalid", s.CONTROL_QUERY, 1), [])
        self.assertEqual(sesion.get.call_count, 2)

    def test_digital_solo_marcas(self):
        cfg = Path(s.__file__).with_name("stores.yaml")
        with patch.object(s, "scrape_generic", return_value=[self.p]) as listado:
            meta = s.run(cfg, 1, False, False, 0, self.out, tiendas="digitalsport")
        self.assertEqual(meta["total"], 7)
        self.assertEqual([c.args[1] for c in listado.call_args_list],
                         ["AD", "NI", "PU", "ON", "UA", "TO", "RE"])

    def test_detalle_parcial(self):
        self.cfg.write_text(self.cfg.read_text(encoding="utf8").replace("vtex", "magento"), encoding="utf8")
        productos = [dict(self.p, url=f"https://test.invalid/{i}") for i in range(5)]
        with patch.object(s, "try_magento", side_effect=[[], productos]), \
             patch.object(s.requests.Session, "get", side_effect=[
                 Mock(status_code=403), Mock(status_code=202), Mock(status_code=200, text="<title>ok</title>"),
                 Mock(status_code=429)]), patch.object(s.time, "sleep"), patch.object(s, "Renderer") as browser:
            meta = s.run(self.cfg, 0, False, True, 0, self.out, tiendas="opensports")
        browser.assert_not_called()
        tienda = meta["tiendas"][0]
        self.assertEqual(meta["tiendas_con_detalle_incompleto"], ["Opensports"])
        self.assertEqual(tienda["detalles_fallidos"], 3)
        self.assertEqual(tienda["detalles_omitidos"], 1)
        filas = [json.loads(l) for l in Path(tienda["archivo"]).read_text(encoding="utf8").splitlines()]
        self.assertEqual(len(filas), 5)
        self.assertIsNone(filas[0]["detalle"])
        self.assertEqual(json.loads(filas[2]["detalle"])["title"], "ok")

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


class DatabricksScript(unittest.TestCase):
    def test_red_sin_file(self):
        # El directorio de trabajo y el del script son distintos.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "scraper.py"
            script.write_bytes(Path(s.__file__).read_bytes())
            script.with_name("stores.yaml").write_text(
                "tiendas: [{nombre: Opensports, url: https://test.invalid}]", encoding="utf8"
            )
            args = [str(script), "--entorno", "databricks", "--modo", "red",
                    "--tiendas", "opensports"]
            with patch("sys.argv", args), patch("requests.get") as get:
                exec(compile(script.read_bytes(), str(script), "exec"), {"__name__": "__main__"})
                get.assert_called_once()
                self.assertEqual(get.call_args.args[0], "https://test.invalid")
