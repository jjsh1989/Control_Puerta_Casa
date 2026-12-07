"""WhatsApp: el número no debe aparecer siempre «en línea» aunque WAHA esté conectado todo el día."""
import unittest

from instalacion import Instalacion, comprobar_requisitos


def setUpModule():
    comprobar_requisitos()


class WhatsAppInvisible(unittest.TestCase):
    def test_sin_en_linea_permanente(self):
        inst = Instalacion()
        self.addCleanup(inst.borrar)
        o = inst.ejecutar("whatsapp_invisible")
        self.assertTrue(o["primera"], "la primera vez cambia la configuración")
        self.assertIs(o["config"]["noweb"]["markOnline"], False)
        self.assertEqual(o["config"]["noweb"]["store"], {"enabled": True}, "no se pierde el resto de noweb")
        self.assertEqual(o["config"]["webhooks"], [{"url": "http://ejemplo.invalid"}], "ni el resto de la sesión")
        self.assertFalse(o["segunda"], "si ya está bien, no la toca (no reinicia la sesión)")
        self.assertEqual(o["envio"][0][1], "/api/sendText")
        self.assertTrue(o["envio"][-1][1].endswith("/presence"))
        self.assertEqual(o["envio"][-1][2], {"presence": "offline"}, "tras enviar vuelve a «desconectado»")
