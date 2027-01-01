"""Escenarios que se ejecutan DENTRO de una instalación de prueba (ver instalacion.py).
Cada uno simula los servicios externos, hace lo que haría el panel y devuelve lo observado;
las comprobaciones están en los test_*.py. Todos los datos son ficticios."""
import itertools
import json
import os
from datetime import datetime, timezone

import cuentas
import nuki_codigos as nk

PASSWORD_COPIAS = "contraseña-de-copias-ficticia"


# ---------------------------------------------------------------- Nuki y WhatsApp simulados

class NukiSimulado:
    """Sustituye las llamadas a la API de Nuki por una lista de autorizaciones en memoria."""

    def __init__(self):
        self.auths, self.ids = [], itertools.count(100)
        n = self

        def crear_codigo(self, sid, nombre, codigo, desde, hasta, franja=None):
            n.auths.append({"id": next(n.ids), "name": nombre, "type": nk.TIPO_CODIGO_TECLADO,
                            "code": int(codigo), "enabled": True})

        def desactivar(self, sid, auth, nuevo_nombre):
            for a in n.auths:
                if a["id"] == auth["id"]:
                    a.update(enabled=False, name=nuevo_nombre[:20])

        nk.Nuki.crear_codigo = crear_codigo
        nk.Nuki.desactivar = desactivar
        nk.Nuki.autorizaciones = lambda self, sid: [dict(a) for a in n.auths]
        nk.Nuki.borrar = lambda self, sid, i: n.auths.__setitem__(slice(None), [a for a in n.auths if a["id"] != i])

    def codigo_anterior(self, cfg, persona, codigo):
        self.auths.append({"id": next(self.ids), "name": nk.nombre_auth_de(cfg, persona),
                           "type": nk.TIPO_CODIGO_TECLADO, "code": int(codigo), "enabled": True})
        return self.auths[-1]["id"]

    def activos(self):
        """Códigos que abren la puerta ahora mismo."""
        return sorted(str(a["code"]) for a in self.auths if a["enabled"])


def _config(proveedor):
    cfg = nk.cargar_config()
    cfg["nuki"].update(token="token-ficticio", smartlock_id=1)
    cfg["whatsapp"]["proveedor"] = proveedor
    cfg["destinatarios"] = [
        {"id": "ana", "nombre": "Ana", "telefono": "+34600000001", "automatico": True},
        {"id": "bea", "nombre": "Bea", "telefono": "+34600000002", "automatico": True},
    ]
    return cfg


def _estado_renovacion(persona_id):
    # las versiones anteriores a «66e41df» no apuntaban las renovaciones sin entregar
    rec = getattr(nk, "renovaciones", dict)().get(persona_id)
    return rec and {"estado": rec.get("estado"), "codigo": rec.get("codigo")}


# ---------------------------------------------------------------- renovaciones

def renovacion_envio_manual():
    """Proveedor «enlace»: el código nuevo queda preparado, pero hasta que el gestor confirma que lo ha
    enviado nadie lo tiene. El anterior tiene que seguir abriendo la puerta hasta entonces."""
    nuki = NukiSimulado()
    obs = {}
    with cuentas.en_cuenta(cuentas.CUENTA_PRINCIPAL, "gestor"):
        cfg = _config("enlace")
        ana = cfg["destinatarios"][0]
        nuki.codigo_anterior(cfg, ana, "111111")
        r = nk.renovar_codigo(cfg, nk.Nuki(cfg["nuki"]["token"]), ana, abrir=False)
        obs["nuevo"] = r["codigo"]
        obs["preparado"] = {"estado": r.get("estado"), "con_enlace": bool(r.get("enlace")),
                            "activos": nuki.activos(), "pendiente": _estado_renovacion("ana")}
        try:
            nk.confirmar_renovacion(cfg, nk.Nuki(cfg["nuki"]["token"]), ana)
            obs["confirmado"] = {"activos": nuki.activos(), "pendiente": _estado_renovacion("ana")}
        except Exception as e:
            obs["confirmado"] = {"error": str(e)}
    return obs


