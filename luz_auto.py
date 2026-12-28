"""Foco automático: de noche, el panel enciende el foco de la cámara cuando ella detecta movimiento.

La cámara ya sabe encender su foco sola con el movimiento, pero a veces no lo hace (sobre todo
cuando se reinicia o mientras el panel tiene su directo abierto para guardar los segundos de antes
de cada aviso). El panel sí recibe la detección, así que, si se activa esta opción, enciende él el
foco y lo apaga pasado el tiempo elegido en la cámara («Tiempo encendido tras el movimiento»).

Solo de noche: entre la puesta y la salida del sol, calculadas para la ubicación de la casa
(por defecto, el centro de la península). No se apaga un foco que alguien encendió a mano.
"""
import math
import threading
import time
from datetime import datetime, timedelta, timezone

UBICACION_DEFECTO = (40.42, -3.70)
MARGEN_MIN = 20          # minutos antes de la puesta y después de la salida que ya cuentan como noche
SEGUNDOS_DEFECTO = 60
TIPOS = ("Movimiento", "Persona", "Persona desconocida", "Alguien merodeando")


def sol(dia, lat, lon):
    """Salida y puesta del sol (en UTC) para una fecha. None si ese día no sale o no se pone."""
    n = dia.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    ecuacion = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                         - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(decl)) - math.tan(la) * math.tan(decl)
    if not -1 <= x <= 1:
        return None
    h = math.degrees(math.acos(x))
    base = datetime(dia.year, dia.month, dia.day, tzinfo=timezone.utc)
    return (base + timedelta(minutes=720 - 4 * (lon + h) - ecuacion),
            base + timedelta(minutes=720 - 4 * (lon - h) - ecuacion))


def es_de_noche(ahora=None, ubicacion=None):
    ahora = (ahora or datetime.now(timezone.utc)).astimezone(timezone.utc)
    lat, lon = ubicacion or UBICACION_DEFECTO
    s = sol(ahora.date(), lat, lon)
    if s is None:
        return False
    salida, puesta = s
    margen = timedelta(minutes=MARGEN_MIN)
    return ahora < salida + margen or ahora > puesta - margen


INTENTOS_APAGAR, REINTENTO_APAGAR = 5, 60  # si la cámara no obedece al apagar


class Foco:
    """Lleva la cuenta de los focos que ha encendido el panel y los apaga a su hora.
    encender(sn) / apagar(sn) son las órdenes reales a la cámara; encendido(sn) dice si está encendido."""

    def __init__(self, encender, apagar, encendido, segundos, log=print):
        self._encender, self._apagar, self._encendido, self._segundos, self._log = \
            encender, apagar, encendido, segundos, log
        self.apagar_en = {}  # sn -> hora a la que el panel apagará el foco que encendió él
        self._cerrojo = threading.Lock()

    def movimiento(self, sn, ahora=None):
        """Devuelve True si ha encendido (o alargado) el foco."""
        ahora = ahora or time.time()
        with self._cerrojo:
            nuestro = sn in self.apagar_en
            if self._encendido(sn) and not nuestro:
                return False  # encendido a mano o por la propia cámara: no se toca
            fin = ahora + (self._segundos(sn) or SEGUNDOS_DEFECTO)
            self.apagar_en[sn] = fin
        if not nuestro:
            try:
                self._encender(sn)
            except Exception as e:
                with self._cerrojo:
                    self.apagar_en.pop(sn, None)
                self._log(f"Foco automático: no se pudo encender ({e})")
                return False
            threading.Thread(target=self._esperar, args=(sn,), daemon=True).start()
        return True

    def manual(self, sn):
        """Alguien ha encendido o apagado el foco a mano: el panel deja de ocuparse de él."""
        with self._cerrojo:
            self.apagar_en.pop(sn, None)

    def toca_apagar(self, sn, ahora=None):
        """Si ya es la hora, lo quita de la lista y devuelve True; si no, devuelve los segundos que faltan
        (o None si el panel ya no se ocupa de ese foco)."""
        ahora = ahora or time.time()
        with self._cerrojo:
            fin = self.apagar_en.get(sn)
            if fin is None:
                return None
            if ahora >= fin:
                del self.apagar_en[sn]
                return True
            return fin - ahora

    def _esperar(self, sn):
        fallos = 0
        while True:
            r = self.toca_apagar(sn)
            if r is None:
                return
            if r is True:
                try:
                    self._apagar(sn)
                except Exception as e:
                    fallos += 1
                    self._log(f"Foco automático: no se pudo apagar ({e})"
                              + (f"; se reintenta en {REINTENTO_APAGAR} s" if fallos < INTENTOS_APAGAR else ""))
                    if fallos < INTENTOS_APAGAR:  # sigue siendo cosa del panel: que no se quede encendido
                        with self._cerrojo:
                            self.apagar_en.setdefault(sn, time.time() + REINTENTO_APAGAR)
                        continue
                return
            time.sleep(min(r, 30))
