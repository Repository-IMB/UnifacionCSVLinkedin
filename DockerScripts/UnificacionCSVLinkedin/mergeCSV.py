from pathlib import Path
from typing import Iterable, Optional, Tuple, List
import pandas as pd
import sys
from datetime import datetime
import io
import shutil
import traceback
import hashlib
import pytz
import csv

# Constantes de configuración (nombres de carpetas)
DEFAULT_INPUT = "SubirFormLeadsLinkedin"
DEFAULT_OUTPUT = "FormLeadsLinkedin"
DEFAULT_BACKUP = "FormLeadsLinkedinBK"
DEFAULT_BACKUP_INPUT = "SubirFormLeadsLinkedinBK"
GLOB_PATTERN = "*.csv"
CHUNKSIZE = 200_000

# Flag global para indicar si el logging a archivo funciona
LOG_WRITE_OK = True

# Zona horaria
ZonaHorariaLocal = pytz.timezone("America/Lima")

# Columnas esperadas (orden exacto)
ColumnasEsperadas = [
    "lead_id",
    "created_time",
    "created_date",
    "ad_id",
    "campaign_id",
    "account_id",
    "form_id",
    "form_name",
    "test_lead",
    "Nombre",
    "Apellidos",
    "Email",
    "Teléfono",
    "País/región",
    "lead_type",
]
ColumnasSalida = ColumnasEsperadas + ["archivoOrigen"]
ColumnasOrdenCanonico = ColumnasSalida


# ------------------ helpers de logging y tiempo ------------------

def ObtenerFechaHoraLocal() -> datetime:
    """Devuelve datetime aware en la zona local definida."""
    return datetime.now(ZonaHorariaLocal)


def ObtenerRutaLog() -> Path:
    proyecto = Path(__file__).parent.resolve()
    return proyecto.parent / "Logs.txt"


def RegistrarLog(
    mensaje: str,
    nivel: str = "INFO",
    etapa: Optional[str] = None,
    nombre_proceso: Optional[str] = None,
    otros_detalles: Optional[str] = None,
) -> None:
    global LOG_WRITE_OK
    try:
        ts = ObtenerFechaHoraLocal().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if etapa is None:
        etapa = "ERROR" if (isinstance(nivel, str)
                            and nivel.strip().upper() == "ERROR") else "INFO"
    if not nombre_proceso:
        nombre_proceso = "General"
    detalles = otros_detalles if otros_detalles is not None else mensaje
    linea = f"| {ts} | Unificacion de data | {etapa} | {nombre_proceso} | {detalles}"

    if isinstance(nivel, str) and nivel.strip().upper() == "ERROR":
        print(linea, file=sys.stderr)
    else:
        print(linea)

    try:
        ruta_log = ObtenerRutaLog()
        ruta_log.parent.mkdir(parents=True, exist_ok=True)
        with ruta_log.open("a", encoding="utf-8") as f:
            f.write(linea + "\n")
        LOG_WRITE_OK = True
    except Exception:
        LOG_WRITE_OK = False
        fallback_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(
            f"{fallback_ts} | Unificacion de data | ERROR | RegistrarLog | No se pudo escribir en Logs.txt: {traceback.format_exc()}",
            file=sys.stderr,
        )

# ------------------ utilidades CSV / encoding / chunks ------------------


def EsUtf8(b: bytes) -> bool:
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def AbrirTextoBytes(path: Path) -> Tuple[str, str]:
    b = path.read_bytes()
    if EsUtf8(b):
        return b.decode("utf-8"), "utf-8"
    else:
        return b.decode("latin-1"), "latin-1"


def LeerCsvPorChunks(texto: str, chunksize: int, sep: str = ","):
    buf = io.StringIO(texto)
    return pd.read_csv(buf, dtype=str, chunksize=chunksize, sep=sep, low_memory=False, na_filter=False)


def NormalizarChunk(chunk: pd.DataFrame) -> pd.DataFrame:
    chunk = chunk.astype(str, copy=False)
    for c in chunk.select_dtypes(include=["object"]).columns:
        chunk[c] = chunk[c].str.strip()
    chunk = chunk.reindex(columns=ColumnasEsperadas)
    chunk = chunk.fillna("")
    return chunk