def renovacion_falla_un_destinatario():
    """Renovación semanal de dos personas en la que el WhatsApp de una falla: la otra se renueva normal,
    la que falla conserva su código anterior y el reintento le manda el MISMO código nuevo."""
    import waha
    nuki = NukiSimulado()
    enviados = []
    caido = {"+34600000002"}

    def enviar(cfg, telefono, texto):
        if telefono in caido:
            raise RuntimeError("WhatsApp no responde (simulado)")
        enviados.append(telefono)
    waha.enviar = enviar
    obs = {}
    with cuentas.en_cuenta(cuentas.CUENTA_PRINCIPAL, "semanal"):
        cfg = _config("waha")
        ana, bea = cfg["destinatarios"]
        nuki.codigo_anterior(cfg, ana, "111111")
        nuki.codigo_anterior(cfg, bea, "222222")
        res = nk.rotar_cuenta(cfg)
        obs["resultado"] = {k: ("error" if "error" in v else v.get("estado")) for k, v in res.items()}
        obs["tras_fallo"] = {"activos": nuki.activos(), "pendiente_bea": _estado_renovacion("bea"),
                             "pendiente_ana": _estado_renovacion("ana"), "enviados": list(enviados)}
        caido.clear()  # WhatsApp vuelve
        try:
            obs["reintento"] = {k: ("error" if "error" in v else v.get("estado"))
                                for k, v in nk.reintentar_fallidas(cfg).items()}
        except Exception as e:
            obs["reintento"] = {"error": str(e)}
        obs["tras_reintento"] = {"activos": nuki.activos(), "pendiente_bea": _estado_renovacion("bea"),
                                 "enviados": list(enviados)}
    return obs


# ---------------------------------------------------------------- copias de seguridad

def _sin_telegram():
    """Ningún administrador con Telegram: la copia se queda en el servidor y no se manda a nadie."""
    import copias
    copias.chats_admin = lambda: []


def preparar_instalacion_con_datos():
    """Una instalación en uso: una casa, un administrador, un secreto en la bóveda y la contraseña de copias."""
    import copias
    casa = cuentas.crear_cuenta("Casa de prueba")
    cuentas.crear_usuario("admin1", "Administradora", "contraseña-admin-ficticia", "admin", casa)
    cuentas.crear_usuario("gestor1", "Gestor", "contraseña-gestor-ficticia", "gestor", casa)
    cuentas.boveda_guardar("nuki_token", "token-nuki-ficticio", casa)
    copias.poner_clave(PASSWORD_COPIAS)
    return {"casa": casa}


def hacer_copia():
    import copias
    _sin_telegram()
    copias.hacer_copia("prueba")
    lista = copias.listar()
    return {"nombre": lista[0]["nombre"], "ruta": str(copias.CARPETA_COPIAS / lista[0]["nombre"])}


