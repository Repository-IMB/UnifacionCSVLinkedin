# main.py
import os
import asyncio
import json
import traceback
from typing import List, Optional, Tuple, Any
from pathlib import Path
from fastapi import FastAPI, BackgroundTasks

from DockerScripts.UnificacionCSVLinkedin.mergeCSV import (
    DEFAULT_INPUT,
    DEFAULT_OUTPUT,
    RegistrarLog,
    UnificarCsvCarpeta,
)
from DockerScripts.Recursos.envioCorreo import EnviarCorreo, ArchivoConfiguracion
from datetime import datetime, timedelta
import pytz

app = FastAPI(title="CSV Merger")


@app.get("/")
def Raiz():
    return {"ok": True, "info": "POST /merge para concatenar"}


@app.post("/merge")
def Unir(
    background_tasks: BackgroundTasks,
    input_folder: str = DEFAULT_INPUT,
    output_file: str = DEFAULT_OUTPUT,
    overwrite: bool = False,
):
    RutaSalida = Path(output_file)
    if overwrite and RutaSalida.exists() and RutaSalida.is_file():
        RutaSalida.unlink()

    background_tasks.add_task(UnificarCsvCarpeta, input_folder, output_file)

    return {
        "message": "merge started",
        "input": str(input_folder),
        "output_dir": str(output_file),  # directorio base
    }


# ----------------- ORQUESTADOR ADICIONAL -----------------
def NormalizarResultado(Resultado: Any) -> dict:
    # Normaliza la salida de UnificarCsvCarpeta (tupla o dict) a un dict conocido.
    Ruta = ""
    Backup = None
    ArchivosUnificados: List[str] = []
    ArchivosIgnorados: List[str] = []
    Errores: List[str] = []
    TotalFilas = 0
    MissingDirs: List[str] = []
    LogWriteOk = True

    if Resultado is None:
        return {
            "ruta": Ruta,
            "backup": Backup,
            "archivos_unificados": ArchivosUnificados,
            "archivos_ignorados": ArchivosIgnorados,
            "errores": Errores,
            "total_filas": TotalFilas,
            "missing_dirs": MissingDirs,
            "log_write_ok": LogWriteOk,
        }

    if isinstance(Resultado, (list, tuple)):
        try:
            Ruta = Resultado[0] if len(Resultado) > 0 else Ruta
            Backup = Resultado[1] if len(Resultado) > 1 else Backup
            ArchivosUnificados = list(Resultado[2]) if len(
                Resultado) > 2 and Resultado[2] is not None else ArchivosUnificados
            ArchivosIgnorados = list(Resultado[3]) if len(
                Resultado) > 3 and Resultado[3] is not None else ArchivosIgnorados
            Errores = list(Resultado[4]) if len(
                Resultado) > 4 and Resultado[4] is not None else Errores
            TotalFilas = int(Resultado[5]) if len(
                Resultado) > 5 and Resultado[5] is not None else TotalFilas
            MissingDirs = list(Resultado[6]) if len(
                Resultado) > 6 and Resultado[6] is not None else MissingDirs
            LogWriteOk = bool(Resultado[7]) if len(
                Resultado) > 7 and Resultado[7] is not None else LogWriteOk
        except Exception:
            try:
                Ruta = str(Resultado[0])
            except Exception:
                Ruta = ""
    elif isinstance(Resultado, dict):
        Ruta = Resultado.get("ruta") or Resultado.get("ruta_generada") or Ruta
        Backup = Resultado.get("backup") or Resultado.get(
            "backup_creado") or Backup
        ArchivosUnificados = Resultado.get(
            "archivos_unificados") or ArchivosUnificados
        ArchivosIgnorados = Resultado.get(
            "archivos_ignorados") or ArchivosIgnorados
        Errores = Resultado.get("errores") or Errores
        TotalFilas = Resultado.get("total_filas") or Resultado.get(
            "total_registros") or TotalFilas
        MissingDirs = Resultado.get("missing_dirs") or MissingDirs
        LogWriteOk = Resultado.get(
            "log_write_ok") if "log_write_ok" in Resultado else LogWriteOk

    ArchivosUnificados = [
        str(x) for x in ArchivosUnificados] if ArchivosUnificados else []
    ArchivosIgnorados = [
        str(x) for x in ArchivosIgnorados] if ArchivosIgnorados else []
    Errores = [str(x) for x in Errores] if Errores else []
    MissingDirs = [str(x) for x in MissingDirs] if MissingDirs else []

    return {
        "ruta": Ruta,
        "backup": Backup,
        "archivos_unificados": ArchivosUnificados,
        "archivos_ignorados": ArchivosIgnorados,
        "errores": Errores,
        "total_filas": TotalFilas,
        "missing_dirs": MissingDirs,
        "log_write_ok": LogWriteOk,
    }


