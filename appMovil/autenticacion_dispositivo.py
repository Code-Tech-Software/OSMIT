from django.contrib.auth.hashers import check_password
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import BasePermission

from .models import Dispositivo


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
        return Response(
            {
                "success": False,
                "message": "Dispositivo no encontrado."
            },
            status=status.HTTP_404_NOT_FOUND
        )

    if not dispositivo.activo:
        return Response(
            {
                "success": False,
                "message": "El dispositivo se encuentra inactivo."
            },
            status=status.HTTP_403_FORBIDDEN
        )

    if not check_password(credencial, dispositivo.credencial_hash):
        return Response(
            {
                "success": False,
                "message": "Credencial incorrecta."
            },
            status=status.HTTP_401_UNAUTHORIZED
        )

    return None


class DispositivoActivoPermission(BasePermission):
    """
    Permiso personalizado de Django REST Framework para dispositivos activos.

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
        """
        Determina si el dispositivo tiene autorización para acceder a la API.

        Extrae las credenciales de los encabezados HTTP y verifica
        su existencia, estado y autenticidad. Si alguna validación
        falla, establece el mensaje correspondiente y deniega el acceso.

        Args:
            request (Request): Solicitud HTTP con los encabezados
                X-Dispositivo y X-Credencial.
            view (APIView): Vista de Django REST Framework que
                solicita la verificación del permiso.

        Returns:
            bool: True si el dispositivo existe, está activo y
                presenta credenciales válidas; False en caso contrario.

        Ejemplo de encabezados:
            X-Dispositivo: DISP001
            X-Credencial: credencial_generada_del_dispositivo

        Notes:
            - Cuando la validación es exitosa, se asigna el dispositivo
              autenticado a request.dispositivo.
            - Los errores de permisos son gestionados por Django REST Framework.
        """
        codigo = request.headers.get("X-Dispositivo")
        credencial = request.headers.get("X-Credencial")

        if not codigo or not credencial:
            self.message = "Credenciales de dispositivo requeridas."
            return False

        try:
            dispositivo = Dispositivo.objects.get(codigo=codigo)
        except Dispositivo.DoesNotExist:
            self.message = "Dispositivo no encontrado."
            return False

        if not dispositivo.activo:
            self.message = "El dispositivo se encuentra inactivo."
            return False

        if not check_password(
            credencial,
            dispositivo.credencial_hash
        ):
            self.message = "Credencial incorrecta."
            return False

        request.dispositivo = dispositivo

        return True