def copia_falla_al_escribir():
    """El disco se llena a mitad de escribir la copia: no debe quedar un archivo a medias con aspecto
    de copia buena, ni estropear la anterior, ni apuntarse como hecha."""
    import copias
    _sin_telegram()
    copias.hacer_copia("prueba")
    antes = {p.name: p.read_bytes() for p in copias.CARPETA_COPIAS.iterdir()}
    ultima_antes = copias.ajustes()["ultima"]
    os.fdopen_real = os.fdopen

    class Llena:
        def __init__(self, f):
            self.f = f

        def write(self, datos):
            self.f.write(datos[: len(datos) // 2])
            raise OSError(28, "No queda espacio en el dispositivo")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

    copias.os.fdopen = lambda fd, modo="r", *a, **k: Llena(os.fdopen_real(fd, modo, *a, **k))
    obs = {}
    try:
        copias.hacer_copia("prueba")
        obs["error"] = None
    except Exception as e:
        obs["error"] = str(e)
    copias.os.fdopen = os.fdopen_real
    despues = {p.name: p.read_bytes() for p in copias.CARPETA_COPIAS.iterdir()}
    obs["archivos_antes"] = sorted(antes)
    obs["archivos_despues"] = sorted(despues)
    obs["anteriores_intactas"] = all(despues.get(n) == b for n, b in antes.items())
    obs["ultima_igual"] = copias.ajustes()["ultima"] == ultima_antes
    obs["listadas"] = [c["nombre"] for c in copias.listar()]
    return obs


def restaurar(ruta, password):
    import copias
    r = copias.restaurar(ruta, password, destino=copias.CARPETA)
    return {"casas": r["casas"], "usuarios": r["usuarios"]}


def leer_instalacion(casa):
    """Lo que ve el panel al arrancar en esta instalación."""
    return {"usuarios": sorted(u["usuario"] for u in cuentas.leer_usuarios()),
            "casas": [c["id"] for c in cuentas.listar_cuentas()],
            "token_nuki": cuentas.boveda_leer("nuki_token", casa),
            "entra_admin": bool(cuentas.verificar_password("admin1", "contraseña-admin-ficticia"))}


# ---------------------------------------------------------------- latido (aviso si se cae el panel)

def latido():
    """El latido lleva el token y los chats de los administradores (no los de otros usuarios), y lo que
    falla dentro del panel; si la tarea del hosting deja de ejecutarse, el panel avisa una sola vez."""
    import threading
    import dispositivos
    import latido as lt
    import telegram
    casa = cuentas.crear_cuenta("Casa de prueba")
    cuentas.crear_usuario("admin1", "Administradora", "contraseña-admin-ficticia", "admin", casa)
    cuentas.crear_usuario("gestor1", "Gestor", "contraseña-gestor-ficticia", "gestor", casa)
    with cuentas.en_cuenta(casa):
        cfg = nk.cargar_config()
        cfg["telegram_avisos"] = {"admin1": {"chat": 111, "nombre": "Admin"}, "gestor1": {"chat": 222, "nombre": "G"}}
        nk.guardar_config(cfg)
    obs = {"sin_configurar": lt.latir({})}
    os.environ["PANEL_URL_ENLACES"] = "https://puerta.ejemplo.invalid"
    cuentas.boveda_guardar(dispositivos.CLAVE_BOVEDA, "secreto-ficticio", cuentas.CUENTA_SISTEMA)
    cuentas.boveda_guardar(telegram.CLAVE_TOKEN, "123456:token-de-bot-ficticio", cuentas.CUENTA_SISTEMA)
    llamadas, enviados = [], []
    dispositivos._llamar = lambda accion, **d: llamadas.append({"accion": accion, **d}) or {"vigia": 0, "ahora": 0}
    telegram.enviar = lambda chat, texto, *a, **k: enviados.append((chat, texto))

    vivo = threading.Thread(target=threading.Event().wait, daemon=True)
    vivo.start()
    parado = threading.Thread(target=lambda: None)
    parado.start()
    parado.join()
    lt.latir({"avisos": vivo, "telegram": parado}, "http://127.0.0.1:9/no-responde")
    obs["latido"] = llamadas[-1]

    t0 = 1_000_000
    obs["recien_empezado"] = lt.revisar_vigia({"vigia": 0, "ahora": t0 + 60}, t0, ahora=t0 + 60)
    obs["parado"] = lt.revisar_vigia({"vigia": t0, "ahora": t0 + 3600}, t0, ahora=t0 + 3600)
    obs["parado_otra_vez"] = lt.revisar_vigia({"vigia": t0, "ahora": t0 + 3900}, t0, ahora=t0 + 3900)
    obs["vuelve"] = lt.revisar_vigia({"vigia": t0 + 4000, "ahora": t0 + 4100}, t0, ahora=t0 + 4100)
    obs["enviados"] = enviados
    return obs


# ---------------------------------------------------------------- copia diaria recogida por un ordenador

def copia_diaria_sin_telegram():
    """Copia diaria: cuándo toca, que no se manda por Telegram si no se quiere y el aviso de recogida."""
    from datetime import datetime, timedelta
    import copias
    preparar_instalacion_con_datos()
    copias.poner_ajustes(activo=True, dia=copias.TODOS_LOS_DIAS, hora="03:30", guardar=3, telegram=False)
    zona = datetime.now().astimezone().tzinfo
    hoy = datetime(2026, 11, 25, tzinfo=zona)
    copias._guardar_ajustes(ultima=(hoy - timedelta(days=1)).replace(hour=3, minute=30).isoformat())
    obs = {"toca_antes_de_la_hora": copias.toca(hoy.replace(hour=3)),
           "toca_despues_de_la_hora": copias.toca(hoy.replace(hour=4))}
    copias._guardar_ajustes(ultima=hoy.replace(hour=3, minute=31).isoformat())
    obs["toca_ya_hecha"] = copias.toca(hoy.replace(hour=23))

    mandadas, avisos = [], []
    copias._mandar_por_telegram = lambda nombre, contenido: mandadas.append(nombre) or (1, None)
    copias.avisar_admins = avisos.append
    obs["texto"] = copias.hacer_copia("prueba")
    obs["mandadas"] = list(mandadas)

    obs["sin_ordenador"] = copias.revisar_recogida()
    marca = copias.CARPETA_COPIAS / copias.MARCA_RECOGIDA
    ahora = datetime.now().astimezone()
    marca.write_text((ahora - timedelta(days=3)).isoformat())
    obs["recogida"] = copias.ajustes()["recogida"]
    obs["retrasada"] = copias.revisar_recogida()
    obs["retrasada_otra_vez"] = copias.revisar_recogida()
    marca.write_text(ahora.isoformat())
    obs["vuelve"] = copias.revisar_recogida()
    obs["avisos"] = len(avisos)
    copias.poner_ajustes(telegram=True)
    copias.hacer_copia("prueba")
    obs["mandadas_con_telegram"] = len(mandadas)
    return obs


# ---------------------------------------------------------------- WhatsApp sin «en línea» permanente

def whatsapp_invisible():
    """La sesión de WAHA se configura para no marcarse «en línea», conservando el resto de su configuración,
    solo una vez; y tras enviar un mensaje el número vuelve a «desconectado»."""
    import waha
    sesion = {"name": waha.WAHA_SESION, "status": "WORKING",
              "config": {"webhooks": [{"url": "http://ejemplo.invalid"}], "noweb": {"store": {"enabled": True}}}}
    llamadas = []

    def api(metodo, ruta, cuerpo=None, **k):
        llamadas.append((metodo, ruta, cuerpo))
        if metodo == "GET" and ruta.startswith("/api/sessions/"):
            return 200, sesion
        if metodo == "PUT":
            sesion["config"] = cuerpo["config"]
        return 200, {}
    waha._api = api
    waha.asegurar_listo = lambda *a, **k: None
    obs = {"primera": waha.asegurar_invisible(), "config": sesion["config"], "segunda": waha.asegurar_invisible()}
    del llamadas[:]
    waha.enviar({}, "+34 600 000 000", "hola")
    obs["envio"] = [(m, r, c) for m, r, c in llamadas]
    return obs


# ---------------------------------------------------------------- foco automático del panel

def whatsapp_caido():
    """Avisa a los 15 minutos, no repite, recuerda al día siguiente y dice cuándo vuelve."""
    import copias
    import extras
    import waha
    cuentas.crear_cuenta("Casa")
    llega, textos = [1], []

    def avisar(texto):
        textos.append(texto)
        return llega[0]
    copias.avisar_admins = avisar
    waha._api = lambda *a, **k: (200, {})
    t0, m = 1_800_000_000, 60
    r = {}

    def pasa(nombre, estado, minuto):
        textos.clear()
        extras.revisar_whatsapp(estado, t0 + minuto * m)
        r[nombre] = list(textos)
    pasa("nunca_usado", "SCAN_QR_CODE", 0)
    pasa("nunca_usado_luego", "SCAN_QR_CODE", 100)
    pasa("funciona", "WORKING", 101)
    pasa("corte", "STARTING", 110)
    pasa("corte_vuelve", "WORKING", 118)
    pasa("cae", "STARTING", 200)
    pasa("a_los_14", "FAILED", 214)
    llega[0] = 0
    pasa("no_llega", "FAILED", 215)
    llega[0] = 1
    pasa("reintenta", "FAILED", 216)
    pasa("no_repite", "FAILED", 300)
    pasa("recuerda", "SCAN_QR_CODE", 216 + 1440)
    pasa("vuelve", "WORKING", 200 + 1500)
    pasa("ya_dicho", "WORKING", 1702)
    pasa("cae_otra_vez", "NO_RESPONDE", 2000)
    waha.cerrar_sesion()
    pasa("desvinculado_a_proposito", "SCAN_QR_CODE", 2100)
    return r


def whatsapp_se_reinicia():
    """A los 10 minutos lo reinicia una sola vez; solo avisa si no basta."""
    import copias
    import extras
    import waha
    cuentas.crear_cuenta("Casa")
    textos, acciones, contenedor, falla = [], [], ["running"], [False]
    copias.avisar_admins = lambda t: textos.append(t) or 1

    def accion(a):
        acciones.append(a)
        if falla[0]:
            raise RuntimeError("Docker no responde")
    waha.accion_contenedor = accion
    waha.iniciar_sesion = lambda: acciones.append("sesion")
    waha.estado_contenedor = lambda: contenedor[0]
    t0 = 1_800_000_000

    def caida(*pasos):
        """pasos: (minuto, estado). Empieza y termina funcionando."""
        textos.clear()
        acciones.clear()
        for minuto, estado in ((0, "WORKING"), *pasos):
            extras.revisar_whatsapp(estado, t0 + minuto * 60)
            try:
                extras.arreglar_whatsapp(estado, t0 + minuto * 60)
            except RuntimeError:
                pass
        r = [list(acciones), list(textos)]
        extras.revisar_whatsapp("WORKING", t0 + 90000)
        return r
    r = {"corte": caida((1, "STARTING"), (9, "STARTING"), (10, "WORKING")),
         "se_arregla": caida((1, "STARTING"), (11, "FAILED"), (12, "WORKING")),
         "sesion_parada": caida((1, "STARTING"), (11, "FAILED"), (12, "STOPPED"), (13, "WORKING")),
         "no_basta": caida((1, "FAILED"), (11, "FAILED"), (12, "STARTING"), (16, "STARTING"), (40, "FAILED")),
         "qr": caida((1, "SCAN_QR_CODE"), (11, "SCAN_QR_CODE"), (16, "SCAN_QR_CODE"))}
    contenedor[0] = "exited"
    r["parado_a_proposito"] = caida((1, "NO_RESPONDE"), (11, "NO_RESPONDE"), (16, "NO_RESPONDE"))
    contenedor[0], falla[0] = "running", True
    r["docker_falla"] = caida((1, "FAILED"), (11, "STARTING"), (12, "STARTING"), (16, "STARTING"))
    return r


def foco_automatico():
    """Con la opción activada, de noche el panel enciende el foco al detectar movimiento; de día o sin la
    opción, no. Los interruptores rápidos solo cambian los ajustes permitidos."""
    from datetime import datetime, timedelta, timezone
    import camara
    sn = "CAMARAFICTICIA01"
    c = camara.CLIENTE
    c.dispositivos[sn] = {"nombre": "Calle", "camara": True}
    c.props[sn] = {"light": False, "lightSettingsMotionTriggeredTimer": 60, "motionDetection": True,
                   "autoNightvision": True, "enabled": True}
    c.meta[sn] = {k: {"writeable": True, "type": "boolean"} for k in ("light", "motionDetection", "autoNightvision", "enabled")}
    c.meta[sn]["lightSettingsMotionTriggeredTimer"] = {"writeable": True, "type": "number"}
    ordenes = []

    def comando(orden, **k):
        ordenes.append((orden, k.get("name"), k.get("value")))
        if orden == "device.set_property":
            c.props[sn][k["name"]] = k["value"]
    c.comando = comando
    camara.FOCO._esperar = lambda sn: None
    noche = datetime(2026, 12, 8, 22, tzinfo=timezone.utc)
    dia = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
    obs = {"sin_opcion": camara.foco_por_movimiento(sn, noche)}
    camara.asignar(sn, luz_auto=True)
    camara.poner_ubicacion(36.72, -4.42)
    obs["de_dia"] = camara.foco_por_movimiento(sn, dia)
    obs["de_noche"] = camara.foco_por_movimiento(sn, noche)
    obs["ordenes"] = list(ordenes)
    obs["ubicacion"] = camara.texto_ubicacion(datetime(2026, 12, 8, 12, tzinfo=timezone(timedelta(hours=1))))
    obs["rapidos"] = camara.capacidades(sn)["rapidos"]
    obs["texto"] = camara.accion(sn, "rapido", {"clave": "autoNightvision", "on": False})
    try:
        camara.accion(sn, "rapido", {"clave": "enabled", "on": False})
        obs["no_permitido"] = "aceptado"
    except RuntimeError as e:
        obs["no_permitido"] = str(e)
    obs["manual"] = camara.accion(sn, "foco", False)
    obs["pendiente"] = sn in camara.FOCO.apagar_en
    return obs


def camara_sin_confirmar():
    """Una cámara con mala conexión recibe la orden pero no siempre la aplica: el panel la repite una vez,
    avisa si no la confirma y cuenta los cambios que la cámara hace por su cuenta."""
    import camara
    camara.ESPERA_CONFIRMAR = 0.3
    sn = "CAMARAFICTICIA02"
    c = camara.CLIENTE
    c.dispositivos[sn] = {"nombre": "Calle", "camara": True}
    c.props[sn] = {"light": False, "motionDetection": True, "lightSettingsMotionTriggered": True, "autoNightvision": True}
    c.meta[sn] = {k: {"writeable": True, "type": "boolean"} for k in c.props[sn]}
    ordenes, ignorar = [], {"n": 0}

    def comando(orden, **k):
        ordenes.append(k.get("name"))
        if ignorar["n"] > 0:
            ignorar["n"] -= 1  # la cámara la recibe pero no la aplica
            return {}
        c.props[sn][k["name"]] = k["value"]
        if k["name"] == "motionDetection" and not k["value"]:
            c.props[sn]["lightSettingsMotionTriggered"] = False  # como la cámara real
    c.comando = comando
    obs = {}
    ignorar["n"] = 1
    obs["segunda_vez"] = camara.accion(sn, "rapido", {"clave": "autoNightvision", "on": False})
    obs["ordenes_segunda"] = list(ordenes)
    ignorar["n"] = 5
    try:
        camara.accion(sn, "rapido", {"clave": "autoNightvision", "on": True})
        obs["nunca"] = "aceptado"
    except RuntimeError as e:
        obs["nunca"] = str(e)
    obs["valor_tras_fallo"] = c.props[sn]["autoNightvision"]
    ignorar["n"] = 0
    obs["deteccion"] = camara.accion(sn, "rapido", {"clave": "motionDetection", "on": False})
    ignorar["n"] = 5
    try:
        camara.accion(sn, "foco", True)
        obs["foco"] = "aceptado"
    except RuntimeError as e:
        obs["foco"] = str(e)
    return obs


# ---------------------------------------------------------------- datos compartidos entre hilos

def cambios_a_la_vez():
    """Muchos hilos cambian a la vez los ajustes comunes, el estado y la bóveda: no se pierde ningún cambio."""
    import threading
    casa = cuentas.crear_cuenta("Casa de prueba")

    def trabajar(n):
        with cuentas.en_cuenta(casa):
            for i in range(10):
                with cuentas.editar_sistema() as s:
                    s.setdefault("prueba", {})[f"{n}-{i}"] = 1
                nk.apuntar_codigo(f"{n}{i}", {"id": "p", "nombre": "P"}, "fijo", "x", datetime.now(timezone.utc), None)
            cuentas.boveda_guardar(f"clave{n}", str(n))
    hilos = [threading.Thread(target=trabajar, args=(n,)) for n in range(8)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    try:
        with cuentas.editar_sistema() as s:
            s["a_medias"] = True
            raise RuntimeError("fallo a mitad")
    except RuntimeError:
        pass
    with cuentas.en_cuenta(casa):
        return {"sistema": len(cuentas.leer_sistema()["prueba"]), "codigos": len(nk.historial_codigos()),
                "secretos": [cuentas.boveda_leer(f"clave{n}") for n in range(8)],
                "a_medias": "a_medias" in cuentas.leer_sistema(),
                "permisos": oct(cuentas.RUTA_SISTEMA.stat().st_mode & 0o777),
                "restos": [p.name for p in cuentas.DATOS.rglob("*.tmp")]}


def eufy_se_corta():
    """Si se corta la conexión con las cámaras, la orden en curso falla enseguida y no deja nada apuntado."""
    import threading
    import time
    import camara
    c = camara.Cliente()
    c._enviar = lambda m: threading.Timer(0.2, lambda: [ev.set() for ev, _ in list(c.pendientes.values())]).start()
    t0 = time.time()
    try:
        c.comando("device.x", timeout=20)
        error = ""
    except RuntimeError as e:
        error = str(e)
    obs = {"error": error, "rapido": time.time() - t0 < 5, "pendientes": len(c.pendientes)}
    c._mensaje({"type": "result", "messageId": "llega-tarde", "success": True})  # no debe romper la conexión
    c._enviar = lambda m: c._mensaje({"type": "result", "messageId": m["messageId"], "success": True, "result": {"v": 7}})
    obs["normal"] = c.comando("device.x")
    return obs


# ---------------------------------------------------------------- servidor web y passkeys

def _servidor_web():
    import http.client
    import threading
    import panel
    panel.time.sleep = lambda s: None
    servidor = panel.ThreadingHTTPServer(("127.0.0.1", 0), panel.Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None, host="puerta.prueba.ts.net", **cabeceras):
        con = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=20)
        datos = cuerpo if isinstance(cuerpo, (bytes, type(None))) else json.dumps(cuerpo).encode()
        con.request(metodo, ruta, datos, {"Host": host, **cabeceras})
        r = con.getresponse()
        crudo = r.read()
        try:
            crudo = json.loads(crudo)
        except ValueError:
            pass
        return r.status, dict(r.getheaders()), crudo

    def entrar(usuario, password):
        _, cab, _ = pedir("POST", "/api/entrar", {"usuario": usuario, "password": password})
        return sesion(cab)

    def sesion(cab):
        galleta = cab["Set-Cookie"].split(";")[0]
        yo = pedir("GET", "/api/yo", Cookie=galleta)[2]["resultado"]
        return {"Cookie": galleta, "X-CSRF": yo["csrf"]}, yo["usuario"]
    return pedir, entrar, sesion


def servidor_web():
    import gzip
    import threading
    import camara
    casa = cuentas.crear_cuenta("Casa de prueba")
    cuentas.crear_usuario("admin1", "Admin", "contraseña-ficticia", "admin", casa)
    pedir, entrar, _ = _servidor_web()
    obs = {}
    _, _, entera = pedir("GET", "/")
    _, cab, comprimida = pedir("GET", "/", **{"Accept-Encoding": "gzip, br"})
    obs["gzip"] = cab.get("Content-Encoding") == "gzip" and gzip.decompress(comprimida) == entera
    est, cab, letra = pedir("GET", "/fuentes/hanken.woff2")
    obs["letra"] = [est, cab["Content-Type"], letra[:4] == b"wOF2", "no-store" in cab["Cache-Control"]]
    obs["raros"] = [pedir("POST", "/api/entrar", c)[0] for c in (b"[1]", b"no-json", {"usuario": 5}, {"password": ["x"]})]
    c, _ = entrar("admin1", "contraseña-ficticia")
    contenido = bytes(range(256)) * 4000
    (camara.carpeta(casa) / "a1.mp4").write_bytes(contenido)

    def trozo(rango):
        est, cab, datos = pedir("GET", "/api/camara/archivo/a1.mp4?csrf=" + c["X-CSRF"], Cookie=c["Cookie"], **({"Range": rango} if rango else {}))
        return est, cab.get("Content-Range"), len(datos) if isinstance(datos, bytes) else datos
    obs["trozos"] = [trozo(r) for r in (None, "bytes=0-99", "bytes=1023900-", "bytes=-50", "bytes=9999999-", "bytes=-")]
    # muchos intentos a la vez no se saltan el límite
    estados = []
    hilos = [threading.Thread(target=lambda: estados.append(
        pedir("POST", "/api/entrar", {"usuario": "admin1", "password": "mala"})[0])) for _ in range(12)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    obs["intentos"] = [estados.count(401), estados.count(429)]
    return obs


class _Dispositivo:
    """Un móvil de mentira que crea y usa una passkey."""

    def __init__(self, sitio):
        from cryptography.hazmat.primitives.asymmetric import ec
        self.sitio, self.privada, self.ident = sitio, ec.generate_private_key(ec.SECP256R1()), os.urandom(16)

    @staticmethod
    def b64(b):
        import base64
        return base64.urlsafe_b64encode(b).decode().rstrip("=")

    def _cliente(self, tipo, reto, origen):
        return json.dumps({"type": tipo, "challenge": reto, "origin": origen or f"https://{self.sitio}",
                           "crossOrigin": False}).encode()

    def _datos(self, banderas, contador=0):
        import hashlib
        return hashlib.sha256(self.sitio.encode()).digest() + bytes([banderas]) + contador.to_bytes(4, "big")

    def crear(self, opciones):
        from fido2 import cbor
        from fido2.cose import ES256
        clave = cbor.encode(dict(ES256.from_cryptography_key(self.privada.public_key())))
        datos = self._datos(0x45) + bytes(16) + len(self.ident).to_bytes(2, "big") + self.ident + clave
        return {"id": self.b64(self.ident), "rawId": self.b64(self.ident), "type": "public-key", "response": {
            "clientDataJSON": self.b64(self._cliente("webauthn.create", opciones["challenge"], None)),
            "attestationObject": self.b64(cbor.encode({"fmt": "none", "attStmt": {}, "authData": datos}))}}

    def firmar(self, opciones, banderas=0x05, origen=None, contador=0):
        import hashlib
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        cliente, datos = self._cliente("webauthn.get", opciones["challenge"], origen), self._datos(banderas, contador)
        firma = self.privada.sign(datos + hashlib.sha256(cliente).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": self.b64(self.ident), "rawId": self.b64(self.ident), "type": "public-key", "response": {
            "clientDataJSON": self.b64(cliente), "authenticatorData": self.b64(datos), "signature": self.b64(firma)}}


def entrar_con_passkey():
    casa = cuentas.crear_cuenta("Casa de prueba")
    cuentas.crear_usuario("admin1", "Admin", "contraseña-ficticia", "admin", casa)
    cuentas.crear_usuario("gestor1", "Gestor", "contraseña-gestor", "gestor", casa)
    pedir, entrar, sesion = _servidor_web()
    movil, obs = _Dispositivo("puerta.prueba.ts.net"), {}
    c, _ = entrar("gestor1", "contraseña-gestor")
    obs["sin_sesion"] = pedir("POST", "/api/passkey/alta", {"password": "contraseña-gestor"})[0]
    obs["password_mala"] = pedir("POST", "/api/passkey/alta", {"password": "otra"}, **c)[0]
    alta = pedir("POST", "/api/passkey/alta", {"password": "contraseña-gestor"}, **c)[2]["resultado"]
    obs["exige_comprobar"] = alta["opciones"]["authenticatorSelection"]["userVerification"]
    otro, _ = entrar("admin1", "contraseña-ficticia")  # el reto de un usuario no le sirve a otro
    obs["reto_de_otro"] = pedir("POST", "/api/passkey/alta/fin", {"reto": alta["reto"], "respuesta": movil.crear(alta["opciones"])}, **otro)[0]
    alta = pedir("POST", "/api/passkey/alta", {"password": "contraseña-gestor"}, **c)[2]["resultado"]
    obs["alta"] = pedir("POST", "/api/passkey/alta/fin", {"reto": alta["reto"], "nombre": "Mi móvil",
                                                         "respuesta": movil.crear(alta["opciones"])}, **c)[0]
    lista = pedir("GET", "/api/passkeys", **c)[2]["resultado"]
    obs["lista"] = [sorted(p) for p in lista]

    def probar(host="puerta.prueba.ts.net", quien=movil, repetir=False, **k):
        r = pedir("POST", "/api/passkey/inicio", {}, host=host)[2]["resultado"]
        envio = {"reto": r["reto"], "respuesta": quien.firmar(r["opciones"], **k)}
        est, cab, _ = pedir("POST", "/api/passkey/entrar", envio, host=host)
        if repetir:
            return pedir("POST", "/api/passkey/entrar", envio, host=host)[0]
        return [est, sesion(cab)[1] if est == 200 else None]
    obs["entra"] = probar()
    obs["repetida"] = probar(repetir=True)
    obs["sin_comprobar_persona"] = probar(banderas=0x01)[0]
    obs["web_falsa"] = probar(origen="https://puerta-falsa.example")[0]
    obs["otra_direccion"] = probar(host="otra.prueba.ts.net")[0]
    impostor = _Dispositivo("puerta.prueba.ts.net")
    impostor.ident = movil.ident  # conoce el identificador, pero no la clave
    obs["firma_falsa"] = probar(quien=impostor)[0]
    obs["desconocida"] = probar(quien=_Dispositivo("puerta.prueba.ts.net"))[0]
    obs["por_ip"] = pedir("POST", "/api/passkey/inicio", {}, host="127.0.0.1")[0]
    obs["contador"] = [probar(contador=5)[0], probar(contador=5)[0], probar(contador=6)[0]]
    # la contraseña cambiada por uno mismo las conserva; restablecida por el administrador, las quita
    cuentas.cambiar_password("gestor1", "contraseña-nueva-1")
    obs["tras_cambiar"] = probar(contador=7)[0]
    pedir("POST", "/api/admin/usuario/gestor1/password", {"password": "contraseña-nueva-2"}, **otro)
    obs["tras_restablecer"] = probar(contador=8)[0]
    return obs