# ------------------ canonicalización y hash por contenido ------------------

def CanonicalizarDataFrame(df: pd.DataFrame) -> pd.DataFrame:
    df2 = df.copy()
    # reindexar columnas - si faltan se añadirán con NaN -> luego fillna
    df2 = df2.reindex(columns=ColumnasSalida)
    df2 = df2.fillna("")
    df2 = df2.astype(str)
    for c in df2.select_dtypes(include=["object"]).columns:
        df2[c] = df2[c].str.strip()
    # ordenar por columnas canónicas para que orden de filas no afecte al hash
    df2 = df2.sort_values(by=ColumnasOrdenCanonico,
                          kind="mergesort").reset_index(drop=True)
    return df2


def CalcularHashDataFrame(df: pd.DataFrame) -> str:
    csv_bytes = CanonicalizarDataFrame(df).to_csv(
        index=False, lineterminator="\n").encode("utf-8")
    return hashlib.sha256(csv_bytes).hexdigest()


def CalcularHashArchivo(path: Path, algo: str = "sha256", chunk_size: int = 8192) -> str:
    h = hashlib.new(algo)
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------ utilidades de archivos/backup/rotación ------------------

def ObtenerUltimoArchivo(carpeta: Path, patron: str = "*") -> Optional[Path]:
    if not carpeta.exists():
        return None
    archivos = [p for p in carpeta.glob(patron) if p.is_file()]
    if not archivos:
        return None
    archivos.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return archivos[0]


def CopiarABackup(src_path: Path, carpeta_backup: Path) -> Optional[Path]:
    try:
        carpeta_backup.mkdir(parents=True, exist_ok=True)
        destino = carpeta_backup / src_path.name
        if destino.exists():
            try:
                src_hash = CalcularHashArchivo(src_path)
                dest_hash = CalcularHashArchivo(destino)
                if src_hash == dest_hash:
                    RegistrarLog(f"[backup] Archivo idéntico ya existe en backup: {destino}. No se copia.",
                                 "INFO", etapa="OK", nombre_proceso="CopiaBackup")
                    return destino
            except Exception as e:
                RegistrarLog(f"[backup] Error calculando hash antes de copiar: {e}\n{traceback.format_exc()}",
                             "ERROR", etapa="ERROR", nombre_proceso="CopiaBackup")
            destino = carpeta_backup / \
                f"{src_path.stem}_{ObtenerFechaHoraLocal().strftime('%Y%m%d%H%M%S')}{src_path.suffix}"

        shutil.copy2(src_path, destino)
        RegistrarLog(f"[backup] Copiado {src_path.name} -> {destino}",
                     "INFO", etapa="FIN", nombre_proceso="CopiaBackup")
        return destino
    except Exception as e:
        RegistrarLog(f"[backup] Error al copiar a backup: {e}\n{traceback.format_exc()}",
                     "ERROR", etapa="ERROR", nombre_proceso="CopiaBackup")
        return None


