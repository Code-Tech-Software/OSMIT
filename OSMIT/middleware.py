import logging
import time

logger = logging.getLogger("osmit.actividad")


class RegistroActividadMiddleware:
    """
    Registra la actividad HTTP de los usuarios de OSMIT,
    incluyendo el tiempo de respuesta y el resultado HTTP.
    """

    RUTAS_EXCLUIDAS = (
        "/static/",
        "/media/",
        "/favicon.ico",

        # Consultas automáticas de inventario
        "/terminado/salidas/stock-actual/",

        # Dashboard de Producto Terminado
        "/terminado/api/entradas-salidas/PT/",
        "/terminado/api/top-productos-salidas/PT/",
        "/terminado/api/indicadoresPT/",

        # Dashboard de Producto a Granel
        "/granel/api/top-productos-salidas/",
        "/granel/api/entradas-salidas/",
        "/granel/api/indicadores/",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        inicio = time.perf_counter()

        # Identificar al usuario antes de ejecutar la vista.
        usuario_antes = getattr(request, "user", None)

        if usuario_antes is not None and usuario_antes.is_authenticated:
            usuario_id = usuario_antes.pk
            nombre_usuario = usuario_antes.get_username()
        else:
            usuario_id = "-"
            nombre_usuario = "Anónimo"

        response = self.get_response(request)

        duracion = (time.perf_counter() - inicio) * 1000
        estado = response.status_code
        ruta = request.path

        # Excluir consultas rutinarias exitosas.
        # Los errores se registran incluso en rutas excluidas.
        if estado < 400 and ruta.startswith(self.RUTAS_EXCLUIDAS):
            return response

        # Identificar al usuario después de ejecutar la vista.
        usuario_despues = getattr(request, "user", None)

        if usuario_despues is not None and usuario_despues.is_authenticated:
            usuario_id = usuario_despues.pk
            nombre_usuario = usuario_despues.get_username()

        if estado >= 500:
            nivel = logging.ERROR
        elif estado >= 400:
            nivel = logging.WARNING
        else:
            nivel = logging.INFO

        logger.log(
            nivel,
            "Usuario=%s | ID=%s | Método=%s | Ruta=%s | "
            "HTTP=%s | Tiempo=%.2f ms",
            nombre_usuario,
            usuario_id,
            request.method,
            ruta,
            estado,
            duracion
        )

        return response