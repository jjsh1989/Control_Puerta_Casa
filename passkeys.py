"""Entrar en el panel con una passkey (Face ID, huella o el PIN del dispositivo) en vez de la contraseña.

- La clave privada nunca sale del dispositivo (o de su llavero, p. ej. el de iCloud); aquí solo se guarda la
  pública, dentro de cada usuario en usuarios.json («passkeys»).
- Cada passkey vale solo para la dirección donde se creó: el navegador no la ofrece en ninguna otra página,
  así que no se puede robar con una web falsa.
- Siempre se exige que el dispositivo compruebe quién eres (cara, huella o PIN), no solo que estés delante.
- Añadir una pide la contraseña del panel. Restablecer la contraseña (administrador, recuperación o consola)
  quita las que hubiera, por si el dispositivo se ha perdido.
"""
import base64
import secrets
import threading
import time
from datetime import datetime

import cuentas

VALIDEZ = 5 * 60       # segundos para completar cada paso
MAX_POR_USUARIO = 10
MAX_RETOS = 500        # cualquiera puede pedir un reto en la página de entrada: que no se acumulen
RETOS = {}             # identificador -> {"estado", "caduca", "usuario" (o None al entrar), "sitio"}
_cerrojo = threading.Lock()


def _servidor(sitio):
    from fido2.server import Fido2Server, reject_cross_origin
    from fido2.webauthn import PublicKeyCredentialRpEntity
    if "." not in sitio and sitio != "localhost" or sitio.replace(".", "").isdigit():
        raise RuntimeError("Las passkeys solo funcionan entrando por la dirección segura (https) del panel.")

    def origen_valido(origen):  # exactamente esta dirección, sin subdominios
        from urllib.parse import urlparse
        u = urlparse(origen)
        return u.hostname == sitio and (u.scheme == "https" or (u.scheme == "http" and sitio == "localhost"))
    return Fido2Server(PublicKeyCredentialRpEntity(id=sitio, name="Puerta"), attestation="none",
                       verify_origin=origen_valido, verify_top_origin=reject_cross_origin)


def _apuntar_reto(estado, sitio, usuario=None):
    ident, ahora = secrets.token_urlsafe(18), time.time()
    with _cerrojo:
        for k in [k for k, r in RETOS.items() if r["caduca"] < ahora]:
            del RETOS[k]
        while len(RETOS) >= MAX_RETOS:
            del RETOS[next(iter(RETOS))]
        RETOS[ident] = {"estado": estado, "caduca": ahora + VALIDEZ, "usuario": usuario, "sitio": sitio}
    return ident


def _usar_reto(ident, sitio, usuario=None):
    """Cada reto sirve una sola vez, para quien lo pidió y en la dirección donde lo pidió."""
    with _cerrojo:
        r = RETOS.pop(str(ident or ""), None)
    if not r or r["caduca"] < time.time() or r["usuario"] != usuario or r["sitio"] != sitio:
        raise RuntimeError("Ha pasado demasiado tiempo. Vuelve a intentarlo.")
    return r["estado"]


def _credencial(p):
    from fido2.webauthn import AttestedCredentialData
    return AttestedCredentialData(base64.b64decode(p["clave"]))


# ---------------------------------------------------------------- gestionar las de un usuario

def listar(usuario):
    u = cuentas.buscar_usuario(usuario) or {}
    return [{k: p.get(k) for k in ("id", "nombre", "sitio", "creada", "ultimo")} for p in u.get("passkeys") or []]


def empezar_alta(usuario, sitio):
    u = cuentas.buscar_usuario(usuario)
    propias = u.get("passkeys") or []
    if len(propias) >= MAX_POR_USUARIO:
        raise RuntimeError(f"Ya tienes {MAX_POR_USUARIO} passkeys. Quita alguna que no uses.")
    opciones, estado = _servidor(sitio).register_begin(
        {"id": u["uid"].encode(), "name": usuario, "displayName": u.get("nombre") or usuario},
        credentials=[_credencial(p) for p in propias if p["sitio"] == sitio],
        resident_key_requirement="required", user_verification="required")
    return {"reto": _apuntar_reto(estado, sitio, usuario), "opciones": dict(opciones.public_key)}