def EliminarArchivosProcesados(archivos: List[Path], backup_input_dir: Optional[Path] = None):
    try:
        if backup_input_dir:
            # crear subcarpeta con timestamp para agrupar esta ejecución
            ts = ObtenerFechaHoraLocal().strftime("%d%m%Y_%H%M%S")
            carpeta_dest = backup_input_dir / f"ArchivosLinkedin_{ts}"
            carpeta_dest.mkdir(parents=True, exist_ok=True)

            for f in archivos:
                try:
                    if f.exists() and f.is_file():
                        destino = carpeta_dest / f.name
                        # si por alguna razón ya existe, renombra con timestamp corto
                        if destino.exists():
                            destino = carpeta_dest / \
                                f"{f.stem}_{int(ObtenerFechaHoraLocal().timestamp())}{f.suffix}"
                        shutil.move(str(f), str(destino))
                        RegistrarLog(
                            f"Movido archivo de entrada a backup_input: {f.name} -> {destino}",
                            "INFO",
                            etapa="FIN",
                            nombre_proceso="MoverInputBackup",
                        )
                except Exception as e:
                    RegistrarLog(
                        f"Error moviendo {f} a {carpeta_dest}: {e}\n{traceback.format_exc()}",
                        "ERROR",
                        etapa="ERROR",
                        nombre_proceso="MoverInputBackup",
                    )
            return
        for f in archivos:
            try:
                if f.exists() and f.is_file():
                    f.unlink()
                    RegistrarLog(
                        f"Eliminado archivo de entrada procesado: {f.name}", "INFO", etapa="FIN", nombre_proceso="EliminarEntrada"
                    )
            except Exception as e:
                RegistrarLog(
                    f"Error eliminando {f}: {e}", "ERROR", etapa="ERROR", nombre_proceso="EliminarEntrada")
    except Exception as e:
        RegistrarLog(f"Error en EliminarArchivosProcesados: {e}\n{traceback.format_exc()}",
                     "ERROR", etapa="ERROR", nombre_proceso="EliminarArchivosProcesados")


def MoverEliminarArchivos(out_dir: Path, backup_dir: Optional[Path]):
    if not out_dir.exists():
        return
    for suf in (".xlsx", ".csv"):
        for item in list(out_dir.glob(f"*{suf}")):
            try:
                if item.is_file():
                    if backup_dir:
                        destino = backup_dir / item.name
                        if destino.exists():
                            try:
                                item_hash = CalcularHashArchivo(item)
                                dest_hash = CalcularHashArchivo(destino)
                                if item_hash == dest_hash:
                                    # idénticos ya en backup -> eliminar item en out_dir
                                    item.unlink()
                                    RegistrarLog(f"[rotate] Archivo {item.name} idéntico ya existe en backup; eliminado en out_dir",
                                                 "INFO", etapa="FIN", nombre_proceso="RotacionArchivos")
                                    continue
                            except Exception as e:
                                RegistrarLog(f"[rotate] Error calculando hash antes de mover: {e}\n{traceback.format_exc()}",
                                             "ERROR", etapa="ERROR", nombre_proceso="RotacionArchivos")
                            # renombrar destino para evitar sobrescribir
                            destino = backup_dir / \
                                f"{item.stem}_{ObtenerFechaHoraLocal().strftime('%Y%m%d%H%M%S')}{item.suffix}"
                        # mover
                        shutil.move(str(item), str(destino))
                        RegistrarLog(f"[rotate] Movido {item.name} -> {destino}",
                                     "INFO", etapa="FIN", nombre_proceso="RotacionArchivos")
                    else:
                        # sin backup: borrar
                        item.unlink()
                        RegistrarLog(f"[rotate] Eliminado {item.name} en {out_dir}",
                                     "INFO", etapa="FIN", nombre_proceso="RotacionArchivos")
            except Exception as e:
                RegistrarLog(f"[rotate] Error moviendo/eliminando {item}: {e}\n{traceback.format_exc()}",
                             "ERROR", etapa="ERROR", nombre_proceso="RotacionArchivos")


# ------------------ nombre salida ------------------

def GenerarNombreSalida(base_output: str, prefijo: str = "ArchivosLinkedin") -> Path:
    ahora = ObtenerFechaHoraLocal()
    ts = ahora.strftime("%Y%m%d_%H%M%S")
    base = Path(base_output)
    carpeta_salida = base.parent if base.suffix.lower() in (".csv", ".xlsx") else base
    carpeta_salida.mkdir(parents=True, exist_ok=True)
    # usamos CSV por compatibilidad con tu pipeline; si prefieres XLSX cambia sufijo
    return carpeta_salida / f"{prefijo}_{ts}.csv"


# ------------------ función principal ------------------

