# =========================================================
# LIBRERÍAS ESTÁNDAR DE PYTHON
# =========================================================
import csv
import io
import json
import logging
import secrets

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from time import perf_counter
from uuid import UUID


# =========================================================
# DJANGO
# =========================================================
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.db import transaction
from django.db.models import (
    F, Sum, Exists, OuterRef, DecimalField, ExpressionWrapper
)
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.template.loader import get_template
from django.utils import timezone
from django.utils.dateparse import parse_datetime, parse_date
from django.utils.decorators import method_decorator
from django.utils.timezone import make_aware, is_naive
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView, ListView, DetailView


# =========================================================
# DJANGO REST FRAMEWORK
# =========================================================
from rest_framework import viewsets, status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle


# =========================================================
# LIBRERÍAS EXTERNAS
# =========================================================
from xhtml2pdf import pisa


# =========================================================
# MODELOS DE OTRAS APLICACIONES
# =========================================================
from ProductoTerminado.models import (
    SalidaPTerminado,
    DetalleSalidaPTerminado,
    EntradaPTerminado,
    DetalleEntradaPTerminado
)


# =========================================================
# FUNCIONES Y DECORADORES DE OTRAS APLICACIONES
# =========================================================
from ProductoGranel.views import get_pusher_client
from Usuario.decorators import requiere_roles, solo_administrador


# =========================================================
# APP MOVIL - MODELOS
# =========================================================
from .models import (
    PedidoReabastecimiento,
    MiniBodega,
    MiniBodegaDetalle,
    Dispositivo,
    CorteInventarioMiniBodega,
    DetalleCorteInventarioMiniBodega,
    Venta,
    Abono,
    Devolucion,
    DevolucionSustitucion,
    Rotacion,
    RotacionDetalle,
    ProductoVariacion,
    Cliente,
    Ruta
)


# =========================================================
# APP MOVIL - FORMULARIOS
# =========================================================
from .forms import (
    DispositivoForm,
    FiltroResumenOperacionesForm,
    CargarCSVForm,
    FiltroVentasForm
)


# =========================================================
# APP MOVIL - SERIALIZADORES Y AUTENTICACIÓN
# =========================================================
from appMovil.serializers import *
from .autenticacion_dispositivo import DispositivoActivoPermission


# =========================================================
# APP MOVIL - SERVICIO DE ACTUALIZACIONES ANDROID
# =========================================================
from appMovil.services.github_updates import (
    GitHubUpdateError,
    descargar_apk,
    obtener_ultima_actualizacion
)

# Create your views here.

logger_sync = logging.getLogger("osmit.sincronizacion")

class BaseSyncViewSet(viewsets.ModelViewSet):
    """ViewSet base para sincronización con permisos de dispositivos activos."""

    permission_classes = [DispositivoActivoPermission]

    def get_queryset(self):
        """Obtiene el conjunto de registros definido por el ViewSet."""
        queryset = super().get_queryset().all()
        return queryset

    def dispatch(self, request, *args, **kwargs):
        """Registra las operaciones de sincronización de los dispositivos."""
        inicio = perf_counter()

        try:
            response = super().dispatch(request, *args, **kwargs)

        except Exception:
            dispositivo = getattr(
                getattr(self, "request", None),
                "dispositivo",
                None
            )

            logger_sync.exception(
                "Acción=SINCRONIZACION_CATALOGO_ERROR | Dispositivo=%r | Dispositivo_ID=%s | Repartidor_ID=%s | Catalogo=%s | Método=%s | Ruta=%s | Tiempo=%.2f ms",
                dispositivo.codigo if dispositivo else None,
                dispositivo.pk if dispositivo else None,
                dispositivo.repartidor_id if dispositivo else None,
                self.queryset.model.__name__,
                request.method,
                request.path,
                (perf_counter() - inicio) * 1000
            )
            raise

        dispositivo = getattr(self.request, "dispositivo", None)
        tiempo_ms = (perf_counter() - inicio) * 1000
        codigo_http = response.status_code
        catalogo = self.queryset.model.__name__
        accion_viewset = getattr(self, "action", None)

        # Los rechazos de dispositivos ya se registran en el permiso.
        if dispositivo is None:
            return response

        if codigo_http >= 500:
            nivel = logging.ERROR
            accion = "SINCRONIZACION_CATALOGO_ERROR"

        elif codigo_http >= 400:
            nivel = logging.WARNING
            accion = "SINCRONIZACION_CATALOGO_RECHAZADA"

        elif request.method == "GET":
            nivel = logging.INFO
            accion = "DESCARGAR_CATALOGO"

        else:
            nivel = logging.INFO
            accion = "OPERACION_CATALOGO"

        registros = None

        if request.method == "GET" and 200 <= codigo_http < 300:
            datos = getattr(response, "data", None)

            if isinstance(datos, list):
                registros = len(datos)

            elif isinstance(datos, dict):
                resultados = datos.get("results")

                if isinstance(resultados, list):
                    registros = len(resultados)

                elif accion_viewset == "retrieve":
                    registros = 1

        logger_sync.log(
            nivel,
            "Acción=%s | Dispositivo=%r | Dispositivo_ID=%s | Repartidor_ID=%s | Catalogo=%s | Operacion=%s | Método=%s | Registros=%s | HTTP=%s | Tiempo=%.2f ms",
            accion,
            dispositivo.codigo,
            dispositivo.pk,
            dispositivo.repartidor_id,
            catalogo,
            accion_viewset,
            request.method,
            registros,
            codigo_http,
            tiempo_ms
        )

        return response

class RolViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de roles para la sincronizacion."""
    queryset = Rol.objects.all()
    serializer_class = RolSerializer


class UsuarioViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de usuarios repartidores con roles activos."""
    queryset = Usuario.objects.filter(
        rol__nombre="Repartidor",
        rol__estado=True
    )
    serializer_class = UsuarioSerializer


class CategoriaProductoViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de categorias de productos."""
    queryset = CategoriaProducto.objects.all()
    serializer_class = CategoriaProductoSerializer


class PresentacionProductoTerminadoViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de presentaciones de productos terminados."""
    queryset = PresentacionProductoTerminado.objects.all()
    serializer_class = PresentacionProductoTerminadoSerializer


class ProductoTerminadoViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de productos terminados."""
    queryset = ProductoTerminado.objects.all()
    serializer_class = ProductoTerminadoSerializer


class ProductoVariacionViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de variaciones de productos terminados."""
    queryset = ProductoVariacion.objects.all()
    serializer_class = ProductoVariacionSerializer


class VehiculoViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de vehiculos registrados"""
    queryset = Vehiculo.objects.all()
    serializer_class = VehiculoSerializer


class RutaViewSet(BaseSyncViewSet):
    """"Gestiona la sincronizacion de rutas asignadas a los repartidores"""
    queryset = Ruta.objects.all()
    serializer_class = RutaSerializer


class ClienteViewSet(BaseSyncViewSet):
    """Gestiona la sincronizacion de clientes registrados"""
    queryset = Cliente.objects.all()
    serializer_class = ClienteSerializer


class ClienteDiasVisitaViewSet(BaseSyncViewSet):
    """"Gestiona la sincronizacion de dias de visita de los clientes registrados"""
    queryset = ClienteDiasVisita.objects.all()
    serializer_class = ClienteDiasVisitaSerializer


class MiniBodegaViewSet(BaseSyncViewSet):
    """"Gestiona la sincronizacion de mini bodegas de los repartidores"""
    queryset = MiniBodega.objects.all()
    serializer_class = MiniBodegaSerializer


class MiniBodegaDetalleViewSet(BaseSyncViewSet):
    """""gestiona la sincronizacion del detalle de inventario de las minibodegas."""
    queryset = MiniBodegaDetalle.objects.all()
    serializer_class = MiniBodegaDetalleSerializer

## Esto no se usa como tal nomas esta por que si
class VentaViewSet(BaseSyncViewSet):
    queryset = Venta.objects.all()
    serializer_class = VentaSerializer


class VentaDetalleViewSet(BaseSyncViewSet):
    queryset = VentaDetalle.objects.all()
    serializer_class = VentaDetalleSerializer


class AbonoViewSet(BaseSyncViewSet):
    queryset = Abono.objects.all()
    serializer_class = AbonoSerializer

class PedidoReabastecimientoViewSet(BaseSyncViewSet):
    queryset = PedidoReabastecimiento.objects.all()
    serializer_class = PedidoReabastecimientoSerializer


class PedidoReabastecimientoDetalleViewSet(BaseSyncViewSet):
    queryset = PedidoReabastecimientoDetalle.objects.all()
    serializer_class = PedidoReabastecimientoDetalleSerializer


class PinAdminThrottle(SimpleRateThrottle):
    """"Limita los intentos de verificacion del Pin administrativo por dispositivo."""
    scope = "pin_admin"

    def get_cache_key(self, request, view):
        """"Genera una clave de limitacion usando el codigo del dispositivo o su IP."""
        codigo = getattr(getattr(request, "dispositivo", None), "codigo", None)
        if not codigo:
            codigo = self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": codigo}

    def get_rate(self):
        """Establece un limite de 5 solicitudes por minuto para la verificacion del PIN administrativo."""
        return "5/min"