def terminar_alta(usuario, sitio, reto, respuesta, nombre):
    estado = _usar_reto(reto, sitio, usuario)
    try:
        datos = _servidor(sitio).register_complete(estado, respuesta)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise RuntimeError("El dispositivo no ha confirmado la passkey. Vuelve a intentarlo.") from None
    cred = datos.credential_data
    ident = base64.urlsafe_b64encode(cred.credential_id).decode().rstrip("=")
    nombre = " ".join(str(nombre or "").split())[:40] or "Passkey"
    with cuentas._cerrojo:
        lista = cuentas.leer_usuarios()
        if any(p["id"] == ident for u in lista for p in u.get("passkeys") or []):
            raise RuntimeError("Esa passkey ya está añadida.")
        u = next(u for u in lista if u["usuario"] == usuario)
        u.setdefault("passkeys", []).append({
            "id": ident, "clave": base64.b64encode(bytes(cred)).decode(), "contador": datos.counter,
            "nombre": nombre, "sitio": sitio, "creada": datetime.now().astimezone().isoformat(timespec="seconds"),
            "ultimo": None})
        cuentas._guardar_usuarios(lista)
    return nombre


def borrar(usuario, ident):
    with cuentas._cerrojo:
        lista = cuentas.leer_usuarios()
        u = next(u for u in lista if u["usuario"] == usuario)
        quitada = next((p for p in u.get("passkeys") or [] if p["id"] == ident), None)
        if not quitada:
            raise RuntimeError("Esa passkey ya no existe.")
        u["passkeys"].remove(quitada)
        cuentas._guardar_usuarios(lista)
    return quitada["nombre"]


# ---------------------------------------------------------------- entrar

def empezar_entrada(sitio):
    """No pide el usuario: el propio dispositivo enseña las passkeys que tiene para esta dirección."""
    opciones, estado = _servidor(sitio).authenticate_begin(user_verification="required")
    return {"reto": _apuntar_reto(estado, sitio), "opciones": dict(opciones.public_key)}


def terminar_entrada(sitio, reto, respuesta):
    """Comprueba la firma y devuelve (usuario, nombre de la passkey)."""
    from fido2.webauthn import AuthenticationResponse
    estado = _usar_reto(reto, sitio)
    try:
        r = AuthenticationResponse.from_dict(respuesta)
        ident = base64.urlsafe_b64encode(r.raw_id).decode().rstrip("=")
        contador = r.response.authenticator_data.counter
    except (ValueError, TypeError, KeyError, AttributeError):
        raise RuntimeError("Respuesta no válida.") from None
    with cuentas._cerrojo:
        lista = cuentas.leer_usuarios()
        u, p = next(((u, p) for u in lista for p in u.get("passkeys") or []
                     if p["id"] == ident and p["sitio"] == sitio), (None, None))
        if not p:
            raise RuntimeError("Esa passkey ya no vale en este panel. Entra con tu contraseña.")
        try:
            _servidor(sitio).authenticate_complete(estado, [_credencial(p)], respuesta)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise RuntimeError("No se ha podido comprobar la passkey. Vuelve a intentarlo.") from None
        # las llaves físicas cuentan sus usos: si retrocede, podría ser una copia (las de iCloud o Google van a 0)
        if p.get("contador") and contador <= p["contador"]:
            raise RuntimeError("Esta passkey no es fiable (posible copia). Quítala y entra con tu contraseña.")
        p["contador"] = contador
        p["ultimo"] = datetime.now().astimezone().isoformat(timespec="seconds")
        cuentas._guardar_usuarios(lista)
    return u, p["nombre"]