def UnificarCsvCarpeta(
    carpeta_entrada: str = DEFAULT_INPUT,
    archivo_salida: str = DEFAULT_OUTPUT,
    patron: str = GLOB_PATTERN,
    chunksize: int = CHUNKSIZE,
    sep: str = ",",
    carpeta_backup: Optional[str] = DEFAULT_BACKUP,
) -> Tuple[str, Optional[str], List[str], List[str], List[str], int, List[str], bool]:
    global LOG_WRITE_OK
    proyecto = Path(__file__).parent.resolve()

    directorio_linkedin = None
    try:
        # intenta detectar carpeta raíz 'UnifacionCSVLinkedin' -> subcarpeta 'Linkedin'
        punto_inicial = Path(__file__).parent.resolve()
        for archivo in [punto_inicial] + list(punto_inicial.parents):
            if archivo.name == "UnifacionCSVLinkedin":
                posible = (archivo / "Linkedin").resolve()
                directorio_linkedin = posible
                break
    except Exception:
        directorio_linkedin = None

    archivos_unificados: List[str] = []
    archivos_ignorados: List[str] = []
    errores: List[str] = []
    total_filas = 0
    missing_dirs: List[str] = []

    if directorio_linkedin:
        RegistrarLog(f"Directorio LinkedIn detectado en: {directorio_linkedin}",
                     "INFO", etapa="INICIO", nombre_proceso="DeteccionRuta")
    else:
        # no encontrado: intentaremos crear en dos niveles arriba o en el proyecto
        try:
            posible_raiz = proyecto.parents[1]
            candidato = (posible_raiz / "Linkedin").resolve()
            candidato.mkdir(parents=True, exist_ok=True)
            directorio_linkedin = candidato
            RegistrarLog(
                f"No se encontró 'UnifacionCSVLinkedin'. Se creó: {directorio_linkedin}", "INFO", etapa="FIN", nombre_proceso="DeteccionRuta")
        except Exception:
            candidato = (proyecto / "Linkedin").resolve()
            candidato.mkdir(parents=True, exist_ok=True)
            directorio_linkedin = candidato
            RegistrarLog(
                f"No se pudo crear en ../UnifacionCSVLinkedin/Linkedin. Se creó: {directorio_linkedin}", "INFO", etapa="FIN", nombre_proceso="DeteccionRuta")

    # resolver carpeta entrada
    carpeta_in = Path(carpeta_entrada)
    if not carpeta_in.is_absolute():
        carpeta_in = (directorio_linkedin / carpeta_entrada).resolve(
        ) if directorio_linkedin else (proyecto / carpeta_entrada).resolve()

    # resolver destino / carpeta salida
    destino = Path(archivo_salida)
    if not destino.is_absolute():
        destino = (directorio_linkedin / archivo_salida).resolve(
        ) if directorio_linkedin else (proyecto / archivo_salida).resolve()
    carpeta_out = destino if destino.suffix == "" else destino.parent

    # resolver backup
    backup_path_obj: Optional[Path] = None
    if carpeta_backup:
        carpeta_backup_path = Path(carpeta_backup)
        if not carpeta_backup_path.is_absolute():
            backup_path_obj = (directorio_linkedin / carpeta_backup_path).resolve(
            ) if directorio_linkedin else (proyecto / carpeta_backup_path).resolve()
        else:
            backup_path_obj = carpeta_backup_path

    backup_input_path_obj: Optional[Path] = None
    try:
        carpeta_backup_input_path = Path(DEFAULT_BACKUP_INPUT)
        if not carpeta_backup_input_path.is_absolute():
            backup_input_path_obj = (directorio_linkedin / carpeta_backup_input_path).resolve(
            ) if directorio_linkedin else (proyecto / carpeta_backup_input_path).resolve()
        else:
            backup_input_path_obj = carpeta_backup_input_path
    except Exception:
        backup_input_path_obj = None

    # Detectar carpetas faltantes ANTES de crearlas
    if not carpeta_in.exists():
        missing_dirs.append(DEFAULT_INPUT)
    if not carpeta_out.exists():
        missing_dirs.append(DEFAULT_OUTPUT)
    if backup_path_obj and not backup_path_obj.exists():
        missing_dirs.append(DEFAULT_BACKUP)
    if backup_input_path_obj and not backup_input_path_obj.exists():
        missing_dirs.append(DEFAULT_BACKUP_INPUT)

    # Crear carpetas si no existen (comportamiento original)
    try:
        if not carpeta_in.exists():
            carpeta_in.mkdir(parents=True, exist_ok=True)
            RegistrarLog(f"Carpeta de entrada creada: {carpeta_in}",
                         "INFO", etapa="FIN", nombre_proceso="PreparacionCarpetas")
        if not carpeta_out.exists():
            carpeta_out.mkdir(parents=True, exist_ok=True)
            RegistrarLog(f"Carpeta salida creada: {carpeta_out}", "INFO",
                         etapa="FIN", nombre_proceso="PreparacionCarpetas")
        if backup_path_obj and not backup_path_obj.exists():
            backup_path_obj.mkdir(parents=True, exist_ok=True)
            RegistrarLog(f"Carpeta backup creada: {backup_path_obj}",
                         "INFO", etapa="FIN", nombre_proceso="PreparacionCarpetas")
        if backup_input_path_obj and not backup_input_path_obj.exists():
            backup_input_path_obj.mkdir(parents=True, exist_ok=True)
            RegistrarLog(f"Carpeta backup_input creada: {backup_input_path_obj}",
                         "INFO", etapa="FIN", nombre_proceso="PreparacionCarpetas")
    except Exception as e:
        RegistrarLog(f"Error creando carpetas: {e}\n{traceback.format_exc()}",
                     "ERROR", etapa="ERROR", nombre_proceso="PreparacionCarpetas")
        errores.append(f"CreacionCarpetas: {e}")

    RegistrarLog(f"CWD: {Path.cwd()}", "INFO",
                 etapa="INICIO", nombre_proceso="UnificacionTotal")
    RegistrarLog(f"Carpeta entrada: {carpeta_in}", "INFO",
                 etapa="INICIO", nombre_proceso="UnificacionTotal")
    RegistrarLog(f"Carpeta salida (out): {carpeta_out}", "INFO",
                 etapa="INICIO", nombre_proceso="UnificacionTotal")
    if backup_path_obj:
        RegistrarLog(f"Carpeta backup: {backup_path_obj}", "INFO",
                     etapa="INICIO", nombre_proceso="UnificacionTotal")
    else:
        RegistrarLog("Carpeta backup: None (los previos serán eliminados si existen)",
                     "INFO", etapa="INICIO", nombre_proceso="UnificacionTotal")

    # listar archivos a procesar
    archivos = sorted(carpeta_in.glob(patron)) if carpeta_in.exists() else []
    if archivos:
        RegistrarLog(f"Archivos encontrados para procesar ({len(archivos)}): " + ", ".join(
            [a.name for a in archivos]), "INFO", etapa="INICIO", nombre_proceso="ListarArchivos")
    else:
        RegistrarLog(f"No se encontraron archivos en {carpeta_in} con patrón {patron}",
                     "ERROR", etapa="ERROR", nombre_proceso="ListarArchivos")
        # devolver la tupla completa
        return ("", None, archivos_unificados, archivos_ignorados, errores, total_filas, missing_dirs, LOG_WRITE_OK)

    # leer y normalizar
    lista_chunks = []
    total_filas = 0
    archivos_procesados: List[Path] = []
    for f in archivos:
        try:
            # validar extensión
            if f.suffix.lower() != ".csv":
                RegistrarLog(f"Archivo {f.name} ignorado: no tiene extensión .csv (se mantiene en carpeta)",
                             "INFO", etapa="FIN", nombre_proceso="ValidacionArchivo")
                archivos_ignorados.append(f"{f.name}: extension_no_valida")
                continue

            texto, encoding = AbrirTextoBytes(f)

            # validar cabecera EXACTA usando csv.reader para respetar quoting
            buf_header = io.StringIO(texto)
            try:
                reader_header = csv.reader(buf_header, delimiter=sep)
                header_row = next(reader_header)
                header_norm = []
                for i, h in enumerate(header_row):
                    if i == 0:
                        h = h.lstrip("\ufeff")
                    h_norm = h.strip().strip('"').strip("'").strip()
                    header_norm.append(h_norm)
            except StopIteration:
                RegistrarLog(f"Archivo {f.name} ignorado: cabecera vacía o no legible (se mantiene en carpeta)",
                             "INFO", etapa="FIN", nombre_proceso="ValidacionCabecera")
                archivos_ignorados.append(f"{f.name}: cabecera_vacia")
                continue
            except Exception as e:
                RegistrarLog(f"Archivo {f.name} ignorado: error leyendo cabecera: {e} (se mantiene en carpeta)",
                             "ERROR", etapa="ERROR", nombre_proceso="ValidacionCabecera")
                archivos_ignorados.append(f"{f.name}: error_lectura_cabecera")
                continue

            if header_norm != ColumnasEsperadas:
                RegistrarLog(
                    f"Archivo {f.name} ignorado: cabecera distinta. Esperada: {ColumnasEsperadas} / Encontrada: {header_norm} (se mantiene en carpeta)",
                    "INFO", etapa="FIN", nombre_proceso="ValidacionCabecera",
                )
                archivos_ignorados.append(f"{f.name}: cabecera_distinta")
                continue

            # lee por chunks
            RegistrarLog(f"Procesando {f.name} ...", "INFO",
                         etapa="INICIO", nombre_proceso="LecturaCSV")
            RegistrarLog(
                f"  encoding detectado: {encoding}", "INFO", etapa="INICIO", nombre_proceso="LecturaCSV")
            reader = LeerCsvPorChunks(texto, chunksize=chunksize, sep=sep)
            filas_antes = total_filas
            for chunk in reader:
                chunk = NormalizarChunk(chunk)
                chunk["archivoOrigen"] = f.name
                chunk = chunk.reindex(columns=ColumnasSalida)
                lista_chunks.append(chunk)
                total_filas += len(chunk)
            archivos_procesados.append(f)
            archivos_unificados.append(f.name)
            RegistrarLog(f"Procesado {f.name}: {total_filas - filas_antes} filas añadidas (acumuladas: {total_filas})",
                         "INFO", etapa="FIN", nombre_proceso="LecturaCSV")
        except pd.errors.EmptyDataError:
            RegistrarLog(f"Archivo vacío: {f}", "ERROR",
                         etapa="ERROR", nombre_proceso="LecturaCSV")
            archivos_ignorados.append(f"{f.name}: archivo_vacio")
        except Exception as e:
            RegistrarLog(f"ERROR procesando {f}: {e}\n{traceback.format_exc()}",
                         "ERROR", etapa="ERROR", nombre_proceso="LecturaCSV")
            archivos_ignorados.append(f"{f.name}: error_procesando")

    if not lista_chunks:
        RegistrarLog("No se procesaron datos", "INFO",
                     etapa="FIN", nombre_proceso="UnificacionTotal")
        return ("", None, archivos_unificados, archivos_ignorados, errores, total_filas, missing_dirs, LOG_WRITE_OK)

    df_final = pd.concat(lista_chunks, ignore_index=True)

    # buscar archivo previo: preferimos en carpeta_out (.csv o .xlsx), si no buscar en backup
    archivo_prev: Optional[Path] = ObtenerUltimoArchivo(
        carpeta_out, patron="ArchivosLinkedin_*.csv")
    if not archivo_prev:
        archivo_prev = ObtenerUltimoArchivo(
            carpeta_out, patron="ArchivosLinkedin_*.xlsx")
    if not archivo_prev and backup_path_obj and backup_path_obj.exists():
        archivo_prev = ObtenerUltimoArchivo(
            backup_path_obj, patron="ArchivosLinkedin_*.csv")
        if not archivo_prev:
            archivo_prev = ObtenerUltimoArchivo(
                backup_path_obj, patron="ArchivosLinkedin_*.xlsx")

    # comparar hashes por contenido si existe previo
    if archivo_prev:
        try:
            nuevo_hash = CalcularHashDataFrame(df_final)

            # leer df_prev según extensión
            if archivo_prev.suffix.lower() == ".xlsx":
                df_prev = pd.read_excel(
                    archivo_prev, dtype=str, engine="openpyxl")
            else:
                txt, enc = AbrirTextoBytes(archivo_prev)
                buf = io.StringIO(txt)
                df_prev = pd.read_csv(
                    buf, dtype=str, sep=sep, low_memory=False, na_filter=False)

            df_prev = df_prev.reindex(
                columns=ColumnasSalida).fillna("").astype(str)
            hash_prev = CalcularHashDataFrame(df_prev)

            RegistrarLog(f"[compare] SHA nuevo: {nuevo_hash}", "INFO",
                         etapa="INICIO", nombre_proceso="ComparacionHash")
            RegistrarLog(f"[compare] SHA previo (archivo: {archivo_prev.name}): {hash_prev}",
                         "INFO", etapa="INICIO", nombre_proceso="ComparacionHash")

            if nuevo_hash == hash_prev:
                # idénticos: no escribir, limpiar inputs y devolver ruta previa
                RegistrarLog("Contenido idéntico a la versión previa; no se genera nuevo archivo.",
                             "INFO", etapa="FIN", nombre_proceso="ComparacionHash")
                # eliminar archivos procesados
                EliminarArchivosProcesados(
                    archivos_procesados, backup_input_path_obj)
                return (str(archivo_prev), None, archivos_unificados, archivos_ignorados, errores, total_filas, missing_dirs, LOG_WRITE_OK)
            # si diferente, proceder a reemplazo
            RegistrarLog("Contenido diferente: se procederá a reemplazar la versión viva por la nueva.",
                         "INFO", etapa="FIN", nombre_proceso="ComparacionHash")
        except Exception as e:
            RegistrarLog(f"[compare] Error comparando: {e}\n{traceback.format_exc()}",
                         "ERROR", etapa="ERROR", nombre_proceso="ComparacionHash")
            errores.append(f"ComparacionHash: {e}")

    try:
        # mover/eliminar archivos previos en carpeta_out antes de escribir la nueva versión
        MoverEliminarArchivos(carpeta_out, backup_path_obj)

        # escribir nuevo archivo CSV (utf-8-sig para compatibilidad con Excel Windows)
        ruta_salida = GenerarNombreSalida(destino)
        df_final.to_csv(ruta_salida, index=False, encoding="utf-8-sig")
        RegistrarLog(f"Completado: {total_filas} filas escritas en {ruta_salida}",
                     "INFO", etapa="FIN", nombre_proceso="EscrituraCSV")

        # copiar nuevo al backup (si corresponde)
        backup_creado = None
        if backup_path_obj:
            backup_creado_path = CopiarABackup(ruta_salida, backup_path_obj)
            backup_creado = str(
                backup_creado_path) if backup_creado_path else None

        # eliminar archivos CSV procesados
        EliminarArchivosProcesados(archivos_procesados, backup_input_path_obj)

        return (str(ruta_salida), backup_creado, archivos_unificados, archivos_ignorados, errores, total_filas, missing_dirs, LOG_WRITE_OK)
    except Exception as e:
        RegistrarLog(f"ERROR al escribir {locals().get('ruta_salida', '??')}: {e}\n{traceback.format_exc()}",
                     "ERROR", etapa="ERROR", nombre_proceso="EscrituraCSV")
        errores.append(f"EscrituraCSV: {e}")
        return ("", None, archivos_unificados, archivos_ignorados, errores, total_filas, missing_dirs, LOG_WRITE_OK)


if __name__ == "__main__":
    salida, backup, ok, ignored, errs, total, missing, log_ok = UnificarCsvCarpeta()
    RegistrarLog(f"RESULTADO: {salida} BK: {backup} OK={ok} IG={ignored} ER={errs} TOTAL={total} MISSING={missing} LOGOK={log_ok}",
                 "INFO", etapa="FIN", nombre_proceso="UnificacionTotal")