@api_view(["POST"])
@permission_classes([DispositivoActivoPermission])
@throttle_classes([PinAdminThrottle])
def verificar_pin_admin(request):
    """
    Verifica el PIN administrativopara autorizar el acceso a funciones protegidas.
    Valida el formato del PIN y lo compara con el hash configurado.
    Registra los intentos fallidos por dispositivo y bloquea temporalmente
    la verificacion despues de 5 intentos fallidos."""
    pin = request.data.get("pin", "")
    if not isinstance(pin, str) or len(pin) != 6 or not pin.isdigit():
        return Response({
            "success": False,
            "message": "El PIN debe contener 6 dígitos."
        }, status=status.HTTP_400_BAD_REQUEST)

    pin_hash = settings.OSMIT_ADMIN_PIN_HASH
    if not pin_hash:
        return Response({
            "success": False,
            "message": "El PIN administrativo no está configurado."
        }, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    codigo = request.dispositivo.codigo
    clave_intentos = f"pin_admin_intentos:{codigo}"
    intentos = cache.get(clave_intentos, 0)

    if intentos >= 5:
        return Response({
            "success": False,
            "message": "Demasiados intentos. Intenta nuevamente en 15 minutos."
        }, status=status.HTTP_429_TOO_MANY_REQUESTS)

    if not check_password(pin, pin_hash):
        cache.set(clave_intentos, intentos + 1, timeout=900)
        return Response({
            "success": False,
            "message": "PIN administrativo incorrecto."
        }, status=status.HTTP_401_UNAUTHORIZED)

    cache.delete(clave_intentos)
    return Response({
        "success": True,
        "message": "PIN administrativo correcto."
    })


@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
def cerrar_mini_bodega(request):
    """
    Cierra una minibodega y actualiza las existencias finales de sus productos.

    Valida las cantidades reportadas, considerando los productos recibidos
    mediante rotaciones. Permite registrar productos nuevos provenientes
    de rotaciones y realiza el cierre dentro de una transacción atómica.

    Args:
        request (Request): Solicitud HTTP con el identificador de la
            minibodega y las cantidades finales de sus productos.

    Returns:
        Response: Confirmación de cierre o detalle de los errores encontrados.

    Ejemplo de solicitud:
        {
            "mini_bodega_id": 1,
            "productos": [
                {"producto_variacion_id": 1, "cantidad_actual": 5},
                {"producto_variacion_id": 2, "cantidad_actual": 0}
            ]
        }

    Ejemplo de respuesta exitosa (HTTP 200):
        {
            "message": "Cierre realizado correctamente"
        }

    Ejemplo de respuesta de error (HTTP 400):
        {
            "error": "La mini bodega ya está cerrada"
        }
    """
    dispositivo = request.dispositivo
    codigo_dispositivo = dispositivo.codigo
    dispositivo_id = dispositivo.pk
    repartidor_id = dispositivo.repartidor_id
    inicio = perf_counter()

    mini_bodega_id = None
    ruta_id = None
    producto_variacion_id = None
    etapa = "VALIDAR_SOLICITUD"

    detalles_actualizados = 0
    detalles_creados = 0
    cantidad_total_reportada = Decimal('0')

    def registrar_rechazo(motivo, cantidad=None, cantidad_maxima=None):
        logger_sync.warning(
            "Acción=CIERRE_MINIBODEGA_RECHAZADO | Dispositivo=%r | Dispositivo_ID=%s | Repartidor_ID=%s | MiniBodega_ID=%s | Ruta_ID=%s | Variacion_ID=%s | Cantidad_reportada=%s | Cantidad_maxima=%s | Motivo=%s | Detalles_procesados=%s | Tiempo=%.2f ms",
            codigo_dispositivo, dispositivo_id, repartidor_id,
            mini_bodega_id, ruta_id, producto_variacion_id,
            cantidad, cantidad_maxima, motivo,
            detalles_actualizados + detalles_creados,
            (perf_counter() - inicio) * 1000
        )

    serializer = CerrarMiniBodegaSerializer2(data=request.data)

    if not serializer.is_valid():
        registrar_rechazo("SERIALIZER_INVALIDO")

        logger_sync.warning(
            "Acción=CIERRE_MINIBODEGA_DATOS_INVALIDOS | Dispositivo=%r | Repartidor_ID=%s | Campos=%s",
            codigo_dispositivo, repartidor_id,
            list(serializer.errors.keys())
        )

        return Response(serializer.errors, status=400)

    data = serializer.validated_data
    mini_bodega_id = data['mini_bodega_id']
    productos = data['productos']

    logger_sync.info(
        "Acción=CIERRE_MINIBODEGA_INICIO | Dispositivo=%r | Dispositivo_ID=%s | Repartidor_ID=%s | MiniBodega_ID=%s | Productos_recibidos=%s",
        codigo_dispositivo, dispositivo_id, repartidor_id,
        mini_bodega_id, len(productos)
    )

    try:
        with transaction.atomic():
            etapa = "OBTENER_MINIBODEGA"

            try:
                mini_bodega = MiniBodega.objects.select_for_update().get(id=mini_bodega_id)
            except MiniBodega.DoesNotExist:
                registrar_rechazo("MINIBODEGA_NO_ENCONTRADA")
                return Response({"error": "Mini bodega no encontrada"}, status=404)

            ruta_id = mini_bodega.ruta_id
            estado_anterior = mini_bodega.estado

            if not mini_bodega.estado:
                registrar_rechazo("MINIBODEGA_YA_CERRADA")
                return Response({"error": "La mini bodega ya está cerrada"}, status=400)

            # =========================================================
            # PRODUCTOS RECIBIDOS MEDIANTE ROTACIONES
            # =========================================================
            etapa = "CONSULTAR_ROTACIONES"

            entradas = {
                item['producto_variacion_id']: item['total']
                for item in RotacionDetalle.objects.filter(
                    rotacion__mini_bodega=mini_bodega
                ).values('producto_variacion_id').annotate(
                    total=Sum('cantidad')
                )
            }

            # =========================================================
            # ACTUALIZAR EXISTENCIAS FINALES
            # =========================================================
            etapa = "ACTUALIZAR_EXISTENCIAS"

            for item in productos:
                producto_variacion_id = item['producto_variacion_id']
                cantidad = Decimal(str(item['cantidad_actual']))

                if cantidad < 0:
                    registrar_rechazo("CANTIDAD_NEGATIVA", cantidad)
                    return Response({"error": "Cantidad negativa no permitida"}, status=400)

                cantidad_recibida = entradas.get(producto_variacion_id, Decimal('0'))

                try:
                    detalle = MiniBodegaDetalle.objects.get(
                        mini_bodega=mini_bodega,
                        producto_variacion_id=producto_variacion_id
                    )

                    cantidad_maxima = detalle.cantidad_inicial + cantidad_recibida

                    if cantidad > cantidad_maxima:
                        registrar_rechazo(
                            "CANTIDAD_MAYOR_A_LA_PERMITIDA",
                            cantidad, cantidad_maxima
                        )

                        return Response({
                            "error": (
                                f"Cantidad mayor a la permitida para el producto "
                                f"{producto_variacion_id}. Máximo: {cantidad_maxima}"
                            )
                        }, status=400)

                    detalle.cantidad_actual = cantidad
                    detalle.save()

                    detalles_actualizados += 1
                    cantidad_total_reportada += cantidad

                except MiniBodegaDetalle.DoesNotExist:
                    # Solo permitir productos nuevos recibidos por rotación
                    cantidad_maxima = cantidad_recibida

                    if cantidad_recibida <= 0:
                        registrar_rechazo(
                            "PRODUCTO_NO_EXISTENTE_NI_RECIBIDO_POR_ROTACION",
                            cantidad, cantidad_maxima
                        )

                        return Response({
                            "error": (
                                f"El producto {producto_variacion_id} no existe "
                                f"en la minibodega ni fue recibido por rotación"
                            )
                        }, status=400)

                    if cantidad > cantidad_maxima:
                        registrar_rechazo(
                            "CANTIDAD_MAYOR_A_LA_RECIBIDA_POR_ROTACION",
                            cantidad, cantidad_maxima
                        )

                        return Response({
                            "error": (
                                f"Cantidad mayor a la recibida por rotación "
                                f"para el producto {producto_variacion_id}. "
                                f"Máximo: {cantidad_maxima}"
                            )
                        }, status=400)

                    MiniBodegaDetalle.objects.create(
                        mini_bodega=mini_bodega,
                        producto_variacion_id=producto_variacion_id,
                        cantidad_inicial=Decimal('0'),
                        cantidad_actual=cantidad
                    )

                    detalles_creados += 1
                    cantidad_total_reportada += cantidad

            # =========================================================
            # CERRAR MINIBODEGA
            # =========================================================
            etapa = "CERRAR_MINIBODEGA"
            producto_variacion_id = None

            mini_bodega.estado = False
            mini_bodega.save()

            # Registrar cierre exitoso después de confirmar la transacción
            transaction.on_commit(lambda: logger_sync.info(
                "Acción=CIERRE_MINIBODEGA_COMPLETADO | Dispositivo=%r | Dispositivo_ID=%s | Repartidor_ID=%s | MiniBodega_ID=%s | Ruta_ID=%s | Estado_anterior=%s | Estado_nuevo=%s | Productos_recibidos=%s | Detalles_actualizados=%s | Detalles_creados=%s | Cantidad_total_reportada=%s | Tiempo=%.2f ms",
                codigo_dispositivo, dispositivo_id, repartidor_id,
                mini_bodega_id, ruta_id,
                estado_anterior, mini_bodega.estado,
                len(productos), detalles_actualizados, detalles_creados,
                cantidad_total_reportada,
                (perf_counter() - inicio) * 1000
            ), robust=True)

    except Exception as e:
        logger_sync.exception(
            "Acción=CIERRE_MINIBODEGA_ERROR | Dispositivo=%r | Dispositivo_ID=%s | Repartidor_ID=%s | MiniBodega_ID=%s | Ruta_ID=%s | Variacion_ID=%s | Etapa=%s | Detalles_actualizados_antes_del_error=%s | Detalles_creados_antes_del_error=%s | Tiempo=%.2f ms",
            codigo_dispositivo, dispositivo_id, repartidor_id,
            mini_bodega_id, ruta_id, producto_variacion_id,
            etapa, detalles_actualizados, detalles_creados,
            (perf_counter() - inicio) * 1000
        )

        return Response({"error": str(e)}, status=400)

    return Response({"message": "Cierre realizado correctamente"})



@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
def crear_reabastecimiento(request):
    """
    Registra un pedido de reabastecimiento para una ruta de reparto.
    valida la ruta , el usuario asigando y los productos solicitados.
    Evita registrar pedidos duplicados mediante su uuid y guarda el
    pedido junto con sus detalles dentro de una transaccion atomica.
    Despues de confirmar el registro,envia una notificacion mediante pusher
    Args:
        request (Request): Solicitud HTTP con los datos del pedido de reabastecimiento.
    Returns:
        Response: Confirmación de creación o detalle de los errores encontrados.

    ejemplo de solicitud:
        {
            "uuid": "550e8400-e29b-41d4-a716-446655440000",
            "ruta_id": 1,
            "productos": [
                {"producto_variacion_id": 1, "cantidad": 20},
                {"producto_variacion_id": 2, "cantidad": 10}
            ]
        }
    """
    data = request.data

    ruta_id = data.get('ruta_id')
    productos = data.get('productos')
    pedido_uuid = data.get('uuid')

    if not ruta_id:
        return Response({"error": "ruta_id es requerido"}, status=400)

    if not productos:
        return Response({"error": "Debe enviar productos"}, status=400)

    if not pedido_uuid:
        return Response({"error": "uuid es requerido"}, status=400)

    try:
        ruta = Ruta.objects.get(id=ruta_id)
    except Ruta.DoesNotExist:
        return Response({"error": "Ruta no encontrada"}, status=404)

    usuario = ruta.usuario

    if not usuario:
        return Response({"error": "La ruta no tiene usuario asignado"}, status=400)

    # Evitar duplicados
    if PedidoReabastecimiento.objects.filter(uuid=pedido_uuid).exists():
        return Response({
            "message": "Este pedido ya fue registrado",
            "pedido_uuid": pedido_uuid
        }, status=200)

    # Crear pedido y detalles
    with transaction.atomic():

        pedido = PedidoReabastecimiento.objects.create(
            uuid=pedido_uuid,
            ruta=ruta,
            usuario=usuario
        )

        for item in productos:
            PedidoReabastecimientoDetalle.objects.create(
                pedido=pedido,
                pedido_uuid=pedido_uuid,
                producto_variacion_id=item['producto_variacion_id'],
                cantidad=item['cantidad']
            )

        # Notificar únicamente después de guardar correctamente
        def enviar_notificacion():
            try:
                pusher_client = get_pusher_client()

                pusher_client.trigger(
                    'reabastecimiento-channel',
                    'nuevo-reabastecimiento',
                    {
                        'message': 'Nuevo pedido de reabastecimiento',
                        'pedido_id': pedido.id,
                        'pedido_uuid': str(pedido.uuid),
                        'usuario': usuario.username,
                        'ruta': str(ruta)
                    }
                )

            except Exception as e:
                print(f"Error al enviar notificación de reabastecimiento: {e}")

        transaction.on_commit(enviar_notificacion)

    return Response({
        "message": "Pedido creado correctamente",
        "pedido_uuid": pedido.uuid
    }, status=201)


# 1. Ver lista de pedidos pendientes
@login_required
@requiere_roles("Producto Terminado")
def lista_pedidos(request):
    """Muestra los pedidos de reabastecimiento activos, ordenados del más reciente al más antiguo."""
    pedidos = PedidoReabastecimiento.objects.filter(estado=True).order_by('-id')
    return render(request, 'appMovil/reabastecimiento/lista_pedidos.html', {'pedidos': pedidos})


# 2. Ver detalles del pedido
@login_required
@requiere_roles("Producto Terminado")
def detalle_pedido(request, pedido_id):
    """
    Muestra la informacion detallada de un pedido de reabastecimiento.
    Consulta los productos solicitados, el catalogo de variaciones disponibles
    y el historial de modificaciones del pedido. Permite editar, agregar o eliminar productos
    
    Args:
        request (Request): Solicitud HTTP del usuario autenticado.
        pedido_id (int): Identificador del pedido a consultar.
    Returns:
        HttpResponse: Renderiza la plantilla con los detalles del pedido o muestra un error si no se encuentra.
    Raises:
        Http404: Si el pedido no existe.
    """
    pedido = get_object_or_404(
        PedidoReabastecimiento.objects.select_related(
            'ruta', 'usuario', 'usuario_cierre'
        ),
        id=pedido_id
    )

    detalles = pedido.pedidoreabastecimientodetalle_set.select_related(
        'producto_variacion__producto',
        'producto_variacion__presentacion'
    ).order_by('id')

    productos = ProductoVariacion.objects.select_related(
        'producto', 'presentacion'
    ).order_by('producto__nombre', 'presentacion__nombre')

    historial = pedido.historial.select_related(
        'usuario', 'producto_anterior__producto',
        'producto_anterior__presentacion',
        'producto_nuevo__producto',
        'producto_nuevo__presentacion'
    ).order_by('-fecha')

    return render(request, 'appMovil/reabastecimiento/detalle_pedido.html', {
        'pedido': pedido,
        'detalles': detalles,
        'productos': productos,
        'historial': historial,
        'puede_editar': pedido.estado and pedido.resultado == 'PENDIENTE'
    })


@login_required
@requiere_roles("Producto Terminado")
@require_POST
def editar_pedido_reabastecimiento(request, pedido_id):
    """
    Modifica un producto o la cantidad solicitada en un pedido de reabastecimiento.
    Valida  que el pedido este activo y pendiente , comprueba la cantidad
    solicitada y evita productos duplicados. Registra las modificaciones
    en el historial y actualiza pedido mediante una transaccion atomica.

    Args:
        request (HttpRequest): Solicitud POST con el identificador del detalle,
            la variacion del producto y la cantidad solicitada.
        pedido_id (int): Identificador del pedido de reabastecimiento a modificar.
    Returns:
        HttpResponseRedirect: Redirige a la vista de detalle del pedido con un mensaje de éxito o error.

    Raises:
        Http404: Si el pedido o el detalle no existen.
    """
    detalle_id = request.POST.get('detalle_id')
    variacion_id = request.POST.get('producto_variacion_id')
    cantidad = validar_cantidad_pedido(request.POST.get('cantidad'))

    if cantidad is None:
        messages.error(request, "La cantidad debe ser mayor a cero y tener máximo dos decimales.")
        return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

    with transaction.atomic():
        pedido = get_object_or_404(
            PedidoReabastecimiento.objects.select_for_update(),
            id=pedido_id
        )

        if not pedido.estado or pedido.resultado != 'PENDIENTE':
            messages.error(request, "Este pedido ya no puede modificarse.")
            return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

        detalle = get_object_or_404(
            PedidoReabastecimientoDetalle,
            id=detalle_id, pedido=pedido
        )
        variacion = get_object_or_404(ProductoVariacion, id=variacion_id)

        duplicado = PedidoReabastecimientoDetalle.objects.filter(
            pedido=pedido, producto_variacion=variacion
        ).exclude(id=detalle.id).exists()

        if duplicado:
            messages.error(request, "Este producto ya existe en el pedido.")
            return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

        producto_anterior = detalle.producto_variacion
        cantidad_anterior = detalle.cantidad

        if producto_anterior.id == variacion.id and cantidad_anterior == cantidad:
            messages.info(request, "No se realizaron cambios.")
            return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

        detalle.producto_variacion = variacion
        detalle.cantidad = cantidad
        detalle.save(update_fields=['producto_variacion', 'cantidad', 'updated_at'])

        PedidoReabastecimientoHistorial.objects.create(
            pedido=pedido,
            usuario=request.user,
            accion='MODIFICAR',
            producto_anterior=producto_anterior,
            producto_nuevo=variacion,
            cantidad_anterior=cantidad_anterior,
            cantidad_nueva=cantidad,
            observacion="Modificación de producto o cantidad solicitada."
        )

        pedido.save(update_fields=['updated_at'])

    messages.success(request, "Producto actualizado correctamente.")
    return redirect('detalle_pedido_reparto', pedido_id=pedido_id)


@login_required
@requiere_roles("Producto Terminado")
@require_POST
def agregar_producto_pedido(request, pedido_id):
    """
    Agregar un producto a un pedido de reabastecimeitno existente.
    Valida que el pedido esté activo y pendiente, comprueba que la cantidad
    sea válida y evita agregar productos duplicados. Registra el nuevo
    producto en el historial y actualiza el pedido mediante una
    transacción atómica.

    Args:
        request (HttpRequest): Solicitud POST con la variación del producto
            y la cantidad que se desea agregar.
        pedido_id (int): Identificador del pedido de reabastecimiento.

    Returns:
        HttpResponseRedirect: Redirección al detalle del pedido con un
            mensaje indicando el resultado de la operación.

    Raises:
        Http404: Si el pedido o la variación del producto no existen.
    """
    variacion_id = request.POST.get('producto_variacion_id')
    cantidad = validar_cantidad_pedido(request.POST.get('cantidad'))

    if cantidad is None:
        messages.error(request, "La cantidad debe ser mayor a cero y tener máximo dos decimales.")
        return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

    with transaction.atomic():
        pedido = get_object_or_404(
            PedidoReabastecimiento.objects.select_for_update(),
            id=pedido_id
        )

        if not pedido.estado or pedido.resultado != 'PENDIENTE':
            messages.error(request, "Este pedido ya no puede modificarse.")
            return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

        variacion = get_object_or_404(ProductoVariacion, id=variacion_id)

        if PedidoReabastecimientoDetalle.objects.filter(
            pedido=pedido, producto_variacion=variacion
        ).exists():
            messages.error(request, "Este producto ya está agregado al pedido.")
            return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

        PedidoReabastecimientoDetalle.objects.create(
            pedido=pedido,
            pedido_uuid=pedido.uuid,
            producto_variacion=variacion,
            cantidad=cantidad
        )

        PedidoReabastecimientoHistorial.objects.create(
            pedido=pedido,
            usuario=request.user,
            accion='AGREGAR',
            producto_nuevo=variacion,
            cantidad_nueva=cantidad,
            observacion="Producto agregado manualmente desde Django."
        )

        pedido.save(update_fields=['updated_at'])

    messages.success(request, "Producto agregado correctamente.")
    return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

@login_required
@requiere_roles("Producto Terminado")
@require_POST
def eliminar_producto_pedido(request, pedido_id, detalle_id):
    """
    Elimina un producto de un pedido de reabastecimiento existente.

    Valida que el pedido este activo y pendienteantes de permitir la
    eliminacion. Registra el producto y la cantidad eliminados en el
    historial, y actualiza el pedido mediante una transacción atómica.

    Args:
        request (HttpRequest): Solicitud POST del usuario autenticado.
        pedido_id (int): Identificador del pedido de reabastecimiento.
        detalle_id (int): Identificador del detalle del producto a eliminar.
    Returns:
        HttpResponseRedirect: Redirige a la vista de detalle del pedido con un mensaje de éxito o error.
    Raises:
        Http404: Si el pedido o el detalle no existen.
    """
    with transaction.atomic():
        pedido = get_object_or_404(
            PedidoReabastecimiento.objects.select_for_update(),
            id=pedido_id
        )

        if not pedido.estado or pedido.resultado != 'PENDIENTE':
            messages.error(request, "Este pedido ya no puede modificarse.")
            return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

        detalle = get_object_or_404(
            PedidoReabastecimientoDetalle,
            id=detalle_id, pedido=pedido
        )

        PedidoReabastecimientoHistorial.objects.create(
            pedido=pedido,
            usuario=request.user,
            accion='ELIMINAR',
            producto_anterior=detalle.producto_variacion,
            cantidad_anterior=detalle.cantidad,
            observacion="Producto eliminado manualmente del pedido."
        )

        detalle.delete()
        pedido.save(update_fields=['updated_at'])

    messages.success(request, "Producto eliminado correctamente.")
    return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

@login_required
@requiere_roles("Producto Terminado")
@require_POST
def rechazar_pedido_reabastecimiento(request, pedido_id):
    """
    Rechaza un pedido de reabastecimiento pendiente.
    
    Validaque el pedido esté activo y pendiente antes de permitir el rechazo.
    Actuañliza su estado y resultado, resgistra el motivo del rechazo,
    el usuario responsable y la fecha de cierre.Guarda la operacion
    en el historial mediante una transacción atómica.

    Args:
        request (HttpRequest): Solicitud POST con el motivo del rechazo,
            que puede estar vacío.
        pedido_id (int): Identificador del pedido de reabastecimiento a rechazar.
    Returns:
        HttpResponseRedirect: Redirige a la lista de pedidos con un mensaje
            indicando el resultado de la operación.
    Raises:
        Http404: Si el pedido no existe.
    """
    motivo = request.POST.get('motivo_rechazo', '').strip()

    with transaction.atomic():
        pedido = get_object_or_404(
            PedidoReabastecimiento.objects.select_for_update(),
            id=pedido_id
        )

        if not pedido.estado or pedido.resultado != 'PENDIENTE':
            messages.error(request, "Este pedido ya fue procesado o rechazado.")
            return redirect('detalle_pedido_reparto', pedido_id=pedido_id)

        pedido.estado = False
        pedido.resultado = 'RECHAZADO'
        pedido.motivo_rechazo = motivo
        pedido.usuario_cierre = request.user
        pedido.fecha_cierre = timezone.now()
        pedido.save(update_fields=[
            'estado', 'resultado', 'motivo_rechazo',
            'usuario_cierre', 'fecha_cierre', 'updated_at'
        ])

        PedidoReabastecimientoHistorial.objects.create(
            pedido=pedido,
            usuario=request.user,
            accion='RECHAZAR',
            observacion=motivo or "Pedido rechazado sin motivo especificado."
        )

    messages.success(request, f"Pedido #{pedido.id} rechazado correctamente.")
    return redirect('lista_pedidos_reparto')

@login_required
@requiere_roles("Producto Terminado")
@require_POST
def procesar_reabastecimiento(request, pedido_id):
    """
    Procesa un pedido de reabastecimineto y actualiza los inventarios.
    Valida que el pedido este activo y pendiente, comprueba sus productos
    y cantidades, y localiza la minibodega correspondinete a la rtuta.
    Reactiva la minibodega y establece las existencias  actuales como
    inventario inicial del dia
    
    Surte los productos segun la disponibilidad del inventario central,
    registra  las salidas de producto terminado y actualiza las existencias
    de la minibodega. clasifica los productos como surtidos completamente,
    parcialmente o no surtidos.
    
    Finalmente, marca el pedido como procesado, registra el usuario 
    responsable y la fecha de cierre. Todas las modificaciones se
    realiazn dentro de una transaccion atómica"""
    try:
        with transaction.atomic():

            # Bloquear el pedido para evitar modificaciones simultáneas.
            pedido = get_object_or_404(
                PedidoReabastecimiento.objects.select_for_update(),
                id=pedido_id
            )

            if not pedido.estado or pedido.resultado != 'PENDIENTE':
                messages.error(request, "Este pedido ya fue procesado o rechazado.")
                return redirect('detalle_pedido_reparto', pedido_id=pedido.id)

            detalles = list(
                PedidoReabastecimientoDetalle.objects.filter(
                    pedido=pedido
                ).select_related('producto_variacion').order_by('id')
            )

            if not detalles:
                messages.error(request, "No se puede procesar un pedido sin productos.")
                return redirect('detalle_pedido_reparto', pedido_id=pedido.id)

            # Buscar la MiniBodega correspondiente a la ruta.
            minibodega = MiniBodega.objects.filter(
                ruta=pedido.ruta
            ).order_by('-id').first()

            if not minibodega:
                messages.error(
                    request,
                    f"No se encontró una MiniBodega para la ruta {pedido.ruta.nombre}."
                )
                return redirect('detalle_pedido_reparto', pedido_id=pedido.id)

            # Bloquear variaciones y trabajar con sus existencias actuales.
            variaciones_ids = sorted({
                item.producto_variacion_id for item in detalles
            })

            variaciones = {
                variacion.id: variacion
                for variacion in ProductoVariacion.objects.select_for_update()
                .filter(id__in=variaciones_ids).order_by('id')
            }

            # Validar cantidades y productos duplicados.
            if len(variaciones_ids) != len(detalles):
                messages.error(request, "El pedido contiene productos duplicados.")
                return redirect('detalle_pedido_reparto', pedido_id=pedido.id)

            if any(item.cantidad <= 0 for item in detalles):
                messages.error(request, "El pedido contiene cantidades inválidas.")
                return redirect('detalle_pedido_reparto', pedido_id=pedido.id)

            # Reactivar la MiniBodega para el nuevo día.
            minibodega.estado = True
            minibodega.save(update_fields=['estado', 'updated_at'])

            # El inventario actual pasa a ser el inicial del nuevo día.
            MiniBodegaDetalle.objects.filter(
                mini_bodega=minibodega
            ).update(cantidad_inicial=F('cantidad_actual'))

            salida = None
            productos_completos = []
            productos_parciales = []
            productos_no_surtidos = []

            for item in detalles:
                variacion = variaciones[item.producto_variacion_id]
                cantidad_pedida = item.cantidad

                # Surtir solamente lo disponible.
                cantidad_surtir = min(
                    max(variacion.stock, 0),
                    cantidad_pedida
                )

                if cantidad_surtir <= 0:
                    productos_no_surtidos.append({
                        'producto': str(variacion),
                        'solicitado': float(cantidad_pedida),
                        'surtido': 0
                    })
                    continue

                # Crear la salida solamente cuando haya algo que surtir.
                if salida is None:
                    salida = SalidaPTerminado.objects.create(
                        fecha_salida=timezone.now(),
                        usuario=request.user,
                        ruta=pedido.ruta,
                        destino='opcion1',
                        nota=(
                            f"Salida generada por reabastecimiento. "
                            f"Pedido #{pedido.id}"
                        )
                    )

                # Descontar existencias centrales.
                variacion.stock -= cantidad_surtir
                variacion.save(update_fields=['stock'])

                # Registrar el producto realmente surtido.
                DetalleSalidaPTerminado.objects.create(
                    salida_p_terminado=salida,
                    producto_variacion=variacion,
                    cantidad=cantidad_surtir,
                    precio_unitario=variacion.precio
                )

                # Agregar las existencias a la MiniBodega.
                mb_detalle, created = MiniBodegaDetalle.objects.get_or_create(
                    mini_bodega=minibodega,
                    producto_variacion=variacion,
                    defaults={
                        'cantidad_inicial': cantidad_surtir,
                        'cantidad_actual': cantidad_surtir
                    }
                )

                if not created:
                    mb_detalle.cantidad_actual += cantidad_surtir
                    mb_detalle.cantidad_inicial = mb_detalle.cantidad_actual
                    mb_detalle.save()

                # Clasificar resultado del surtido.
                producto_resultado = {
                    'producto': str(variacion),
                    'solicitado': float(cantidad_pedida),
                    'surtido': float(cantidad_surtir)
                }

                if cantidad_surtir == cantidad_pedida:
                    productos_completos.append(producto_resultado)
                else:
                    productos_parciales.append(producto_resultado)

            # Eliminar registros sin existencias.
            MiniBodegaDetalle.objects.filter(
                mini_bodega=minibodega,
                cantidad_actual=0
            ).delete()

            # Cerrar el pedido y registrar quién lo procesó.
            pedido.estado = False
            pedido.resultado = 'PROCESADO'
            pedido.usuario_cierre = request.user
            pedido.fecha_cierre = timezone.now()
            pedido.save(update_fields=[
                'estado', 'resultado', 'usuario_cierre',
                'fecha_cierre', 'updated_at'
            ])

        # Preparar el resultado para la modal existente.
        resultado = {
            'completos': productos_completos,
            'parciales': productos_parciales,
            'no_surtidos': productos_no_surtidos
        }

        if productos_parciales or productos_no_surtidos:
            messages.warning(request, json.dumps(resultado))
        else:
            messages.success(request, json.dumps(resultado))

        return redirect('lista_pedidos_reparto')

    except Exception as e:
        messages.error(request, f"Ocurrió un error al procesar: {str(e)}")
        return redirect('detalle_pedido_reparto', pedido_id=pedido_id)


def validar_cantidad_pedido(valor):
    """
    Valida y convierte una cantidad solicitada en un pedido de reabastecimiento.
    
    Comprueba que sea un numero decimal finito, mayor a cero, con un
    máximo de dos decimales y menor a 100,000,000.Devuelve None si
    no cumple con los criterios.
    Args:
        valor (Any): Valor que se desea convertir y validar.
    Returns:
        Decimal or None: La cantidad validada como Decimal, o None si es inválida."""
    try:
        cantidad = Decimal(str(valor))
        if not cantidad.is_finite() or cantidad <= 0:
            return None
        if cantidad.as_tuple().exponent < -2 or cantidad >= Decimal('100000000'):
            return None
        return cantidad
    except (InvalidOperation, TypeError, ValueError):
        return None


# Vista para el listado
@login_required
@requiere_roles("Producto Terminado","Recursos Humanos","Producción","Producto a Granel")
def minibodega_list(request):
    """
    Muestra un listado de todas las Mini Bodegas registradas en el sistema.
    
    Consulta las minibodegas y las ordena por fecha e identificador
    de forma descendente,mmostrando primero las mas recientes.
    
    Args:
        request (HttpRequest): Solicitud HTTP del usuario autenticado.
    Returns:
        HttpResponse: Renderiza la plantilla con el listado de minibodegas.
    """
    minibodegas = MiniBodega.objects.all().order_by('-fecha', '-id')

    # Mandamos el contexto al template
    context = {
        'minibodegas': minibodegas
    }
    return render(request, 'appMovil/miniBodegas/minibodega_list.html', context)


# Vista para el detalle

@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def minibodega_detail(request, pk):
    """
    Muestra información detallada de la minibodega.

    Obtiene la minibodega mediante su clave primaria y presenta
    los productos ordenados según el orden personalizado.

    Args:
        request (HttpRequest): Solicitud HTTP del usuario autenticado.
        pk (int): Clave primaria de la minibodega a consultar.
    Returns:
        HttpResponse: Renderiza la plantilla con los detalles de la minibodega.
    Raises:
        Http404: Si la minibodega no existe.
    """
    minibodega = get_object_or_404(MiniBodega, pk=pk)

    orden_productos = {nombre.strip().upper(): i for i, nombre in enumerate(ORDEN_PRODUCTOS_CORTE_MINIBODEGA)}
    orden_presentaciones = {nombre.strip().upper(): i for i, nombre in enumerate(ORDEN_PRESENTACIONES_CORTE_MINIBODEGA)}

    detalles = list(
        MiniBodegaDetalle.objects.filter(mini_bodega=minibodega)
        .select_related('producto_variacion__producto', 'producto_variacion__presentacion')
    )

    detalles.sort(key=lambda detalle: (
        orden_productos.get(detalle.producto_variacion.producto.nombre.strip().upper(), len(orden_productos)),
        detalle.producto_variacion.producto.nombre.strip().upper(),
        orden_presentaciones.get(detalle.producto_variacion.presentacion.nombre.strip().upper(), len(orden_presentaciones)),
        detalle.producto_variacion.presentacion.nombre.strip().upper()
    ))

    context = {
        'minibodega': minibodega,
        'detalles': detalles
    }
    return render(request, 'appMovil/miniBodegas/minibodega_detail.html', context)

@login_required
@requiere_roles("Producto Terminado")
def cerrar_minibodega(request, pk):
    """
    Cierra una minibodega registrada en el sistema.
    Valda que la solicitud utilice el metodo POST y compruebe que la
    minibodega se encuentre activa antes de modificar su estado.
    Actualiza el estado de cerraro y devuelve una respuestaJSON
    indicacndo ek resultado de la operación.

    Args:
        request (HttpRequest): Solicitud HTTP del usuario autenticado.
        pk (int): Clave primaria de la minibodega a cerrar.
    Returns:
        JsonResponse: Respuesta JSON indicando el éxito o error de la operación.
    """
    if request.method != 'POST':
        return JsonResponse({
            'success': False,
            'message': 'Método no permitido.'
        }, status=405)

    try:
        minibodega = get_object_or_404(
            MiniBodega,
            pk=pk
        )

        if not minibodega.estado:
            return JsonResponse({
                'success': False,
                'message': 'La Mini Bodega ya está cerrada.'
            })

        minibodega.estado = False
        minibodega.save()

        return JsonResponse({
            'success': True,
            'message': 'La Mini Bodega ha sido cerrada correctamente.'
        })

    except Exception as e:

        return JsonResponse({
            'success': False,
            'message': str(e)
        })


from django.http import JsonResponse

@login_required
@requiere_roles("Producto Terminado")
def abrir_minibodega_manual(request, pk):
    """
    Abre manualmente una minibodega y prepara su inventario inicial.
    
    Valida que la solicitud utilice el metodo POST, elimina los productos
    sin existencias y actualiza la cantidad inical de los productos
    restantes utilizando la cantidad actual. Finalmenete, establece
    la minibodega como activa.
    
    Args:
        request (HttpRequest): Solicitud HTTP del usuario autenticado.
        pk (int): Clave primaria de la minibodega a abrir.
    Returns:
        JsonResponse:  Resultado de la operación, indicando si la apertura
            fue exitosa o el motivo por el que no pudo realizarse."""
    if request.method == 'POST':

        try:
            minibodega = get_object_or_404(
                MiniBodega,
                pk=pk
            )

            # Eliminar productos que ya no tienen existencia
            MiniBodegaDetalle.objects.filter(
                mini_bodega=minibodega,
                cantidad_actual=0
            ).delete()

            # Lo que quedó pasa a ser el nuevo inicial
            MiniBodegaDetalle.objects.filter(
                mini_bodega=minibodega,
                cantidad_actual__gt=0
            ).update(
                cantidad_inicial=F('cantidad_actual')
            )

            # Abrir MiniBodega
            minibodega.estado = True
            minibodega.save()

            return JsonResponse({
                'success': True,
                'message': 'La Mini Bodega ha sido abierta exitosamente.'
            })

        except Exception as e:

            return JsonResponse({
                'success': False,
                'message': str(e)
            })

    return JsonResponse({
        'success': False,
        'message': 'Método no permitido.'
    }, status=405)

#  ESto solo debe tenerlo producto terminado y admin por defecto
@login_required
@requiere_roles("Producto Terminado")
def regresar_producto_bodega(request, detalle_pk):
    """
     Regresa existencias de una minibodega al inventario principal.

    Valida que la solicitud utilice el método POST y que la cantidad
    solicitada sea mayor a cero y no supere las existencias disponibles.
    Descuenta la cantidad de la minibodega, actualiza su inventario
    inicial y elimina el detalle si las existencias llegan a cero.

    Incrementa el stock del producto en la bodega principal y registra
    el movimiento mediante una entrada de producto terminado.
    Todas las modificaciones se realizan dentro de una transacción
    atómica para mantener la consistencia de los inventarios.

    Args:
        request (HttpRequest): Solicitud POST con un cuerpo JSON que
            contiene la cantidad de producto que se desea regresar.
        detalle_pk (int): Identificador del detalle de inventario
            de la minibodega.

    Returns:
        JsonResponse: Resultado de la operación, indicando si el retorno
            fue exitoso o el motivo por el que no pudo realizarse.
    """
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            cantidad_a_regresar = Decimal(str(data.get('cantidad', 0)))

            if cantidad_a_regresar <= 0:
                return JsonResponse({
                    'success': False,
                    'message': 'La cantidad debe ser mayor a 0.'
                })

            with transaction.atomic():

                detalle = (
                    MiniBodegaDetalle.objects
                    .select_for_update()
                    .get(pk=detalle_pk)
                )

                if cantidad_a_regresar > detalle.cantidad_actual:
                    return JsonResponse({
                        'success': False,
                        'message': 'No puedes regresar más de lo que hay en la Mini Bodega.'
                    })

                # Guardamos la MiniBodega y producto antes de modificar/eliminar
                minibodega = detalle.mini_bodega

                variacion = (
                    ProductoVariacion.objects
                    .select_for_update()
                    .get(pk=detalle.producto_variacion.id)
                )

                # 1. Restar de la MiniBodega
                detalle.cantidad_actual -= cantidad_a_regresar

                # 2. La cantidad que queda se convierte en la nueva inicial
                detalle.cantidad_inicial = detalle.cantidad_actual

                # 3. Si ya no queda producto, eliminar el detalle
                if detalle.cantidad_actual == 0:
                    detalle.delete()
                else:
                    detalle.save()

                # 4. Sumar al stock principal
                variacion.stock += cantidad_a_regresar
                variacion.save()

                # 5. Registrar la entrada para historial
                entrada = EntradaPTerminado.objects.create(
                    fecha_entrada=timezone.now(),
                    usuario=request.user,
                    nota=(
                        f"Retorno desde Mini Bodega #{minibodega.id} "
                        f"(Ruta: {minibodega.ruta.nombre})"
                    )
                )

                DetalleEntradaPTerminado.objects.create(
                    entrada_p_terminado=entrada,
                    producto_variacion=variacion,
                    cantidad=cantidad_a_regresar
                )

            return JsonResponse({
                'success': True,
                'message': 'El stock ha sido regresado a la bodega principal.'
            })

        except Exception as e:
            return JsonResponse({
                'success': False,
                'message': str(e)
            })

    return JsonResponse({
        'success': False,
        'message': 'Método no permitido.'
    }, status=405)





# views.py
from django.shortcuts import render, redirect
from django.contrib import messages
from .forms import MiniBodegaForm, FiltroDevolucionesForm

@login_required
@requiere_roles("Producto Terminado","Recursos Humanos")
def agregar_minibodega(request):
    """
    Permite registrar una nueva minibodega en el sistema.

    Muestra el formulario de registro mediante GET y procesa los datos
    recibidos mediante POST. Valida la información antes de guardar
    la minibodega y muestra mensajes de éxito o error según el resultado.

    Args:
        request (HttpRequest): Solicitud HTTP del usuario, que puede
            contener los datos del formulario de registro.

    Returns:
        HttpResponse | HttpResponseRedirect: Formulario de registro
            o redirección al listado de minibodegas tras guardar
            correctamente la información.
    """
    if request.method == 'POST':
        form = MiniBodegaForm(request.POST)
        if form.is_valid():
            form.save()
            # Esto activará la notificación Notyf que ya tienes en tu HTML base
            messages.success(request, 'Mini Bodega agregada exitosamente.')
            return redirect('minibodega_lista')
        else:
            messages.error(request, 'Error al guardar. Revisa los datos del formulario.')
    else:
        form = MiniBodegaForm()

    context = {
        'form': form
    }
    return render(request, 'appMovil/miniBodegas/minibodega_form.html', context)


##Nuevas apis 

@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
def sync_ventas(request):
    """
    Sincroniza las ventas y sus detalles enviados desde la aplicación Android.

    Registra las ventas evitando duplicados mediante UUID, valida los usuarios
    y clientes asociados, y determina el estado de pago según el tipo y
    modalidad de venta.

    Las ventas a crédito por transferencia se registran como pagadas,
    sin saldo pendiente y sin incrementar el adeudo del cliente.
    Las ventas a crédito normales conservan su comportamiento habitual.

    Posteriormente, registra los detalles asociados a cada venta, evitando
    duplicados. Todas las operaciones se realizan dentro de una transacción
    atómica para mantener la integridad de los registros.

    No realiza movimientos de inventario.

    Args:
        request (Request): Solicitud POST con las listas de ventas y detalles.

    Returns:
        Response: Confirmación de la sincronización realizada.

    Ejemplo de solicitud:
        {
            "ventas": [
                {
                    "uuid": "11111111-1111-1111-1111-111111111111",
                    "usuario_id": 2,
                    "cliente_id": 10,
                    "total": 150.00,
                    "tipo_venta": "CREDITO",
                    "fecha": "2026-05-19T10:02:10",
                    "credito_por_transferencia": true
                }
            ],
            "detalles": [
                {
                    "uuid": "aaaaaaa1-aaaa-aaaa-aaaa-aaaaaaaaaaa1",
                    "venta_uuid": "11111111-1111-1111-1111-111111111111",
                    "producto_variacion_id": 5,
                    "cantidad": 2,
                    "precio_unitario": 75.00,
                    "nombre_producto": "Coca 600ml"
                }
            ]
        }
    """
    data = request.data
    ventas = data.get('ventas', [])
    detalles = data.get('detalles', [])
    ventas_cache = {}
    hubo_omisiones = False

    dispositivo = request.dispositivo

    with transaction.atomic():
        # Registrar ventas
        for v in ventas:
            if Venta.objects.filter(uuid=v.get('uuid')).exists():
                continue

            usuario = Usuario.objects.filter(id=v.get('usuario_id')).first()
            if not usuario:
                hubo_omisiones = True
                continue

            cliente = Cliente.objects.filter(id=v.get('cliente_id')).first() if v.get('cliente_id') else None
            total = Decimal(str(v.get('total', 0)))
            tipo = v.get('tipo_venta', 'CONTADO')

            credito_por_transferencia = (
                tipo == "CREDITO" and
                v.get('credito_por_transferencia', False) is True
            )

            if total <= 0:
                hubo_omisiones = True
                continue

            if tipo == "CONTADO" or credito_por_transferencia:
                estado = "PAGADO"
                saldo = Decimal("0.00")
            else:
                estado = "PENDIENTE"
                saldo = total

            fecha_str = v.get('fecha')
            if fecha_str:
                try:
                    fecha = datetime.fromisoformat(fecha_str)
                    if timezone.is_naive(fecha):
                        fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
                except:
                    fecha = timezone.now()
            else:
                fecha = timezone.now()

            venta = Venta.objects.create(
                uuid=v.get('uuid'), cliente=cliente, usuario=usuario,
                total=total, tipo_venta=tipo, estado_pago=estado,
                saldo_pendiente=saldo, fecha=fecha,
                credito_por_transferencia=credito_por_transferencia
            )

            if tipo == "CREDITO" and cliente and not credito_por_transferencia:
                cliente.saldo_adeudo += Decimal(str(total))
                cliente.save()

            ventas_cache[str(v.get('uuid'))] = venta

        # Registrar detalles de ventas
        for d in detalles:
            if VentaDetalle.objects.filter(uuid=d.get('uuid')).exists():
                continue

            venta = ventas_cache.get(d.get('venta_uuid')) or Venta.objects.filter(
                uuid=d.get('venta_uuid')
            ).first()

            if not venta:
                raise Exception(f"Venta no encontrada para detalle {d.get('uuid')}")

            VentaDetalle.objects.create(
                uuid=d.get('uuid'), venta=venta,
                producto_variacion_id=d.get('producto_variacion_id'),
                cantidad=d.get('cantidad'),
                precio_unitario=d.get('precio_unitario'),
                nombre_producto=d.get('nombre_producto', 'Producto')
            )

        # Registrar resultado únicamente después de guardar la transacción
        nivel = logging.WARNING if hubo_omisiones else logging.INFO
        resultado = "Ventas sincronizadas con registros omitidos" if hubo_omisiones else "Ventas sincronizadas correctamente"

        transaction.on_commit(lambda: logger_sync.log(
            nivel,
            "Acción=SYNC_VENTAS | Dispositivo=%r | Repartidor_ID=%s | Resultado=%s",
            dispositivo.codigo, dispositivo.repartidor_id, resultado
        ), robust=True)

    return Response({"message": "Ventas sincronizadas correctamente"})


@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
def sync_abonos(request):
    """
    Sincroniza los abonos registrados desde la aplicación Android.

    Evita duplicados mediante UUID y verifica la existencia de la venta
    y el usuario asociados. Valida el monto y conserva la fecha original
    del abono, utilizando la fecha actual cuando no está disponible.

    No permite registrar abonos en ventas a crédito por transferencia,
    debido a que estas no generan saldo pendiente ni adeudo del cliente.

    Actualiza el saldo pendiente y estado de pago de cada venta, además
    del saldo adeudado por el cliente correspondiente. Todas las operaciones
    se ejecutan dentro de una transacción atómica.

    Args:
        request (Request): Solicitud POST con una lista de abonos en JSON.

    Returns:
        Response: Confirmación de la sincronización realizada.

    Raises:
        Exception: Si alguno de los abonos contiene un monto no válido
            o corresponde a una venta a crédito por transferencia.

    Ejemplo de solicitud:
        {
            "abonos": [
                {
                    "uuid": "33333333-3333-3333-3333-333333333333",
                    "venta_uuid": "11111111-1111-1111-1111-111111111111",
                    "usuario_id": 5,
                    "monto": 50.00,
                    "fecha": "2026-05-19T10:02:10"
                }
            ]
        }
    """
    data = request.data
    abonos = data.get('abonos', [])
    dispositivo = request.dispositivo
    hubo_omisiones = False

    with transaction.atomic():
        for a in abonos:
            # Evitar duplicados
            if Abono.objects.filter(uuid=a.get('uuid')).exists():
                continue

            # Verificar venta
            venta = Venta.objects.filter(uuid=a.get('venta_uuid')).first()
            if not venta:
                hubo_omisiones = True
                continue

            # Impedir abonos en ventas a crédito por transferencia
            if venta.credito_por_transferencia:
                raise Exception(f"No se permiten abonos en ventas por transferencia: {venta.uuid}")

            # Verificar usuario
            usuario = Usuario.objects.filter(id=a.get('usuario_id')).first()
            if not usuario:
                hubo_omisiones = True
                continue

            monto = Decimal(str(a.get('monto', 0)))
            if monto <= 0:
                raise Exception(f"Monto inválido en abono {a.get('uuid')}")

            # Fecha desde Android
            fecha_str = a.get('fecha')
            if fecha_str:
                try:
                    fecha = datetime.fromisoformat(fecha_str)
                    if timezone.is_naive(fecha):
                        fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
                except:
                    fecha = timezone.now()
            else:
                fecha = timezone.now()

            # Crear abono
            Abono.objects.create(
                uuid=a.get('uuid'),
                venta=venta,
                venta_uuid=a.get('venta_uuid'),
                usuario=usuario,
                monto=monto,
                fecha=fecha
            )

            # Actualizar venta
            venta.saldo_pendiente -= monto

            if venta.saldo_pendiente <= 0:
                venta.saldo_pendiente = 0
                venta.estado_pago = "PAGADO"
            elif venta.saldo_pendiente < venta.total:
                venta.estado_pago = "PARCIAL"
            else:
                venta.estado_pago = "PENDIENTE"

            venta.save()

            # Actualizar cliente
            if venta.cliente:
                cliente = venta.cliente
                cliente.saldo_adeudo -= monto

                if cliente.saldo_adeudo < 0:
                    cliente.saldo_adeudo = 0

                cliente.save()

        # Registrar resultado de la sincronización
        nivel = logging.WARNING if hubo_omisiones else logging.INFO
        resultado = "Abonos sincronizados con registros omitidos" if hubo_omisiones else "Abonos sincronizados correctamente"

        transaction.on_commit(lambda: logger_sync.log(
            nivel,
            "Acción=SYNC_ABONOS | Dispositivo=%r | Repartidor_ID=%s | Resultado=%s",
            dispositivo.codigo, dispositivo.repartidor_id, resultado
        ), robust=True)

    return Response({"message": "Abonos sincronizados correctamente"})

@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
def sync_devoluciones(request):
    """
    Sincroniza las devoluciones registradas desde la aplicación Android.

    Procesa devoluciones, detalles, mermas y sustituciones, evitando
    registros duplicados mediante UUID. Verifica la existencia de los
    usuarios y minibodegas asociados, conserva las fechas originales
    y registra las diferencias monetarias y formas de liquidación.

    Valida que las sustituciones correspondan a los detalles de sus
    devoluciones y que sus cantidades y precios sean válidos.
    Todas las operaciones se ejecutan dentro de una transacción atómica
    para garantizar la integridad de los registros.

    Args:
        request (Request): Solicitud POST con un cuerpo JSON que contiene
            las listas de devoluciones, detalles, mermas y sustituciones.

    Returns:
        Response: Confirmación de la sincronización completada correctamente.

    Raises:
        ValueError: Si una sustitución no corresponde al detalle de su
            devolución o contiene cantidades o precios inválidos.
        Devolucion.DoesNotExist: Si no existe una devolución referenciada.
        DevolucionDetalle.DoesNotExist: Si no existe un detalle referenciado
            por una sustitución.

    Ejemplo de solicitud:
        {
            "devoluciones": [
                {
                    "uuid": "11111111-1111-1111-1111-111111111111",
                    "tipo": "Devolución de cliente",
                    "cliente_id": 10,
                    "usuario_id": 3,
                    "mini_bodega_id": 1,
                    "fecha": "2026-10-03T14:30:00",
                    "descripcion": "",
                    "diferencia_dinero": 0,
                    "tipo_diferencia": "SIN_DIFERENCIA",
                    "forma_liquidacion": "EFECTIVO"
                }
            ],
            "detalles": [
                {
                    "uuid": "22222222-2222-2222-2222-222222222222",
                    "devolucion_uuid": "11111111-1111-1111-1111-111111111111",
                    "producto_variacion_id": 5,
                    "cantidad": 2,
                    "precio_unitario": 20.00
                }
            ],
            "mermas": [
                {
                    "uuid": "33333333-3333-3333-3333-333333333333",
                    "mini_bodega_id": 1,
                    "producto_variacion_id": 5,
                    "cantidad": 2,
                    "devolucion_uuid": "11111111-1111-1111-1111-111111111111"
                }
            ],
            "sustituciones": [
                {
                    "uuid": "44444444-4444-4444-4444-444444444444",
                    "devolucion_uuid": "11111111-1111-1111-1111-111111111111",
                    "devolucion_detalle_uuid": "22222222-2222-2222-2222-222222222222",
                    "producto_variacion_id": 8,
                    "cantidad": 1,
                    "precio_unitario": 40.00
                }
            ]
        }

    Ejemplo de respuesta:
        {
            "message": "Sincronización completada correctamente"
        }
    """
    data = request.data
    devoluciones = data.get('devoluciones', [])
    detalles = data.get('detalles', [])
    mermas = data.get('mermas', [])
    sustituciones = data.get('sustituciones', [])
    dispositivo = request.dispositivo
    hubo_omisiones = False

    with transaction.atomic():
        # =========================================================
        # 1. DEVOLUCIONES
        # =========================================================
        for d in devoluciones:
            if Devolucion.objects.filter(uuid=d['uuid']).exists():
                continue

            if not Usuario.objects.filter(id=d['usuario_id']).exists():
                hubo_omisiones = True
                continue

            if not MiniBodega.objects.filter(id=d['mini_bodega_id']).exists():
                hubo_omisiones = True
                continue

            fecha_str = d.get('fecha')
            if fecha_str:
                try:
                    fecha = datetime.fromisoformat(fecha_str)
                    if timezone.is_naive(fecha):
                        fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
                except:
                    fecha = timezone.now()
            else:
                fecha = timezone.now()

            Devolucion.objects.create(
                uuid=d['uuid'],
                tipo=d['tipo'],
                cliente_id=d.get('cliente_id'),
                usuario_id=d['usuario_id'],
                mini_bodega_id=d['mini_bodega_id'],
                fecha=fecha,
                descripcion=d.get('descripcion', ''),
                sincronizado=True,
                diferencia_dinero=Decimal(str(d.get('diferencia_dinero', 0))),
                tipo_diferencia=d.get('tipo_diferencia', 'SIN_DIFERENCIA'),
                forma_liquidacion=d.get('forma_liquidacion', 'EFECTIVO')
            )

        # =========================================================
        # 2. DETALLES
        # =========================================================
        for det in detalles:
            if DevolucionDetalle.objects.filter(uuid=det['uuid']).exists():
                continue

            devolucion = Devolucion.objects.get(uuid=det['devolucion_uuid'])

            DevolucionDetalle.objects.create(
                uuid=det['uuid'],
                devolucion=devolucion,
                devolucion_uuid=det['devolucion_uuid'],
                producto_variacion_id=det['producto_variacion_id'],
                cantidad=det['cantidad'],
                precio_unitario=det.get('precio_unitario', 0),
                cambio_por_dinero=det.get('cambio_por_dinero', False)
            )

        # =========================================================
        # 3. MERMAS
        # =========================================================
        for m in mermas:
            if MiniBodegaDetalleMerma.objects.filter(uuid=m['uuid']).exists():
                continue

            devolucion = None
            if m.get('devolucion_uuid'):
                devolucion = Devolucion.objects.get(uuid=m['devolucion_uuid'])

            MiniBodegaDetalleMerma.objects.create(
                uuid=m['uuid'],
                mini_bodega_id=m['mini_bodega_id'],
                producto_variacion_id=m['producto_variacion_id'],
                cantidad=m['cantidad'],
                devolucion=devolucion,
                devolucion_uuid=m.get('devolucion_uuid')
            )

        # =========================================================
        # 4. SUSTITUCIONES
        # =========================================================
        for s in sustituciones:
            if DevolucionSustitucion.objects.filter(uuid=s['uuid']).exists():
                continue

            devolucion = Devolucion.objects.get(uuid=s['devolucion_uuid'])
            detalle = DevolucionDetalle.objects.get(uuid=s['devolucion_detalle_uuid'])

            if detalle.devolucion_id != devolucion.id:
                raise ValueError("La sustitución no corresponde al detalle de esta devolución")

            cantidad = Decimal(str(s.get('cantidad', 0)))
            precio = Decimal(str(s.get('precio_unitario', 0)))

            if not cantidad.is_finite() or cantidad <= 0:
                raise ValueError(f"Cantidad inválida en sustitución {s['uuid']}")

            if not precio.is_finite() or precio < 0:
                raise ValueError(f"Precio inválido en sustitución {s['uuid']}")

            DevolucionSustitucion.objects.create(
                uuid=s['uuid'],
                devolucion=devolucion,
                devolucion_detalle=detalle,
                producto_sustituto_id=s['producto_variacion_id'],
                cantidad=cantidad,
                precio_unitario=precio,
                sincronizado=True
            )

        # Registrar resultado de la sincronización
        nivel = logging.WARNING if hubo_omisiones else logging.INFO
        resultado = "Devoluciones sincronizadas con registros omitidos" if hubo_omisiones else "Devoluciones sincronizadas correctamente"

        transaction.on_commit(lambda: logger_sync.log(
            nivel,
            "Acción=SYNC_DEVOLUCIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=%s",
            dispositivo.codigo, dispositivo.repartidor_id, resultado
        ), robust=True)

    return Response({"message": "Sincronización completada correctamente"})


@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
def sync_cancelaciones(request):
    """
    Sincroniza las cancelaciones de ventas registradas desde la aplicación Android.

    Procesa las cancelaciones y sus detalles, evitando registros duplicados
    mediante UUID. Verifica la existencia de los usuarios, minibodegas y
    productos asociados, y conserva las fechas originales de las operaciones.

    Registra cada cancelación con su venta de referencia, motivo e importe
    total, junto con los productos y cantidades correspondientes.

    No modifica el inventario, el adeudo del cliente ni los abonos.
    """
    data = request.data
    cancelaciones = data.get('cancelaciones', [])
    detalles = data.get('detalles', [])
    dispositivo = request.dispositivo
    hubo_omisiones = False

    with transaction.atomic():
        # Registrar cancelaciones
        for c in cancelaciones:
            if CancelacionVenta.objects.filter(uuid=c['uuid']).exists():
                continue

            usuario = Usuario.objects.filter(id=c['usuario_id']).first()
            if not usuario:
                hubo_omisiones = True
                continue

            mini_bodega = MiniBodega.objects.filter(id=c['mini_bodega_id']).first()
            if not mini_bodega:
                hubo_omisiones = True
                continue

            fecha_str = c.get('fecha')
            if fecha_str:
                try:
                    fecha = datetime.fromisoformat(fecha_str)
                    if timezone.is_naive(fecha):
                        fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
                except:
                    fecha = timezone.now()
            else:
                fecha = timezone.now()

            CancelacionVenta.objects.create(
                uuid=c['uuid'],
                venta_uuid=c['venta_uuid'],
                usuario=usuario,
                mini_bodega=mini_bodega,
                fecha=fecha,
                total=c['total'],
                motivo=c.get('motivo', '')
            )

        # Registrar detalles de cancelaciones
        for detalle in detalles:
            if CancelacionVentaDetalle.objects.filter(uuid=detalle['uuid']).exists():
                continue

            cancelacion = CancelacionVenta.objects.get(
                uuid=detalle['cancelacion_uuid']
            )

            producto_variacion = ProductoVariacion.objects.filter(
                id=detalle['producto_variacion_id']
            ).first()

            if not producto_variacion:
                hubo_omisiones = True
                continue

            CancelacionVentaDetalle.objects.create(
                uuid=detalle['uuid'],
                cancelacion=cancelacion,
                cancelacion_uuid=detalle['cancelacion_uuid'],
                producto_variacion=producto_variacion,
                nombre_producto=detalle['nombre_producto'],
                cantidad=detalle['cantidad'],
                precio_unitario=detalle.get('precio_unitario', 0)
            )

        # Registrar resultado de la sincronización
        nivel = logging.WARNING if hubo_omisiones else logging.INFO
        resultado = "Cancelaciones de ventas sincronizadas con registros omitidos" if hubo_omisiones else "Cancelaciones de ventas sincronizadas correctamente"

        transaction.on_commit(lambda: logger_sync.log(
            nivel,
            "Acción=SYNC_CANCELACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=%s",
            dispositivo.codigo, dispositivo.repartidor_id, resultado
        ), robust=True)

    return Response({"message": "Cancelaciones sincronizadas correctamente"})

@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
def sync_cancelaciones_devoluciones(request):
    """
    Sincroniza las cancelaciones de devoluciones desde la aplicación Android.

    Procesa las cancelaciones, sus detalles y productos de sustitución,
    evitando registros duplicados mediante UUID. Verifica la existencia
    de los usuarios, minibodegas y productos asociados, y conserva las
    fechas originales de las operaciones.

    Registra el motivo, importe total, diferencias monetarias y forma
    de liquidación de cada cancelación. Los detalles y sustituciones
    se vinculan con su cancelación correspondiente.

    Todas las operaciones se ejecutan dentro de una transacción atómica
    para mantener la integridad de los registros.

    Args:
        request (Request): Solicitud POST con un cuerpo JSON que contiene
            las listas de cancelaciones, detalles y sustituciones.

    Returns:
        Response: Confirmación de la sincronización completada correctamente.

    Raises:
        CancelacionDevolucion.DoesNotExist: Si no existe la cancelación
            referenciada por un detalle o una sustitución.

    Ejemplo de solicitud:
        {
            "cancelaciones": [
                {
                    "uuid": "11111111-1111-1111-1111-111111111111",
                    "devolucion_uuid": "22222222-2222-2222-2222-222222222222",
                    "usuario_id": 3,
                    "mini_bodega_id": 1,
                    "fecha": "2026-10-03T14:30:00",
                    "total": 100.00,
                    "motivo": "Error al registrar la devolución",
                    "diferencia_dinero": 20.00,
                    "tipo_diferencia": "CLIENTE_PAGA",
                    "forma_liquidacion": "EFECTIVO"
                }
            ],
            "detalles": [
                {
                    "uuid": "33333333-3333-3333-3333-333333333333",
                    "cancelacion_uuid": "11111111-1111-1111-1111-111111111111",
                    "producto_variacion_id": 5,
                    "nombre_producto": "Producto devuelto",
                    "cantidad": 2,
                    "precio_unitario": 50.00
                }
            ],
            "sustituciones": [
                {
                    "uuid": "44444444-4444-4444-4444-444444444444",
                    "cancelacion_uuid": "11111111-1111-1111-1111-111111111111",
                    "producto_variacion_id": 8,
                    "nombre_producto": "Producto sustituto",
                    "cantidad": 2,
                    "precio_unitario": 40.00
                }
            ]
        }

    Ejemplo de respuesta:
        {
            "message": "Cancelaciones de devoluciones sincronizadas correctamente"
        }
    """
    data = request.data
    cancelaciones = data.get('cancelaciones', [])
    detalles = data.get('detalles', [])
    sustituciones = data.get('sustituciones', [])
    dispositivo = request.dispositivo
    hubo_omisiones = False

    with transaction.atomic():
        # =========================================================
        # 1. CANCELACIONES
        # =========================================================
        for c in cancelaciones:
            if CancelacionDevolucion.objects.filter(uuid=c['uuid']).exists():
                continue

            usuario = Usuario.objects.filter(id=c['usuario_id']).first()
            if not usuario:
                hubo_omisiones = True
                continue

            mini_bodega = MiniBodega.objects.filter(id=c['mini_bodega_id']).first()
            if not mini_bodega:
                hubo_omisiones = True
                continue

            fecha_str = c.get('fecha')
            if fecha_str:
                try:
                    fecha = datetime.fromisoformat(fecha_str)
                    if timezone.is_naive(fecha):
                        fecha = timezone.make_aware(fecha, timezone.get_current_timezone())
                except:
                    fecha = timezone.now()
            else:
                fecha = timezone.now()

            CancelacionDevolucion.objects.create(
                uuid=c['uuid'],
                devolucion_uuid=c['devolucion_uuid'],
                usuario=usuario,
                mini_bodega=mini_bodega,
                fecha=fecha,
                total=c['total'],
                motivo=c.get('motivo', ''),
                diferencia_dinero=Decimal(str(c.get('diferencia_dinero', 0))),
                tipo_diferencia=c.get('tipo_diferencia', 'SIN_DIFERENCIA'),
                forma_liquidacion=c.get('forma_liquidacion', 'EFECTIVO')
            )

        # =========================================================
        # 2. DETALLES
        # =========================================================
        for detalle in detalles:
            if CancelacionDevolucionDetalle.objects.filter(uuid=detalle['uuid']).exists():
                continue

            cancelacion = CancelacionDevolucion.objects.get(
                uuid=detalle['cancelacion_uuid']
            )

            producto_variacion = ProductoVariacion.objects.filter(
                id=detalle['producto_variacion_id']
            ).first()

            if not producto_variacion:
                hubo_omisiones = True
                continue

            CancelacionDevolucionDetalle.objects.create(
                uuid=detalle['uuid'],
                cancelacion=cancelacion,
                cancelacion_uuid=detalle['cancelacion_uuid'],
                producto_variacion=producto_variacion,
                nombre_producto=detalle['nombre_producto'],
                cantidad=detalle['cantidad'],
                precio_unitario=detalle.get('precio_unitario', 0),
                cambio_por_dinero=detalle.get('cambio_por_dinero', False)
            )

        # =========================================================
        # 3. SUSTITUCIONES
        # =========================================================
        for sustitucion in sustituciones:
            if CancelacionDevolucionSustitucion.objects.filter(uuid=sustitucion['uuid']).exists():
                continue

            cancelacion = CancelacionDevolucion.objects.get(
                uuid=sustitucion['cancelacion_uuid']
            )

            producto_variacion = ProductoVariacion.objects.filter(
                id=sustitucion['producto_variacion_id']
            ).first()

            if not producto_variacion:
                hubo_omisiones = True
                continue

            CancelacionDevolucionSustitucion.objects.create(
                uuid=sustitucion['uuid'],
                cancelacion=cancelacion,
                cancelacion_uuid=sustitucion['cancelacion_uuid'],
                producto_variacion=producto_variacion,
                nombre_producto=sustitucion['nombre_producto'],
                cantidad=sustitucion['cantidad'],
                precio_unitario=sustitucion.get('precio_unitario', 0)
            )

        # Registrar resultado de la sincronización
        nivel = logging.WARNING if hubo_omisiones else logging.INFO
        resultado = "Cancelaciones de devoluciones sincronizadas con registros omitidos" if hubo_omisiones else "Cancelaciones de devoluciones sincronizadas correctamente"

        transaction.on_commit(lambda: logger_sync.log(
            nivel,
            "Acción=SYNC_CANCELACIONES_DEVOLUCIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=%s",
            dispositivo.codigo, dispositivo.repartidor_id, resultado
        ), robust=True)

    return Response({"message": "Cancelaciones de devoluciones sincronizadas correctamente"})





@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
@transaction.atomic
def sync_rotaciones(request):
    """
    Sincroniza las rotaciones de productos registradas desde la aplicación Android.

    Procesa rotaciones, detalles y sustituciones, evitando registros duplicados
    mediante UUID. Valida el formato de los datos, las fechas, los valores
    decimales y las diferencias económicas asociadas a cada operación.

    Comprueba que las sustituciones correspondan a los detalles de su
    rotación y registra las cantidades, precios y productos involucrados.
    Todas las operaciones se ejecutan dentro de una transacción atómica,
    revirtiendo los cambios si ocurre algún error.

    Args:
        request (Request): Solicitud POST con un cuerpo JSON que contiene
            las listas de rotaciones, detalles y sustituciones.

    Returns:
        Response: Confirmación de la sincronización y cantidad de registros
            recibidos por categoría. Devuelve HTTP 400 si los datos son
            inválidos o se produce un error durante el procesamiento.

    Ejemplo de solicitud:
        {
            "rotaciones": [
                {
                    "uuid": "11111111-1111-1111-1111-111111111111",
                    "cliente_id": 10,
                    "usuario_id": 3,
                    "mini_bodega_id": 1,
                    "fecha": "2026-10-03T14:30:00",
                    "descripcion": "Rotación de productos en buen estado",
                    "diferencia_dinero": 0.00,
                    "tipo_diferencia": "SIN_DIFERENCIA",
                    "forma_liquidacion": "EFECTIVO",
                    "created_at": "2026-10-03T14:30:00"
                }
            ],
            "detalles": [
                {
                    "uuid": "22222222-2222-2222-2222-222222222222",
                    "rotacion_uuid": "11111111-1111-1111-1111-111111111111",
                    "producto_variacion_id": 5,
                    "nombre_producto": "Producto devuelto",
                    "cantidad": 2,
                    "precio_unitario": 20.00
                }
            ],
            "sustituciones": [
                {
                    "uuid": "33333333-3333-3333-3333-333333333333",
                    "rotacion_uuid": "11111111-1111-1111-1111-111111111111",
                    "rotacion_detalle_uuid": "22222222-2222-2222-2222-222222222222",
                    "producto_variacion_id": 8,
                    "nombre_producto": "Producto sustituto",
                    "cantidad": 1,
                    "precio_unitario": 40.00,
                    "created_at": "2026-10-03T14:30:00"
                }
            ]
        }

    Ejemplo de respuesta exitosa (HTTP 200):
        {
            "message": "Rotaciones sincronizadas correctamente",
            "rotaciones": 1,
            "detalles": 1,
            "sustituciones": 1
        }

    Ejemplo de respuesta de error (HTTP 400):
        {
            "error": "La sustitución no corresponde al detalle de esta rotación"
        }

    Notes:
        - Los registros existentes se reutilizan mediante get_or_create().
        - Las fechas deben tener un formato ISO 8601 válido.
        - Los valores decimales deben ser finitos.
        - La diferencia económica no puede ser negativa.
        - Los tipos de diferencia permitidos son CLIENTE_PAGO,
          REPARTIDOR_PAGO y SIN_DIFERENCIA.
        - La única forma de liquidación permitida es EFECTIVO.
        - Los contadores de respuesta representan registros recibidos,
          no necesariamente registros nuevos.
        - Las excepciones se capturan y se devuelven como respuestas HTTP 400.
    """
    rotaciones_data = request.data.get('rotaciones', [])
    detalles_data = request.data.get('detalles', [])
    sustituciones_data = request.data.get('sustituciones', [])
    dispositivo = request.dispositivo

    if not isinstance(rotaciones_data, list) or not isinstance(detalles_data, list) or not isinstance(sustituciones_data, list):
        logger_sync.warning(
            "Acción=SYNC_ROTACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=Formato de datos inválido",
            dispositivo.codigo, dispositivo.repartidor_id
        )
        return Response({"error": "Formato de datos inválido"}, status=400)

    def convertir_fecha(valor):
        if not isinstance(valor, str):
            raise ValueError("Fecha inválida")
        fecha = parse_datetime(valor)
        if fecha is None:
            raise ValueError(f"Formato de fecha inválido: {valor}")
        if timezone.is_naive(fecha):
            fecha = timezone.make_aware(fecha)
        return fecha

    def convertir_decimal(valor):
        numero = Decimal(str(valor))
        if not numero.is_finite():
            raise ValueError("Cantidad, precio o diferencia económica inválida")
        return numero

    try:
        # =========================================================
        # 1. ROTACIONES
        # =========================================================
        for item in rotaciones_data:
            diferencia = convertir_decimal(item.get('diferencia_dinero', 0))
            tipo = item.get('tipo_diferencia', 'SIN_DIFERENCIA')
            forma = item.get('forma_liquidacion', 'EFECTIVO')

            if diferencia < 0:
                raise ValueError("La diferencia económica no puede ser negativa")
            if tipo not in ('CLIENTE_PAGO', 'REPARTIDOR_PAGO', 'SIN_DIFERENCIA'):
                raise ValueError(f"Tipo de diferencia inválido: {tipo}")
            if forma != 'EFECTIVO':
                raise ValueError(f"Forma de liquidación inválida: {forma}")
            if (tipo == 'SIN_DIFERENCIA') != (diferencia == 0):
                raise ValueError("El tipo de diferencia no coincide con el importe")

            Rotacion.objects.get_or_create(
                uuid=item['uuid'],
                defaults={
                    'cliente_id': item.get('cliente_id'),
                    'usuario_id': item['usuario_id'],
                    'mini_bodega_id': item['mini_bodega_id'],
                    'fecha': convertir_fecha(item['fecha']),
                    'descripcion': item.get('descripcion', ''),
                    'diferencia_dinero': diferencia,
                    'tipo_diferencia': tipo,
                    'forma_liquidacion': forma,
                    'created_at': convertir_fecha(item['created_at'])
                }
            )

        # =========================================================
        # 2. DETALLES
        # =========================================================
        for item in detalles_data:
            rotacion = Rotacion.objects.get(uuid=item['rotacion_uuid'])

            RotacionDetalle.objects.get_or_create(
                uuid=item['uuid'],
                defaults={
                    'rotacion': rotacion,
                    'producto_variacion_id': item['producto_variacion_id'],
                    'nombre_producto': item['nombre_producto'],
                    'cantidad': convertir_decimal(item['cantidad']),
                    'precio_unitario': convertir_decimal(item.get('precio_unitario', 0)),
                    'cambio_por_dinero': item.get('cambio_por_dinero', False)
                }
            )

        # =========================================================
        # 3. SUSTITUCIONES
        # =========================================================
        for item in sustituciones_data:
            rotacion = Rotacion.objects.get(uuid=item['rotacion_uuid'])
            detalle = RotacionDetalle.objects.get(uuid=item['rotacion_detalle_uuid'])

            if detalle.rotacion_id != rotacion.id:
                raise ValueError("La sustitución no corresponde al detalle de esta rotación")

            RotacionSustitucion.objects.get_or_create(
                uuid=item['uuid'],
                defaults={
                    'rotacion': rotacion,
                    'rotacion_detalle': detalle,
                    'producto_variacion_id': item['producto_variacion_id'],
                    'nombre_producto': item['nombre_producto'],
                    'cantidad': convertir_decimal(item['cantidad']),
                    'precio_unitario': convertir_decimal(item.get('precio_unitario', 0)),
                    'created_at': convertir_fecha(item['created_at']),
                    'sincronizado': True
                }
            )

        # Registrar sincronización exitosa
        transaction.on_commit(lambda: logger_sync.info(
            "Acción=SYNC_ROTACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=Rotaciones sincronizadas correctamente",
            dispositivo.codigo, dispositivo.repartidor_id
        ), robust=True)

        return Response({
            "message": "Rotaciones sincronizadas correctamente",
            "rotaciones": len(rotaciones_data),
            "detalles": len(detalles_data),
            "sustituciones": len(sustituciones_data)
        })

    except (KeyError, ValueError, TypeError, InvalidOperation, Rotacion.DoesNotExist, RotacionDetalle.DoesNotExist) as e:
        transaction.set_rollback(True)
        logger_sync.warning(
            "Acción=SYNC_ROTACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=Sincronización rechazada | Tipo_error=%s",
            dispositivo.codigo, dispositivo.repartidor_id, type(e).__name__
        )
        return Response({"error": str(e)}, status=400)

    except Exception as e:
        transaction.set_rollback(True)
        logger_sync.error(
            "Acción=SYNC_ROTACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=Error de sincronización | Tipo_error=%s",
            dispositivo.codigo, dispositivo.repartidor_id, type(e).__name__
        )
        return Response({"error": str(e)}, status=400)



@api_view(['POST'])
@permission_classes([DispositivoActivoPermission])
@transaction.atomic
def sync_cancelaciones_rotaciones(request):
    """
    Sincroniza las cancelaciones de rotaciones desde la aplicación Android.

    Procesa las cancelaciones y sus detalles, evitando registros duplicados
    mediante UUID. Verifica la existencia de los usuarios, minibodegas y
    productos asociados, y registra el motivo de cada cancelación.

    Valida las diferencias económicas, formas de liquidación, cantidades,
    precios y tipos de movimiento de los productos involucrados.
    Todas las operaciones se ejecutan dentro de una transacción atómica,
    revirtiendo los cambios cuando se produce un error controlado.

    Args:
        request (Request): Solicitud POST con un cuerpo JSON que contiene
            las listas de cancelaciones y detalles.

    Returns:
        Response: Confirmación de la sincronización y cantidad de registros
            recibidos por categoría. Devuelve HTTP 400 cuando el formato
            es inválido o se produce un error de validación controlado.

    Ejemplo de solicitud:
        {
            "cancelaciones": [
                {
                    "uuid": "11111111-1111-1111-1111-111111111111",
                    "rotacion_uuid": "22222222-2222-2222-2222-222222222222",
                    "usuario_id": 3,
                    "mini_bodega_id": 1,
                    "fecha": "2026-10-03T14:30:00",
                    "descripcion": "Cancelación de rotación registrada",
                    "diferencia_dinero": 0.00,
                    "tipo_diferencia": "SIN_DIFERENCIA",
                    "forma_liquidacion": "EFECTIVO",
                    "motivo": "Error al registrar los productos",
                    "created_at": "2026-10-03T14:35:00"
                }
            ],
            "detalles": [
                {
                    "uuid": "33333333-3333-3333-3333-333333333333",
                    "cancelacion_uuid": "11111111-1111-1111-1111-111111111111",
                    "producto_variacion_id": 5,
                    "nombre_producto": "Producto recibido",
                    "cantidad": 2,
                    "precio_unitario": 20.00,
                    "tipo_movimiento": "RECIBIDO"
                },
                {
                    "uuid": "44444444-4444-4444-4444-444444444444",
                    "cancelacion_uuid": "11111111-1111-1111-1111-111111111111",
                    "producto_variacion_id": 8,
                    "nombre_producto": "Producto entregado",
                    "cantidad": 1,
                    "precio_unitario": 40.00,
                    "tipo_movimiento": "ENTREGADO"
                }
            ]
        }

    Ejemplo de respuesta exitosa (HTTP 200):
        {
            "message": "Cancelaciones de rotaciones sincronizadas correctamente",
            "cancelaciones": 1,
            "detalles": 2
        }

    Ejemplo de respuesta de error (HTTP 400):
        {
            "error": "El motivo de cancelación es obligatorio"
        }
    """
    cancelaciones = request.data.get('cancelaciones', [])
    detalles = request.data.get('detalles', [])
    dispositivo = request.dispositivo

    if not isinstance(cancelaciones, list) or not isinstance(detalles, list):
        logger_sync.warning(
            "Acción=SYNC_CANCELACIONES_ROTACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=Formato de datos inválido",
            dispositivo.codigo, dispositivo.repartidor_id
        )
        return Response({"error": "Formato de datos inválido"}, status=400)

    try:
        # Registrar cancelaciones
        for c in cancelaciones:
            if CancelacionRotacion.objects.filter(uuid=c['uuid']).exists():
                continue

            usuario = Usuario.objects.filter(id=c['usuario_id']).first()
            mini_bodega = MiniBodega.objects.filter(id=c['mini_bodega_id']).first()
            if not usuario or not mini_bodega:
                raise ValueError("Usuario o MiniBodega no encontrados")

            diferencia = Decimal(str(c.get('diferencia_dinero', 0)))
            tipo = c.get('tipo_diferencia', 'SIN_DIFERENCIA')
            forma = c.get('forma_liquidacion', 'EFECTIVO')

            if not diferencia.is_finite() or diferencia < 0:
                raise ValueError("Diferencia económica inválida")
            if tipo not in ('CLIENTE_PAGO', 'REPARTIDOR_PAGO', 'SIN_DIFERENCIA'):
                raise ValueError("Tipo de diferencia inválido")
            if forma != 'EFECTIVO':
                raise ValueError("Forma de liquidación inválida")
            if (tipo == 'SIN_DIFERENCIA') != (diferencia == 0):
                raise ValueError("El tipo de diferencia no coincide con el importe")
            if not c.get('motivo', '').strip():
                raise ValueError("El motivo de cancelación es obligatorio")

            CancelacionRotacion.objects.create(
                uuid=c['uuid'],
                rotacion_uuid=c['rotacion_uuid'],
                usuario=usuario,
                mini_bodega=mini_bodega,
                fecha=str(c['fecha']),
                descripcion=c.get('descripcion', ''),
                diferencia_dinero=diferencia,
                tipo_diferencia=tipo,
                forma_liquidacion=forma,
                motivo=c['motivo'].strip(),
                sincronizado=True,
                created_at=str(c['created_at'])
            )

        # Registrar detalles
        for d in detalles:
            if CancelacionRotacionDetalle.objects.filter(uuid=d['uuid']).exists():
                continue

            cancelacion = CancelacionRotacion.objects.filter(uuid=d['cancelacion_uuid']).first()
            if not cancelacion:
                raise ValueError("No se encontró la cancelación del detalle")

            producto = ProductoVariacion.objects.filter(id=d['producto_variacion_id']).first()
            if not producto:
                raise ValueError("No se encontró el producto de la cancelación")

            cantidad = Decimal(str(d['cantidad']))
            precio = Decimal(str(d.get('precio_unitario', 0)))

            if not cantidad.is_finite() or cantidad <= 0 or not precio.is_finite() or precio < 0:
                raise ValueError("Cantidad o precio inválido")
            if d['tipo_movimiento'] not in ('RECIBIDO', 'ENTREGADO'):
                raise ValueError("Tipo de movimiento inválido")

            CancelacionRotacionDetalle.objects.create(
                uuid=d['uuid'],
                cancelacion=cancelacion,
                producto_variacion=producto,
                nombre_producto=d['nombre_producto'],
                cantidad=cantidad,
                precio_unitario=precio,
                tipo_movimiento=d['tipo_movimiento'],
                cambio_por_dinero=d.get('cambio_por_dinero', False)
            )

        # Registrar sincronización exitosa
        transaction.on_commit(lambda: logger_sync.info(
            "Acción=SYNC_CANCELACIONES_ROTACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=Cancelaciones de rotaciones sincronizadas correctamente",
            dispositivo.codigo, dispositivo.repartidor_id
        ), robust=True)

        return Response({
            "message": "Cancelaciones de rotaciones sincronizadas correctamente",
            "cancelaciones": len(cancelaciones),
            "detalles": len(detalles)
        })

    except (KeyError, ValueError, TypeError, InvalidOperation) as e:
        transaction.set_rollback(True)
        logger_sync.warning(
            "Acción=SYNC_CANCELACIONES_ROTACIONES | Dispositivo=%r | Repartidor_ID=%s | Resultado=Sincronización rechazada | Tipo_error=%s",
            dispositivo.codigo, dispositivo.repartidor_id, type(e).__name__
        )
        return Response({"error": str(e)}, status=400)



@method_decorator(login_required,'dispatch')
@method_decorator(requiere_roles("Producto Terminado","Recursos Humanos"), name='dispatch')
class DetalleVentaView(DetailView):
    """
    Muestra el detalle de una venta registrada en el sistema.

    Presenta los productos vendidos, abonos realizados e información
    económica de la operación. Calcula el subtotal, descuento histórico
    y porcentaje aplicado, comparándolo con el descuento actual del cliente.

    El acceso está restringido a usuarios autenticados con los roles
    Producto Terminado o Recursos Humanos.
    """
    model = Venta
    template_name = 'appMovil/ventas/detalle_venta.html'
    context_object_name = 'venta'

    def get_queryset(self):
        """
        Obtiene las ventas con sus productos y abonos relacionados.

        Utiliza prefetch_related para optimizar las consultas de los detalles
        de venta, variaciones de productos y usuarios asociados a los abonos.

        Returns:
            QuerySet: Conjunto de ventas con sus relaciones precargadas.
        """
        return super().get_queryset().prefetch_related(
            'ventadetalle_set__producto_variacion',
            'abonos__usuario'
        )

    def get_context_data(self, **kwargs):
        """
            Agrega al contexto los cálculos económicos y descuentos de la venta.

            Calcula el subtotal a partir de los detalles registrados y obtiene
            el descuento histórico mediante la diferencia entre dicho subtotal
            y el total almacenado. Determina el porcentaje aplicado originalmente
            y lo compara con el descuento actual del cliente, utilizando una
            tolerancia de 0.01 puntos porcentuales.

            Args:
                **kwargs: Argumentos adicionales proporcionados por DetailView.

            Returns:
                dict: Contexto de la plantilla con los siguientes valores:
                    - subtotal_venta: Subtotal antes del descuento.
                    - monto_descuento: Importe descontado en la venta.
                    - porcentaje_descuento_venta: Porcentaje histórico aplicado.
                    - porcentaje_descuento_cliente: Porcentaje actual del cliente.
                    - descuento_coincide: Indica si ambos porcentajes coinciden.
        """
        context = super().get_context_data(**kwargs)

        venta = self.object

        # Descuento que el cliente tiene actualmente
        porcentaje_descuento_cliente = (
            venta.cliente.porcentaje_descuento
            if venta.cliente
            else Decimal('0.00')
        )

        # Subtotal real de la venta antes del descuento
        subtotal_venta = sum(
            (
                detalle.subtotal
                for detalle in venta.ventadetalle_set.all()
            ),
            Decimal('0.00')
        )

        # El descuento histórico se obtiene de la diferencia
        # entre el subtotal de los productos y el total guardado.
        monto_descuento = subtotal_venta - venta.total

        if monto_descuento < 0:
            monto_descuento = Decimal('0.00')

        # Porcentaje que realmente se aplicó en esa venta
        porcentaje_descuento_venta = Decimal('0.00')

        if subtotal_venta > 0 and monto_descuento > 0:
            porcentaje_descuento_venta = (
                monto_descuento / subtotal_venta
            ) * Decimal('100')

        # Determinar si el porcentaje histórico coincide
        # con el porcentaje actual del cliente.
        descuento_coincide = (
            abs(
                porcentaje_descuento_venta -
                porcentaje_descuento_cliente
            ) < Decimal('0.01')
        )

        context['subtotal_venta'] = subtotal_venta
        context['monto_descuento'] = monto_descuento
        context['porcentaje_descuento_venta'] = porcentaje_descuento_venta
        context['porcentaje_descuento_cliente'] = porcentaje_descuento_cliente
        context['descuento_coincide'] = descuento_coincide

        return context


@method_decorator(login_required,'dispatch')
@method_decorator(requiere_roles("Producto Terminado","Recursos Humanos"), name='dispatch')
class DetalleDevolucionView(DetailView):
    """
    Muestra el detalle de una devolución registrada en el sistema.

    Presenta la información del cliente, usuario, minibodega, productos
    devueltos y sustituciones realizadas. Incluye el cálculo del valor
    total de los productos devueltos.

    El acceso está restringido a usuarios autenticados con los roles
    Producto Terminado o Recursos Humanos.
    """
    model = Devolucion
    template_name = 'appMovil/devoluciones/detalle_devolucion.html'
    context_object_name = 'devolucion'

    def get_queryset(self):
        """Obtiene la devolución con sus productos, sustituciones y modalidades de cambio."""
        return super().get_queryset().select_related(
            'cliente', 'usuario', 'mini_bodega'
        ).prefetch_related(
            'devoluciondetalle_set__producto_variacion__presentacion',
            'devoluciondetalle_set__devolucionsustitucion_set',
            'devolucionsustitucion_set__producto_sustituto__presentacion',
            'devolucionsustitucion_set__devolucion_detalle__producto_variacion__presentacion'
        ).annotate(
            total=Sum(
                F('devoluciondetalle__cantidad') * F('devoluciondetalle__precio_unitario'),
                output_field=DecimalField(max_digits=18, decimal_places=2)
            ),
            tiene_cambio_producto=Exists(
                DevolucionSustitucion.objects.filter(devolucion=OuterRef('pk'))
            ),
            tiene_cambio_dinero=Exists(
                DevolucionDetalle.objects.filter(devolucion=OuterRef('pk'), cambio_por_dinero=True)
            )
        )

@method_decorator(login_required, name='dispatch')
@method_decorator(requiere_roles("Producto Terminado", "Recursos Humanos"), name='dispatch')
class DetalleRotacionView(DetailView):
    """
    Muestra el detalle de una rotación de productos registrada en el sistema.

    Presenta la información del cliente, repartidor y minibodega, junto
    con los productos recibidos y entregados durante la operación.

    Calcula los valores monetarios de ambos grupos de productos y permite
    regresar al resumen de operaciones conservando los filtros de consulta.

    El acceso está restringido a usuarios autenticados con los roles
    Producto Terminado o Recursos Humanos.
    """
    model = Rotacion
    template_name = 'appMovil/rotaciones/detalle_rotacion.html'
    context_object_name = 'rotacion'

    def get_queryset(self):
        """
        Obtiene las rotaciones con sus relaciones precargadas.

        Utiliza select_related para cargar el cliente, usuario y minibodega,
        y prefetch_related para obtener los detalles y sustituciones asociados,
        reduciendo las consultas adicionales a la base de datos.

        También precarga las sustituciones de cada detalle para identificar
        individualmente los cambios por producto y dinero.

        Returns:
            QuerySet: Conjunto de rotaciones con sus relaciones precargadas.
        """
        return Rotacion.objects.select_related(
            'cliente', 'usuario', 'mini_bodega'
        ).prefetch_related(
            'rotaciondetalle_set__rotacionsustitucion_set',
            'rotacionsustitucion_set'
        )

    def get_context_data(self, **kwargs):
        """
        Agrega al contexto los productos y cálculos económicos de la rotación.

        Obtiene los detalles de los productos recibidos y las sustituciones
        entregadas. Calcula el valor total de cada grupo multiplicando
        las cantidades por sus respectivos precios unitarios.

        También genera la URL de regreso al resumen de operaciones,
        conservando los filtros de fecha y repartidor.

        Identifica las modalidades de cambio por producto, dinero o mixto,
        tanto para la operación completa como para cada producto recibido.

        Args:
            **kwargs: Argumentos adicionales proporcionados por DetailView.

        Returns:
            dict: Contexto de la plantilla con los siguientes valores:
                - detalles_rotacion: Productos recibidos en la rotación.
                - sustituciones_rotacion: Productos entregados como sustitución.
                - total_devuelto: Valor monetario de los productos recibidos.
                - total_entregado: Valor monetario de los productos entregados.
                - url_regreso: URL del resumen con los filtros correspondientes.
                - detalles_dinero: Productos marcados para cambio por dinero.
                - total_cambio_dinero: Valor de los productos marcados para dinero.
                - tiene_cambio_producto: Indica si existen sustituciones.
                - tiene_cambio_dinero: Indica si existen cambios por dinero.
                - modalidad_cambio: Modalidad general de la rotación.
        """
        context = super().get_context_data(**kwargs)
        rotacion = self.object
        detalles = list(rotacion.rotaciondetalle_set.all())
        sustituciones = list(rotacion.rotacionsustitucion_set.all())
        cero = Decimal('0.00')

        total_devuelto = sum((d.cantidad * d.precio_unitario for d in detalles), cero)
        total_entregado = sum((s.cantidad * s.precio_unitario for s in sustituciones), cero)

        detalles_dinero = [d for d in detalles if d.cambio_por_dinero]
        total_cambio_dinero = sum((d.cantidad * d.precio_unitario for d in detalles_dinero), cero)

        tiene_cambio_producto = bool(sustituciones)
        tiene_cambio_dinero = bool(detalles_dinero)

        if tiene_cambio_producto and tiene_cambio_dinero:
            modalidad_cambio = 'MIXTO'
        elif tiene_cambio_dinero:
            modalidad_cambio = 'DINERO'
        elif tiene_cambio_producto:
            modalidad_cambio = 'PRODUCTO'
        else:
            modalidad_cambio = 'SIN_CAMBIO'

        for detalle in detalles:
            sustituciones_detalle = list(detalle.rotacionsustitucion_set.all())
            tiene_sustitucion = bool(sustituciones_detalle)

            if detalle.cambio_por_dinero and tiene_sustitucion:
                detalle.modalidad_cambio = 'MIXTO'
            elif detalle.cambio_por_dinero:
                detalle.modalidad_cambio = 'DINERO'
            elif tiene_sustitucion:
                detalle.modalidad_cambio = 'PRODUCTO'
            else:
                detalle.modalidad_cambio = 'SIN_CAMBIO'

        context.update(
            detalles_rotacion=detalles,
            sustituciones_rotacion=sustituciones,
            detalles_dinero=detalles_dinero,
            total_devuelto=total_devuelto,
            total_entregado=total_entregado,
            total_cambio_dinero=total_cambio_dinero,
            tiene_cambio_producto=tiene_cambio_producto,
            tiene_cambio_dinero=tiene_cambio_dinero,
            modalidad_cambio=modalidad_cambio,
            url_regreso=self.obtener_url_regreso(rotacion)
        )
        return context

    def obtener_url_regreso(self, rotacion):
        """
        Genera la URL de regreso al resumen de operaciones.

        Recupera los filtros de fecha y repartidor de los parámetros GET.
        Si no se proporciona una fecha, utiliza la fecha local de la rotación.
        Incluye el repartidor únicamente cuando su identificador es numérico.

        Args:
            rotacion (Rotacion): Instancia de la rotación consultada.

        Returns:
            str: URL del resumen de operaciones con los filtros aplicados.

        Ejemplo de resultado:
            /resumen-operaciones/?fecha=2026-10-03&repartidor=3

        Notes:
            - Conserva la fecha seleccionada cuando está disponible.
            - Utiliza la fecha de la rotación como valor predeterminado.
            - Omite el filtro de repartidor si no contiene únicamente dígitos.
        """
        from django.urls import reverse
        from urllib.parse import urlencode

        fecha = self.request.GET.get('fecha') or timezone.localtime(rotacion.fecha).date().isoformat()
        repartidor = self.request.GET.get('repartidor', '')
        parametros = {'fecha': fecha}

        if repartidor.isdigit():
            parametros['repartidor'] = repartidor

        return f"{reverse('resumen_operaciones')}?{urlencode(parametros)}"


@method_decorator(login_required, name='dispatch')
@method_decorator(requiere_roles("Producto Terminado", "Recursos Humanos"), name='dispatch')
class ResumenOperacionesView(TemplateView):
    """
    Muestra el resumen diario de operaciones de los repartidores.

    Centraliza las ventas, abonos, devoluciones y rotaciones registradas
    en el sistema, permitiendo consultar la información por fecha y
    repartidor.

    Presenta los movimientos realizados, sus importes, balances
    económicos, cantidades de operaciones y el efectivo total
    correspondiente a la jornada.

    El acceso está restringido a usuarios autenticados con los roles
    Producto Terminado o Recursos Humanos.
    """
    template_name = 'appMovil/resumen_operaciones.html'

    def get_context_data(self, **kwargs):
        """
        Genera el contexto del resumen de operaciones para la fecha seleccionada.

        Procesa los filtros de fecha y repartidor, utilizando la fecha actual
        cuando no se proporciona una. Consulta las ventas, abonos, devoluciones
        y rotaciones correspondientes, optimizando las relaciones mediante
        select_related.

        Calcula los importes de ventas de contado y crédito, abonos recibidos,
        valores de productos devueltos y balances económicos derivados de
        devoluciones y rotaciones.

        Determina el efectivo total de la jornada sumando las ventas de
        contado, los abonos y los balances de devoluciones y rotaciones.
        Incorpora los movimientos ordenados, indicadores económicos y
        cantidades de operaciones al contexto de la plantilla.

        Args:
            **kwargs: Argumentos adicionales proporcionados por TemplateView.

        Returns:
            dict: Contexto de la plantilla con los siguientes grupos de datos:

                Filtros:
                    - form: Formulario de filtros.
                    - fecha_seleccionada: Fecha consultada.
                    - repartidor_seleccionado: Repartidor seleccionado.

                Operaciones:
                    - ventas: Ventas registradas.
                    - abonos: Abonos realizados.
                    - devoluciones: Devoluciones con sus importes calculados.
                    - rotaciones: Rotaciones con sus importes calculados.

                Ventas y abonos:
                    - total_ventas: Importe total de ventas.
                    - total_contado: Ventas de contado.
                    - total_credito: Ventas a crédito.
                    - total_abonos: Importe de abonos recibidos.
                    - total_recibido: Suma de contado y abonos.

                Devoluciones:
                    - total_devoluciones_recibido: Efectivo recibido.
                    - total_devoluciones_entregado: Efectivo entregado.
                    - balance_devoluciones: Diferencia entre ambos importes.
                    - total_productos_devueltos: Valor de productos devueltos.

                Rotaciones:
                    - total_rotaciones_recibido: Efectivo recibido.
                    - total_rotaciones_entregado: Efectivo entregado.
                    - balance_rotaciones: Diferencia entre ambos importes.

                Resumen general:
                    - total_efectivo: Efectivo neto de la jornada.
                    - cantidad_ventas: Número de ventas.
                    - cantidad_abonos: Número de abonos.
                    - cantidad_devoluciones: Número de devoluciones.
                    - cantidad_rotaciones: Número de rotaciones.

        Notes:
            - La fecha predeterminada es la fecha local actual.
            - El filtro de repartidor se aplica a todas las operaciones.
            - Los importes monetarios utilizan Decimal.
            - El total de ventas incluye operaciones de contado y crédito.
            - El total recibido incluye únicamente contado y abonos.
            - El efectivo neto incorpora los balances de devoluciones
            y rotaciones.
            - Los productos devueltos se valoran independientemente
            de los movimientos de efectivo.
            - Las operaciones se ordenan por fecha e identificador
            de forma descendente.
        """
        context = super().get_context_data(**kwargs)

        # =========================================================
        # FILTROS
        # =========================================================
        datos_filtro = self.request.GET.copy()
        if 'fecha' not in datos_filtro:
            datos_filtro['fecha'] = timezone.localdate().isoformat()

        form = FiltroResumenOperacionesForm(datos_filtro)
        fecha = timezone.localdate()
        repartidor = None

        if form.is_valid():
            fecha = form.cleaned_data['fecha']
            repartidor = form.cleaned_data['repartidor']

        # =========================================================
        # CONSULTAS DEL DÍA
        # =========================================================
        ventas = Venta.objects.select_related('cliente', 'usuario').filter(fecha__date=fecha)
        abonos = Abono.objects.select_related('venta', 'venta__cliente', 'usuario').filter(fecha__date=fecha)
        devoluciones = Devolucion.objects.select_related('cliente', 'usuario', 'mini_bodega').filter(fecha__date=fecha)
        rotaciones = Rotacion.objects.select_related('cliente', 'usuario', 'mini_bodega').filter(fecha__date=fecha)

        if repartidor:
            ventas = ventas.filter(usuario=repartidor)
            abonos = abonos.filter(usuario=repartidor)
            devoluciones = devoluciones.filter(usuario=repartidor)
            rotaciones = rotaciones.filter(usuario=repartidor)

        # =========================================================
        # VENTAS Y ABONOS
        # =========================================================
        cero = Decimal('0.00')

        total_contado = ventas.filter(
            tipo_venta='CONTADO'
        ).aggregate(total=Sum('total'))['total'] or cero

        total_credito_normal = ventas.filter(
            tipo_venta='CREDITO',
            credito_por_transferencia=False
        ).aggregate(total=Sum('total'))['total'] or cero

        total_credito_transferencia = ventas.filter(
            tipo_venta='CREDITO',
            credito_por_transferencia=True
        ).aggregate(total=Sum('total'))['total'] or cero

        total_credito = total_credito_normal + total_credito_transferencia

        total_ventas = total_contado + total_credito

        total_abonos = abonos.aggregate(
            total=Sum('monto')
        )['total'] or cero

        # =========================================================
        # DEVOLUCIONES
        # =========================================================
        total_devoluciones_recibido = devoluciones.filter(
            forma_liquidacion='EFECTIVO',
            tipo_diferencia='CLIENTE_PAGO'
        ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

        total_devoluciones_entregado = devoluciones.filter(
            forma_liquidacion='EFECTIVO',
            tipo_diferencia='REPARTIDOR_PAGO'
        ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

        balance_devoluciones = total_devoluciones_recibido - total_devoluciones_entregado

        # Valor de los productos devueltos, independiente del efectivo
        valor_detalle = ExpressionWrapper(
            F('devoluciondetalle__cantidad') * F('devoluciondetalle__precio_unitario'),
            output_field=DecimalField(max_digits=18, decimal_places=2)
        )

        devoluciones = devoluciones.annotate(
            total=Sum(valor_detalle),
            tiene_cambio_producto=Exists(DevolucionSustitucion.objects.filter(devolucion=OuterRef('pk'))),
            tiene_cambio_dinero=Exists(DevolucionDetalle.objects.filter(devolucion=OuterRef('pk'), cambio_por_dinero=True))
        )

        # NUEVO: TOTAL MONETARIO DE PRODUCTOS DEVUELTOS
        total_productos_devueltos = devoluciones.aggregate(
            total_general=Sum('total')
        )['total_general'] or cero

        # =========================================================
        # ROTACIONES
        # =========================================================
        total_rotaciones_recibido = rotaciones.filter(
            forma_liquidacion='EFECTIVO',
            tipo_diferencia='CLIENTE_PAGO'
        ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

        total_rotaciones_entregado = rotaciones.filter(
            forma_liquidacion='EFECTIVO',
            tipo_diferencia='REPARTIDOR_PAGO'
        ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

        balance_rotaciones = total_rotaciones_recibido - total_rotaciones_entregado

        valor_rotacion = ExpressionWrapper(
            F('rotaciondetalle__cantidad') * F('rotaciondetalle__precio_unitario'),
            output_field=DecimalField(max_digits=18, decimal_places=2)
        )

        rotaciones = rotaciones.annotate(
            total=Sum(valor_rotacion),
            tiene_cambio_producto=Exists(RotacionSustitucion.objects.filter(rotacion=OuterRef('pk'))),
            tiene_cambio_dinero=Exists(RotacionDetalle.objects.filter(rotacion=OuterRef('pk'), cambio_por_dinero=True))
        )

        # =========================================================
        # DINERO A ENTREGAR - MISMA LÓGICA DE ANDROID
        # =========================================================
        total_recibido = total_contado + total_abonos

        total_efectivo = (
            total_contado
            + total_abonos
            + balance_devoluciones
            + balance_rotaciones
        )

        # =========================================================
        # CONTEXTO PARA EL TEMPLATE
        # =========================================================
        context.update(
            form=form,
            fecha_seleccionada=fecha,
            repartidor_seleccionado=repartidor,

            ventas=ventas.order_by('-fecha', '-id'),
            abonos=abonos.order_by('-fecha', '-id'),
            devoluciones=devoluciones.order_by('-fecha', '-id'),
            rotaciones=rotaciones.order_by('-fecha', '-id'),

            total_ventas=total_ventas,
            total_contado=total_contado,
            total_credito=total_credito,
            total_credito_normal=total_credito_normal,
            total_credito_transferencia=total_credito_transferencia,
            total_abonos=total_abonos,
            total_recibido=total_recibido,

            total_devoluciones_recibido=total_devoluciones_recibido,
            total_devoluciones_entregado=total_devoluciones_entregado,
            balance_devoluciones=balance_devoluciones,
            total_productos_devueltos=total_productos_devueltos,

            total_rotaciones_recibido=total_rotaciones_recibido,
            total_rotaciones_entregado=total_rotaciones_entregado,
            balance_rotaciones=balance_rotaciones,

            total_efectivo=total_efectivo,

            cantidad_ventas=ventas.count(),
            cantidad_abonos=abonos.count(),
            cantidad_devoluciones=devoluciones.count(),
            cantidad_rotaciones=rotaciones.count()
        )

        return context




#CARGAR COSAS#



def visitas_coinciden(frecuencia_a, semana_a, frecuencia_b, semana_b):
    """
    Determina si dos configuraciones de visita coinciden en alguna semana.

    Considera que las visitas coinciden cuando alguna tiene frecuencia
    semanal, cuando falta una fecha de referencia o cuando ambas visitas
    quincenales corresponden a la misma alternancia de semanas.

    Args:
        frecuencia_a (int): Frecuencia de la primera visita (1 o 2).
        semana_a (date | None): Semana de referencia de la primera visita.
        frecuencia_b (int): Frecuencia de la segunda visita (1 o 2).
        semana_b (date | None): Semana de referencia de la segunda visita.

    Returns:
        bool: True si las visitas coinciden en alguna semana;
            False si pertenecen a semanas quincenales alternas.
    """
    if frecuencia_a == 1 or frecuencia_b == 1:
        return True

    if not semana_a or not semana_b:
        return True

    diferencia = (semana_a - semana_b).days // 7
    return diferencia % 2 == 0


@login_required
@solo_administrador
def cargar_clientes_csv(request):
    """
        Permite registrar clientes y sus configuraciones de visita mediante CSV.

        Presenta el formulario de carga y procesa archivos CSV enviados mediante
        POST. Admite codificación UTF-8 con BOM y utiliza Latin-1 como alternativa.

        Valida que el archivo contenga las 36 columnas esperadas en el orden
        establecido, incluyendo los datos generales del cliente y la configuración
        de visitas para cada día de la semana.

        Comprueba los campos obligatorios, valores numéricos, estado, ruta,
        días de visita, orden, frecuencia y semanas de referencia. También
        verifica que los clientes activos no compartan una misma posición
        de visita en la misma ruta, día y semana coincidente.

        Registra los clientes y sus configuraciones dentro de una transacción
        atómica, evitando registros parciales cuando ocurre un error.

        Args:
            request (HttpRequest): Solicitud HTTP que contiene el formulario
                y, mediante POST, el archivo CSV en el campo 'archivo_csv'.

        Returns:
            HttpResponse: Renderiza el formulario de carga mediante GET
                o cuando el formulario no es válido. Redirige a la misma
                vista después de procesar un archivo válido o detectar
                un error durante su procesamiento.

        Ejemplo de columnas del CSV:
            nombre,nombre_negocio,giro,tipo_exhibidor,direccion,localidad,
            colonia,telefono,observaciones,limite_credito,saldo_adeudo,
            porcentaje_descuento,ruta_id,estado,dias_visita,
            orden_miercoles,frecuencia_miercoles,semana_miercoles,...

        Ejemplo de configuración de visitas:
            dias_visita: "miercoles,viernes"
            orden_miercoles: "1"
            frecuencia_miercoles: "1"
            semana_miercoles: ""
            orden_viernes: "3"
            frecuencia_viernes: "2"
            semana_viernes: "2026-11-04"
    """
    if request.method == 'POST':
        form = CargarCSVForm(request.POST, request.FILES)

        if form.is_valid():
            archivo = request.FILES['archivo_csv']

            if not archivo.name.lower().endswith('.csv'):
                messages.error(request, 'Por favor, sube un archivo con extensión .csv')
                return redirect('cargar_clientes_csv')

            try:
                try:
                    data_set = archivo.read().decode('utf-8-sig')
                except UnicodeDecodeError:
                    archivo.seek(0)
                    data_set = archivo.read().decode('latin-1')

                reader = csv.DictReader(io.StringIO(data_set))
                dias_validos = [dia for dia, _ in ClienteDiasVisita.DIAS]

                columnas_originales = [
                    'nombre', 'nombre_negocio', 'giro', 'tipo_exhibidor',
                    'direccion', 'localidad', 'colonia', 'telefono',
                    'observaciones', 'limite_credito', 'saldo_adeudo',
                    'porcentaje_descuento', 'ruta_id', 'estado', 'dias_visita'
                ]

                columnas_nuevas = [
                    f'{campo}_{dia}'
                    for dia in dias_validos
                    for campo in ['orden', 'frecuencia', 'semana']
                ]

                columnas_esperadas = columnas_originales + columnas_nuevas

                if reader.fieldnames != columnas_esperadas:
                    raise ValueError(
                        'Las columnas del CSV no coinciden con el formato esperado. '
                        'Verifica los nombres y el orden de las 36 columnas.'
                    )

                contador_clientes = 0
                contador_visitas = 0

                with transaction.atomic():
                    for numero_fila, row in enumerate(reader, start=2):

                        if None in row:
                            raise ValueError(f'Fila {numero_fila}: hay más valores que columnas.')

                        if all(not str(valor or '').strip() for valor in row.values()):
                            continue

                        nombre = (row.get('nombre') or '').strip()
                        nombre_negocio = (row.get('nombre_negocio') or '').strip()

                        if not nombre or not nombre_negocio:
                            raise ValueError(
                                f'Fila {numero_fila}: nombre y nombre_negocio son obligatorios.'
                            )

                        # RUTA
                        ruta_id = (row.get('ruta_id') or '').strip()
                        ruta_obj = None

                        if ruta_id:
                            try:
                                ruta_obj = Ruta.objects.get(id=int(ruta_id))
                            except (Ruta.DoesNotExist, ValueError):
                                raise ValueError(
                                    f'Fila {numero_fila}: la ruta {ruta_id} no existe.'
                                )

                        # ESTADO
                        estado_str = (row.get('estado') or 'true').strip().lower()

                        if estado_str not in ['true', 'false', '1', '0', 'si', 'sí', 'no', 'yes', 'active', 'inactive']:
                            raise ValueError(f'Fila {numero_fila}: estado inválido.')

                        estado_bool = estado_str in ['true', '1', 'si', 'sí', 'yes', 'active']

                        # CAMPOS NUMÉRICOS
                        valores_numericos = {}

                        for campo in ['limite_credito', 'saldo_adeudo', 'porcentaje_descuento']:
                            valor = (row.get(campo) or '0').strip()

                            try:
                                valores_numericos[campo] = Decimal(valor)
                            except InvalidOperation:
                                raise ValueError(
                                    f'Fila {numero_fila}: valor inválido en {campo}.'
                                )

                        # DÍAS DE VISITA
                        dias_texto = (row.get('dias_visita') or '').strip()
                        lista_dias = [d.strip().lower() for d in dias_texto.split(',') if d.strip()]

                        if len(lista_dias) != len(set(lista_dias)):
                            raise ValueError(f'Fila {numero_fila}: hay días de visita repetidos.')

                        for dia in lista_dias:
                            if dia not in dias_validos:
                                raise ValueError(
                                    f'Fila {numero_fila}: día de visita inválido: {dia}.'
                                )

                        configuraciones = []

                        for dia in dias_validos:
                            orden_str = (row.get(f'orden_{dia}') or '').strip()
                            frecuencia_str = (row.get(f'frecuencia_{dia}') or '').strip()
                            semana_str = (row.get(f'semana_{dia}') or '').strip()

                            if dia not in lista_dias:
                                if orden_str or frecuencia_str or semana_str:
                                    raise ValueError(
                                        f'Fila {numero_fila}: hay datos de {dia}, '
                                        'pero no está incluido en dias_visita.'
                                    )
                                continue

                            if not orden_str:
                                raise ValueError(
                                    f'Fila {numero_fila}: falta orden_{dia}.'
                                )

                            try:
                                orden = int(orden_str)
                                frecuencia = int(frecuencia_str or '1')
                            except ValueError:
                                raise ValueError(
                                    f'Fila {numero_fila}: orden o frecuencia inválidos para {dia}.'
                                )

                            if orden < 1:
                                raise ValueError(
                                    f'Fila {numero_fila}: orden_{dia} debe ser mayor a cero.'
                                )

                            if frecuencia not in [1, 2]:
                                raise ValueError(
                                    f'Fila {numero_fila}: frecuencia_{dia} debe ser 1 o 2.'
                                )

                            semana_referencia = None

                            if frecuencia == 2:
                                if not semana_str:
                                    raise ValueError(
                                        f'Fila {numero_fila}: falta semana_{dia} para visita quincenal.'
                                    )

                                try:
                                    semana_referencia = date.fromisoformat(semana_str)
                                except ValueError:
                                    raise ValueError(
                                        f'Fila {numero_fila}: semana_{dia} debe tener formato AAAA-MM-DD.'
                                    )

                                if semana_referencia.weekday() != 2:
                                    raise ValueError(
                                        f'Fila {numero_fila}: semana_{dia} debe ser un miércoles.'
                                    )

                            elif semana_str:
                                raise ValueError(
                                    f'Fila {numero_fila}: semana_{dia} debe estar vacía '
                                    'cuando la visita es semanal.'
                                )

                            # VALIDAR POSICIÓN CONTRA CLIENTES EXISTENTES
                            if ruta_obj and estado_bool:
                                visitas_existentes = ClienteDiasVisita.objects.filter(
                                    cliente__ruta=ruta_obj,
                                    cliente__estado=True,
                                    dia_semana=dia,
                                    orden=orden
                                )

                                for existente in visitas_existentes:
                                    if visitas_coinciden(
                                        frecuencia, semana_referencia,
                                        existente.frecuencia_semanas,
                                        existente.semana_referencia
                                    ):
                                        raise ValueError(
                                            f'Fila {numero_fila}: el orden {orden} de {dia} '
                                            f'ya está ocupado en la ruta {ruta_obj.nombre} '
                                            'por un cliente que coincide en la misma semana.'
                                        )

                            configuraciones.append({
                                'dia_semana': dia,
                                'orden': orden,
                                'frecuencia_semanas': frecuencia,
                                'semana_referencia': semana_referencia
                            })

                        # CREAR CLIENTE
                        cliente = Cliente.objects.create(
                            nombre=nombre,
                            nombre_negocio=nombre_negocio,
                            giro=row.get('giro') or None,
                            tipo_exhibidor=row.get('tipo_exhibidor') or None,
                            direccion=(row.get('direccion') or '').strip(),
                            localidad=row.get('localidad') or None,
                            colonia=row.get('colonia') or None,
                            telefono=row.get('telefono') or None,
                            observaciones=row.get('observaciones') or None,
                            limite_credito=valores_numericos['limite_credito'],
                            saldo_adeudo=valores_numericos['saldo_adeudo'],
                            porcentaje_descuento=valores_numericos['porcentaje_descuento'],
                            ruta=ruta_obj,
                            estado=estado_bool
                        )

                        contador_clientes += 1

                        # CREAR VISITAS
                        for configuracion in configuraciones:
                            ClienteDiasVisita.objects.create(cliente=cliente, **configuracion)
                            contador_visitas += 1

                messages.success(
                    request,
                    f'¡Éxito! Se registraron {contador_clientes} clientes '
                    f'y {contador_visitas} configuraciones de visita.'
                )
                return redirect('cargar_clientes_csv')

            except Exception as e:
                messages.error(request, f'Error al procesar el CSV: {e}')
                return redirect('cargar_clientes_csv')

    else:
        form = CargarCSVForm()

    return render(request, 'appMovil/cargaDatos/cargar_csv.html', {'form': form})



@login_required
@solo_administrador
def cargar_productos_csv(request):
    """
    Permite cargar y actualizar productos terminados mediante un archivo CSV.

    Procesa un archivo CSV con codificación UTF-8, creando las categorías,
    productos y presentaciones que no existan en la base de datos.
    Registra o actualiza las variaciones de productos con sus costos,
    precios, existencias, stock mínimo y códigos de barras.

    Todas las operaciones se ejecutan dentro de una transacción atómica,
    garantizando que los cambios se reviertan si ocurre algún error.

    Args:
        request (HttpRequest): Solicitud HTTP que contiene el formulario
            y el archivo CSV enviado mediante POST.

    Returns:
        HttpResponse: Renderiza el formulario de carga mediante GET.
            Después de procesar una solicitud POST, redirige a la vista
            de carga y muestra un mensaje de éxito o error.

    Ejemplo de contenido CSV:
        categoria,producto_nombre,presentacion,codigo_barras,costo,precio,stock,stock_min
        Botanas,Cacahuate japonés,Chico,7501234567890,8.50,15.00,100,20
        Botanas,Cacahuate japonés,Grande,7501234567891,18.00,30.00,50,10
        Semillas,Pistache,Mediano,,25.00,40.00,30,5

    Notes:
        - Solo los administradores autenticados pueden acceder.
        - El archivo debe tener extensión .csv.
        - Los códigos de barras vacíos se almacenan como None.
        - Las variaciones existentes se actualizan en lugar de duplicarse.
        - Cualquier error durante el procesamiento revierte la transacción.
    """
    if request.method == 'POST':
        form = CargarCSVForm(request.POST, request.FILES)

        if form.is_valid():
            archivo = request.FILES['archivo_csv']

            if not archivo.name.endswith('.csv'):
                messages.error(request, 'El archivo debe tener extensión .csv.')
                return redirect('cargar_productos')  # Asegúrate de que este nombre de URL sea el correcto

            try:
                decoded_file = archivo.read().decode('utf-8-sig').splitlines()
                reader = csv.DictReader(decoded_file)

                with transaction.atomic():
                    for row in reader:
                        # 1. Categoría
                        categoria, _ = CategoriaProducto.objects.get_or_create(
                            nombre=row['categoria'].strip()
                        )

                        producto, _ = ProductoTerminado.objects.get_or_create(
                            nombre=row['producto_nombre'].strip(),
                            defaults={'categoria_producto': categoria}
                        )

                        presentacion, _ = PresentacionProductoTerminado.objects.get_or_create(
                            nombre=row['presentacion'].strip()
                        )

                        codigo_barras = row.get('codigo_barras', '').strip()
                        if not codigo_barras:
                            codigo_barras = None

                        ProductoVariacion.objects.update_or_create(
                            producto=producto,
                            presentacion=presentacion,
                            defaults={
                                'costo': row['costo'],
                                'precio': row['precio'],
                                'stock': row['stock'],
                                'stock_min': row['stock_min'],
                                'codigo_barras': codigo_barras
                            }
                        )

                messages.success(request, 'Todos los productos se cargaron exitosamente.')
                return redirect('cargar_productos')

            except Exception as e:
                # Si algo falla (ej. una letra en un campo decimal), se cancela toda la transacción
                messages.error(request, f'Error procesando el archivo: {str(e)}')
                return redirect('cargar_productos')
        else:
            messages.error(request, 'Por favor, selecciona un archivo válido.')
            return redirect('cargar_productos')

    else:
        form = CargarCSVForm()
    return render(request, 'appMovil/cargaDatos/cargarProductosTerminados_csv.html', {'form': form})



@login_required
@solo_administrador
def registrar_dispositivo(request):
    """
    Registra un nuevo dispositivo autorizado para utilizar la aplicación.

    Presenta el formulario de registro y procesa los datos enviados
    mediante POST. Cuando el formulario es válido, genera una credencial
    aleatoria de 16 caracteres utilizando secrets.choice.

    Almacena únicamente el hash de la credencial en la base de datos
    mediante make_password, evitando guardar su valor original.
    Después del registro, muestra una página con la credencial generada
    para que el administrador pueda configurarla en el dispositivo.

    Args:
        request (HttpRequest): Solicitud HTTP con los datos del formulario
            de registro del dispositivo.

    Returns:
        HttpResponse: Renderiza el formulario de registro mediante GET
            o cuando los datos son inválidos. Si el registro es exitoso,
            muestra la plantilla con el dispositivo y su credencial.

    Notes:
        - Solo los administradores autenticados pueden acceder.
        - La credencial contiene 16 caracteres aleatorios.
        - Utiliza únicamente letras mayúsculas y números.
        - Excluye caracteres que pueden confundirse visualmente.
        - La credencial original no se almacena en la base de datos.
    """
    if request.method == "POST":
        form = DispositivoForm(request.POST)

        if form.is_valid():
            dispositivo = form.save(commit=False)

            # Generar credencial aleatoria para el dispositivo
            caracteres = "ABCDEFGHJKMNPQRSTUVWXYZ123456789"
            credencial = "".join(secrets.choice(caracteres) for _ in range(16))

            # Guardar únicamente el hash en la base de datos
            dispositivo.credencial_hash = make_password(credencial)
            dispositivo.save()

            return render(request, "appMovil/dispositivos/credencial.html", {
                "dispositivo": dispositivo,
                "credencial": credencial,
            })
    else:
        form = DispositivoForm()

    return render(request, "appMovil/dispositivos/registrar_dispositivo.html", {
        "form": form
    })

@login_required
@solo_administrador
def lista_dispositivos(request):
    """
    Muestra la lista de dispositivos registrados en el sistema.

    Obtiene todos los dispositivos junto con sus repartidores asociados,
    utilizando select_related para optimizar las consultas a la base
    de datos.

    Args:
        request (HttpRequest): Solicitud HTTP del administrador.

    Returns:
        HttpResponse: Renderiza la plantilla con el listado de dispositivos
            y sus respectivos repartidores.
    """
    dispositivos = Dispositivo.objects.select_related("repartidor").all()

    return render(
        request,
        "appMovil/dispositivos/lista_dispositivos.html",
        {
            "dispositivos": dispositivos
        }
    )


@login_required
@solo_administrador
def editar_dispositivo(request, dispositivo_id):
    """
    Permite modificar la información de un dispositivo registrado.

    Recupera el dispositivo mediante su identificador y presenta el
    formulario con sus datos actuales. Procesa las modificaciones
    enviadas mediante POST y guarda los cambios cuando el formulario
    es válido.

    Después de actualizar el dispositivo, redirige al listado general.
    Si el dispositivo no existe, Django devuelve una respuesta HTTP 404.

    Args:
        request (HttpRequest): Solicitud HTTP con los datos del formulario.
        dispositivo_id (int): Identificador del dispositivo que se editará.

    Returns:
        HttpResponse: Renderiza el formulario de edición mediante GET
            o cuando los datos son inválidos. Si la actualización es
            exitosa, devuelve una redirección al listado de dispositivos.
    """
    dispositivo = get_object_or_404(Dispositivo, id=dispositivo_id)

    if request.method == "POST":
        form = DispositivoForm(request.POST, instance=dispositivo)

        if form.is_valid():
            form.save()

            return redirect("lista_dispositivos")

    else:
        form = DispositivoForm(instance=dispositivo)

    return render(
        request,
        "appMovil/dispositivos/editar.html",
        {
            "form": form,
            "dispositivo": dispositivo
        }
    )

@login_required
@solo_administrador
def activar_dispositivo(request, dispositivo_id):
    """
    Activa un dispositivo registrado en el sistema.
    Busca el dispositivo mediante su identificador y establece su estado
    comoa ctivo, permitiendo nuevamente su autenticacion en la API.

    Args:
        request (HttpResquest): Solicitud del administrador.
        dispositivo_id (int): Identificador del dispositivo que se activara.

    Returns:
        HttpResponseRedirect:Redirige al listado de dispositivos despues de actualzair su estado.
    """
    dispositivo = get_object_or_404(Dispositivo, id=dispositivo_id)
    dispositivo.activo = True
    dispositivo.save(update_fields=["activo"])
    #messages.success(request, f'Dispositivo {dispositivo.nombre} activado.')
    return redirect('lista_dispositivos')


@login_required
@solo_administrador
def desactivar_dispositivo(request, dispositivo_id):
    """
    Desactiva un dispositivo resgistrado en el sistema.

    Busca el dispositivo mediante su identificador y establece su estado 
    como inactivo, impidiendo que pueda autentificarse mediante la API
    de activarlo

    Args:
        request (HttpResquest): Solicitud HTTP del administrador.
        dispositivo_id (int):Identificador del dispositivo.
    Returns:
        HttpResponseRedirect: Redirige al listado de dispositivos
            despues de actualizar el estado.
    """
    dispositivo = get_object_or_404(Dispositivo, id=dispositivo_id)
    dispositivo.activo = False
    dispositivo.save(update_fields=["activo"])
    #messages.success(request, f'Dispositivo {dispositivo.nombre} desactivado.')
    return redirect('lista_dispositivos')


@login_required
@solo_administrador
def eliminar_dispositivo(request, dispositivo_id):
    """
    Permite elimiar un dispositivo resgistrado en el sistema.

    Recupera el dispositivo meidante su identificador y presenta una
    pagina de confirmacion. Cuando recibe uns solicitud POST, elimina
    el registro de la base de datos y r4edirige al listado general.
    Args:
        request(HttpRequest): Solicitud HTTP para consultar o confirmar
            la eliminacion.
        dispositivo_id (int):Identificador del dispositivo.
    
    Returns:
        HttpResponse: Renderiza la apgina de confirmacion mediante GET.
        Si se confirma la eliminacion mediante POST, devuelve una
        redireccion al listado de dispositivos. 
    """
    dispositivo = get_object_or_404(Dispositivo, id=dispositivo_id)

    if request.method == "POST":
        dispositivo.delete()

        return redirect("lista_dispositivos")

    return render(
        request,
        "appMovil/dispositivos/eliminar.html",
        {
            "dispositivo": dispositivo
        }
    )

@api_view(['POST'])
def activar_dispositivo_api(request):
    """
    Autentica un dispositivo mediante su8 codigo y credencial.

    Valida los datos recibidos, verifica que el dispositivo exista
    y se encuentre activo, y compara la credencial proporcionada
    con el hash almacenado mediante check_password.

    Si la autenticacion es coreecta, actualiza la fecha y hora de la 
    ultima conexion del dispositivo.

    Args:request (Request): Solicitud POST con el código y la credencial
            del dispositivo.

    Returns:
        Response: Resultado de la autenticación:
            - HTTP 200: Autenticación exitosa.
            - HTTP 400: Datos inválidos.
            - HTTP 401: Credencial incorrecta.
            - HTTP 403: Dispositivo inactivo.
            - HTTP 404: Dispositivo no encontrado.

    Ejemplo de solicitud:
        {
            "codigo": "DISP001",
            "credencial": "credencial_generada_del_dispositivo"
        }

    Ejemplo de respuesta exitosa (HTTP 200):
        {
            "success": true,
            "message": "Dispositivo activado correctamente"
        }

    Ejemplo de respuesta con datos inválidos (HTTP 400):
        {
            "succes": false,
            "message": "Datos invalidos",
            "errors": {
                "codigo": ["Este campo es requerido."]
            }
        }

    Ejemplo de respuesta con credencial incorrecta (HTTP 401):
        {
            "success": false,
            "message": "Credencial incorrecta"
        }

    Ejemplo de respuesta con dispositivo inactivo (HTTP 403):
        {
            "success": false,
            "message": "El dispositivo se encuentra inactivo."
        }

    Ejemplo de respuesta con dispositivo inexistente (HTTP 404):
        {
            "success": false,
            "message": "Dispositivo no encontrado"
        }
    """
    serializer=DispositivoActivacionSerializer(data=request.data)

    if not serializer.is_valid():
        return Response(
            {
            "succes":False,
            "message":"Datos invalidos",
            "errors":serializer.errors
            },
            status=status.HTTP_400_BAD_REQUEST
        )

    codigo=serializer.validated_data["codigo"]
    credencial=serializer.validated_data["credencial"]

    try:
        dispositivo=Dispositivo.objects.get(codigo=codigo)
    except Dispositivo.DoesNotExist:
        return Response(
            {
                "success":False,
                "message":"Dispositivo no encontrado",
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

    if not check_password(credencial,dispositivo.credencial_hash):
        return Response(
            {
            "success":False,
            "message":"Credencial incorrecta"
            },
            status=status.HTTP_401_UNAUTHORIZED
        )

    dispositivo.ultima_conexion=timezone.now()
    dispositivo.save(update_fields=["ultima_conexion"])

    return Response(
        {
            "success":True,
            "message":"Dispositivo activado correctamente"
        },
        status=status.HTTP_200_OK
    )

##CORTE 


@login_required
@requiere_roles("Producto Terminado","Producto a Granel","Producción")
def realizar_corte_minibodega(request, pk):
    """
    Registra un corte de inventario  para una minibodega.

    Obtienen los productos de la minibodega con sus existencias actuales
    y los presenta en el orden establecido para realizar el conteo fisico.

    Al recibir una solictud POST, crea el corte de inventario y registra
    el stock teorico, stock real y diferencia de cada producto.
    Si se detecta alguna diferencia, establece el estado del corte
    como pendiente; de lo contrario, permanece como correcto.

    Args:
        request (HttpRequest): Solicitud HTTP con los datos del corte,
            incluyendo las observaciones y existencias reales.
        pk (int): Identificador de la minibodega que se revisará.

    Returns:
        HttpResponse: Renderiza el formulario del corte mediante GET.
            Después de registrar el corte, redirige al listado de
            minibodegas y muestra un mensaje de confirmación.

    Ejemplo de datos POST:
        observaciones: "Se realizó el conteo físico de productos."
        stock_real_15: "20"
        stock_real_16: "12"
        stock_real_17: "8"

    Notes:
        - Solo pueden acceder usuarios autenticados con el rol
          Producto Terminado.
        - La diferencia se calcula como stock real menos stock teórico.
        - El corte no modifica directamente las existencias de la minibodega.
    """
    minibodega = get_object_or_404(MiniBodega, pk=pk)

    detalles = ordenar_corte_minibodega(
        MiniBodegaDetalle.objects.filter(
            mini_bodega=minibodega
        ).select_related(
            'producto_variacion__producto',
            'producto_variacion__presentacion'
        )
    )

    if request.method == 'POST':
        observaciones = request.POST.get('observaciones', '')

        corte = CorteInventarioMiniBodega.objects.create(
            mini_bodega=minibodega,
            usuario=request.user,
            observaciones=observaciones,
            estado='correcto'
        )

        hay_diferencias = False

        for detalle in detalles:
            stock_teorico = detalle.cantidad_actual
            stock_real = request.POST.get(f'stock_real_{detalle.id}', '0')
            stock_real = Decimal(stock_real)
            diferencia = stock_real - stock_teorico
            ajuste_necesario = diferencia != Decimal('0')

            if ajuste_necesario:
                hay_diferencias = True

            DetalleCorteInventarioMiniBodega.objects.create(
                corte_inventario=corte,
                mini_bodega_detalle=detalle,
                stock_teorico=stock_teorico,
                stock_real=stock_real,
                diferencia=diferencia,
                ajuste_necesario=ajuste_necesario
            )

        if hay_diferencias:
            corte.estado = 'pendiente'
            corte.save()

        messages.success(request, "Corte de inventario realizado correctamente")
        return redirect('minibodega_lista')

    context = {
        'minibodega': minibodega,
        'detalles': detalles
    }
    return render(request, 'appMovil/cortes/realizar_corte.html', context)



@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos", "Producto a Granel", "Producción")
def lista_cortes_minibodega(request):
    """
    Muestra los cortes de MiniBodega correspondientes a una fecha.

    Por defecto utiliza el martes más reciente. Permite consultar
    cualquier otra fecha mediante el parámetro GET 'fecha'.

    Args:
        request (HttpRequest): Solicitud HTTP del usuario autenticado.
    Returns:
        HttpResponse: Renderiza la lista de cortes filtrados por fecha.
    """
    hoy = timezone.localdate()
    dias_desde_martes = (hoy.weekday() - 1) % 7
    martes_reciente = hoy - timedelta(days=dias_desde_martes)

    fecha_parametro = request.GET.get('fecha')
    fecha_seleccionada = parse_date(fecha_parametro) if fecha_parametro else martes_reciente

    if fecha_seleccionada is None:
        fecha_seleccionada = martes_reciente

    cortes = CorteInventarioMiniBodega.objects.filter(
        fecha__date=fecha_seleccionada
    ).select_related(
        'mini_bodega',
        'mini_bodega__ruta',
        'mini_bodega__vehiculo',
        'usuario'
    ).order_by('-fecha', '-id')

    for corte in cortes:
        corte.requiere_ajustes = corte.estado == 'pendiente'

    context = {
        'cortes': cortes,
        'fecha_seleccionada': fecha_seleccionada
    }

    return render(
        request,
        'appMovil/cortes/lista_cortes.html',
        context
    )




@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos", "Producto a Granel", "Producción")
def detalle_corte_minibodegas(request, corte_id):
    """
    Muestra el detalle del corte de MiniBodega y calcula
    el valor total del inventario registrado en el corte.
    """
    corte = get_object_or_404(CorteInventarioMiniBodega, id=corte_id)

    detalles = ordenar_corte_minibodega(
        DetalleCorteInventarioMiniBodega.objects.filter(
            corte_inventario=corte
        ).select_related(
            'mini_bodega_detalle__producto_variacion__producto',
            'mini_bodega_detalle__producto_variacion__presentacion'
        ),
        es_detalle_corte=True
    )

    valor_total_inventario = Decimal('0.00')
    for detalle in detalles:
        variacion = detalle.mini_bodega_detalle.producto_variacion
        valor_total_inventario += detalle.stock_real * variacion.precio

    context = {
        'corte': corte,
        'detalles': detalles,
        'valor_total_inventario': valor_total_inventario
    }
    return render(request, 'appMovil/cortes/detalle_corte.html', context)





@login_required
@requiere_roles("Producto Terminado", "Producto a Granel", "Producción")
def ajustar_inventario_minibodega(request, corte_id):
    """
    Aplica los ajustes de inventario registrados en un corte de minibodega.

    Obtiene el corte de inventario y sus detalles, ordenando los productos
    según la configuración establecida. Permite consultar las diferencias
    entre el stock teórico y el stock real de cada producto.

    Al recibir una solicitud POST, actualiza las existencias de los
    productos que presentan diferencias, asignándoles el stock real
    registrado durante el corte. Finalmente, cambia el estado del
    corte a 'ajustado'.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar o confirmar
            los ajustes del inventario.
        corte_id (int): Identificador del corte de inventario.

    Returns:
        HttpResponse: Renderiza la página de ajustes mediante GET.
            Después de aplicar los cambios mediante POST, redirige
            al listado de cortes y muestra un mensaje de confirmación.

    Notes:
        - Solo pueden acceder usuarios autenticados con el rol
          Producto Terminado.
        - Únicamente se actualizan los productos con diferencias.
        - Los productos sin diferencias conservan sus existencias.
    """
    corte = get_object_or_404(CorteInventarioMiniBodega, id=corte_id)

    detalles = ordenar_corte_minibodega(
        DetalleCorteInventarioMiniBodega.objects.filter(
            corte_inventario=corte
        ).select_related(
            'mini_bodega_detalle__producto_variacion__producto',
            'mini_bodega_detalle__producto_variacion__presentacion'
        ),
        es_detalle_corte=True
    )

    if request.method == 'POST':
        for detalle in detalles:
            if detalle.diferencia != Decimal('0'):
                mini_bodega_detalle = detalle.mini_bodega_detalle
                mini_bodega_detalle.cantidad_actual = detalle.stock_real
                mini_bodega_detalle.save()

        corte.estado = 'ajustado'
        corte.save()

        messages.success(request, "Ajuste de inventario realizado correctamente")
        return redirect('lista_cortes_minibodega')

    context = {
        'corte': corte,
        'detalles': detalles
    }
    return render(request, 'appMovil/cortes/ajuste_inventario.html', context)








@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos", "Producto a Granel", "Producción")
def pdf_corte_minibodega(request, corte_id):
    """
    Genera el PDF del corte de inventario de una MiniBodega.

    Ordena los productos A y B según sus catálogos y el orden
    personalizado de presentaciones. Distribuye los productos
    en dos grupos consecutivos de columnas, mostrando cantidades
    reales y diferencias de inventario.

    Ajusta dinámicamente el tamaño de letra y la separación entre
    filas según la cantidad de registros, permitiendo la paginación
    cuando el contenido supera el espacio disponible.

    Args:
        request (HttpRequest): Solicitud HTTP autenticada.
        corte_id (int): Identificador del corte de inventario.

    Returns:
        HttpResponse: PDF del corte en formato carta horizontal.

    Notes:
        - Solo incluye productos de PRODUCTOS_A y PRODUCTOS_B.
        - Respeta el orden de productos y presentaciones.
        - Las cantidades corresponden al stock real del corte.
        - Las diferencias iguales a cero se muestran con un guion.
        - Los productos A tienen fondo blanco y los B fondo gris.
        - El valor total utiliza el precio de cada variación.
        - No agrupa productos ni muestra subtotales por precio.
        - El valor total y la firma aparecen al final del documento.
    """
    corte = get_object_or_404(
        CorteInventarioMiniBodega.objects.select_related(
            "mini_bodega__ruta", "mini_bodega__usuario"
        ),
        id=corte_id
    )
    detalles = DetalleCorteInventarioMiniBodega.objects.filter(
        corte_inventario=corte
    ).select_related(
        "mini_bodega_detalle__producto_variacion__producto",
        "mini_bodega_detalle__producto_variacion__presentacion"
    )

    PRODUCTOS_A = [
        267, 268, 269, 270, 271, 272, 273, 274, 275, 276,
        277, 278, 279, 280, 281, 282, 284, 285, 288, 289,
        286, 287, 294, 295, 291, 292, 293, 314, 313, 318,
        317, 315, 316, 290
    ]
    PRODUCTOS_B = [
        312, 298, 299, 300, 304, 301, 303, 302, 283,
        305, 306, 307, 308, 310, 311, 309, 296, 297
    ]

    orden_a = {producto_id: i for i, producto_id in enumerate(PRODUCTOS_A)}
    orden_b = {producto_id: i for i, producto_id in enumerate(PRODUCTOS_B)}
    orden_presentaciones = {
        nombre.upper(): i
        for i, nombre in enumerate(ORDEN_PRESENTACIONES_CORTE_MINIBODEGA)
    }

    productos = []
    total_inventario = Decimal("0.00")

    for detalle in detalles:
        variacion = detalle.mini_bodega_detalle.producto_variacion
        producto_id = variacion.producto_id

        if producto_id in orden_a:
            orden, tipo = (0, orden_a[producto_id]), "A"
        elif producto_id in orden_b:
            orden, tipo = (1, orden_b[producto_id]), "B"
        else:
            continue

        cantidad = detalle.stock_real
        presentacion = variacion.presentacion.nombre.strip().upper()

        productos.append({
            "nombre": variacion.producto.nombre,
            "presentacion": variacion.presentacion.nombre,
            "cantidad": cantidad,
            "diferencia": detalle.diferencia,
            "orden": orden,
            "orden_presentacion": orden_presentaciones.get(
                presentacion, len(orden_presentaciones)
            ),
            "tipo": tipo
        })
        total_inventario += variacion.precio * cantidad

    # Orden personalizado de productos y presentaciones.
    productos.sort(key=lambda p: (
        p["orden"],
        p["orden_presentacion"],
        p["presentacion"].strip().upper()
    ))

    # Distribuir los productos en dos mitades consecutivas.
    mitad = (len(productos) + 1) // 2
    izquierda = productos[:mitad]
    derecha = productos[mitad:]

    filas = [
        {
            "izquierda": izquierda[i],
            "derecha": derecha[i] if i < len(derecha) else None
        }
        for i in range(len(izquierda))
    ]

    # Ajustar el tamaño de la tabla según la cantidad de filas.
    cantidad_filas = len(filas)

    if cantidad_filas <= 24:
        tamano_letra = 10
        padding_vertical = 3
    elif cantidad_filas <= 28:
        tamano_letra = 10
        padding_vertical = 2
    elif cantidad_filas <= 32:
        tamano_letra = 10
        padding_vertical = 1
    elif cantidad_filas <= 36:
        tamano_letra = 9
        padding_vertical = 1
    else:
        tamano_letra = 9
        padding_vertical = 1

    context = {
        "corte": corte,
        "filas": filas,
        "total_inventario": total_inventario,
        "repartidor": corte.mini_bodega.usuario,
        "tamano_letra": tamano_letra,
        "padding_vertical": padding_vertical
    }

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="corte_minibodega_{corte.id}.pdf"'
    html = get_template("appMovil/cortes/pdf_corte_minibodega.html").render(context)
    resultado = pisa.CreatePDF(html, dest=response)

    if resultado.err:
        return HttpResponse("Ocurrió un error al generar el PDF.", status=500)
    return response







ORDEN_PRESENTACIONES_CORTE_MINIBODEGA = [
    "Minis", "Chico", "Mediano", "Grande", "250g", "500g",
    "1kg", "Kiosko", "Grande 150g", "Grande 140g", "Pieza"
]

ORDEN_PRODUCTOS_CORTE_MINIBODEGA = [
    "PISTACHE", "ENCHILADO", "JAPONES", "JAPONES FUEGO", "MACHO",
    "HORNEADO", "CASCARITA", "SURTIDO", "HABA PELADA", "HABA CON CASCARA",
    "GARBANZA", "GARAPIÑADO", "GOMITA", "LUNETA", "HUEVITO CHOCOLATE",
    "GALLETA MARINA", "CIRUELA", "PASAS", "SEMILLA DE CALABAZA",
    "SEMILLA DE GIRASOL", "NUEZ", "ALMENDRA", "GRANOLA", "CHILE DE ARBOL",
    "CHILE PULLA", "CHILE CASCABEL", "CAMARON", "CAMARON MOLIDO",
    "CHARAL NATURAL", "CHARAL ADOBADO", "CECINA NATURAL", "CECINA ADOBADA",
    "CECINA DE LIMON", "CECINA CHILTEPIN", "CECINA CHIPOTLE",
    "CECINA HABANERO", "CECINA ARTESANAL", "PAPA FRITA",
    "CHURRO DE MASA", "CHURRO DELGADO", "CHICHARRON", "CHICHARRON CRAC",
    "PLATANO", "TOSTADA", "MIEL", "TIRA DE CC MINI", "TIRA DE DULCE",
    "MIX VERDE", "MIX ROJO"
]

def ordenar_corte_minibodega(registros, es_detalle_corte=False):
    orden_productos = {nombre.upper(): i for i, nombre in enumerate(ORDEN_PRODUCTOS_CORTE_MINIBODEGA)}
    orden_presentaciones = {nombre.upper(): i for i, nombre in enumerate(ORDEN_PRESENTACIONES_CORTE_MINIBODEGA)}
    prefijos_especiales = ("ML ", "Y ", "YML ", "YV ", "JP ", "N ")

    def clave(registro):
        detalle = registro.mini_bodega_detalle if es_detalle_corte else registro
        variacion = detalle.producto_variacion
        producto = variacion.producto.nombre.strip().upper()
        presentacion = variacion.presentacion.nombre.strip().upper()
        es_especial = producto.startswith(prefijos_especiales)

        return (
            1 if es_especial else 0,
            orden_productos.get(producto, len(orden_productos)),
            producto if producto not in orden_productos else '',
            orden_presentaciones.get(presentacion, len(orden_presentaciones)),
            presentacion,
            registro.id
        )

    return sorted(registros, key=clave)




###Dasboard



@login_required
def dashboard_repartidor_api(request):
    """
    Genera el resumen de operaciones e inventario del repartidor autenticado.

    Obtiene la ruta activa, vehículo y minibodega asignados al repartidor,
    incluyendo las existencias iniciales y actuales de sus productos.

    Consulta las ventas, abonos, devoluciones y rotaciones del día actual,
    calculando sus cantidades, importes y movimientos de efectivo.
    Determina el efectivo esperado sumando las ventas de contado, abonos
    y balances económicos de devoluciones y rotaciones.

    Args:
        request (HttpRequest): Solicitud HTTP del repartidor autenticado.

    Returns:
        JsonResponse: Información del repartidor, ruta, vehículo,
            minibodega, inventario y resumen económico de la jornada.
            Si no existe una ruta activa, devuelve success=False
            con el mensaje correspondiente.

    Ejemplo de respuesta exitosa:
        {
            "success": true,
            "repartidor": {
                "nombre": "Juan Pérez"
            },
            "ruta": {
                "id": 3,
                "nombre": "Ruta Centro"
            },
            "vehiculo": {
                "marca": "Nissan",
                "placa": "ABC-123"
            },
            "minibodega": {
                "id": 5,
                "estado": true
            },
            "inventario": [
                {
                    "producto": "Pistache",
                    "presentacion": "Chico",
                    "cantidad_inicial": 50,
                    "cantidad_actual": 35
                }
            ],
            "jornada": {
                "fecha": "2026-11-14",
                "ventas": {
                    "cantidad": 10,
                    "dinero": 1500.00,
                    "contado": 1000.00,
                    "credito": 500.00
                },
                "abonos": {
                    "cantidad": 3,
                    "dinero": 200.00
                },
                "devoluciones": {
                    "cantidad": 2,
                    "dinero": 150.00,
                    "balance": -20.00,
                    "recibido": 0.00,
                    "entregado": 20.00
                },
                "rotaciones": {
                    "cantidad": 1,
                    "dinero": 100.00,
                    "balance": 10.00,
                    "recibido": 10.00,
                    "entregado": 0.00
                },
                "total_recibido": 1200.00,
                "efectivo_esperado": 1190.00
            }
        }

    Ejemplo de respuesta sin ruta asignada:
        {
            "success": false,
            "mensaje": "No tienes una ruta asignada."
        }

    Notes:
        - Requiere que el usuario esté autenticado.
        - Los cálculos corresponden a la fecha local actual.
        - Las ventas a crédito no se incluyen en el efectivo esperado.
        - Los importes monetarios se convierten a float para la respuesta JSON.
        - Si no existe una minibodega asignada, el inventario se devuelve vacío.
    """
    repartidor = request.user
    cero = Decimal('0.00')

    # RUTA
    ruta = Ruta.objects.filter(usuario=repartidor, estado=True).select_related('vehiculo').first()
    if not ruta:
        return JsonResponse({'success': False, 'mensaje': 'No tienes una ruta asignada.'})

    # MINIBODEGA E INVENTARIO
    minibodega = MiniBodega.objects.filter(ruta=ruta).select_related('vehiculo').first()
    inventario = []
    if minibodega:
        detalles = MiniBodegaDetalle.objects.filter(
            mini_bodega=minibodega
        ).select_related(
            'producto_variacion__producto',
            'producto_variacion__presentacion'
        ).order_by(
            'producto_variacion__producto__nombre',
            'producto_variacion__presentacion__nombre'
        )
        for detalle in detalles:
            inventario.append({
                'producto': detalle.producto_variacion.producto.nombre,
                'presentacion': detalle.producto_variacion.presentacion.nombre,
                'cantidad_inicial': detalle.cantidad_inicial,
                'cantidad_actual': detalle.cantidad_actual,
            })

    # OPERACIONES DEL DÍA
    hoy = timezone.localdate()
    ventas_hoy = Venta.objects.filter(usuario=repartidor, fecha__date=hoy)
    abonos_hoy = Abono.objects.filter(usuario=repartidor, fecha__date=hoy)
    devoluciones_hoy = Devolucion.objects.filter(usuario=repartidor, fecha__date=hoy)
    rotaciones_hoy = Rotacion.objects.filter(usuario=repartidor, fecha__date=hoy)

    # VENTAS
    cantidad_ventas = ventas_hoy.count()
    ventas_contado = ventas_hoy.filter(tipo_venta='CONTADO').aggregate(total=Sum('total'))['total'] or cero
    ventas_credito = ventas_hoy.filter(tipo_venta='CREDITO').aggregate(total=Sum('total'))['total'] or cero
    dinero_ventas = ventas_hoy.aggregate(total=Sum('total'))['total'] or cero

    # ABONOS
    cantidad_abonos = abonos_hoy.count()
    dinero_abonos = abonos_hoy.aggregate(total=Sum('monto'))['total'] or cero

    # DEVOLUCIONES
    cantidad_devoluciones = devoluciones_hoy.count()
    valor_devolucion = ExpressionWrapper(
        F('cantidad') * F('precio_unitario'),
        output_field=DecimalField(max_digits=18, decimal_places=2)
    )
    dinero_devoluciones = DevolucionDetalle.objects.filter(
        devolucion__in=devoluciones_hoy
    ).aggregate(total=Sum(valor_devolucion))['total'] or cero

    total_devoluciones_recibido = devoluciones_hoy.filter(
        forma_liquidacion='EFECTIVO',
        tipo_diferencia='CLIENTE_PAGO'
    ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

    total_devoluciones_entregado = devoluciones_hoy.filter(
        forma_liquidacion='EFECTIVO',
        tipo_diferencia='REPARTIDOR_PAGO'
    ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

    balance_devoluciones = total_devoluciones_recibido - total_devoluciones_entregado

    # ROTACIONES
    cantidad_rotaciones = rotaciones_hoy.count()
    valor_rotacion = ExpressionWrapper(
        F('cantidad') * F('precio_unitario'),
        output_field=DecimalField(max_digits=18, decimal_places=2)
    )
    dinero_rotaciones = RotacionDetalle.objects.filter(
        rotacion__in=rotaciones_hoy
    ).aggregate(total=Sum(valor_rotacion))['total'] or cero

    total_rotaciones_recibido = rotaciones_hoy.filter(
        forma_liquidacion='EFECTIVO',
        tipo_diferencia='CLIENTE_PAGO'
    ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

    total_rotaciones_entregado = rotaciones_hoy.filter(
        forma_liquidacion='EFECTIVO',
        tipo_diferencia='REPARTIDOR_PAGO'
    ).aggregate(total=Sum('diferencia_dinero'))['total'] or cero

    balance_rotaciones = total_rotaciones_recibido - total_rotaciones_entregado

    # DINERO A ENTREGAR
    total_recibido = ventas_contado + dinero_abonos
    efectivo_esperado = total_recibido + balance_devoluciones + balance_rotaciones

    # RESPUESTA
    return JsonResponse({
        'success': True,
        'repartidor': {
            'nombre': f'{repartidor.first_name} {repartidor.last_name}'.strip(),
        },
        'ruta': {
            'id': ruta.id,
            'nombre': ruta.nombre,
        },
        'vehiculo': {
            'marca': ruta.vehiculo.marca if ruta.vehiculo else '-',
            'placa': ruta.vehiculo.placa if ruta.vehiculo else '-',
        },
        'minibodega': {
            'id': minibodega.id if minibodega else None,
            'estado': minibodega.estado if minibodega else None,
        },
        'inventario': inventario,
        'jornada': {
            'fecha': hoy.strftime('%Y-%m-%d'),
            'ventas': {
                'cantidad': cantidad_ventas,
                'dinero': float(dinero_ventas),
                'contado': float(ventas_contado),
                'credito': float(ventas_credito),
            },
            'abonos': {
                'cantidad': cantidad_abonos,
                'dinero': float(dinero_abonos),
            },
            'devoluciones': {
                'cantidad': cantidad_devoluciones,
                'dinero': float(dinero_devoluciones),
                'balance': float(balance_devoluciones),
                'recibido': float(total_devoluciones_recibido),
                'entregado': float(total_devoluciones_entregado),
            },
            'rotaciones': {
                'cantidad': cantidad_rotaciones,
                'dinero': float(dinero_rotaciones),
                'balance': float(balance_rotaciones),
                'recibido': float(total_rotaciones_recibido),
                'entregado': float(total_rotaciones_entregado),
            },
            'total_recibido': float(total_recibido),
            'efectivo_esperado': float(efectivo_esperado),
        }
    })



###Consulta de actualizaciones de app

@api_view(['GET'])
@permission_classes([DispositivoActivoPermission])
def consultar_actualizaciones(request):
    """
    Consulta la ultima actualizacion disponible de la aplicacion andorid
    segun el canal de actualizaciones configurada.
    Compara el versionCode instalado en el dispositivo con el VersionCode
    de la publicacion disponible de GitHub.
    """
    try:
        version_actual=int (request.query_params.get('versionCode',""))

        if version_actual<=0:
            raise ValueError

    except (ValueError,TypeError):
        return Response(
            {
                "success":False,
                "message":"VersionCode invalido"
            },
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        actualizacion=obtener_ultima_actualizacion()
    except GitHubUpdateError as e:
        return Response(
            {
                "success":False,
                "message":str(e)
                
            },
            status=status.HTTP_502_BAD_GATEWAY
        )

    if not actualizacion:
        return Response({
            "success": True,
            "actualizacion_disponible": False,
            "message": "No hay actualizaciones publicadas."
        })

    if actualizacion["version_code"] <=version_actual:
        return Response({
            "success": True,
            "actualizacion_disponible": False,
            "message": "La aplicación está actualizada."
        })

    return Response({
        "success": True,
        "actualizacion_disponible": True,
        "message": "Hay una actualización disponible.",
        "actualizacion": actualizacion
    })

@api_view(['GET'])
@permission_classes([DispositivoActivoPermission])
def descargar_actualizacion(request):
    """
    Descarga el APK autorizado desde el repositorio privado de GitHub
    Transmite el archivo mediante streaming para evitar cargarlo 
    completamnete en la memoria del servidor. 
    """
    try:
        asset_id=int(request.query_params.get('asset_id',""))
                     
        if asset_id<=0:
            raise ValueError
    except (ValueError,TypeError):
            return Response(
                {
                    "success":False,
                    "message":"El identificador del APK no es valido"
                },
                status=status.HTTP_400_BAD_REQUEST
            )
    try:
        archivo=descargar_apk(asset_id)
    except GitHubUpdateError as e:
        return Response(
            {
                "success":False,
                "message":str(e)
            },
            status=status.HTTP_502_BAD_GATEWAY
        )

    def generar_contenido():
        try:
            for bloque in archivo.iter_content(chunk_size=1024*64):
                if bloque:
                    yield bloque
        finally:
            archivo.close()

    response=StreamingHttpResponse(generar_contenido(),content_type="application/vnd.android.package-archive")
    response["Content-Disposition"]=('attachment; filename="osmit-update.apk"')

    if archivo.headers.get("Content-Length"):
        response["Content-Length"]=archivo.headers.get("Content-Length")
    response["Cache-Control"]="no-store"

    return response

##Administrar minibodegas cambios de productos y eso

@login_required
@solo_administrador
def admin_minibodega_list(request):
    """
    Muestra el listado administrativo de minibodegas registradas.

    Obtiene todas las minibodegas junto con sus rutas, usuarios y vehículos
    asociados, utilizando select_related para optimizar las consultas.
    Ordena los registros por fecha e identificador de forma descendente.

    Args:
        request (HttpRequest): Solicitud HTTP del administrador.

    Returns:
        HttpResponse: Renderiza la plantilla con el listado de minibodegas.
    """
    minibodegas = MiniBodega.objects.select_related(
        'ruta',
        'usuario',
        'vehiculo'
    ).order_by('-fecha', '-id')

    context = {
        'minibodegas': minibodegas
    }

    return render(
        request,
        'appMovil/miniBodegas/administracion/list.html',
        context
    )


@login_required
@solo_administrador
def admin_minibodega_edit(request, pk):
    """
    Permite administrar la información y el inventario de una minibodega.

    Recupera la minibodega seleccionada y permite modificar sus datos
    generales, incluyendo ruta, usuario, vehículo y estado.

    Procesa diferentes acciones mediante solicitudes POST:
        - guardar: Actualiza la información general de la minibodega.
        - modificar_cantidades: Actualiza las existencias iniciales y
          actuales de varios productos en una sola operación.
        - modificar_cantidad: Modifica las existencias de un producto.
        - agregar_producto: Incorpora una nueva variación al inventario.
        - quitar_producto: Elimina un producto del inventario.

    Valida las cantidades ingresadas, impidiendo valores negativos y
    evitando agregar variaciones duplicadas. Las modificaciones se
    ejecutan dentro de una transacción atómica.

    Para las solicitudes GET, obtiene los detalles del inventario,
    catálogos de rutas, usuarios y vehículos, además de los productos
    y presentaciones disponibles. Aplica el orden personalizado
    establecido para productos y presentaciones.

    Args:
        request (HttpRequest): Solicitud HTTP con la acción administrativa
            y los datos correspondientes.
        pk (int): Identificador de la minibodega que se administrará.

    Returns:
        HttpResponse: Renderiza la página de administración mediante GET.
            Cuando una operación se completa correctamente, redirige
            nuevamente a la edición de la minibodega.

        JsonResponse: Devuelve HTTP 400 cuando determinadas validaciones
            fallan o se produce un error no controlado específicamente.

    Ejemplo de datos POST para modificar varias cantidades:
        accion: "modificar_cantidades"
        cantidad_inicial_15: "50"
        cantidad_actual_15: "35"
        cantidad_inicial_16: "30"
        cantidad_actual_16: "20"

    Ejemplo de datos POST para agregar un producto:
        accion: "agregar_producto"
        producto: "5"
        variacion: "12"
        cantidad: "25"

    Ejemplo de respuesta de error (HTTP 400):
        {
            "success": false,
            "message": "El producto ya existe en esta Mini Bodega."
        }

    Notes:
        - Solo los administradores autenticados pueden acceder.
        - Las cantidades deben ser valores numéricos no negativos.
        - La modificación masiva utiliza select_for_update y bulk_update.
        - Los productos agregados reciben la misma cantidad inicial y actual.
        - Los errores de tipo ValueError se comunican mediante mensajes
          y redirección a la página de edición.
    """
    minibodega = get_object_or_404(
        MiniBodega.objects.select_related('ruta', 'usuario', 'vehiculo'),
        pk=pk
    )

    # =========================================================
    # ACCIONES POST
    # =========================================================
    if request.method == 'POST':
        accion = request.POST.get('accion')

        try:
            with transaction.atomic():

                # =================================================
                # GUARDAR INFORMACIÓN GENERAL
                # =================================================
                if accion == 'guardar':
                    ruta_id = request.POST.get('ruta')
                    usuario_id = request.POST.get('usuario')
                    vehiculo_id = request.POST.get('vehiculo')
                    estado = request.POST.get('estado') == 'on'

                    minibodega.ruta = get_object_or_404(Ruta, pk=ruta_id)
                    minibodega.usuario = get_object_or_404(Usuario, pk=usuario_id)
                    minibodega.vehiculo = get_object_or_404(Vehiculo, pk=vehiculo_id)
                    minibodega.estado = estado
                    minibodega.save()

                    return redirect('admin_minibodega_edit', pk=minibodega.pk)

                # =================================================
                # MODIFICAR VARIAS CANTIDADES
                # =================================================
                elif accion == 'modificar_cantidades':
                    detalles = list(
                        MiniBodegaDetalle.objects.select_for_update()
                        .filter(mini_bodega=minibodega)
                    )
                    cambios = []

                    for detalle in detalles:
                        cantidad_inicial = request.POST.get(f'cantidad_inicial_{detalle.id}')
                        cantidad_actual = request.POST.get(f'cantidad_actual_{detalle.id}')

                        if cantidad_inicial is None or cantidad_actual is None:
                            raise ValueError(f'Faltan cantidades para el detalle {detalle.id}.')

                        try:
                            nueva_cantidad_inicial = Decimal(cantidad_inicial)
                            nueva_cantidad_actual = Decimal(cantidad_actual)
                        except (InvalidOperation, TypeError, ValueError):
                            raise ValueError(f'Las cantidades del detalle {detalle.id} no son válidas.')

                        if (not nueva_cantidad_inicial.is_finite() or
                            not nueva_cantidad_actual.is_finite() or
                            nueva_cantidad_inicial < 0 or nueva_cantidad_actual < 0):
                            raise ValueError(f'Las cantidades del detalle {detalle.id} deben ser números no negativos.')

                        if (detalle.cantidad_inicial != nueva_cantidad_inicial or
                            detalle.cantidad_actual != nueva_cantidad_actual):
                            detalle.cantidad_inicial = nueva_cantidad_inicial
                            detalle.cantidad_actual = nueva_cantidad_actual
                            cambios.append(detalle)

                    if cambios:
                        MiniBodegaDetalle.objects.bulk_update(
                            cambios, ['cantidad_inicial', 'cantidad_actual']
                        )

                    messages.success(request, f'Se actualizaron {len(cambios)} productos correctamente.')
                    return redirect('admin_minibodega_edit', pk=minibodega.pk)

                # =================================================
                # MODIFICAR CANTIDAD INDIVIDUAL (SE CONSERVA)
                # =================================================
                elif accion == 'modificar_cantidad':
                    detalle_id = request.POST.get('detalle_id')
                    cantidad_inicial = request.POST.get('cantidad_inicial')
                    cantidad_actual = request.POST.get('cantidad_actual')

                    detalle = get_object_or_404(
                        MiniBodegaDetalle,
                        pk=detalle_id,
                        mini_bodega=minibodega
                    )

                    try:
                        nueva_cantidad_inicial = Decimal(cantidad_inicial)
                        nueva_cantidad_actual = Decimal(cantidad_actual)
                    except (InvalidOperation, TypeError):
                        return JsonResponse({
                            'success': False,
                            'message': 'Las cantidades ingresadas no son válidas.'
                        }, status=400)

                    if nueva_cantidad_inicial < 0 or nueva_cantidad_actual < 0:
                        return JsonResponse({
                            'success': False,
                            'message': 'Las cantidades no pueden ser negativas.'
                        }, status=400)

                    detalle.cantidad_inicial = nueva_cantidad_inicial
                    detalle.cantidad_actual = nueva_cantidad_actual
                    detalle.save()

                    return redirect('admin_minibodega_edit', pk=minibodega.pk)

                # =================================================
                # AGREGAR PRODUCTO CON VARIACIÓN
                # =================================================
                elif accion == 'agregar_producto':
                    producto_id = request.POST.get('producto')
                    variacion_id = request.POST.get('variacion')
                    cantidad = request.POST.get('cantidad')

                    producto = get_object_or_404(
                        ProductoVariacion,
                        pk=variacion_id,
                        producto_id=producto_id,
                        producto__estado=True,
                        presentacion__estado=True
                    )

                    try:
                        nueva_cantidad = Decimal(cantidad)
                    except (InvalidOperation, TypeError):
                        return JsonResponse({
                            'success': False,
                            'message': 'La cantidad ingresada no es válida.'
                        }, status=400)

                    if nueva_cantidad < 0:
                        return JsonResponse({
                            'success': False,
                            'message': 'La cantidad no puede ser negativa.'
                        }, status=400)

                    existe = MiniBodegaDetalle.objects.filter(
                        mini_bodega=minibodega,
                        producto_variacion=producto
                    ).exists()

                    if existe:
                        return JsonResponse({
                            'success': False,
                            'message': 'El producto ya existe en esta Mini Bodega.'
                        }, status=400)

                    MiniBodegaDetalle.objects.create(
                        mini_bodega=minibodega,
                        producto_variacion=producto,
                        cantidad_inicial=nueva_cantidad,
                        cantidad_actual=nueva_cantidad
                    )

                    return redirect('admin_minibodega_edit', pk=minibodega.pk)

                # =================================================
                # QUITAR PRODUCTO (SIN CAMBIOS)
                # =================================================
                elif accion == 'quitar_producto':
                    detalle_id = request.POST.get('detalle_id')

                    detalle = get_object_or_404(
                        MiniBodegaDetalle,
                        pk=detalle_id,
                        mini_bodega=minibodega
                    )

                    detalle.delete()

                    return redirect('admin_minibodega_edit', pk=minibodega.pk)

                else:
                    return JsonResponse({
                        'success': False,
                        'message': 'Acción no válida.'
                    }, status=400)

        except ValueError as e:
            messages.error(request, str(e))
            return redirect('admin_minibodega_edit', pk=minibodega.pk)
        except Exception as e:
            return JsonResponse({
                'success': False,
                'message': str(e)
            }, status=400)

    # =========================================================
    # DETALLES DE LA MINIBODEGA
    # =========================================================
    # ORDEN PERSONALIZADO DE PRODUCTOS Y PRESENTACIONES
    orden_productos = {nombre.strip().upper(): i for i, nombre in enumerate(ORDEN_PRODUCTOS_CORTE_MINIBODEGA)}
    orden_presentaciones = {nombre.strip().upper(): i for i, nombre in enumerate(ORDEN_PRESENTACIONES_CORTE_MINIBODEGA)}

    def clave_orden(variacion):
        nombre_producto = variacion.producto.nombre.strip().upper()
        nombre_presentacion = variacion.presentacion.nombre.strip().upper()
        return (
            orden_productos.get(nombre_producto, len(orden_productos)),
            nombre_producto if nombre_producto not in orden_productos else '',
            orden_presentaciones.get(nombre_presentacion, len(orden_presentaciones)),
            nombre_presentacion
        )

    detalles = list(
        MiniBodegaDetalle.objects.filter(mini_bodega=minibodega)
        .select_related('producto_variacion__producto', 'producto_variacion__presentacion')
    )
    detalles.sort(key=lambda detalle: clave_orden(detalle.producto_variacion))

    # =========================================================
    # CATÁLOGOS GENERALES
    # =========================================================
    rutas = Ruta.objects.all().order_by('nombre')
    usuarios = Usuario.objects.filter(is_active=True).order_by('username')
    vehiculos = Vehiculo.objects.all().order_by('placa')

    # =========================================================
    # PRODUCTOS Y VARIACIONES PARA SELECTS DEPENDIENTES
    # =========================================================
    variaciones = list(
        ProductoVariacion.objects.filter(
            producto__estado=True,
            presentacion__estado=True
        ).select_related('producto', 'presentacion')
    )
    variaciones.sort(key=clave_orden)


    productos = {}

    for variacion in variaciones:
        producto = variacion.producto

        if producto.id not in productos:
            productos[producto.id] = {
                'id': producto.id,
                'nombre': producto.nombre,
                'variaciones': []
            }

        productos[producto.id]['variaciones'].append({
            'id': variacion.id,
            'nombre': variacion.presentacion.nombre
        })

    productos = list(productos.values())

    # =========================================================
    # CONTEXTO
    # =========================================================
    context = {
        'minibodega': minibodega,
        'detalles': detalles,
        'rutas': rutas,
        'usuarios': usuarios,
        'vehiculos': vehiculos,
        'productos': productos,
        'variaciones': variaciones,
    }

    return render(
        request,
        'appMovil/miniBodegas/administracion/edit.html',
        context
    )