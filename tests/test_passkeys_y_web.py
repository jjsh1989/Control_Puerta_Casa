"""Passkeys, servidor web y datos compartidos entre hilos."""
import unittest

from instalacion import Instalacion, comprobar_requisitos


class Base(unittest.TestCase):
    def setUp(self):
        comprobar_requisitos()
        self.i = Instalacion()
        self.addCleanup(self.i.borrar)


class Passkeys(Base):
    def test_entrar_con_passkey(self):
        o = self.i.ejecutar("entrar_con_passkey")
        self.assertEqual([o["sin_sesion"], o["password_mala"], o["reto_de_otro"]], [401, 400, 400])
        self.assertEqual(o["exige_comprobar"], "required")
        self.assertEqual(o["alta"], 200)
        self.assertEqual(o["lista"], [["creada", "id", "nombre", "sitio", "ultimo"]], "no se enseña la clave guardada")
        self.assertEqual(o["entra"], [200, "gestor1"])
        for caso in ("repetida", "sin_comprobar_persona", "web_falsa", "otra_direccion", "firma_falsa", "desconocida", "por_ip"):
            self.assertEqual(o[caso], 400, caso)
        self.assertEqual(o["contador"], [200, 400, 200])
        self.assertEqual(o["tras_cambiar"], 200)
        self.assertEqual(o["tras_restablecer"], 400)


class Web(Base):
    def test_servidor(self):
        o = self.i.ejecutar("servidor_web")
        self.assertTrue(o["gzip"])
        self.assertEqual(o["letra"], [200, "font/woff2", True, False])
        self.assertEqual(o["raros"], [400] * 4)
        self.assertEqual(o["trozos"], [[200, None, 1024000], [206, "bytes 0-99/1024000", 100],
                                       [206, "bytes 1023900-1023999/1024000", 100], [206, "bytes 1023950-1023999/1024000", 50],
                                       [416, "bytes */1024000", 0], [200, None, 1024000]])
        self.assertEqual(o["intentos"], [5, 7])


class WhatsAppCaido(Base):
    def test_aviso(self):
        o = self.i.ejecutar("whatsapp_caido")
        for caso in ("nunca_usado", "nunca_usado_luego", "funciona", "corte", "corte_vuelve", "cae", "a_los_14",
                     "no_repite", "ya_dicho", "cae_otra_vez", "desvinculado_a_proposito"):
            self.assertEqual(o[caso], [], caso)
        self.assertIn("lleva 15 min sin funcionar", o["no_llega"][0])
        self.assertIn("lleva 16 min sin funcionar", o["reintenta"][0])
        self.assertIn("escanear el QR", o["recuerda"][0])
        self.assertEqual(o["vuelve"], ["✅ WhatsApp vuelve a funcionar. Ha estado caído 1 d 1 h."])


    def test_reinicio(self):
        o = self.i.ejecutar("whatsapp_se_reinicia")
        self.assertEqual(o["corte"], [[], []])
        self.assertEqual(o["se_arregla"], [["reiniciar"], []], "si se arregla solo, no molesta")
        self.assertEqual(o["sesion_parada"], [["reiniciar", "sesion"], []])
        for caso in ("no_basta", "docker_falla"):
            self.assertEqual((o[caso][0], len(o[caso][1])), (["reiniciar"], 1), caso)
            self.assertIn("ya lo ha reiniciado", o[caso][1][0])
        for caso in ("qr", "parado_a_proposito"):
            self.assertEqual((o[caso][0], len(o[caso][1])), ([], 1), caso)
            self.assertNotIn("ya lo ha reiniciado", o[caso][1][0])


class Hilos(Base):
    def test_no_se_pierden_cambios(self):
        o = self.i.ejecutar("cambios_a_la_vez")
        self.assertEqual((o["sistema"], o["codigos"]), (80, 80))
        self.assertEqual(o["secretos"], [str(n) for n in range(8)])
        self.assertEqual((o["a_medias"], o["permisos"], o["restos"]), (False, "0o600", []))

    def test_eufy_se_corta(self):
        o = self.i.ejecutar("eufy_se_corta")
        self.assertIn("Se cortó", o["error"])
        self.assertTrue(o["rapido"])
        self.assertEqual((o["pendientes"], o["normal"]), (0, {"v": 7}))
