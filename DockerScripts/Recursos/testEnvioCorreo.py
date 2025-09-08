import datetime
import sys

from DockerScripts.Recursos.envioCorreo import EnviarCorreo


def GenerarCodigoProceso(prefijo="Lin"):
    dias = ["Lunes", "Martes", "Miércoles",
            "Jueves", "Viernes", "Sábado", "Domingo"]
    ahora = datetime.datetime.now()
    dia_semana = dias[ahora.weekday()]
    return f"{prefijo} - {dia_semana} {ahora.strftime('%d-%m-%Y %H:%M:%S')}"


def main():
    # Escoge el bloque del JSON a usar
    Ambito = "Local"   # también puedes usar "Server"
    # Destinatarios (pasar por args o usar uno por defecto)
    destinatarios = sys.argv[1:] or ["destino@ejemplo.com"]

    asunto = "Prueba de envío real"
    cuerpo = "Hola,\nEste es un correo de prueba enviado desde TestEnvioCorreo.py\nSaludos."
    codigo = GenerarCodigoProceso()

    ok, err = EnviarCorreo(destinatarios, asunto, cuerpo, codigo)
    print(f"Resultado: OK={ok} ERROR={err} CodigoProceso='{codigo}'")


if __name__ == "__main__":
    main()
