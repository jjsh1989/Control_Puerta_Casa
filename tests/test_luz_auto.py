"""Foco automático: de noche el panel enciende el foco con el movimiento y lo apaga a su hora."""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import luz_auto  # noqa: E402

MALAGA = (36.72, -4.42)


class Noche(unittest.TestCase):
    def test_horas_de_sol(self):
        salida, puesta = luz_auto.sol(datetime(2026, 12, 8).date(), *MALAGA)
        self.assertEqual(salida.strftime("%H:%M")[:4], "07:1", "en diciembre sale hacia las 8:17 (7:17 UTC)")
        self.assertEqual(puesta.strftime("%H:%M")[:4], "17:0", "y se pone hacia las 18:02 (17:02 UTC)")

    def test_noche_y_dia(self):
        utc = lambda h, m=0: datetime(2026, 12, 8, h, m, tzinfo=timezone.utc)
        self.assertTrue(luz_auto.es_de_noche(utc(22), MALAGA))
        self.assertTrue(luz_auto.es_de_noche(utc(3), MALAGA))
        self.assertFalse(luz_auto.es_de_noche(utc(12), MALAGA))
        self.assertTrue(luz_auto.es_de_noche(utc(16, 50), MALAGA), "con margen: poco antes de la puesta ya cuenta")
        self.assertFalse(luz_auto.es_de_noche(utc(16, 20), MALAGA))


class Foco(unittest.TestCase):
    def setUp(self):
        self.ordenes, self.luz = [], {}

        def encender(sn):
            self.ordenes.append(("on", sn)); self.luz[sn] = True

        def apagar(sn):
            self.ordenes.append(("off", sn)); self.luz[sn] = False
        self.f = luz_auto.Foco(encender, apagar, lambda sn: self.luz.get(sn, False), lambda sn: 30, log=lambda t: None)
        self.f._esperar = lambda sn: None  # el apagado se prueba con toca_apagar, sin hilos ni esperas

    def test_enciende_alarga_y_apaga(self):
        self.assertTrue(self.f.movimiento("A", ahora=1000))
        self.assertEqual(self.ordenes, [("on", "A")])
        self.assertTrue(self.f.movimiento("A", ahora=1020), "más movimiento alarga el tiempo")
        self.assertEqual(self.ordenes, [("on", "A")], "sin mandar otra orden a la cámara")
        self.assertAlmostEqual(self.f.toca_apagar("A", ahora=1040), 10)
        self.assertIs(self.f.toca_apagar("A", ahora=1050), True)
        self.assertIsNone(self.f.toca_apagar("A", ahora=1060), "ya no se ocupa de él")

    def test_no_toca_un_foco_encendido_a_mano(self):
        self.luz["B"] = True
        self.assertFalse(self.f.movimiento("B", ahora=1000))
        self.assertEqual(self.ordenes, [])
        self.assertIsNone(self.f.toca_apagar("B", ahora=5000))

    def test_si_alguien_lo_toca_a_mano_deja_de_apagarlo(self):
        self.f.movimiento("C", ahora=1000)
        self.f.manual("C")
        self.assertIsNone(self.f.toca_apagar("C", ahora=5000))

    def test_si_la_camara_no_responde(self):
        def falla(sn):
            raise RuntimeError("sin conexión")
        f = luz_auto.Foco(falla, falla, lambda sn: False, lambda sn: 0, log=lambda t: None)
        self.assertFalse(f.movimiento("D"))
        self.assertEqual(f.apagar_en, {}, "no se queda pendiente de apagar algo que no encendió")

    def test_reintenta_apagar(self):
        intentos = []

        def apagar(sn):
            intentos.append(sn)
            if len(intentos) < 3:
                raise RuntimeError("no obedece")
        f = luz_auto.Foco(lambda sn: None, apagar, lambda sn: False, lambda sn: 30, log=lambda t: None)
        antes, luz_auto.REINTENTO_APAGAR = luz_auto.REINTENTO_APAGAR, 0
        self.addCleanup(setattr, luz_auto, "REINTENTO_APAGAR", antes)
        f.apagar_en["E"] = 1
        f._esperar("E")
        self.assertEqual((len(intentos), f.apagar_en), (3, {}), "insiste hasta que la cámara obedece")


class FocoEnLaCamara(unittest.TestCase):
    def test_con_la_camara(self):
        from instalacion import Instalacion, comprobar_requisitos
        comprobar_requisitos()
        inst = Instalacion()
        self.addCleanup(inst.borrar)
        o = inst.ejecutar("foco_automatico")
        self.assertFalse(o["sin_opcion"], "sin activar la opción no enciende nada")
        self.assertFalse(o["de_dia"], "de día no")
        self.assertTrue(o["de_noche"])
        self.assertEqual(o["ordenes"], [["device.set_property", "light", True]])
        self.assertFalse(o["ubicacion"]["defecto"])
        self.assertEqual(o["ubicacion"]["puesta"][:4], "18:0", "hora local de la puesta")
        self.assertEqual([r["clave"] for r in o["rapidos"]], ["motionDetection", "autoNightvision"],
                         "solo salen los interruptores que tiene la cámara")
        self.assertIn("Visión nocturna automática → no", o["texto"])
        self.assertIn("no tiene ese ajuste", o["no_permitido"], "apagar la cámara no va por aquí")
        self.assertFalse(o["pendiente"], "al tocar el foco a mano, el panel deja de apagarlo solo")


class CamaraConMalaConexion(unittest.TestCase):
    def test_confirmar_los_cambios(self):
        from instalacion import Instalacion, comprobar_requisitos
        comprobar_requisitos()
        inst = Instalacion()
        self.addCleanup(inst.borrar)
        o = inst.ejecutar("camara_sin_confirmar")
        self.assertIn("Visión nocturna automática → no", o["segunda_vez"], "a la segunda la aplica")
        self.assertEqual(o["ordenes_segunda"], ["autoNightvision", "autoNightvision"], "se repite una sola vez")
        self.assertIn("no la ha aplicado", o["nunca"], "si no la confirma, se avisa en vez de darla por hecha")
        self.assertIs(o["valor_tras_fallo"], False)
        self.assertIn("Detección → no", o["deteccion"])
        self.assertIn("también ha cambiado: Foco con movimiento → no", o["deteccion"])
        self.assertIn("no la ha aplicado", o["foco"])


if __name__ == "__main__":
    unittest.main()