# Construcción de asunto y cuerpo de email
def ConstruirAsuntoYCuerpoDetallado(CodigoProceso: str, Resumen: dict) -> Tuple[str, str]:
    Ahora = datetime.now().astimezone()
    Asunto = f"[Unificación CSV] {CodigoProceso} - {Ahora.strftime('%Y-%m-%d %H:%M:%S')}"
    Lineas: List[str] = []
    Lineas.append(f"Código de proceso: {CodigoProceso}")
    Lineas.append(f"Hora ejecución: {Ahora.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    Lineas.append("")

    # Mostrar sólo si hay error en carpetas críticas
    if Resumen.get("missing_dirs"):
        Lineas.append("ERROR: Faltan carpetas críticas:")
        for d in Resumen["missing_dirs"]:
            Lineas.append(f" - {d}")
        Lineas.append("")

    # Mostrar sólo si falla el logging
    if not Resumen.get("log_write_ok", True):
        Lineas.append(
            "ERROR: El proceso de log NO está funcionando (no se pudo escribir Logs.txt).")
        Lineas.append("")

    # Resumen numérico
    TotalUnificados = len(Resumen.get("archivos_unificados", []))
    TotalIgnorados = len(Resumen.get("archivos_ignorados", []))
    TotalEncontrados = TotalUnificados + TotalIgnorados
    Lineas.append(f"Archivos encontrados: {TotalEncontrados}")
    Lineas.append(f"Archivos unificados: {TotalUnificados}")
    Lineas.append(
        f"Archivos no procesados (ignorados / fallados): {TotalIgnorados}")
    Lineas.append(
        f"Registros unificados (filas): {Resumen.get('total_filas', 'N/A')}")
    Lineas.append("")

    # Lista explícita de archivos no procesados
    if Resumen.get("archivos_ignorados"):
        Lineas.append("Archivos no procesados (ignorados / motivo):")
        for Item in Resumen["archivos_ignorados"]:
            # si Item es tupla (nombre, motivo) o dict
            if isinstance(Item, (list, tuple)) and len(Item) >= 2:
                Lineas.append(f" - {Item[0]}  (motivo: {Item[1]})")
            elif isinstance(Item, dict):
                nombre = Item.get("nombre") or Item.get("file") or str(Item)
                motivo = Item.get("motivo") or Item.get("reason") or ""
                if motivo:
                    Lineas.append(f" - {nombre}  (motivo: {motivo})")
                else:
                    Lineas.append(f" - {nombre}")
            else:
                Lineas.append(f" - {Item}")
        Lineas.append("")

    # Lista explícita de archivos unificados
    if Resumen.get("archivos_unificados"):
        Lineas.append("Archivos unificados:")
        for Item in Resumen["archivos_unificados"]:
            # Item puede ser Path, str, etc.
            Lineas.append(f" - {Item}")
        Lineas.append("")

    # Errores generales
    if Resumen.get("errores"):
        Lineas.append("Errores detectados durante la ejecución:")
        for E in Resumen["errores"]:
            Lineas.append(f" - {E}")
        Lineas.append("")

    Lineas.append(
        "Mensaje automático generado por el servicio de unificación.")
    Cuerpo = "\n".join(Lineas)
    return Asunto, Cuerpo


# Envío de correo con fallback a ConfigCorreo.json
async def MaybeEnviarEmail(Resumen: dict, CodigoProceso: str) -> dict:
    # Busca destinatarios en NOTIFY_RECIPIENTS o en ArchivoConfiguracion (ConfigCorreo.json)
    DestinatariosEnv = os.getenv("NOTIFY_RECIPIENTS", "")
    Destinatarios = [s.strip()
                     for s in DestinatariosEnv.split(",") if s.strip()]

    if not Destinatarios:
        try:
            RutaCfg = Path(ArchivoConfiguracion)
            if RutaCfg.exists():
                Cfg = json.loads(RutaCfg.read_text(encoding="utf-8"))
                for Key in ("Local", "Server", next(iter(Cfg.keys()), None)):
                    if Key is None:
                        continue
                    Bloque = Cfg.get(Key, {}) if isinstance(Cfg, dict) else {}
                    EmailBlock = Bloque.get("Email", {}) if isinstance(
                        Bloque, dict) else {}
                    if not EmailBlock:
                        continue
                    for Candidate in ("notify_recipients", "recipients", "notify"):
                        R = EmailBlock.get(Candidate)
                        if R:
                            if isinstance(R, list):
                                Destinatarios = [x.strip() for x in R if x]
                            else:
                                Destinatarios = [x.strip() for x in str(
                                    R).split(",") if x.strip()]
                            break
                    if Destinatarios:
                        break
        except Exception:
            pass

    if not Destinatarios:
        RegistrarLog("No hay destinatarios configurados. No se envía correo.",
                     "INFO", etapa="FIN", nombre_proceso="EnvioEmail")
        return {"email_sent": False, "reason": "no_recipients", "recipients": []}

    Asunto, Cuerpo = ConstruirAsuntoYCuerpoDetallado(CodigoProceso, Resumen)

    try:
        EnviadosOk, EnviadosErr = EnviarCorreo(
            destinatario_lista=Destinatarios,
            asunto=Asunto,
            cuerpo=Cuerpo,
            codigo_proceso=CodigoProceso,
        )
        RegistrarLog(f"Email enviado: OK={EnviadosOk} ERR={EnviadosErr}",
                     "INFO", etapa="FIN", nombre_proceso="EnvioEmail")
        return {"email_sent": True, "ok": EnviadosOk, "err": EnviadosErr, "recipients": Destinatarios}
    except Exception as E:
        RegistrarLog(
            f"Error enviando email: {E}", "ERROR", etapa="ERROR", nombre_proceso="EnvioEmail")
        return {"email_sent": False, "reason": str(E), "recipients": Destinatarios}


# Orquestador endpoint (ejecuta y opcionalmente envía correo)
@app.post("/orquestar")
async def Orquestar(
    background_tasks: BackgroundTasks,
    input_folder: str = DEFAULT_INPUT,
    output_file: str = DEFAULT_OUTPUT,
    send_email: bool = False
):
    Codigo = f"Lin-{int(asyncio.get_event_loop().time())}"

    async def TareaOrquestador():
        Resultado = await asyncio.to_thread(UnificarCsvCarpeta, input_folder, output_file)
        Resumen = NormalizarResultado(Resultado)

        Resumen["total_archivos"] = len(Resumen.get(
            "archivos_unificados", [])) + len(Resumen.get("archivos_ignorados", []))
        Resumen["codigo_proceso"] = Codigo
        Resumen["total_filas"] = Resumen.get("total_filas", 0)

        RegistrarLog(f"Proceso {Codigo} finalizado. Ruta: {Resumen.get('ruta')}, Backup: {Resumen.get('backup')}",
                     "INFO", etapa="FIN", nombre_proceso="Orquestador")

        if send_email:
            await MaybeEnviarEmail(Resumen, Codigo)

    # programar la coroutine en el event loop actual
    asyncio.create_task(TareaOrquestador())

    RegistrarLog(
        f"Orquestador: tarea programada con código {Codigo}", "INFO", etapa="INICIO", nombre_proceso="Orquestador")

    return {"message": "orquestador started", "codigo": Codigo, "input": input_folder, "output": output_file}

# SCHEDULER: ejecución diaria a las 18:00 (America/Lima)


@app.on_event("startup")
async def StartupEvent():
    ScheduleEnabled = os.getenv(
        "SCHEDULE_DAILY", "true").lower() in ("1", "true", "yes")
    if not ScheduleEnabled:
        RegistrarLog("Scheduler deshabilitado por SCHEDULE_DAILY=false",
                     "INFO", etapa="INICIO", nombre_proceso="Scheduler")
        return

    # leer configuración del scheduler (con defaults)
    try:
        TzName = os.getenv("SCHEDULE_TZ", "America/Lima")
        ScheduleHour = int(os.getenv("SCHEDULE_HOUR", "18"))
        ScheduleMin = int(os.getenv("SCHEDULE_MIN", "0"))
    except Exception:
        ScheduleHour, ScheduleMin = 18, 0
        TzName = "America/Lima"

    async def SchedulerLoop():
        tz = pytz.timezone(TzName)
        RegistrarLog(f"Scheduler arrancado. Zona={TzName} Hora={ScheduleHour:02d}:{ScheduleMin:02d}",
                     "INFO", etapa="INICIO", nombre_proceso="Scheduler")
        while True:
            try:
                # calculamos ahora (UTC y zona local)
                now_utc = datetime.utcnow().replace(tzinfo=pytz.utc)
                now_local = now_utc.astimezone(tz)

                # construimos la próxima ejecución local
                next_run_local = now_local.replace(
                    hour=ScheduleHour, minute=ScheduleMin, second=0, microsecond=0)
                if next_run_local <= now_local:
                    # si ya pasó hoy, programar para mañana
                    next_run_local = next_run_local + timedelta(days=1)

                # segundos a esperar (convertimos next_run_local a UTC para diferencia)
                wait_seconds = (next_run_local.astimezone(
                    pytz.utc) - now_utc).total_seconds()
                RegistrarLog(
                    f"Scheduler: próxima ejecución programada para {next_run_local.isoformat()} (esperando {int(wait_seconds)} s)", "INFO", etapa="INICIO", nombre_proceso="Scheduler")

                # dormir hasta la próxima ejecución
                await asyncio.sleep(max(0, wait_seconds))

                # ejecutar la unificación en hilo y luego enviar correo
                codigo_sched = f"Scheduled-{next_run_local.strftime('%Y%m%d_%H%M')}"
                RegistrarLog(
                    f"Scheduler: iniciando ejecución programada {codigo_sched}", "INFO", etapa="INICIO", nombre_proceso="Scheduler")
                try:
                    resultado = await asyncio.to_thread(UnificarCsvCarpeta, DEFAULT_INPUT, DEFAULT_OUTPUT)
                    resumen = NormalizarResultado(resultado)
                    resumen["codigo_proceso"] = codigo_sched
                    resumen["total_archivos"] = len(resumen.get(
                        "archivos_unificados", [])) + len(resumen.get("archivos_ignorados", []))
                    resumen["total_filas"] = resumen.get("total_filas", 0)
                    RegistrarLog(
                        f"Scheduler: ejecución {codigo_sched} finalizada. Ruta={resumen.get('ruta')} Backup={resumen.get('backup')}", "INFO", etapa="FIN", nombre_proceso="Scheduler")

                    # enviar correo si hay destinatarios
                    try:
                        await MaybeEnviarEmail(resumen, codigo_sched)
                    except Exception as mail_ex:
                        RegistrarLog(
                            f"Scheduler: error enviando email: {mail_ex}", "ERROR", etapa="ERROR", nombre_proceso="SchedulerEmail")
                except Exception as ex:
                    RegistrarLog(
                        f"Scheduler: error durante unificacion: {ex}\n{traceback.format_exc()}", "ERROR", etapa="ERROR", nombre_proceso="Scheduler")
            except asyncio.CancelledError:
                RegistrarLog("Scheduler: cancelado", "INFO",
                             etapa="FIN", nombre_proceso="Scheduler")
                break
            except Exception as outer_ex:
                # si hay un error externo, esperar 60s y continuar el loop
                RegistrarLog(
                    f"Scheduler: error inesperado: {outer_ex}\n{traceback.format_exc()}", "ERROR", etapa="ERROR", nombre_proceso="Scheduler")
                await asyncio.sleep(60)

    # arrancar la tarea de scheduler en background (no bloquea startup)
    asyncio.create_task(SchedulerLoop())
