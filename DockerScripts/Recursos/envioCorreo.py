# EnvioCorreo.py  (MERGE v1 + v2, compatible hacia atrás)
import os
import json
import smtplib
import importlib.util
from pathlib import Path
from email.message import EmailMessage
import sys
from typing import Callable, Tuple, List, Optional

# ===== Selector de ámbito (cambia a "Server" al desplegar) =====
Ambito = "Local"   # "Local" | "Server"
# ===============================================================

# Ruta del archivo de configuración (una línea activa)
ArchivoConfiguracion: str = os.getenv(
    "CONFIG_CORREO",
    (
        str(Path(__file__).parent / "ConfigCorreo.json")
        if not Path(r"C:\Users\edson\OneDrive\Escritorio\Curso MVC\ProcesamientoData\ConfigCorreo.json").exists()
        else r"C:\Users\edson\OneDrive\Escritorio\Curso MVC\ProcesamientoData\ConfigCorreo.json"
    )
)

# ---------- Utilidades de configuración / logger ----------


def CargarJson(ruta: str) -> dict:
    ruta_path = Path(ruta)
    if not ruta_path.exists():
        raise FileNotFoundError(
            f"Archivo de configuración no encontrado: {ruta}")
    with ruta_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def ObtenerConfiguracion(ambito_valor: str) -> Tuple[dict, dict]:
    cfg = CargarJson(ArchivoConfiguracion)
    if ambito_valor not in cfg:
        raise RuntimeError(
            f"No existe el bloque de configuración: {ambito_valor}")
    bloque = cfg[ambito_valor]
    correo_cfg = bloque.get("Email", {}) or {}
    rutas_cfg = bloque.get("Paths", {}) or {}
    return correo_cfg, rutas_cfg


def CargarLogger(ruta_modulo_logger: str) -> Callable:
    ruta = Path(ruta_modulo_logger)
    if not ruta.exists():
        raise FileNotFoundError(
            f"Archivo de logger no encontrado: {ruta_modulo_logger}")

    spec = importlib.util.spec_from_file_location("LoggerFile", str(ruta))
    module = importlib.util.module_from_spec(spec)
    loader = spec.loader
    assert loader is not None
    loader.exec_module(module)  # type: ignore

    # buscar cualquiera de las firmas conocidas para máxima compatibilidad
    candidatos = ["registrar_log", "RegistrarLog",
                  "registrarLog", "Registrar", "registrar"]
    for nombre in candidatos:
        fn = getattr(module, nombre, None)
        if callable(fn):
            return fn

    # si no encontramos ninguna firma conocida fallamos con AttributeError
    raise AttributeError(
        "El módulo logger no expone ninguna función conocida: registrar_log / RegistrarLog / registrarLog / Registrar"
    )


def Registrar(registrar_fn: Optional[Callable], ruta_log: str, proceso: str, estado: str, codigo_proceso: str, mensaje: str, usuario: str = "mailer") -> None:
    if registrar_fn is None:
        return

    try:
        # Intentar llamada con parámetros nombrados
        registrar_fn(ruta_log, proceso, estado,
                     codigo_proceso, mensaje, usuario=usuario)
    except TypeError:
        try:
            # Fallback: llamar posicional
            registrar_fn(ruta_log, proceso, estado, codigo_proceso, mensaje)
        except Exception:
            pass
    except Exception:
        pass


# ---------- Helpers de SMTP / correo ----------
def ObtenerCredencialesYParametros(correo_cfg: dict) -> Tuple[Optional[str], Optional[str], str, int]:
    usuario = os.getenv("GMAIL_USER") or correo_cfg.get("user")
    contrasena = (os.getenv("GMAIL_APP_PASSWORD")
                  or correo_cfg.get("app_password") or "")
    contrasena = contrasena.replace(" ", "")
    servidor = correo_cfg.get("smtp_host", "smtp.gmail.com")
    puerto = int(correo_cfg.get("smtp_port", 587))
    return usuario, contrasena, servidor, puerto


def CrearSMTP(servidor: str, puerto: int, usuario: str, contrasena: str) -> smtplib.SMTP:
    if puerto == 465:
        smtp = smtplib.SMTP_SSL(servidor, puerto, timeout=30)
        smtp.login(usuario, contrasena)
        return smtp

    smtp = smtplib.SMTP(servidor, puerto, timeout=30)
    smtp.ehlo()
    smtp.starttls()
    smtp.ehlo()
    smtp.login(usuario, contrasena)
    return smtp


def ConstruirMensaje(de: str, para: str, asunto: str, cuerpo: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = de
    msg["To"] = para
    msg["Subject"] = asunto
    msg.set_content(cuerpo)
    return msg


# ---------- API principal ----------
def EnviarCorreo(destinatario_lista: List[str], asunto: str, cuerpo: str, codigo_proceso: str) -> Tuple[int, int]:
    registrar_fn = None
    ruta_log = None
    usuario = None

    try:
        correo_cfg, rutas_cfg = ObtenerConfiguracion(Ambito)
        ruta_modulo_logger = rutas_cfg.get("RutaModuloLogger")
        ruta_log = rutas_cfg.get("RutaArchivoLog")
        if ruta_modulo_logger:
            try:
                registrar_fn = CargarLogger(ruta_modulo_logger)
            except Exception as e:
                # error sin interrumpir el flujo
                print(
                    f"[EnvioCorreo] No se pudo cargar Logger: {e}", file=sys.stderr)

        usuario, contrasena, servidor, puerto = ObtenerCredencialesYParametros(
            correo_cfg)
        if not usuario or not contrasena:
            # registrar con la función Registrar
            Registrar(registrar_fn, ruta_log, "EnvioCorreo", "ERROR", codigo_proceso,
                      "Faltan credenciales (GMAIL_USER/GMAIL_APP_PASSWORD o app_password)")
            raise RuntimeError("Credenciales faltantes para envío de correo")

        # registrar inicio
        Registrar(registrar_fn, ruta_log, "EnvioCorreo", "INICIO", codigo_proceso,
                  f"Dest={len(destinatario_lista)} Asunto='{asunto[:120]}'", usuario)

        enviados_ok = 0
        enviados_err = 0
        smtp = None
        try:
            smtp = CrearSMTP(servidor, puerto, usuario, contrasena)
            for destinatario in destinatario_lista:
                try:
                    mensaje = ConstruirMensaje(
                        usuario, destinatario, asunto, cuerpo)
                    smtp.send_message(mensaje)
                    Registrar(registrar_fn, ruta_log, "EnvioCorreo", "OK", codigo_proceso,
                              f"Enviado a {destinatario}", usuario)
                    enviados_ok += 1
                except Exception as ex_det:
                    Registrar(registrar_fn, ruta_log, "EnvioCorreo", "ERROR", codigo_proceso,
                              f"{destinatario}: {ex_det}", usuario)
                    enviados_err += 1
        finally:
            try:
                if smtp:
                    smtp.quit()
            except Exception:
                pass

        Registrar(registrar_fn, ruta_log, "EnvioCorreo", "FIN", codigo_proceso,
                  f"OK={enviados_ok} ERR={enviados_err}", usuario)
        return enviados_ok, enviados_err

    except Exception as ex:
        try:
            Registrar(registrar_fn, ruta_log, "EnvioCorreo", "ERROR", codigo_proceso,
                      f"SMTP general: {ex}", usuario or "mailer")
        except Exception:
            pass
        raise
