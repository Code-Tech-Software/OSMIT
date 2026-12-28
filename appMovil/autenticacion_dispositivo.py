import logging

from django.contrib.auth.hashers import check_password
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import BasePermission

from .models import Dispositivo


logger_sync = logging.getLogger("osmit.sincronizacion")


def registrar_rechazo_dispositivo(request, codigo, motivo, dispositivo=None):
    """Registra un intento de acceso rechazado sin exponer credenciales."""
    logger_sync.warning(
        "Acción=DISPOSITIVO_RECHAZADO | Dispositivo=%r | Dispositivo_ID=%s | Repartidor_ID=%s | Método=%s | Ruta=%s | Motivo=%s",
        str(codigo or "")[:100],
        dispositivo.pk if dispositivo else None,
        dispositivo.repartidor_id if dispositivo else None,
        request.method,
        request.path,
        motivo
    )


def validar_dispositivo(request):
    """
    Valida las credenciales de un dispositivo registrado en el sistema.

    Obtiene el código y la credencial desde los encabezados HTTP
    X-Dispositivo y X-Credencial. Verifica que ambos estén presentes,
    que el dispositivo exista, se encuentre activo y que la credencial
    coincida con el hash almacenado en la base de datos.

    Args:
        request (HttpRequest): Solicitud HTTP que contiene las
            credenciales del dispositivo en sus encabezados.

    Returns:
        Response | None: Devuelve una respuesta JSON cuando la
            validación falla, o None si el dispositivo está autorizado.

    Ejemplo de encabezados:
        X-Dispositivo: DISP001
        X-Credencial: credencial_generada_del_dispositivo

    Ejemplo de respuesta sin credenciales (HTTP 401):
        {
            "success": false,
            "message": "Credenciales de dispositivo requeridas."
        }

    Ejemplo de respuesta con credencial incorrecta (HTTP 401):
        {
            "success": false,
            "message": "Credencial incorrecta."
        }

    Ejemplo de respuesta con dispositivo inactivo (HTTP 403):
        {
            "success": false,
            "message": "El dispositivo se encuentra inactivo."
        }

    Ejemplo de respuesta con dispositivo inexistente (HTTP 404):
        {
            "success": false,
            "message": "Dispositivo no encontrado."
        }
    """
    codigo = request.headers.get("X-Dispositivo")
    credencial = request.headers.get("X-Credencial")

    if not codigo or not credencial:
        registrar_rechazo_dispositivo(
            request, codigo, "CREDENCIALES_NO_PROPORCIONADAS"
        )
        return Response(
            {
                "success": False,
                "message": "Credenciales de dispositivo requeridas."
            },
            status=status.HTTP_401_UNAUTHORIZED
        )

    try:
        dispositivo = Dispositivo.objects.get(codigo=codigo)
    except Dispositivo.DoesNotExist:
        registrar_rechazo_dispositivo(
            request, codigo, "DISPOSITIVO_NO_ENCONTRADO"
        )
        return Response(
            {
                "success": False,
                "message": "Dispositivo no encontrado."
            },
            status=status.HTTP_404_NOT_FOUND
        )

    if not dispositivo.activo:
        registrar_rechazo_dispositivo(
            request, codigo, "DISPOSITIVO_INACTIVO", dispositivo
        )
        return Response(
            {
                "success": False,
                "message": "El dispositivo se encuentra inactivo."
            },
            status=status.HTTP_403_FORBIDDEN
        )

    if not check_password(credencial, dispositivo.credencial_hash):
        registrar_rechazo_dispositivo(
            request, codigo, "CREDENCIAL_INCORRECTA", dispositivo
        )
        return Response(
            {
                "success": False,
                "message": "Credencial incorrecta."
            },
            status=status.HTTP_401_UNAUTHORIZED
        )

    request.dispositivo = dispositivo

    return None


class DispositivoActivoPermission(BasePermission):
    """
    Permiso personalizado para dispositivos activos.

    Restringe el acceso a los endpoints protegidos, verificando que
    las solicitudes incluyan un código y una credencial válidos.

    Comprueba que el dispositivo esté registrado, se encuentre activo
    y que su credencial coincida con el hash almacenado.

    Cuando la validación es exitosa, permite continuar con la solicitud
    y almacena el dispositivo autenticado en request.dispositivo.

    Attributes:
        message (str): Mensaje utilizado para indicar el motivo
            por el cual se deniega el acceso.
    """
    message = "Dispositivo no autorizado."

    def has_permission(self, request, view):
        codigo = request.headers.get("X-Dispositivo")
        credencial = request.headers.get("X-Credencial")

        if not codigo or not credencial:
            registrar_rechazo_dispositivo(
                request, codigo, "CREDENCIALES_NO_PROPORCIONADAS"
            )
            self.message = "Credenciales de dispositivo requeridas."
            return False

        try:
            dispositivo = Dispositivo.objects.get(codigo=codigo)
        except Dispositivo.DoesNotExist:
            registrar_rechazo_dispositivo(
                request, codigo, "DISPOSITIVO_NO_ENCONTRADO"
            )
            self.message = "Dispositivo no encontrado."
            return False

        if not dispositivo.activo:
            registrar_rechazo_dispositivo(
                request, codigo, "DISPOSITIVO_INACTIVO", dispositivo
            )
            self.message = "El dispositivo se encuentra inactivo."
            return False

        if not check_password(credencial, dispositivo.credencial_hash):
            registrar_rechazo_dispositivo(
                request, codigo, "CREDENCIAL_INCORRECTA", dispositivo
            )
            self.message = "Credencial incorrecta."
            return False

        request.dispositivo = dispositivo

        return True