from mergeCSV import UnificarCsvCarpeta

input_path = r"C:\Users\Usuario\Desktop\2024-Tr\UnifacionCSVLinkedin\Linkedin\SubirFormLeadsLinkedin"
output_path = r"C:\Users\Usuario\Desktop\2024-Tr\UnifacionCSVLinkedin\Linkedin\FormLeadsLinkedin"
backup_path = r"C:\Users\Usuario\Desktop\2024-Tr\UnifacionCSVLinkedin\Linkedin\FormLeadsLinkedinBK"

# Llamamos y capturamos la tupla completa
resultado = UnificarCsvCarpeta(
    carpeta_entrada=input_path,
    archivo_salida=output_path,
    carpeta_backup=backup_path,
)

# Desempaquetar explícitamente (ó usa indices si prefieres)
(ruta_generada,
 backup_creado,
 archivos_unificados,
 archivos_ignorados,
 errores,
 total_filas,
 missing_dirs,
 log_write_ok) = resultado

print("RESULTADO FINAL:")
print("Archivo generado:", ruta_generada)
print("Backup creado:", backup_creado)
print("Total filas unificadas:", total_filas)
print("Archivos unificados:", archivos_unificados)
print("Archivos ignorados:", archivos_ignorados)
print("Errores durante proceso:", errores)
print("Carpetas faltantes detectadas:", missing_dirs)
print("Log escribible?:", log_write_ok)
