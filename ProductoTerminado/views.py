# Librerías estándar de Python
import csv
import datetime
import decimal
import io
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from xml.sax.saxutils import escape

# Django
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.messages import get_messages
from django.db import transaction
from django.db.models import (
    Case, DecimalField, Exists, ExpressionWrapper, F,
    IntegerField, OuterRef, Q, Sum, Value, When
)
from django.db.models.functions import TruncDate
from django.forms import inlineformset_factory
from django.http import (
    Http404, HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.timezone import now
from django.views.decorators.http import require_POST

# Django REST Framework
from rest_framework.decorators import api_view
from rest_framework.response import Response

# ReportLab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
    Spacer, Table, TableStyle
)

# Aplicaciones del proyecto
from ProductoGranel.models import PedidoProduccion, User
from Usuario.decorators import requiere_roles, solo_administrador
from appMovil.models import MiniBodega, MiniBodegaDetalle, PedidoReabastecimiento

# Formularios de Producto Terminado
from .forms import (
    CorteInventarioPTerminadoForm, EntradaForm, PresentacionProductoTerminadoForm,
    ProductoTerminadoForm, ProductoVariacionBaseFormSet,
    ProductoVariacionForm, SalidaForm
)

# Modelos de Producto Terminado
from .models import (
    CorreccionPTerminado, CorteInventarioPTerminado,
    DetalleCorteInventarioPTerminado, DetalleEntradaPTerminado,
    DetalleSalidaPTerminado, EntradaPTerminado,
    PresentacionProductoTerminado, ProductoTerminado,
    ProductoVariacion, Ruta, SalidaPTerminado
)


logger_pt = logging.getLogger("osmit.producto_terminado")


@login_required
@requiere_roles("Producto Terminado")
@transaction.atomic
def agregar_producto(request):
    """
    Registra un producto terminado junto con sus variaciones y existencias iniciales.

    Utiliza un formulario principal para capturar los datos del producto y
    un formset para registrar sus variaciones, incluyendo presentaciones,
    imágenes y cantidades de inventario.

    Al recibir una solicitud POST, valida y guarda el producto junto con
    sus variaciones. Por cada variación con stock mayor a cero, genera
    automáticamente una entrada de producto terminado y su detalle,
    permitiendo conservar el historial de las existencias iniciales.

    Toda la operación se ejecuta dentro de una transacción atómica para
    garantizar la integridad de los registros.

    Args:
        request (HttpRequest): Solicitud HTTP que contiene los datos
            del producto, sus variaciones y los archivos adjuntos.

    Returns:
        HttpResponse: Renderiza el formulario de registro mediante GET
            o cuando existen errores de validación.

        HttpResponseRedirect: Redirige al listado de productos terminados
            cuando el registro se completa correctamente.

    Ejemplo de datos POST:
        nombre: "Pistache"
        categoria: "2"
        variaciones-TOTAL_FORMS: "2"
        variaciones-INITIAL_FORMS: "0"
        variaciones-0-presentacion: "1"
        variaciones-0-stock: "50"
        variaciones-1-presentacion: "2"
        variaciones-1-stock: "30"

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Las variaciones con stock igual a cero no generan entradas.
        - Los errores de validación se muestran mediante mensajes.
        - Las imágenes se procesan mediante request.FILES.
    """
    # Definimos el formset
    ProductoVariacionFormSet = inlineformset_factory(
        ProductoTerminado,
        ProductoVariacion,
        form=ProductoVariacionForm,
        formset=ProductoVariacionBaseFormSet,
        extra=1,
        can_delete=True
    )

    if request.method == 'POST':
        form = ProductoTerminadoForm(request.POST, request.FILES)
        # BUG SOLUCIONADO: Faltaba request.FILES para las imágenes de las variaciones
        formset = ProductoVariacionFormSet(request.POST, request.FILES)

        if form.is_valid() and formset.is_valid():
            # 1. Guardamos el producto base
            producto = form.save()

            # 2. BUG SOLUCIONADO: Vinculamos el formset a la instancia del producto padre
            formset.instance = producto

            # 3. Guardamos las variaciones (Django maneja las eliminaciones automáticamente aquí)
            variaciones = formset.save()

            # 4. Generamos las entradas automáticas de stock
            for variacion in variaciones:
                if variacion.stock > 0:
                    entrada = EntradaPTerminado.objects.create(
                        fecha_entrada=timezone.now(),
                        usuario=request.user,
                        nota=f"Entrada automática por variación: {producto.nombre}"
                    )

                    DetalleEntradaPTerminado.objects.create(
                        entrada_p_terminado=entrada,
                        producto_variacion=variacion,
                        cantidad=variacion.stock
                    )

            messages.success(request, "Producto y variaciones agregados correctamente.")
            return redirect('listar_productosPT')
        else:
            if formset.non_form_errors():
                for error in formset.non_form_errors():
                    messages.error(request, error)
            if formset.errors:
                messages.error(request, "Hay errores en los campos de las variaciones.")
            if form.errors:
                messages.error(request, "Error en los datos generales del producto.")

    else:
        form = ProductoTerminadoForm()
        formset = ProductoVariacionFormSet()

    return render(
        request,
        'ProductoTerminado/entradas/agregar_producto.html',
        {'form': form, 'formset': formset}
    )




@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def listar_productos(request):
    """
    Muestra un listado agrupado con todas las variaciones de productos terminados.
    Consulta las variaciones de productos junto con sus presentaciones,
    permitiendo mostrar unicamente productos activos o incluir todos 
    los registrados. Tambien permite aplicar un orden personalizado
    de productos o utilizar el orden alfabetico.

    Args:
        request (HttpRequest): Solicitud HTTP con los parámetros
            opcionales 'mostrar_todos' y 'orden'.

    Returns:
        HttpResponse: Renderiza el template de listado de productos
            terminados con las variaciones y los filtros seleccionados.

    Ejemplo GET:
        ?mostrar_todos=1&orden=personalizado

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - Por defecto, muestra únicamente productos activos.
        - El parámetro 'mostrar_todos=1' incluye productos inactivos.
        - El parámetro 'orden=personalizado' aplica el orden
          predefinido de productos.
        - Sin orden personalizado, organiza los productos
          alfabéticamente.
        - Las presentaciones mantienen un orden fijo en ambos casos.
        - Normaliza los nombres a mayúsculas y elimina espacios
          adicionales para realizar las comparaciones.
        - Los productos y presentaciones no incluidos en los
          órdenes personalizados se colocan después de los definidos.
        - Utiliza select_related() para consultar las relaciones
          de producto y presentación.
        - No modifica los productos ni sus existencias.
    """
    mostrar_todos = request.GET.get('mostrar_todos') == '1'
    usar_orden_personalizado = request.GET.get('orden') == 'personalizado'

    # =========================================================
    # ORDEN PERSONALIZADO DE PRODUCTOS
    # =========================================================
    orden_productos = [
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

    # =========================================================
    # ORDEN FIJO DE PRESENTACIONES
    # =========================================================
    orden_presentaciones = [
        "Minis", "Chico", "Mediano", "Grande", "250g", "500g",
        "1kg", "Kiosko", "Grande 150g", "Grande 140g", "Pieza"
    ]

    normalizar = lambda nombre: " ".join(nombre.upper().split())

    orden_productos_dict = {
        normalizar(nombre): i for i, nombre in enumerate(orden_productos)
    }
    orden_presentaciones_dict = {
        normalizar(nombre): i for i, nombre in enumerate(orden_presentaciones)
    }

    # =========================================================
    # CONSULTA DE VARIACIONES
    # =========================================================
    queryset = ProductoVariacion.objects.select_related(
        'producto', 'presentacion'
    ).order_by('producto__nombre')

    if mostrar_todos:
        variaciones = list(queryset.all())
    else:
        variaciones = list(queryset.filter(producto__estado=True))

    # =========================================================
    # ORDENAR PRODUCTOS Y PRESENTACIONES
    # =========================================================
    if usar_orden_personalizado:
        variaciones.sort(
            key=lambda item: (
                orden_productos_dict.get(normalizar(item.producto.nombre), 9999),
                normalizar(item.producto.nombre),
                item.producto.id,
                orden_presentaciones_dict.get(normalizar(item.presentacion.nombre), 9999),
                normalizar(item.presentacion.nombre)
            )
        )
    else:
        variaciones.sort(
            key=lambda item: (
                normalizar(item.producto.nombre),
                item.producto.id,
                orden_presentaciones_dict.get(normalizar(item.presentacion.nombre), 9999),
                normalizar(item.presentacion.nombre)
            )
        )

    return render(request, 'ProductoTerminado/productos/listar_productos.html', {
        'variaciones': variaciones,
        'mostrar_todos': mostrar_todos,
        'usar_orden_personalizado': usar_orden_personalizado
    })


@login_required
@requiere_roles("Producto Terminado")
def editar_producto(request, pk):
    """
    Permite editar un producto terminado existente y sus variaciones.

    Obtiene el producto seleccionado, organiza sus variaciones según
    un orden fijo de presentaciones y utiliza un formulario principal
    junto con un formset para administrar sus datos.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST con los datos
            del producto y sus variaciones.
        pk (int): Identificador del producto terminado que se editará.

    Returns:
        HttpResponse: Renderiza el formulario de edición del producto.
        HttpResponseRedirect: Redirige al listado de productos cuando
            los formularios se guardan correctamente.

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Ordena las variaciones según las presentaciones definidas.
        - Las presentaciones no incluidas en el orden personalizado
          se colocan después de las establecidas.
        - Utiliza un formset que permite editar y eliminar variaciones.
        - No agrega formularios adicionales vacíos (extra=0).
        - Valida el formulario principal y el formset antes de guardar.
        - Muestra mensajes de éxito o error según el resultado.
        - En solicitudes GET, muestra los datos existentes.
    """
    producto = get_object_or_404(ProductoTerminado, pk=pk)

    # =========================================================
    # ORDEN FIJO DE PRESENTACIONES
    # =========================================================
    orden_presentaciones = [
        "Minis", "Chico", "Mediano", "Grande", "250g", "500g",
        "1kg", "Kiosko", "Grande 150g", "Grande 140g", "Pieza"
    ]
    orden_case = Case(
        *[When(presentacion__nombre__iexact=nombre, then=Value(i)) for i, nombre in enumerate(orden_presentaciones)],
        default=Value(9999), output_field=IntegerField()
    )
    variaciones_ordenadas = ProductoVariacion.objects.filter(producto=producto).order_by(
        orden_case, 'presentacion__nombre', 'id'
    )

    # =========================================================
    # FORMSET DE VARIACIONES
    # =========================================================
    VariacionFormSet = inlineformset_factory(
        ProductoTerminado, ProductoVariacion, form=ProductoVariacionForm,
        formset=ProductoVariacionBaseFormSet, extra=0, can_delete=True
    )

    if request.method == 'POST':
        form = ProductoTerminadoForm(request.POST, request.FILES, instance=producto)
        formset = VariacionFormSet(request.POST, instance=producto, queryset=variaciones_ordenadas)

        if form.is_valid() and formset.is_valid():
            form.save()
            formset.save()
            messages.success(request, "Producto y variaciones actualizados correctamente.")
            return redirect('listar_productosPT')
        else:
            messages.error(request, "No se pudo guardar. Por favor, revisa los errores.")
    else:
        form = ProductoTerminadoForm(instance=producto)
        formset = VariacionFormSet(instance=producto, queryset=variaciones_ordenadas)

    return render(request, 'ProductoTerminado/productos/editar_producto.html', {
        'form': form,
        'formset': formset
    })

@login_required
@requiere_roles("Producto Terminado")
def eliminar_producto(request, pk):
    """
    Desactiva lógicamente un producto terminado.

    Recupera el producto mediante su identificador y establece su
    estado como inactivo, conservando el registro y sus relaciones
    en la base de datos.

    Args:
        request (HttpRequest): Solicitud HTTP del usuario autenticado.
        pk (int): Identificador del producto que se desactivará.

    Returns:
        HttpResponseRedirect: Redirige al listado de productos terminados
            después de actualizar su estado y mostrar un mensaje
            de confirmación.
    """
    producto = get_object_or_404(ProductoTerminado, pk=pk)
    producto.estado = False
    producto.save()
    messages.success(request, "Producto desactivado correctamente.")
    return redirect('listar_productosPT')


@login_required
@requiere_roles("Producto Terminado")
def registrar_entrada(request):
    """
    Registra entradas de inventario de productos terminados.

    Obtiene los productos activos y sus variaciones, excluyendo los
    productos especiales identificados mediante los prefijos ML, Y,
    YML, YV, JP y N. Organiza las variaciones en una matriz de
    productos y presentaciones para facilitar la captura de cantidades.

    Permite visualizar los productos en orden alfabético o mediante
    un orden personalizado definido para el inventario.

    Al recibir una solicitud POST, valida el formulario y procesa
    las cantidades ingresadas para cada variación. Si existen
    cantidades mayores a cero, crea un registro de entrada con
    sus respectivos detalles y aumenta las existencias de cada
    variación involucrada.

    El registro de la entrada y la actualización del inventario
    se ejecutan dentro de una transacción atómica.

    Args:
        request (HttpRequest): Solicitud HTTP que contiene los datos
            de la entrada, las cantidades por variación y el
            parámetro opcional de ordenamiento.

    Returns:
        HttpResponse: Renderiza el formulario de registro de entradas
            junto con la matriz de productos y presentaciones.
        HttpResponseRedirect: Redirige al formulario de entradas
            cuando el registro se completa correctamente.

    Ejemplo de datos POST:
        nota: "Entrada de producción del día"
        cantidad_15: "50"
        cantidad_16: "25"
        cantidad_17: "10"

    Ejemplo de parámetro GET:
        ?orden=personalizado

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Solo se registran variaciones con cantidades mayores a cero.
        - Cada entrada conserva el usuario, fecha y nota.
        - Los productos especiales se gestionan por separado.
        - Si no existen cantidades válidas, no se registra la entrada.
        - Los movimientos exitosos se registran en los logs después
          de confirmar la transacción.
    """
    # =========================================================
    # PRESENTACIONES NORMALES
    # =========================================================
    presentaciones = PresentacionProductoTerminado.objects.filter(
        estado=True,
        nombre__in=[
            "Minis", "Chico", "Mediano", "Grande", "125g", "250g",
            "500g", "1kg", "Grande 150g", "Grande 140g", "Pieza", "Kiosko"
        ]
    )

    # =========================================================
    # PRODUCTOS NORMALES
    # Excluimos los que comienzan con los prefijos especiales
    # =========================================================
    productos = ProductoTerminado.objects.filter(estado=True).exclude(
        Q(nombre__startswith="ML ") | Q(nombre__startswith="Y ") |
        Q(nombre__startswith="YML ") | Q(nombre__startswith="YV ") |
        Q(nombre__startswith="JP ") | Q(nombre__startswith="N ")
    ).prefetch_related('variaciones', 'variaciones__presentacion')

    # =========================================================
    # ORDEN PERSONALIZADO DE PRODUCTOS
    # =========================================================
    orden_productos = [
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
    usar_orden_personalizado = request.GET.get('orden') == 'personalizado'

    if request.method == 'POST':
        form = EntradaForm(request.POST)
        usuario_id = request.user.pk
        nombre_usuario = request.user.get_username()

        if form.is_valid():
            nota = form.cleaned_data.get('nota', '')
            detalles_validos = []

            for key, value in request.POST.items():
                if key.startswith('cantidad_'):
                    try:
                        variacion_id = int(key.split('_')[1])
                        cantidad = Decimal(value)
                        if cantidad > 0:
                            variacion = ProductoVariacion.objects.get(id=variacion_id)
                            detalles_validos.append((variacion, cantidad))
                    except (ValueError, TypeError, ProductoVariacion.DoesNotExist):
                        logger_pt.warning(
                            "Acción=ENTRADA_CANTIDAD_OMITIDA | Usuario=%s | ID=%s | Campo=%r | Motivo=DATO_INVALIDO_O_VARIACION_INEXISTENTE",
                            nombre_usuario, usuario_id, key
                        )
                        continue

            if detalles_validos:
                try:
                    with transaction.atomic():
                        entrada = EntradaPTerminado.objects.create(
                            fecha_entrada=timezone.now(), usuario=request.user, nota=nota
                        )
                        detalles_log = []

                        for variacion, cantidad in detalles_validos:
                            stock_anterior = variacion.stock

                            DetalleEntradaPTerminado.objects.create(
                                entrada_p_terminado=entrada, producto_variacion=variacion, cantidad=cantidad
                            )
                            variacion.stock += cantidad
                            variacion.save()

                            detalles_log.append((
                                variacion.pk, cantidad, stock_anterior, variacion.stock
                            ))

                        entrada_id = entrada.pk
                        total_variaciones = len(detalles_log)
                        total_cantidad = sum(detalle[1] for detalle in detalles_log)

                        # Registrar únicamente después de confirmar la transacción.
                        def registrar_logs_entrada():
                            logger_pt.info(
                                "Acción=REGISTRAR_ENTRADA | Usuario=%s | ID=%s | Entrada_ID=%s | Variaciones=%s | Cantidad_total=%s",
                                nombre_usuario, usuario_id, entrada_id, total_variaciones, total_cantidad
                            )

                            for variacion_id, cantidad, stock_anterior, stock_nuevo in detalles_log:
                                logger_pt.info(
                                    "Acción=DETALLE_ENTRADA | Usuario=%s | ID=%s | Entrada_ID=%s | Variacion_ID=%s | Cantidad=%s | Stock_anterior=%s | Stock_nuevo=%s",
                                    nombre_usuario, usuario_id, entrada_id, variacion_id, cantidad, stock_anterior, stock_nuevo
                                )

                        transaction.on_commit(registrar_logs_entrada, robust=True)

                    messages.success(request, 'Entrada registrada correctamente.')
                    return redirect('registrar_entradaPT')

                except Exception as e:
                    logger_pt.exception(
                        "Acción=REGISTRAR_ENTRADA_ERROR | Usuario=%s | ID=%s | Variaciones=%s",
                        nombre_usuario, usuario_id, len(detalles_validos)
                    )
                    messages.error(request, f'Error al registrar la entrada: {str(e)}')
            else:
                logger_pt.warning(
                    "Acción=REGISTRAR_ENTRADA_RECHAZADA | Usuario=%s | ID=%s | Motivo=SIN_CANTIDADES_VALIDAS",
                    nombre_usuario, usuario_id
                )
                messages.error(request, 'Debe ingresar al menos una cantidad mayor a 0.')
        else:
            logger_pt.warning(
                "Acción=REGISTRAR_ENTRADA_RECHAZADA | Usuario=%s | ID=%s | Motivo=FORMULARIO_INVALIDO | Campos_invalidos=%s",
                nombre_usuario, usuario_id, list(form.errors.keys())
            )
    else:
        form = EntradaForm()

    # =========================================================
    # MATRIZ DE PRODUCTOS Y PRESENTACIONES
    # =========================================================
    productos_matriz = []
    for prod in productos:
        vars_dict = {var.presentacion.id: var for var in prod.variaciones.all()}
        if not vars_dict:
            continue

        celdas = []
        for pres in presentaciones:
            variacion = vars_dict.get(pres.id)
            if variacion:
                celdas.append({
                    'existe': True, 'variacion_id': variacion.id,
                    'stock': variacion.stock, 'stock_min': variacion.stock_min,
                    'nombre_presentacion': str(pres)
                })
            else:
                celdas.append({'existe': False})

        productos_matriz.append({'producto': prod, 'celdas': celdas})

    # =========================================================
    # ORDENAR PRODUCTOS
    # =========================================================
    if usar_orden_personalizado:
        orden_dict = {nombre: i for i, nombre in enumerate(orden_productos)}
        productos_matriz.sort(
            key=lambda item: (
                orden_dict.get(item['producto'].nombre.strip().upper(), 9999),
                item['producto'].nombre
            )
        )
    else:
        productos_matriz.sort(key=lambda item: item['producto'].nombre)

    return render(request, 'ProductoTerminado/entradas/registrar_entrada.html', {
        'form': form,
        'presentaciones': presentaciones,
        'productos_matriz': productos_matriz,
        'usar_orden_personalizado': usar_orden_personalizado
    })


@login_required
@requiere_roles("Producto Terminado")
def registrar_entrada_especial(request):
    """
    Registra entradas de inventario para productos terminados especiales.

    Permite seleccionar un catálogo especial mediante su prefijo (ML, Y,
    YML, YV, JP o N), mostrando únicamente los productos activos y las
    presentaciones correspondientes a dicho catálogo.

    Organiza las variaciones en una matriz de productos y presentaciones
    para facilitar la captura de cantidades.

    Al recibir una solicitud POST, valida las cantidades ingresadas y
    registra una entrada de producto terminado con sus respectivos
    detalles, incrementando las existencias de cada variación.

    Las operaciones de registro y actualización del inventario se
    ejecutan dentro de una transacción atómica.

    Args:
        request (HttpRequest): Solicitud HTTP con las cantidades,
            observaciones y el catálogo especial seleccionado.

    Returns:
        HttpResponse: Renderiza el formulario con los productos y
            presentaciones del catálogo seleccionado.

        HttpResponseRedirect: Redirige al formulario de entradas
            especiales cuando el registro se completa correctamente.

    Ejemplo de parámetro GET:
        ?especial=ML

    Ejemplo de datos POST:
        nota: "Entrada de productos Mega Lupita"
        cantidad_15: "50"
        cantidad_16: "25"

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - El catálogo ML se utiliza por defecto.
        - Solo se registran cantidades mayores a cero.
        - Las existencias se actualizan únicamente si la entrada
          se registra correctamente.
    """
    especiales = {
        "ML": {"nombre": "Mega Lupita", "presentaciones": [
            "250g", "230g", "60g", "50g", "150g", "40g"
        ]},
        "Y": {"nombre": "Yeos", "presentaciones": [
            "200g", "180g", "150g", "120g", "60g", "220g", "250g", "100g", "700g", "650g"
        ]},
        "YML": {"nombre": "Super la merced", "presentaciones": [
            "20g", "70g", "80g", "60g", "65g", "100g", "50g",
            "45g", "40g", "200g", "150g", "180g", "220g", "500g"
        ]},
        "YV": {"nombre": "Yeos Victoria", "presentaciones": [
            "200g", "180g", "150g", "220g", "60g", "100g", "250g", "700g", "650g"
        ]},
        "JP": {"nombre": "Juaquin Perez", "presentaciones": [
            "750g", "250g", "150g"
        ]},
        "N": {"nombre": "Norma", "presentaciones": ["620g", "600g"]}
    }

    # Catálogo especial seleccionado
    especial_seleccionado = request.GET.get('especial', 'ML')
    if especial_seleccionado not in especiales:
        especial_seleccionado = 'ML'

    especial = especiales[especial_seleccionado]
    nombres_presentaciones = especial['presentaciones']

    # Presentaciones y productos del catálogo
    presentaciones = PresentacionProductoTerminado.objects.filter(
        estado=True, nombre__in=nombres_presentaciones
    )

    productos = ProductoTerminado.objects.filter(
        estado=True, nombre__startswith=f"{especial_seleccionado} "
    ).order_by('id').prefetch_related('variaciones', 'variaciones__presentacion')

    # Registrar entrada
    if request.method == 'POST':
        form = EntradaForm(request.POST)

        if form.is_valid():
            nota = form.cleaned_data.get('nota', '')
            detalles_validos = []

            for key, value in request.POST.items():
                if not key.startswith('cantidad_'):
                    continue
                try:
                    variacion_id = int(key.split('_')[1])
                    cantidad = Decimal(value)

                    if cantidad > 0:
                        variacion = ProductoVariacion.objects.get(
                            id=variacion_id,
                            producto__nombre__startswith=f"{especial_seleccionado} ",
                            presentacion__nombre__in=nombres_presentaciones
                        )
                        detalles_validos.append((variacion, cantidad))
                except (ValueError, TypeError, InvalidOperation, ProductoVariacion.DoesNotExist):
                    continue

            if detalles_validos:
                try:
                    with transaction.atomic():
                        entrada = EntradaPTerminado.objects.create(
                            fecha_entrada=timezone.now(), usuario=request.user, nota=nota
                        )
                        for variacion, cantidad in detalles_validos:
                            DetalleEntradaPTerminado.objects.create(
                                entrada_p_terminado=entrada,
                                producto_variacion=variacion,
                                cantidad=cantidad
                            )
                            variacion.stock += cantidad
                            variacion.save()

                    messages.success(request, 'Entrada registrada correctamente.')
                    return redirect('registrar_entrada_especialPT')
                except Exception as e:
                    messages.error(request, f'Error al registrar la entrada: {str(e)}')
            else:
                messages.error(request, 'Debe ingresar al menos una cantidad mayor a 0.')
    else:
        form = EntradaForm()

    # Matriz de productos y presentaciones
    productos_matriz = []
    for prod in productos:
        vars_dict = {
            var.presentacion.id: var for var in prod.variaciones.all()
            if var.presentacion.nombre in nombres_presentaciones
        }
        if not vars_dict:
            continue
        celdas = []
        for pres in presentaciones:
            variacion = vars_dict.get(pres.id)
            if variacion:
                celdas.append({
                    'existe': True,
                    'variacion_id': variacion.id,
                    'stock': variacion.stock,
                    'stock_min': variacion.stock_min,
                    'nombre_presentacion': str(pres)
                })
            else:
                celdas.append({'existe': False})

        productos_matriz.append({'producto': prod, 'celdas': celdas})

    return render(request, 'ProductoTerminado/entradas/registrar_entrada_especial.html', {
        'form': form,
        'especiales': especiales,
        'especial_seleccionado': especial_seleccionado,
        'especial': especial,
        'presentaciones': presentaciones,
        'productos_matriz': productos_matriz
    })



@login_required
@requiere_roles("Producto Terminado")
def registrar_salida(request):
    """
    Registra salidas de inventario de productos terminados.

    Obtiene los productos activos y sus variaciones, excluyendo los
    productos especiales identificados por los prefijos ML, Y, YML,
    YV, JP y N. Organiza los productos y presentaciones en una matriz
    que permite capturar las cantidades de salida.

    Al recibir una solicitud POST, valida el formulario, el destino,
    el modo de aplicación y las cantidades solicitadas, verificando
    que exista suficiente inventario disponible.

    Si el destino es una ruta, permite aplicar inmediatamente la salida
    a la minibodega o dejarla pendiente de confirmación.

    En todos los casos, registra la salida, sus detalles y descuenta
    las cantidades del inventario de producto terminado.

    Las operaciones se realizan dentro de una transacción atómica,
    utilizando select_for_update para evitar modificaciones simultáneas
    del stock durante el registro.

    Args:
        request (HttpRequest): Solicitud HTTP con el destino, ruta,
            modo de aplicación, observaciones y cantidades de productos.

    Returns:
        HttpResponse: Renderiza el formulario de salidas con la matriz
            de productos, presentaciones y existencias disponibles.

        HttpResponseRedirect: Redirige al formulario de salidas
            cuando el registro se completa correctamente.

    Ejemplo de datos POST:
        destino: "opcion1"
        ruta: "3"
        modo_aplicacion: "pendiente"
        nota: "Reabastecimiento de la ruta Centro"
        cantidad_15: "50"
        cantidad_16: "25"

    Ejemplo de parámetro GET:
        ?orden=personalizado

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - La ruta es obligatoria cuando el destino es 'opcion1'.
        - El modo de aplicación es obligatorio para salidas a rutas.
        - No permite registrar salidas superiores al stock disponible.
        - Solo procesa cantidades mayores a cero.
        - Las salidas inmediatas actualizan la minibodega.
        - Las salidas pendientes no modifican la minibodega.
        - Todas las salidas descuentan el stock de Producto Terminado.
        - No modifica el estado de apertura o cierre de la minibodega existente.
        - Los detalles conservan el precio unitario de cada variación.
        - Los logs de éxito se generan después de confirmar la transacción.
    """
    # =========================================================
    # PRODUCTOS NORMALES
    # =========================================================
    productos = ProductoTerminado.objects.filter(estado=True).exclude(
        Q(nombre__startswith="ML ") | Q(nombre__startswith="Y ") |
        Q(nombre__startswith="YML ") | Q(nombre__startswith="YV ") |
        Q(nombre__startswith="JP ") | Q(nombre__startswith="N ")
    ).order_by('id').prefetch_related('variaciones', 'variaciones__presentacion')

    # =========================================================
    # PRESENTACIONES NORMALES
    # =========================================================
    presentaciones_qs = PresentacionProductoTerminado.objects.filter(
        estado=True,
        nombre__in=[
            "Minis", "Chico", "Mediano", "Grande", "125g", "250g",
            "500g", "1kg", "Grande 150g", "Grande 140g", "Pieza", "Kiosko"
        ]
    )

    orden_deseado = [
        "Chico", "Mediano", "Grande", "250g", "500g", "1kg",
        "Grande 150g", "Grande 140g", "Minis", "Kiosko"
    ]

    presentaciones = list(presentaciones_qs)
    presentaciones.sort(key=lambda p: orden_deseado.index(str(p)) if str(p) in orden_deseado else 99)

    # =========================================================
    # ORDEN DE PRODUCTOS
    # =========================================================
    orden_productos = [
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
    usar_orden_personalizado = request.GET.get('orden') == 'personalizado'

    if request.method == 'POST':
        form = SalidaForm(request.POST, requerir_modo_aplicacion=True)
        usuario_id = request.user.pk
        nombre_usuario = request.user.get_username()

        if form.is_valid():
            ruta = form.cleaned_data.get('ruta')
            destino = form.cleaned_data.get('destino')
            nota = form.cleaned_data.get('nota', '')
            modo_aplicacion = form.cleaned_data.get('modo_aplicacion')
            ruta_id = ruta.pk if ruta and destino == 'opcion1' else None

            # 1. Validar que la ruta sea obligatoria cuando corresponda
            if destino == 'opcion1' and not ruta:
                logger_pt.warning("Acción=REGISTRAR_SALIDA_RECHAZADA | Usuario=%s | ID=%s | Motivo=RUTA_NO_SELECCIONADA",
                                  nombre_usuario, usuario_id)
                messages.error(request, 'Debes seleccionar una Ruta específica cuando el destino es "Ruta".')
            else:
                try:
                    with transaction.atomic():
                        detalles_validos = []
                        errores_stock = []

                        # 2. Recopilar cantidades y validar stock
                        for key, value in request.POST.items():
                            if key.startswith('cantidad_'):
                                try:
                                    variacion_id = int(key.split('_')[1])
                                    cantidad = Decimal(value)

                                    if cantidad > 0:
                                        variacion = ProductoVariacion.objects.select_for_update().get(id=variacion_id)

                                        if cantidad > variacion.stock:
                                            errores_stock.append(
                                                f"{variacion.producto.nombre} ({variacion.presentacion}): Solicitado {cantidad}, Disponible {variacion.stock}"
                                            )
                                            logger_pt.warning(
                                                "Acción=SALIDA_STOCK_INSUFICIENTE | Usuario=%s | ID=%s | Ruta_ID=%s | Variacion_ID=%s | Solicitado=%s | Disponible=%s",
                                                nombre_usuario, usuario_id, ruta_id, variacion_id, cantidad, variacion.stock
                                            )
                                        else:
                                            detalles_validos.append((variacion, cantidad))

                                except (ValueError, TypeError, ProductoVariacion.DoesNotExist):
                                    logger_pt.warning(
                                        "Acción=SALIDA_CANTIDAD_OMITIDA | Usuario=%s | ID=%s | Campo=%r | Motivo=DATO_INVALIDO_O_VARIACION_INEXISTENTE",
                                        nombre_usuario, usuario_id, key
                                    )
                                    continue

                        # Procesar errores o continuar
                        if errores_stock:
                            logger_pt.warning(
                                "Acción=REGISTRAR_SALIDA_RECHAZADA | Usuario=%s | ID=%s | Destino=%s | Ruta_ID=%s | Motivo=STOCK_INSUFICIENTE | Variaciones_afectadas=%s",
                                nombre_usuario, usuario_id, destino, ruta_id, len(errores_stock)
                            )
                            for error in errores_stock:
                                messages.error(request, f'Stock insuficiente - {error}')

                        elif not detalles_validos:
                            logger_pt.warning(
                                "Acción=REGISTRAR_SALIDA_RECHAZADA | Usuario=%s | ID=%s | Destino=%s | Ruta_ID=%s | Motivo=SIN_CANTIDADES_VALIDAS",
                                nombre_usuario, usuario_id, destino, ruta_id
                            )
                            messages.error(request, 'Debe ingresar al menos una cantidad mayor a 0.')

                        else:
                            # 3. Determinar el estado de aplicación
                            fecha_actual = timezone.now()
                            estado_aplicacion = "no_aplica"
                            fecha_aplicacion = None
                            usuario_aplicacion = None

                            if destino == 'opcion1':
                                if modo_aplicacion == 'inmediata':
                                    estado_aplicacion = "aplicada"
                                    fecha_aplicacion = fecha_actual
                                    usuario_aplicacion = request.user
                                else:
                                    estado_aplicacion = "pendiente"

                            # 4. Crear el registro principal de la salida
                            salida = SalidaPTerminado.objects.create(
                                fecha_salida=fecha_actual, usuario=request.user,
                                ruta=ruta if destino == 'opcion1' else None,
                                destino=destino, nota=nota,
                                estado_aplicacion=estado_aplicacion,
                                fecha_aplicacion=fecha_aplicacion,
                                usuario_aplicacion=usuario_aplicacion
                            )

                            # 5. Obtener o crear la minibodega únicamente
                            # cuando la salida se aplica inmediatamente
                            minibodega = None
                            minibodega_creada = False

                            if destino == 'opcion1' and ruta and estado_aplicacion == "aplicada":
                                hoy = timezone.localdate(fecha_actual)

                                minibodega, created = MiniBodega.objects.select_for_update().get_or_create(
                                    ruta=ruta,
                                    defaults={
                                        'fecha': hoy, 'usuario': ruta.usuario,
                                        'vehiculo': ruta.vehiculo, 'estado': True
                                    }
                                )
                                minibodega_creada = created

                                if not created:
                                    if minibodega.usuario != ruta.usuario or minibodega.vehiculo != ruta.vehiculo:
                                        minibodega.usuario = ruta.usuario
                                        minibodega.vehiculo = ruta.vehiculo
                                        minibodega.save()

                            detalles_log_pt = []
                            detalles_log_mb = []

                            # 6. Registrar los detalles y descontar el stock
                            # de Producto Terminado en todos los casos
                            for variacion, cantidad in detalles_validos:
                                stock_anterior = variacion.stock

                                DetalleSalidaPTerminado.objects.create(
                                    salida_p_terminado=salida, producto_variacion=variacion,
                                    cantidad=cantidad, precio_unitario=variacion.precio
                                )

                                variacion.stock -= cantidad
                                variacion.save()

                                detalles_log_pt.append((
                                    variacion.pk, cantidad, stock_anterior, variacion.stock
                                ))

                                # 7. Actualizar la minibodega únicamente
                                # si la salida se aplica inmediatamente
                                if minibodega:
                                    mb_detalle, created_mb = MiniBodegaDetalle.objects.select_for_update().get_or_create(
                                        mini_bodega=minibodega, producto_variacion=variacion,
                                        defaults={
                                            'cantidad_inicial': Decimal('0.00'),
                                            'cantidad_actual': Decimal('0.00')
                                        }
                                    )

                                    mb_actual_anterior = mb_detalle.cantidad_actual
                                    mb_inicial_anterior = mb_detalle.cantidad_inicial

                                    mb_detalle.cantidad_actual += cantidad
                                    mb_detalle.cantidad_inicial = mb_detalle.cantidad_actual
                                    mb_detalle.save()

                                    detalles_log_mb.append((
                                        variacion.pk, cantidad,
                                        mb_actual_anterior, mb_detalle.cantidad_actual,
                                        mb_inicial_anterior, mb_detalle.cantidad_inicial
                                    ))

                            # =========================================================
                            # LOGS DE LA SALIDA
                            # =========================================================
                            salida_id = salida.pk
                            minibodega_id = minibodega.pk if minibodega else None
                            total_variaciones = len(detalles_log_pt)
                            total_cantidad = sum(detalle[1] for detalle in detalles_log_pt)

                            def registrar_logs_salida():
                                logger_pt.info(
                                    "Acción=REGISTRAR_SALIDA | Usuario=%s | ID=%s | Salida_ID=%s | Destino=%s | Ruta_ID=%s | Estado_aplicacion=%s | Variaciones=%s | Cantidad_total=%s | MiniBodega_ID=%s",
                                    nombre_usuario, usuario_id, salida_id, destino, ruta_id,
                                    estado_aplicacion, total_variaciones, total_cantidad, minibodega_id
                                )

                                for variacion_id, cantidad, stock_anterior, stock_nuevo in detalles_log_pt:
                                    logger_pt.info(
                                        "Acción=DETALLE_SALIDA | Usuario=%s | ID=%s | Salida_ID=%s | Variacion_ID=%s | Cantidad=%s | Stock_anterior=%s | Stock_nuevo=%s",
                                        nombre_usuario, usuario_id, salida_id, variacion_id, cantidad, stock_anterior, stock_nuevo
                                    )

                                if minibodega_creada:
                                    logger_pt.info(
                                        "Acción=MINIBODEGA_CREADA_POR_SALIDA | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s",
                                        nombre_usuario, usuario_id, salida_id, ruta_id, minibodega_id
                                    )

                                for variacion_id, cantidad, actual_anterior, actual_nueva, inicial_anterior, inicial_nueva in detalles_log_mb:
                                    logger_pt.info(
                                        "Acción=DETALLE_SALIDA_MINIBODEGA | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s | Variacion_ID=%s | Cantidad=%s | Actual_anterior=%s | Actual_nueva=%s | Inicial_anterior=%s | Inicial_nueva=%s",
                                        nombre_usuario, usuario_id, salida_id, ruta_id, minibodega_id,
                                        variacion_id, cantidad, actual_anterior, actual_nueva, inicial_anterior, inicial_nueva
                                    )

                            # Registrar únicamente después de confirmar la transacción.
                            transaction.on_commit(registrar_logs_salida, robust=True)

                            # 8. Mostrar mensaje según el estado de aplicación
                            if estado_aplicacion == "pendiente":
                                messages.success(
                                    request,
                                    'Salida registrada correctamente. El stock de Producto Terminado fue actualizado y la aplicación a la minibodega quedó pendiente.'
                                )
                            else:
                                messages.success(request, 'Salida registrada y stock actualizado correctamente.')

                            return redirect('registrar_salidaPT')

                except Exception as e:
                    logger_pt.exception(
                        "Acción=REGISTRAR_SALIDA_ERROR | Usuario=%s | ID=%s | Destino=%s | Ruta_ID=%s | Modo_aplicacion=%s",
                        nombre_usuario, usuario_id, destino, ruta_id, modo_aplicacion
                    )
                    messages.error(request, f'Error crítico al registrar la salida: {str(e)}')

        else:
            logger_pt.warning(
                "Acción=REGISTRAR_SALIDA_RECHAZADA | Usuario=%s | ID=%s | Motivo=FORMULARIO_INVALIDO | Campos_invalidos=%s",
                nombre_usuario, usuario_id, list(form.errors.keys())
            )
            messages.error(request, 'Por favor, corrige los errores en el formulario.')

    else:
        form = SalidaForm(requerir_modo_aplicacion=True)

    # =========================================================
    # CONSTRUIR MATRIZ DE PRODUCTOS
    # =========================================================
    productos_matriz = []

    for prod in productos:
        vars_dict = {var.presentacion.id: var for var in prod.variaciones.all()}

        if not vars_dict:
            continue

        celdas = []

        for pres in presentaciones:
            variacion = vars_dict.get(pres.id)

            if variacion:
                celdas.append({
                    'existe': True, 'variacion_id': variacion.id,
                    'stock': variacion.stock, 'stock_min': variacion.stock_min,
                    'nombre_presentacion': str(pres)
                })
            else:
                celdas.append({'existe': False})

        productos_matriz.append({'producto': prod, 'celdas': celdas})

    # =========================================================
    # ORDENAR PRODUCTOS
    # =========================================================
    if usar_orden_personalizado:
        orden_dict = {nombre: i for i, nombre in enumerate(orden_productos)}

        productos_matriz.sort(
            key=lambda item: (
                orden_dict.get(item['producto'].nombre.strip().upper(), 9999),
                item['producto'].nombre
            )
        )
    else:
        productos_matriz.sort(key=lambda item: item['producto'].nombre)

    # =========================================================
    # REVISIÓN OBLIGATORIA DE LA SALIDA
    # =========================================================
    requiere_revision_obligatoria = (
        not request.user.is_superuser
        and getattr(request.user.rol, 'nombre', '') == "Producto Terminado"
    )

    return render(request, 'ProductoTerminado/salidas/registrar_salida.html', {
        'form': form,
        'presentaciones': presentaciones,
        'productos_matriz': productos_matriz,
        'usar_orden_personalizado': usar_orden_personalizado,
        'requiere_revision_obligatoria': requiere_revision_obligatoria
    })

##Hacer asicnrono el stock en las salidas
@login_required
@requiere_roles("Producto Terminado")
def obtener_stock_productos_pt(request):
    """
    Obtiene las existencias actuales y mínimas de los productos terminados activos.

    Consulta las variaciones de productos cuyas relaciones de producto
    y presentación se encuentran activas. Organiza los resultados en
    un diccionario utilizando el identificador de cada variación
    como clave para facilitar su consulta desde el frontend.

    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            las existencias de los productos terminados.

    Returns:
        JsonResponse: Devuelve un objeto JSON con la clave 'stocks',
            que contiene las existencias actuales y mínimas de
            cada variación, identificadas mediante su ID.

    Ejemplo de respuesta JSON:
        {
            "stocks": {
                "15": {"stock": 120.0, "stock_min": 20.0},
                "16": {"stock": 50.0, "stock_min": 10.0}
            }
        }
    """
    variaciones = ProductoVariacion.objects.filter(
        producto__estado=True,
        presentacion__estado=True
    ).values("id", "stock", "stock_min")

    return JsonResponse({
        "stocks": {
            str(v["id"]): {
                "stock": float(v["stock"]),
                "stock_min": float(v["stock_min"])
            }
            for v in variaciones
        }
    })


@login_required
@requiere_roles("Producto Terminado")
def registrar_salida_especial(request):
    """
    Registra salidas de inventario para productos terminados especiales.

    Permite seleccionar un catálogo especial (ML, Y, YML, YV, JP o N)
    y consultar sus productos activos y presentaciones disponibles.

    Valida las cantidades solicitadas, las existencias disponibles
    y la ruta cuando el destino requiere una minibodega.

    Registra la salida y sus detalles, descuenta el inventario principal
    y, cuando corresponde, incrementa las existencias de la minibodega.
    Las operaciones se ejecutan dentro de una transacción atómica.

    Args:
        request (HttpRequest): Solicitud HTTP con el catálogo especial,
            destino, ruta, nota y cantidades de los productos.

    Returns:
        HttpResponse: Renderiza el formulario y la matriz de productos.
        HttpResponseRedirect: Redirige al mismo catálogo especial cuando
            la salida se registra correctamente.

    Ejemplo GET:
        ?especial=ML

    Ejemplo POST:
        especial: "ML"
        destino: "opcion1"
        ruta: "3"
        nota: "Salida para reparto"
        cantidad_15: "50"
        cantidad_16: "25"

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - El catálogo ML se utiliza por defecto.
        - No permite salidas superiores al stock disponible.
        - Utiliza select_for_update para bloquear las variaciones.
    """
    # =========================================================
    # CONFIGURACIÓN DE PRODUCTOS ESPECIALES
    # =========================================================
    especiales = {
        "ML": {"nombre": "Mega Lupita", "presentaciones": [
            "250g", "230g", "60g", "50g", "150g", "40g"
        ]},
        "Y": {"nombre": "Yeos", "presentaciones": [
            "200g", "180g", "150g", "120g", "60g", "220g", "250g", "100g", "700g", "650g"
        ]},
        "YML": {"nombre": "Super la merced", "presentaciones": [
            "20g", "70g", "80g", "60g", "65g", "100g", "50g",
            "45g", "40g", "200g", "150g", "180g", "220g", "500g"
        ]},
        "YV": {"nombre": "Yeos Victoria", "presentaciones": [
            "200g", "180g", "150g", "220g", "60g", "100g", "250g", "700g", "650g"
        ]},
        "JP": {"nombre": "Juaquin Perez", "presentaciones": ["750g", "250g", "150g"]},
        "N": {"nombre": "Norma", "presentaciones": ["620g", "600g"]}
    }

    # =========================================================
    # OBTENER EL ESPECIAL SELECCIONADO
    # =========================================================
    # GET -> cuando cambias el dropdown
    # POST -> cuando mandas el formulario de salida
    especial_seleccionado = request.GET.get("especial") or request.POST.get("especial") or "ML"

    # Protección por si llega algo inválido
    if especial_seleccionado not in especiales:
        especial_seleccionado = "ML"

    especial = especiales[especial_seleccionado]
    nombres_presentaciones = especial["presentaciones"]

    # =========================================================
    # PRODUCTOS DEL ESPECIAL SELECCIONADO
    # =========================================================
    # Ejemplos:
    # ML -> "ML Enchilado"
    # Y  -> "Y Enchilado"
    # JP -> "JP Enchilado"
    productos = ProductoTerminado.objects.filter(
        estado=True, nombre__startswith=f"{especial_seleccionado} "
    ).order_by("id").prefetch_related("variaciones", "variaciones__presentacion")

    # =========================================================
    # PRESENTACIONES DEL ESPECIAL
    # =========================================================
    presentaciones_qs = PresentacionProductoTerminado.objects.filter(
        estado=True, nombre__in=nombres_presentaciones
    )

    # Mantener exactamente el orden definido en el diccionario
    presentaciones = list(presentaciones_qs)
    presentaciones.sort(
        key=lambda p: nombres_presentaciones.index(p.nombre)
        if p.nombre in nombres_presentaciones else 99
    )

    # =========================================================
    # POST - REGISTRAR SALIDA
    # =========================================================
    if request.method == "POST":
        form = SalidaForm(request.POST)

        if form.is_valid():
            ruta = form.cleaned_data.get("ruta")
            destino = form.cleaned_data.get("destino")
            nota = form.cleaned_data.get("nota", "")

            # =================================================
            # VALIDAR RUTA
            # =================================================
            if destino == "opcion1" and not ruta:
                messages.error(request, 'Debes seleccionar una Ruta específica cuando el destino es "Ruta".')
            else:
                try:
                    with transaction.atomic():
                        detalles_validos = []
                        errores_stock = []

                        # =================================================
                        # RECORRER LAS CANTIDADES
                        # =================================================
                        for key, value in request.POST.items():
                            if not key.startswith("cantidad_"):
                                continue

                            try:
                                variacion_id = int(key.split("_")[1])
                                cantidad = Decimal(value)

                                if cantidad <= 0:
                                    continue

                                # =================================
                                # IMPORTANTE:
                                # Además del ID validamos que:
                                # 1. Sea del especial seleccionado.
                                # 2. Sea de una presentación permitida.
                                # Así no pueden mandar manualmente
                                # un ID de otro producto.
                                # =================================
                                variacion = ProductoVariacion.objects.select_for_update().get(
                                    id=variacion_id,
                                    producto__estado=True,
                                    producto__nombre__startswith=f"{especial_seleccionado} ",
                                    presentacion__estado=True,
                                    presentacion__nombre__in=nombres_presentaciones
                                )

                                # =================================
                                # VALIDAR STOCK
                                # =================================
                                if cantidad > variacion.stock:
                                    errores_stock.append(
                                        f"{variacion.producto.nombre} ({variacion.presentacion}): "
                                        f"Solicitado {cantidad}, Disponible {variacion.stock}"
                                    )
                                else:
                                    detalles_validos.append((variacion, cantidad))

                            except (ValueError, TypeError, InvalidOperation, ProductoVariacion.DoesNotExist):
                                continue

                        # =================================================
                        # ERRORES DE STOCK
                        # =================================================
                        if errores_stock:
                            for error in errores_stock:
                                messages.error(request, f"Stock insuficiente - {error}")
                        elif not detalles_validos:
                            messages.error(request, "Debe ingresar al menos una cantidad mayor a 0.")
                        else:
                            # =================================================
                            # CREAR SALIDA
                            # =================================================
                            salida = SalidaPTerminado.objects.create(
                                fecha_salida=timezone.now(),
                                usuario=request.user,
                                ruta=ruta if destino == "opcion1" else None,
                                destino=destino,
                                nota=nota
                            )

                            # =================================================
                            # MINIBODEGA
                            # =================================================
                            minibodega = None

                            if destino == "opcion1" and ruta:
                                hoy = timezone.localdate()
                                minibodega, created = MiniBodega.objects.get_or_create(
                                    ruta=ruta,
                                    defaults={
                                        "fecha": hoy,
                                        "usuario": ruta.usuario,
                                        "vehiculo": ruta.vehiculo,
                                        "estado": True
                                    }
                                )

                                # Si ya existe, actualizar usuario/vehículo
                                # en caso de que hayan cambiado en la Ruta.
                                if not created and (
                                    minibodega.usuario != ruta.usuario
                                    or minibodega.vehiculo != ruta.vehiculo
                                ):
                                    minibodega.usuario = ruta.usuario
                                    minibodega.vehiculo = ruta.vehiculo
                                    minibodega.save()

                            # =================================================
                            # REGISTRAR DETALLES
                            # =================================================
                            for variacion, cantidad in detalles_validos:

                                # Detalle de la salida
                                DetalleSalidaPTerminado.objects.create(
                                    salida_p_terminado=salida,
                                    producto_variacion=variacion,
                                    cantidad=cantidad,
                                    precio_unitario=variacion.precio
                                )

                                # Descontar stock principal
                                variacion.stock -= cantidad
                                variacion.save()

                                # Si sale a Ruta -> MiniBodega
                                if minibodega:
                                    mb_detalle, created_mb = MiniBodegaDetalle.objects.get_or_create(
                                        mini_bodega=minibodega,
                                        producto_variacion=variacion,
                                        defaults={
                                            "cantidad_inicial": Decimal("0.00"),
                                            "cantidad_actual": Decimal("0.00")
                                        }
                                    )

                                    # Se acumula con lo que ya tenga
                                    # la MiniBodega.
                                    mb_detalle.cantidad_actual += cantidad
                                    mb_detalle.cantidad_inicial = mb_detalle.cantidad_actual
                                    mb_detalle.save()

                            messages.success(request, "Salida especial registrada y stock actualizado correctamente.")

                            # =================================================
                            # REGRESAR AL MISMO ESPECIAL
                            # =================================================
                            url = reverse("registrar_salida_especialPT")
                            return redirect(f"{url}?especial={especial_seleccionado}")

                except Exception as e:
                    messages.error(request, f"Error crítico al registrar la salida: {str(e)}")
        else:
            messages.error(request, "Por favor, corrige los errores en el formulario.")
    else:
        form = SalidaForm()

    # =========================================================
    # CONSTRUIR MATRIZ DE PRODUCTOS
    # =========================================================
    productos_matriz = []

    for prod in productos:
        # Relacionar presentación -> variación
        vars_dict = {var.presentacion.id: var for var in prod.variaciones.all()}
        if not vars_dict:
            continue

        celdas = []
        for pres in presentaciones:
            variacion = vars_dict.get(pres.id)

            if variacion:
                celdas.append({
                    "existe": True,
                    "variacion_id": variacion.id,
                    "stock": variacion.stock,
                    "stock_min": variacion.stock_min,
                    "nombre_presentacion": str(pres)
                })
            else:
                celdas.append({"existe": False})

        productos_matriz.append({"producto": prod, "celdas": celdas})

    # =========================================================
    # TEMPLATE
    # =========================================================
    return render(request, "ProductoTerminado/salidas/registrar_salida_especial.html", {
        "form": form,
        "especiales": especiales,
        "especial": especial,
        "especial_seleccionado": especial_seleccionado,
        "presentaciones": presentaciones,
        "productos_matriz": productos_matriz
    })



@login_required
@require_POST
@requiere_roles("Producto Terminado")
def corregir_detalle_entrada(request, detalle_id):
    """
    Corrige un detalle de entrada de producto terminado.

    Permite modificar el producto o presentación, corregir la cantidad
    registrada o eliminar un detalle de una entrada existente.
    Las correcciones solo se permiten para entradas del día actual.
    Se valida que las variaciones pertenezcan al catálogo original
    (normal o especial) y que sus presentaciones estén permitidas.
    Cada operación ajusta las existencias correspondientes y genera
    un registro de auditoría en CorreccionPTerminado.

    Args:
        request (HttpRequest): Solicitud POST con el tipo de corrección
            y los datos necesarios para realizarla.
        detalle_id (int): Identificador del detalle que se corregirá.

    Returns:
        HttpResponseRedirect: Redirige al detalle de la entrada,
            mostrando un mensaje de éxito o error.

    Ejemplos de datos POST:
        Cambiar producto:
            tipo_correccion: "producto"
            producto_nuevo_id: "15"

        Corregir cantidad:
            tipo_correccion: "cantidad"
            cantidad_nueva: "25"

        Eliminar detalle:
            tipo_correccion: "eliminar"

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Utiliza transacciones atómicas y bloqueos select_for_update.
        - Si la nueva variación ya existe en la entrada, combina
          las cantidades en un mismo detalle.
        - Los logs de éxito se generan después de confirmar la transacción.
    """
    usuario_id = request.user.pk
    nombre_usuario = request.user.get_username()
    entrada_id = None
    tipo = request.POST.get("tipo_correccion")

    def registrar_rechazo(motivo):
        logger_pt.warning(
            "Acción=CORREGIR_ENTRADA_RECHAZADA | Usuario=%s | ID=%s | Entrada_ID=%s | Detalle_ID=%s | Tipo=%r | Motivo=%s",
            nombre_usuario, usuario_id, entrada_id, detalle_id, tipo, motivo
        )

    try:
        with transaction.atomic():
            detalle = get_object_or_404(
                DetalleEntradaPTerminado.objects.select_for_update().select_related(
                    "entrada_p_terminado", "producto_variacion",
                    "producto_variacion__producto", "producto_variacion__presentacion"
                ),
                id=detalle_id
            )
            entrada = detalle.entrada_p_terminado
            entrada_id = entrada.pk

            # =========================================================
            # SOLO SE PUEDEN CORREGIR ENTRADAS DEL DÍA ACTUAL
            # =========================================================
            if entrada.fecha_entrada.date() != timezone.localdate():
                registrar_rechazo("ENTRADA_DE_OTRO_DIA")
                messages.error(request, "Solo se pueden corregir entradas del día actual.")
                return redirect("detalle_entrada", entrada_id=entrada.id)

            # =========================================================
            # DETERMINAR CATÁLOGO DE LA ENTRADA
            # =========================================================
            prefijos_especiales = ["ML ", "Y ", "YML ", "YV ", "JP ", "N "]
            prefijo_especial = None

            detalles_entrada = DetalleEntradaPTerminado.objects.select_related(
                "producto_variacion__producto", "producto_variacion__presentacion"
            ).filter(entrada_p_terminado=entrada)

            for detalle_entrada in detalles_entrada:
                nombre_producto = detalle_entrada.producto_variacion.producto.nombre
                prefijo_especial = next(
                    (prefijo for prefijo in prefijos_especiales if nombre_producto.startswith(prefijo)),
                    None
                )
                if prefijo_especial:
                    break

            # =========================================================
            # PRESENTACIONES PERMITIDAS
            # =========================================================
            presentaciones_normales = [
                "Minis", "Chico", "Mediano", "Grande", "250g", "500g",
                "1kg", "Grande 150g", "Grande 140g", "Pieza", "Kiosko"
            ]

            presentaciones_especiales = {
                "ML ": ["250g", "230g", "60g", "50g", "150g", "40g"],
                "Y ": ["200g", "180g", "150g", "120g", "60g", "220g", "250g", "100g", "700g", "650g"],
                "YML ": ["20g", "70g", "80g", "60g", "65g", "100g", "50g", "45g", "40g", "200g", "150g", "180g", "220g", "500g"],
                "YV ": ["200g", "180g", "150g", "220g", "60g", "100g", "250g", "700g", "650g"],
                "JP ": ["750g", "250g", "150g"],
                "N ": ["620g", "600g"]
            }

            # =========================================================
            # PRODUCTO INCORRECTO
            # =========================================================
            if tipo == "producto":
                producto_nuevo_id = request.POST.get("producto_nuevo_id")

                if not producto_nuevo_id:
                    registrar_rechazo("VARIACION_NO_SELECCIONADA")
                    messages.error(request, "Debe seleccionar el producto y presentación correctos.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)

                try:
                    producto_nuevo_id = int(producto_nuevo_id)
                except (ValueError, TypeError):
                    registrar_rechazo("VARIACION_INVALIDA")
                    messages.error(request, "La variación seleccionada no es válida.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)

                # =====================================================
                # OBTENER LA NUEVA VARIACIÓN
                # =====================================================
                producto_nuevo = get_object_or_404(
                    ProductoVariacion.objects.select_for_update().select_related("producto", "presentacion"),
                    id=producto_nuevo_id, producto__estado=True, presentacion__estado=True
                )

                # =====================================================
                # NO PUEDE SER LA MISMA VARIACIÓN
                # =====================================================
                if producto_nuevo.id == detalle.producto_variacion_id:
                    registrar_rechazo("MISMA_VARIACION")
                    messages.error(request, "El producto y presentación seleccionados son los mismos actuales.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)

                # =====================================================
                # VALIDAR QUE PERTENEZCA AL CATÁLOGO DE LA ENTRADA
                # =====================================================
                nombre_producto_nuevo = producto_nuevo.producto.nombre
                nombre_presentacion_nueva = producto_nuevo.presentacion.nombre

                if prefijo_especial:
                    # La entrada es especial: debe pertenecer al mismo catálogo.
                    if not nombre_producto_nuevo.startswith(prefijo_especial):
                        registrar_rechazo("PRODUCTO_FUERA_DEL_CATALOGO_ESPECIAL")
                        messages.error(request, "El producto seleccionado no pertenece al tipo de entrada.")
                        return redirect("detalle_entrada", entrada_id=entrada.id)

                    if nombre_presentacion_nueva not in presentaciones_especiales[prefijo_especial]:
                        registrar_rechazo("PRESENTACION_FUERA_DEL_CATALOGO_ESPECIAL")
                        messages.error(request, "La presentación seleccionada no pertenece al tipo de entrada.")
                        return redirect("detalle_entrada", entrada_id=entrada.id)
                else:
                    # La entrada es normal: no puede cambiarse a un producto especial.
                    if any(nombre_producto_nuevo.startswith(p) for p in prefijos_especiales):
                        registrar_rechazo("PRODUCTO_ESPECIAL_EN_ENTRADA_NORMAL")
                        messages.error(request, "No se puede seleccionar un producto especial en una entrada normal.")
                        return redirect("detalle_entrada", entrada_id=entrada.id)

                    if nombre_presentacion_nueva not in presentaciones_normales:
                        registrar_rechazo("PRESENTACION_FUERA_DEL_CATALOGO_NORMAL")
                        messages.error(request, "La presentación seleccionada no pertenece al catálogo normal.")
                        return redirect("detalle_entrada", entrada_id=entrada.id)

                # =====================================================
                # PRODUCTO ANTERIOR
                # =====================================================
                producto_anterior = ProductoVariacion.objects.select_for_update().get(
                    id=detalle.producto_variacion_id
                )
                cantidad = detalle.cantidad

                # =====================================================
                # VERIFICAR SI YA EXISTE LA NUEVA VARIACIÓN
                # EN LA MISMA ENTRADA
                # =====================================================
                detalle_existente = DetalleEntradaPTerminado.objects.select_for_update().filter(
                    entrada_p_terminado=entrada, producto_variacion=producto_nuevo
                ).exclude(id=detalle.id).first()

                # =====================================================
                # AJUSTAR STOCK
                # =====================================================
                stock_producto_anterior_antes = producto_anterior.stock
                stock_producto_nuevo_antes = producto_nuevo.stock

                # Descontar la cantidad del producto anterior.
                producto_anterior.stock -= cantidad
                producto_anterior.save(update_fields=["stock"])

                # Agregar la cantidad al producto correcto.
                producto_nuevo.stock += cantidad
                producto_nuevo.save(update_fields=["stock"])

                # =====================================================
                # SI YA EXISTE LA VARIACIÓN, COMBINAR CANTIDADES
                # =====================================================
                cantidades_combinadas = detalle_existente is not None

                if detalle_existente:
                    detalle_existente.cantidad += cantidad
                    detalle_existente.save(update_fields=["cantidad"])
                    detalle.delete()
                    detalle_corregido = detalle_existente
                    cantidad_nueva = detalle_existente.cantidad
                else:
                    # No existe otro detalle: simplemente cambiar la variación.
                    detalle.producto_variacion = producto_nuevo
                    detalle.save(update_fields=["producto_variacion"])
                    detalle_corregido = detalle
                    cantidad_nueva = cantidad

                # =====================================================
                # REGISTRAR CORRECCIÓN
                # =====================================================
                correccion = CorreccionPTerminado.objects.create(
                    entrada=entrada, detalle_entrada=detalle_corregido,
                    tipo_correccion="producto", producto_anterior=producto_anterior,
                    producto_nuevo=producto_nuevo, cantidad_anterior=cantidad,
                    cantidad_nueva=cantidad_nueva, usuario=request.user
                )

                datos_log = (
                    nombre_usuario, usuario_id, entrada_id, detalle_id,
                    detalle_corregido.pk, correccion.pk,
                    producto_anterior.pk, producto_nuevo.pk,
                    cantidad, cantidad_nueva, cantidades_combinadas,
                    stock_producto_anterior_antes, producto_anterior.stock,
                    stock_producto_nuevo_antes, producto_nuevo.stock
                )

                transaction.on_commit(
                    lambda datos=datos_log: logger_pt.info(
                        "Acción=CORREGIR_ENTRADA_PRODUCTO | Usuario=%s | ID=%s | Entrada_ID=%s | Detalle_original_ID=%s | Detalle_resultante_ID=%s | Correccion_ID=%s | Variacion_anterior_ID=%s | Variacion_nueva_ID=%s | Cantidad_transferida=%s | Cantidad_detalle_resultante=%s | Cantidades_combinadas=%s | Stock_variacion_anterior_antes=%s | Stock_variacion_anterior_despues=%s | Stock_variacion_nueva_antes=%s | Stock_variacion_nueva_despues=%s",
                        *datos
                    ),
                    robust=True
                )

                messages.success(request, "Producto y presentación corregidos correctamente.")

            # =========================================================
            # CANTIDAD INCORRECTA
            # =========================================================
            elif tipo == "cantidad":
                try:
                    cantidad_nueva = Decimal(request.POST.get("cantidad_nueva"))
                    if cantidad_nueva <= 0:
                        raise ValueError
                except (TypeError, ValueError, InvalidOperation):
                    registrar_rechazo("CANTIDAD_INVALIDA")
                    messages.error(request, "La cantidad indicada no es válida.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)

                cantidad_anterior = detalle.cantidad
                diferencia = cantidad_nueva - cantidad_anterior
                producto = ProductoVariacion.objects.select_for_update().get(
                    id=detalle.producto_variacion_id
                )

                stock_anterior = producto.stock

                # Ajustar únicamente la diferencia en el inventario.
                producto.stock += diferencia
                producto.save(update_fields=["stock"])

                detalle.cantidad = cantidad_nueva
                detalle.save(update_fields=["cantidad"])

                # Registrar corrección de cantidad.
                correccion = CorreccionPTerminado.objects.create(
                    entrada=entrada, detalle_entrada=detalle,
                    tipo_correccion="cantidad", producto_anterior=producto,
                    producto_nuevo=producto, cantidad_anterior=cantidad_anterior,
                    cantidad_nueva=cantidad_nueva, usuario=request.user
                )

                datos_log = (
                    nombre_usuario, usuario_id, entrada_id, detalle_id,
                    correccion.pk, producto.pk, cantidad_anterior,
                    cantidad_nueva, diferencia, stock_anterior, producto.stock
                )

                transaction.on_commit(
                    lambda datos=datos_log: logger_pt.info(
                        "Acción=CORREGIR_ENTRADA_CANTIDAD | Usuario=%s | ID=%s | Entrada_ID=%s | Detalle_ID=%s | Correccion_ID=%s | Variacion_ID=%s | Cantidad_anterior=%s | Cantidad_nueva=%s | Diferencia=%s | Stock_anterior=%s | Stock_nuevo=%s",
                        *datos
                    ),
                    robust=True
                )

                messages.success(request, "Cantidad corregida correctamente.")

            # =========================================================
            # ELIMINAR PRODUCTO
            # =========================================================
            elif tipo == "eliminar":
                producto = ProductoVariacion.objects.select_for_update().get(
                    id=detalle.producto_variacion_id
                )
                cantidad_anterior = detalle.cantidad
                stock_anterior = producto.stock

                # Revertir completamente la cantidad agregada por la entrada.
                producto.stock -= cantidad_anterior
                producto.save(update_fields=["stock"])

                # Registrar corrección antes de eliminar el detalle.
                correccion = CorreccionPTerminado.objects.create(
                    entrada=entrada, detalle_entrada=None,
                    tipo_correccion="eliminar", producto_anterior=producto,
                    producto_nuevo=None, cantidad_anterior=cantidad_anterior,
                    cantidad_nueva=Decimal("0.00"), usuario=request.user
                )

                detalle.delete()

                datos_log = (
                    nombre_usuario, usuario_id, entrada_id, detalle_id,
                    correccion.pk, producto.pk, cantidad_anterior,
                    stock_anterior, producto.stock
                )

                transaction.on_commit(
                    lambda datos=datos_log: logger_pt.info(
                        "Acción=CORREGIR_ENTRADA_ELIMINAR | Usuario=%s | ID=%s | Entrada_ID=%s | Detalle_eliminado_ID=%s | Correccion_ID=%s | Variacion_ID=%s | Cantidad_eliminada=%s | Stock_anterior=%s | Stock_nuevo=%s",
                        *datos
                    ),
                    robust=True
                )

                messages.success(request, "Producto eliminado de la entrada correctamente.")

            # =========================================================
            # TIPO NO VÁLIDO
            # =========================================================
            else:
                registrar_rechazo("TIPO_CORRECCION_INVALIDO")
                messages.error(request, "Tipo de corrección no válido.")

    except Http404:
        registrar_rechazo("DETALLE_O_VARIACION_NO_ENCONTRADA")
        raise

    except Exception:
        logger_pt.exception(
            "Acción=CORREGIR_ENTRADA_ERROR | Usuario=%s | ID=%s | Entrada_ID=%s | Detalle_ID=%s | Tipo=%r",
            nombre_usuario, usuario_id, entrada_id, detalle_id, tipo
        )
        raise

    return redirect("detalle_entrada", entrada_id=entrada.id)



@login_required
@require_POST
@requiere_roles("Producto Terminado")
def agregar_producto_entrada(request, entrada_id):
    """
    Agrega un producto a una entrada de producto terminado del día actual.

    Valida la información recibida, verifica que el producto pertenezca
    al catálogo correspondiente y comprueba que no esté registrado
    previamente en la entrada. Posteriormente, actualiza las existencias,
    crea el detalle y registra la corrección realizada.

    Args:
        request (HttpRequest): Solicitud HTTP POST que contiene
            'producto_variacion_id' y 'cantidad'.
        entrada_id (int): Identificador de la entrada de producto
            terminado a la que se agregará el producto.

    Returns:
        HttpResponseRedirect: Redirige al detalle de la entrada,
            mostrando un mensaje de éxito o error según el resultado.

    Notes:
        - Requiere autenticación, método POST y rol Producto Terminado.
        - Solo permite modificar entradas correspondientes al día actual.
        - Ejecuta las operaciones dentro de una transacción atómica.
        - Utiliza select_for_update() para bloquear los registros
          correspondientes durante la operación.
        - Valida que la cantidad sea positiva, finita y tenga
          como máximo dos decimales.
        - Solo permite productos y presentaciones activos.
        - Identifica el catálogo de la entrada mediante su primer detalle.
        - Impide mezclar productos normales con productos especiales
          o agregar presentaciones ajenas al catálogo correspondiente.
        - Evita registrar dos veces la misma variación en una entrada.
        - Incrementa el stock de la variación seleccionada.
        - Registra la operación en CorreccionPTerminado con el tipo
          de corrección 'agregar' y el usuario responsable.
        - Si ocurre un error de validación, no realiza cambios
          en las existencias ni en los detalles de la entrada.
        - Los logs de éxito se generan después de confirmar la transacción.
    """
    usuario_id = request.user.pk
    nombre_usuario = request.user.get_username()
    variacion_id = None

    def registrar_rechazo(motivo):
        logger_pt.warning(
            "Acción=AGREGAR_PRODUCTO_ENTRADA_RECHAZADO | Usuario=%s | ID=%s | Entrada_ID=%s | Variacion_ID=%s | Motivo=%s",
            nombre_usuario, usuario_id, entrada_id, variacion_id, motivo
        )

    try:
        with transaction.atomic():
            entrada = get_object_or_404(EntradaPTerminado.objects.select_for_update(), id=entrada_id)

            if timezone.localtime(entrada.fecha_entrada).date() != timezone.localdate():
                registrar_rechazo("ENTRADA_DE_OTRO_DIA")
                messages.error(request, "Solo se pueden agregar productos a entradas del día actual.")
                return redirect("detalle_entrada", entrada_id=entrada.id)

            try:
                variacion_id = int(request.POST.get("producto_variacion_id"))
                cantidad = Decimal(request.POST.get("cantidad"))
            except (TypeError, ValueError, InvalidOperation):
                registrar_rechazo("PRODUCTO_O_CANTIDAD_INVALIDA")
                messages.error(request, "El producto o la cantidad indicada no es válido.")
                return redirect("detalle_entrada", entrada_id=entrada.id)

            if not cantidad.is_finite() or cantidad <= 0 or cantidad.as_tuple().exponent < -2:
                registrar_rechazo("CANTIDAD_INVALIDA")
                messages.error(request, "La cantidad debe ser mayor que cero y tener máximo dos decimales.")
                return redirect("detalle_entrada", entrada_id=entrada.id)

            variacion = ProductoVariacion.objects.select_for_update().select_related(
                "producto", "presentacion"
            ).filter(id=variacion_id, producto__estado=True, presentacion__estado=True).first()

            if not variacion:
                registrar_rechazo("VARIACION_INEXISTENTE_O_INACTIVA")
                messages.error(request, "El producto seleccionado no existe o está inactivo.")
                return redirect("detalle_entrada", entrada_id=entrada.id)

            prefijos_especiales = ["ML ", "Y ", "YML ", "YV ", "JP ", "N "]
            presentaciones_normales = [
                "Minis", "Chico", "Mediano", "Grande", "250g", "500g",
                "1kg", "Grande 150g", "Grande 140g", "Pieza", "Kiosko"
            ]
            presentaciones_especiales = {
                "ML ": ["250g", "230g", "60g", "50g", "150g", "40g"],
                "Y ": ["200g", "180g", "150g", "120g", "60g", "220g", "250g", "100g", "700g", "650g"],
                "YML ": ["20g", "70g", "80g", "60g", "65g", "100g", "50g", "45g", "40g", "200g", "150g", "180g", "220g", "500g"],
                "YV ": ["200g", "180g", "150g", "220g", "60g", "100g", "250g", "700g", "650g"],
                "JP ": ["750g", "250g", "150g"],
                "N ": ["620g", "600g"]
            }

            detalles = DetalleEntradaPTerminado.objects.select_related(
                "producto_variacion__producto"
            ).filter(entrada_p_terminado=entrada)

            primer_detalle = detalles.first()
            if not primer_detalle:
                registrar_rechazo("ENTRADA_SIN_PRODUCTOS")
                messages.error(request, "No se puede determinar el catálogo de una entrada sin productos.")
                return redirect("detalle_entrada", entrada_id=entrada.id)

            prefijo_entrada = next(
                (p for p in prefijos_especiales if primer_detalle.producto_variacion.producto.nombre.startswith(p)), None
            )
            nombre_producto = variacion.producto.nombre
            nombre_presentacion = variacion.presentacion.nombre

            if prefijo_entrada:
                if not nombre_producto.startswith(prefijo_entrada):
                    registrar_rechazo("PRODUCTO_FUERA_DEL_CATALOGO_ESPECIAL")
                    messages.error(request, "El producto seleccionado no pertenece al tipo de entrada.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)

                if nombre_presentacion not in presentaciones_especiales[prefijo_entrada]:
                    registrar_rechazo("PRESENTACION_FUERA_DEL_CATALOGO_ESPECIAL")
                    messages.error(request, "La presentación seleccionada no pertenece al tipo de entrada.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)
            else:
                if any(nombre_producto.startswith(p) for p in prefijos_especiales):
                    registrar_rechazo("PRODUCTO_ESPECIAL_EN_ENTRADA_NORMAL")
                    messages.error(request, "No se puede agregar un producto especial a una entrada normal.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)

                if nombre_presentacion not in presentaciones_normales:
                    registrar_rechazo("PRESENTACION_FUERA_DEL_CATALOGO_NORMAL")
                    messages.error(request, "La presentación seleccionada no pertenece al catálogo normal.")
                    return redirect("detalle_entrada", entrada_id=entrada.id)

            if detalles.filter(producto_variacion=variacion).exists():
                registrar_rechazo("VARIACION_YA_REGISTRADA")
                messages.error(request, "Este producto y presentación ya están registrados en la entrada.")
                return redirect("detalle_entrada", entrada_id=entrada.id)

            # =========================================================
            # ACTUALIZAR STOCK
            # =========================================================
            stock_anterior = variacion.stock

            variacion.stock += cantidad
            variacion.save(update_fields=["stock"])

            # =========================================================
            # CREAR DETALLE DE ENTRADA
            # =========================================================
            detalle = DetalleEntradaPTerminado.objects.create(
                entrada_p_terminado=entrada, producto_variacion=variacion, cantidad=cantidad
            )

            # =========================================================
            # REGISTRAR CORRECCIÓN
            # =========================================================
            correccion = CorreccionPTerminado.objects.create(
                entrada=entrada, detalle_entrada=detalle, tipo_correccion="agregar",
                producto_nuevo=variacion, cantidad_nueva=cantidad, usuario=request.user
            )

            # =========================================================
            # REGISTRAR LOG DESPUÉS DE CONFIRMAR LA TRANSACCIÓN
            # =========================================================
            datos_log = (
                nombre_usuario, usuario_id, entrada.pk, detalle.pk,
                correccion.pk, variacion.pk, cantidad,
                stock_anterior, variacion.stock
            )

            transaction.on_commit(
                lambda datos=datos_log: logger_pt.info(
                    "Acción=AGREGAR_PRODUCTO_ENTRADA | Usuario=%s | ID=%s | Entrada_ID=%s | Detalle_ID=%s | Correccion_ID=%s | Variacion_ID=%s | Cantidad_agregada=%s | Stock_anterior=%s | Stock_nuevo=%s",
                    *datos
                ),
                robust=True
            )

            messages.success(request, "Producto agregado correctamente a la entrada.")

    except Http404:
        registrar_rechazo("ENTRADA_NO_ENCONTRADA")
        raise

    except Exception:
        logger_pt.exception(
            "Acción=AGREGAR_PRODUCTO_ENTRADA_ERROR | Usuario=%s | ID=%s | Entrada_ID=%s | Variacion_ID=%s",
            nombre_usuario, usuario_id, entrada_id, variacion_id
        )
        raise

    return redirect("detalle_entrada", entrada_id=entrada_id)


@login_required
@requiere_roles("Producto Terminado")
@require_POST
def corregir_detalle_salida(request, detalle_id):
    """
    Corrige un detalle de salida de producto terminado.

    Permite cambiar la variación de un producto, modificar su cantidad
    o eliminarlo de una salida registrada durante el día actual.

    Valida que los cambios de producto respeten el catálogo original
    y que exista inventario suficiente para realizar las correcciones.

    Cuando la salida está pendiente de aplicar, las correcciones
    únicamente afectan al inventario del almacén principal y a los
    detalles de la salida.

    Cuando la salida corresponde a una ruta y ya fue aplicada,
    las correcciones afectan tanto al almacén principal como a
    la minibodega correspondiente.

    Las operaciones se realizan dentro de una transacción atómica,
    bloqueando los registros necesarios para evitar modificaciones
    simultáneas y registrando las correcciones en el historial.

    Args:
        request (HttpRequest): Solicitud POST con el tipo de corrección
            y los datos necesarios para realizarla.
        detalle_id (int): Identificador del detalle de salida.

    Returns:
        HttpResponseRedirect: Redirige al detalle de la salida,
            mostrando un mensaje de confirmación o error.

    Ejemplos de datos POST:
        Cambiar producto:
            tipo_correccion: "producto"
            producto_nuevo_id: "15"

        Corregir cantidad:
            tipo_correccion: "cantidad"
            cantidad_nueva: "25"

        Eliminar producto:
            tipo_correccion: "eliminar"

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Solo permite corregir salidas del día actual.
        - Las salidas pendientes no modifican la minibodega.
        - Las salidas a ruta aplicadas modifican ambos inventarios.
        - Conserva el historial mediante CorreccionPTerminado.
        - Los logs de éxito se generan después de confirmar la transacción.
    """
    usuario_id = request.user.pk
    nombre_usuario = request.user.get_username()
    tipo_correccion = request.POST.get("tipo_correccion")
    salida_id = None
    ruta_id = None
    destino = None
    estado_aplicacion = None
    variacion_anterior_id = None
    minibodega = None

    movimientos_pt = []
    movimientos_mb = []

    # =========================================================
    # FUNCIONES AUXILIARES PARA LOGS
    # =========================================================
    def registrar_rechazo(motivo):
        logger_pt.warning(
            "Acción=CORREGIR_SALIDA_RECHAZADA | Usuario=%s | ID=%s | Salida_ID=%s | Detalle_ID=%s | Ruta_ID=%s | Estado_aplicacion=%s | Variacion_ID=%s | Tipo=%r | Motivo=%s",
            nombre_usuario, usuario_id, salida_id, detalle_id, ruta_id,
            estado_aplicacion, variacion_anterior_id, tipo_correccion, motivo
        )

    def registrar_movimiento_pt(variacion, stock_anterior):
        movimientos_pt.append((
            variacion.pk, stock_anterior, variacion.stock,
            variacion.stock - stock_anterior
        ))

    def registrar_movimiento_mb(variacion_id, actual_anterior, actual_nueva,
                                inicial_anterior, inicial_nueva,
                                creado=False, eliminado=False):
        movimientos_mb.append((
            variacion_id, actual_anterior, actual_nueva,
            inicial_anterior, inicial_nueva, creado, eliminado
        ))

    def programar_logs(correccion, detalle_resultante_id, variacion_nueva_id,
                       cantidad_anterior, cantidad_nueva, combinadas=False):
        datos = (
            nombre_usuario, usuario_id, salida_id, detalle_id,
            detalle_resultante_id, correccion.pk, destino, ruta_id,
            estado_aplicacion, tipo_correccion, variacion_anterior_id,
            variacion_nueva_id, cantidad_anterior, cantidad_nueva,
            combinadas, minibodega.pk if minibodega else None
        )

        datos_pt = tuple(movimientos_pt)
        datos_mb = tuple(movimientos_mb)
        correccion_id = correccion.pk
        minibodega_id = minibodega.pk if minibodega else None

        def emitir_logs():
            logger_pt.info(
                "Acción=CORREGIR_SALIDA_%s | Usuario=%s | ID=%s | Salida_ID=%s | Detalle_original_ID=%s | Detalle_resultante_ID=%s | Correccion_ID=%s | Destino=%s | Ruta_ID=%s | Estado_aplicacion=%s | Tipo=%s | Variacion_anterior_ID=%s | Variacion_nueva_ID=%s | Cantidad_anterior=%s | Cantidad_nueva=%s | Cantidades_combinadas=%s | MiniBodega_ID=%s",
                tipo_correccion.upper(), *datos
            )

            for variacion_id, stock_anterior, stock_nuevo, diferencia in datos_pt:
                logger_pt.info(
                    "Acción=CORREGIR_SALIDA_STOCK_PT | Usuario=%s | ID=%s | Salida_ID=%s | Correccion_ID=%s | Variacion_ID=%s | Stock_anterior=%s | Stock_nuevo=%s | Diferencia=%s",
                    nombre_usuario, usuario_id, salida_id, correccion_id,
                    variacion_id, stock_anterior, stock_nuevo, diferencia
                )

            for variacion_id, actual_anterior, actual_nueva, inicial_anterior, inicial_nueva, creado, eliminado in datos_mb:
                logger_pt.info(
                    "Acción=CORREGIR_SALIDA_STOCK_MINIBODEGA | Usuario=%s | ID=%s | Salida_ID=%s | Correccion_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s | Variacion_ID=%s | Actual_anterior=%s | Actual_nueva=%s | Inicial_anterior=%s | Inicial_nueva=%s | Detalle_MB_creado=%s | Detalle_MB_eliminado=%s",
                    nombre_usuario, usuario_id, salida_id, correccion_id,
                    ruta_id, minibodega_id, variacion_id,
                    actual_anterior, actual_nueva, inicial_anterior,
                    inicial_nueva, creado, eliminado
                )

        transaction.on_commit(emitir_logs, robust=True)

    # =========================================================
    # CONFIGURACIÓN DE CATÁLOGOS
    # =========================================================
    especiales = {
        "ML": {
            "nombre": "Mega Lupita",
            "presentaciones": ["250g", "230g", "60g", "50g", "150g", "40g"]
        },
        "Y": {
            "nombre": "Yeos",
            "presentaciones": [
                "200g", "180g", "150g", "120g", "60g",
                "220g", "250g", "100g", "700g", "650g"
            ]
        },
        "YML": {
            "nombre": "Super la merced",
            "presentaciones": [
                "20g", "70g", "80g", "60g", "65g", "100g", "50g",
                "45g", "40g", "200g", "150g", "180g", "220g", "500g"
            ]
        },
        "YV": {
            "nombre": "Yeos Victoria",
            "presentaciones": [
                "200g", "180g", "150g", "220g", "60g",
                "100g", "250g", "700g", "650g"
            ]
        },
        "JP": {
            "nombre": "Juaquin Perez",
            "presentaciones": ["750g", "250g", "150g"]
        },
        "N": {
            "nombre": "Norma",
            "presentaciones": ["620g", "600g"]
        }
    }

    presentaciones_normales = [
        "Minis", "Chico", "Mediano", "Grande", "250g", "500g",
        "1kg", "Grande 150g", "Grande 140g", "Pieza", "Kiosko"
    ]

    # Obtener la salida para conservar la redirección ante errores
    try:
        detalle_base = get_object_or_404(DetalleSalidaPTerminado, id=detalle_id)
        salida_id = detalle_base.salida_p_terminado_id
    except Http404:
        registrar_rechazo("DETALLE_NO_ENCONTRADO")
        raise

    try:
        with transaction.atomic():

            # =====================================================
            # OBTENER SALIDA
            # =====================================================
            salida = SalidaPTerminado.objects.select_for_update().get(
                id=salida_id
            )

            ruta_id = salida.ruta_id
            destino = salida.destino
            estado_aplicacion = salida.estado_aplicacion

            # =====================================================
            # OBTENER DETALLE
            # =====================================================
            detalle = DetalleSalidaPTerminado.objects.select_for_update(
                of=("self",)
            ).select_related(
                "producto_variacion",
                "producto_variacion__producto",
                "producto_variacion__presentacion"
            ).get(
                id=detalle_id,
                salida_p_terminado=salida
            )

            # =====================================================
            # SOLO SE PUEDEN CORREGIR SALIDAS DE HOY
            # =====================================================
            if timezone.localtime(salida.fecha_salida).date() != timezone.localdate():
                registrar_rechazo("SALIDA_DE_OTRO_DIA")
                messages.error(request, "Solo se pueden corregir salidas del día actual.")
                return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # DATOS ORIGINALES
            # =====================================================
            variacion_anterior_id = detalle.producto_variacion_id
            cantidad_anterior = detalle.cantidad

            # =====================================================
            # DETERMINAR SI LA SALIDA AFECTA A LA MINIBODEGA
            # =====================================================
            es_ruta = salida.destino == "opcion1"
            minibodega = None

            if es_ruta:
                if not salida.ruta_id:
                    registrar_rechazo("SALIDA_SIN_RUTA")
                    messages.error(
                        request,
                        "La salida está marcada como Ruta, pero no tiene una ruta asignada."
                    )
                    return redirect("detalle_salida", salida_id=salida.id)

                if salida.estado_aplicacion not in ["pendiente", "aplicada"]:
                    registrar_rechazo("ESTADO_APLICACION_INVALIDO")
                    messages.error(
                        request,
                        "La salida no tiene un estado de aplicación válido."
                    )
                    return redirect("detalle_salida", salida_id=salida.id)

                # Solo obtener la MiniBodega si la salida ya fue aplicada
                if salida.estado_aplicacion == "aplicada":
                    try:
                        minibodega = MiniBodega.objects.select_for_update().get(
                            ruta_id=salida.ruta_id
                        )
                    except MiniBodega.DoesNotExist:
                        registrar_rechazo("MINIBODEGA_NO_ENCONTRADA")
                        messages.error(
                            request,
                            "No se encontró la MiniBodega correspondiente a esta ruta."
                        )
                        return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # CORRECCIÓN DE PRODUCTO
            # =====================================================
            if tipo_correccion == "producto":
                producto_nuevo_id = request.POST.get("producto_nuevo_id")

                if not producto_nuevo_id:
                    registrar_rechazo("VARIACION_NO_SELECCIONADA")
                    messages.error(request, "Debes seleccionar el nuevo producto.")
                    return redirect("detalle_salida", salida_id=salida.id)

                try:
                    producto_nuevo_id = int(producto_nuevo_id)
                except (TypeError, ValueError):
                    registrar_rechazo("VARIACION_INVALIDA")
                    messages.error(request, "El producto seleccionado no es válido.")
                    return redirect("detalle_salida", salida_id=salida.id)

                # =================================================
                # OBTENER VARIACIÓN NUEVA
                # =================================================
                try:
                    variacion_nueva = ProductoVariacion.objects.select_for_update().select_related(
                        "producto", "presentacion"
                    ).get(
                        id=producto_nuevo_id,
                        producto__estado=True,
                        presentacion__estado=True
                    )
                except ProductoVariacion.DoesNotExist:
                    registrar_rechazo("VARIACION_INEXISTENTE_O_INACTIVA")
                    messages.error(
                        request,
                        "El producto seleccionado no existe o está inactivo."
                    )
                    return redirect("detalle_salida", salida_id=salida.id)

                # =================================================
                # OBTENER VARIACIÓN ANTERIOR BLOQUEADA
                # =================================================
                variacion_anterior = ProductoVariacion.objects.select_for_update().select_related(
                    "producto", "presentacion"
                ).get(id=variacion_anterior_id)

                # =================================================
                # VALIDAR MISMO CATÁLOGO
                # =================================================
                nombre_anterior = variacion_anterior.producto.nombre
                nombre_nuevo = variacion_nueva.producto.nombre

                prefijo_anterior = next(
                    (p for p in especiales if nombre_anterior.startswith(f"{p} ")),
                    None
                )

                prefijo_nuevo = next(
                    (p for p in especiales if nombre_nuevo.startswith(f"{p} ")),
                    None
                )

                if prefijo_anterior != prefijo_nuevo:
                    registrar_rechazo("CATALOGO_DIFERENTE")
                    messages.error(
                        request,
                        "No puedes cambiar un producto por otro de un catálogo diferente."
                    )
                    return redirect("detalle_salida", salida_id=salida.id)

                # =================================================
                # VALIDAR PRESENTACIÓN
                # =================================================
                presentaciones_permitidas = (
                    especiales[prefijo_nuevo]["presentaciones"]
                    if prefijo_nuevo else presentaciones_normales
                )

                if variacion_nueva.presentacion.nombre not in presentaciones_permitidas:
                    registrar_rechazo("PRESENTACION_FUERA_DEL_CATALOGO")
                    messages.error(
                        request,
                        "La presentación seleccionada no pertenece a este catálogo."
                    )
                    return redirect("detalle_salida", salida_id=salida.id)

                # =================================================
                # MISMO PRODUCTO
                # =================================================
                if variacion_anterior.id == variacion_nueva.id:
                    registrar_rechazo("MISMA_VARIACION")
                    messages.warning(
                        request,
                        "El producto seleccionado es el mismo que ya tenía."
                    )
                    return redirect("detalle_salida", salida_id=salida.id)

                # =================================================
                # VALIDAR STOCK DEL PRODUCTO NUEVO
                # =================================================
                if variacion_nueva.stock < cantidad_anterior:
                    registrar_rechazo("STOCK_NUEVA_VARIACION_INSUFICIENTE")
                    logger_pt.warning(
                        "Acción=CORREGIR_SALIDA_STOCK_INSUFICIENTE | Usuario=%s | ID=%s | Salida_ID=%s | Variacion_ID=%s | Solicitado=%s | Disponible=%s",
                        nombre_usuario, usuario_id, salida_id,
                        variacion_nueva.pk, cantidad_anterior, variacion_nueva.stock
                    )
                    messages.error(
                        request,
                        "No hay suficiente stock del nuevo producto para realizar la corrección."
                    )
                    return redirect("detalle_salida", salida_id=salida.id)

                # =================================================
                # BUSCAR SI YA EXISTE EN LA MISMA SALIDA
                # =================================================
                detalle_existente = DetalleSalidaPTerminado.objects.select_for_update().filter(
                    salida_p_terminado=salida,
                    producto_variacion=variacion_nueva
                ).exclude(id=detalle.id).first()

                # =================================================
                # STOCK PRINCIPAL
                # =================================================
                stock_anterior = variacion_anterior.stock
                variacion_anterior.stock += cantidad_anterior
                variacion_anterior.save(update_fields=["stock"])
                registrar_movimiento_pt(variacion_anterior, stock_anterior)

                stock_anterior = variacion_nueva.stock
                variacion_nueva.stock -= cantidad_anterior
                variacion_nueva.save(update_fields=["stock"])
                registrar_movimiento_pt(variacion_nueva, stock_anterior)

                # =================================================
                # MINIBODEGA (SOLO SALIDAS APLICADAS)
                # =================================================
                if minibodega:
                    detalle_mb_anterior = MiniBodegaDetalle.objects.select_for_update().filter(
                        mini_bodega=minibodega,
                        producto_variacion=variacion_anterior
                    ).first()

                    if not detalle_mb_anterior:
                        registrar_rechazo("DETALLE_MB_ANTERIOR_NO_ENCONTRADO")
                        messages.error(
                            request,
                            "No se encontró el producto anterior en la MiniBodega."
                        )
                        raise ValueError("Detalle de MiniBodega no encontrado.")

                    if detalle_mb_anterior.cantidad_actual < cantidad_anterior:
                        registrar_rechazo("STOCK_MB_INSUFICIENTE")
                        messages.error(
                            request,
                            "No se puede corregir porque la cantidad disponible en la MiniBodega es menor."
                        )
                        raise ValueError("Cantidad insuficiente en MiniBodega.")

                    # ---------------------------------------------
                    # QUITAR DEL PRODUCTO ANTERIOR
                    # ---------------------------------------------
                    actual_anterior = detalle_mb_anterior.cantidad_actual
                    inicial_anterior = detalle_mb_anterior.cantidad_inicial

                    detalle_mb_anterior.cantidad_actual -= cantidad_anterior
                    detalle_mb_anterior.cantidad_inicial = detalle_mb_anterior.cantidad_actual

                    eliminado = detalle_mb_anterior.cantidad_actual == 0

                    registrar_movimiento_mb(
                        variacion_anterior.pk, actual_anterior,
                        detalle_mb_anterior.cantidad_actual, inicial_anterior,
                        detalle_mb_anterior.cantidad_inicial, eliminado=eliminado
                    )

                    if eliminado:
                        detalle_mb_anterior.delete()
                    else:
                        detalle_mb_anterior.save(
                            update_fields=["cantidad_actual", "cantidad_inicial"]
                        )

                    # ---------------------------------------------
                    # AGREGAR AL PRODUCTO NUEVO
                    # ---------------------------------------------
                    detalle_mb_nuevo, creado = MiniBodegaDetalle.objects.select_for_update().get_or_create(
                        mini_bodega=minibodega,
                        producto_variacion=variacion_nueva,
                        defaults={
                            "cantidad_inicial": Decimal("0"),
                            "cantidad_actual": Decimal("0")
                        }
                    )

                    actual_anterior = detalle_mb_nuevo.cantidad_actual
                    inicial_anterior = detalle_mb_nuevo.cantidad_inicial

                    detalle_mb_nuevo.cantidad_actual += cantidad_anterior
                    detalle_mb_nuevo.cantidad_inicial = detalle_mb_nuevo.cantidad_actual

                    detalle_mb_nuevo.save(
                        update_fields=["cantidad_actual", "cantidad_inicial"]
                    )

                    registrar_movimiento_mb(
                        variacion_nueva.pk, actual_anterior,
                        detalle_mb_nuevo.cantidad_actual, inicial_anterior,
                        detalle_mb_nuevo.cantidad_inicial, creado=creado
                    )

                # =================================================
                # REGISTRAR CORRECCIÓN
                # =================================================
                if detalle_existente:
                    detalle_existente.cantidad += cantidad_anterior
                    detalle_existente.precio_unitario = variacion_nueva.precio

                    detalle_existente.save(
                        update_fields=["cantidad", "precio_unitario"]
                    )

                    correccion = CorreccionPTerminado.objects.create(
                        salida=salida,
                        detalle_salida=detalle_existente,
                        tipo_correccion="producto",
                        producto_anterior=variacion_anterior,
                        producto_nuevo=variacion_nueva,
                        cantidad_anterior=cantidad_anterior,
                        cantidad_nueva=cantidad_anterior,
                        usuario=request.user
                    )

                    detalle.delete()
                    detalle_resultante_id = detalle_existente.pk
                    cantidad_resultante = detalle_existente.cantidad

                else:
                    detalle.producto_variacion = variacion_nueva
                    detalle.precio_unitario = variacion_nueva.precio

                    detalle.save(
                        update_fields=["producto_variacion", "precio_unitario"]
                    )

                    correccion = CorreccionPTerminado.objects.create(
                        salida=salida,
                        detalle_salida=detalle,
                        tipo_correccion="producto",
                        producto_anterior=variacion_anterior,
                        producto_nuevo=variacion_nueva,
                        cantidad_anterior=cantidad_anterior,
                        cantidad_nueva=cantidad_anterior,
                        usuario=request.user
                    )

                    detalle_resultante_id = detalle.pk
                    cantidad_resultante = detalle.cantidad

                programar_logs(
                    correccion, detalle_resultante_id, variacion_nueva.pk,
                    cantidad_anterior, cantidad_resultante,
                    combinadas=detalle_existente is not None
                )

                messages.success(request, "Producto corregido correctamente.")

            # =====================================================
            # CORRECCIÓN DE CANTIDAD
            # =====================================================
            elif tipo_correccion == "cantidad":
                try:
                    cantidad_nueva = Decimal(request.POST.get("cantidad_nueva"))
                except (TypeError, ValueError, InvalidOperation):
                    registrar_rechazo("CANTIDAD_INVALIDA")
                    messages.error(request, "La cantidad indicada no es válida.")
                    return redirect("detalle_salida", salida_id=salida.id)

                if not cantidad_nueva.is_finite():
                    registrar_rechazo("CANTIDAD_NO_FINITA")
                    messages.error(request, "La cantidad indicada no es válida.")
                    return redirect("detalle_salida", salida_id=salida.id)

                if cantidad_nueva <= 0:
                    registrar_rechazo("CANTIDAD_NO_POSITIVA")
                    messages.error(request, "La cantidad debe ser mayor que cero.")
                    return redirect("detalle_salida", salida_id=salida.id)

                if cantidad_nueva.as_tuple().exponent < -2:
                    registrar_rechazo("CANTIDAD_CON_MAS_DE_DOS_DECIMALES")
                    messages.error(request, "La cantidad debe tener máximo dos decimales.")
                    return redirect("detalle_salida", salida_id=salida.id)

                diferencia = cantidad_nueva - cantidad_anterior

                variacion_bloqueada = ProductoVariacion.objects.select_for_update().get(
                    id=variacion_anterior_id
                )

                stock_anterior = variacion_bloqueada.stock

                # =================================================
                # AUMENTAR CANTIDAD
                # =================================================
                if diferencia > 0:
                    if variacion_bloqueada.stock < diferencia:
                        registrar_rechazo("STOCK_PT_INSUFICIENTE")
                        logger_pt.warning(
                            "Acción=CORREGIR_SALIDA_STOCK_INSUFICIENTE | Usuario=%s | ID=%s | Salida_ID=%s | Variacion_ID=%s | Solicitado=%s | Disponible=%s",
                            nombre_usuario, usuario_id, salida_id,
                            variacion_bloqueada.pk, diferencia, variacion_bloqueada.stock
                        )
                        messages.error(
                            request,
                            "No hay suficiente stock para aumentar la cantidad de la salida."
                        )
                        return redirect("detalle_salida", salida_id=salida.id)

                    # Stock principal disminuye
                    variacion_bloqueada.stock -= diferencia
                    variacion_bloqueada.save(update_fields=["stock"])

                    # MiniBodega aumenta solo si la salida está aplicada
                    if minibodega:
                        detalle_mb = MiniBodegaDetalle.objects.select_for_update().filter(
                            mini_bodega=minibodega,
                            producto_variacion=variacion_bloqueada
                        ).first()

                        if not detalle_mb:
                            registrar_rechazo("DETALLE_MB_NO_ENCONTRADO")
                            messages.error(
                                request,
                                "No se encontró el producto en la MiniBodega."
                            )
                            raise ValueError("Detalle de MiniBodega no encontrado.")

                        actual_anterior = detalle_mb.cantidad_actual
                        inicial_anterior = detalle_mb.cantidad_inicial

                        detalle_mb.cantidad_actual += diferencia
                        detalle_mb.cantidad_inicial = detalle_mb.cantidad_actual

                        detalle_mb.save(
                            update_fields=["cantidad_actual", "cantidad_inicial"]
                        )

                        registrar_movimiento_mb(
                            variacion_bloqueada.pk, actual_anterior,
                            detalle_mb.cantidad_actual, inicial_anterior,
                            detalle_mb.cantidad_inicial
                        )

                # =================================================
                # DISMINUIR CANTIDAD
                # =================================================
                elif diferencia < 0:
                    diferencia_reduccion = abs(diferencia)

                    # MiniBodega disminuye solo si la salida está aplicada
                    if minibodega:
                        detalle_mb = MiniBodegaDetalle.objects.select_for_update().filter(
                            mini_bodega=minibodega,
                            producto_variacion=variacion_bloqueada
                        ).first()

                        if not detalle_mb:
                            registrar_rechazo("DETALLE_MB_NO_ENCONTRADO")
                            messages.error(
                                request,
                                "No se encontró el producto en la MiniBodega."
                            )
                            raise ValueError("Detalle de MiniBodega no encontrado.")

                        if detalle_mb.cantidad_actual < diferencia_reduccion:
                            registrar_rechazo("STOCK_MB_INSUFICIENTE")
                            messages.error(
                                request,
                                "No se puede reducir la salida porque la cantidad disponible en la MiniBodega es menor."
                            )
                            raise ValueError("Cantidad insuficiente en MiniBodega.")

                        actual_anterior = detalle_mb.cantidad_actual
                        inicial_anterior = detalle_mb.cantidad_inicial

                        detalle_mb.cantidad_actual -= diferencia_reduccion
                        detalle_mb.cantidad_inicial = detalle_mb.cantidad_actual

                        eliminado = detalle_mb.cantidad_actual == 0

                        registrar_movimiento_mb(
                            variacion_bloqueada.pk, actual_anterior,
                            detalle_mb.cantidad_actual, inicial_anterior,
                            detalle_mb.cantidad_inicial, eliminado=eliminado
                        )

                        if eliminado:
                            detalle_mb.delete()
                        else:
                            detalle_mb.save(
                                update_fields=["cantidad_actual", "cantidad_inicial"]
                            )

                    # Stock principal aumenta
                    variacion_bloqueada.stock += diferencia_reduccion
                    variacion_bloqueada.save(update_fields=["stock"])

                if diferencia != 0:
                    registrar_movimiento_pt(variacion_bloqueada, stock_anterior)

                # =================================================
                # GUARDAR NUEVA CANTIDAD
                # =================================================
                detalle.cantidad = cantidad_nueva
                detalle.save(update_fields=["cantidad"])

                # =================================================
                # REGISTRAR CORRECCIÓN
                # =================================================
                correccion = CorreccionPTerminado.objects.create(
                    salida=salida,
                    detalle_salida=detalle,
                    tipo_correccion="cantidad",
                    producto_anterior=variacion_bloqueada,
                    cantidad_anterior=cantidad_anterior,
                    cantidad_nueva=cantidad_nueva,
                    usuario=request.user
                )

                programar_logs(
                    correccion, detalle.pk, variacion_bloqueada.pk,
                    cantidad_anterior, cantidad_nueva
                )

                messages.success(request, "Cantidad corregida correctamente.")

            # =====================================================
            # ELIMINAR PRODUCTO
            # =====================================================
            elif tipo_correccion == "eliminar":
                variacion_bloqueada = ProductoVariacion.objects.select_for_update().get(
                    id=variacion_anterior_id
                )

                # =================================================
                # DEVOLVER AL STOCK PRINCIPAL
                # =================================================
                stock_anterior = variacion_bloqueada.stock

                variacion_bloqueada.stock += cantidad_anterior
                variacion_bloqueada.save(update_fields=["stock"])

                registrar_movimiento_pt(variacion_bloqueada, stock_anterior)

                # =================================================
                # MINIBODEGA (SOLO SALIDAS APLICADAS)
                # =================================================
                if minibodega:
                    detalle_mb = MiniBodegaDetalle.objects.select_for_update().filter(
                        mini_bodega=minibodega,
                        producto_variacion=variacion_bloqueada
                    ).first()

                    if not detalle_mb:
                        registrar_rechazo("DETALLE_MB_NO_ENCONTRADO")
                        messages.error(
                            request,
                            "No se encontró el producto en la MiniBodega."
                        )
                        raise ValueError("Detalle de MiniBodega no encontrado.")

                    if detalle_mb.cantidad_actual < cantidad_anterior:
                        registrar_rechazo("STOCK_MB_INSUFICIENTE")
                        messages.error(
                            request,
                            "No se puede eliminar porque la cantidad disponible en la MiniBodega es menor."
                        )
                        raise ValueError("Cantidad insuficiente en MiniBodega.")

                    actual_anterior = detalle_mb.cantidad_actual
                    inicial_anterior = detalle_mb.cantidad_inicial

                    detalle_mb.cantidad_actual -= cantidad_anterior
                    detalle_mb.cantidad_inicial = detalle_mb.cantidad_actual

                    eliminado = detalle_mb.cantidad_actual == 0

                    registrar_movimiento_mb(
                        variacion_bloqueada.pk, actual_anterior,
                        detalle_mb.cantidad_actual, inicial_anterior,
                        detalle_mb.cantidad_inicial, eliminado=eliminado
                    )

                    if eliminado:
                        detalle_mb.delete()
                    else:
                        detalle_mb.save(
                            update_fields=["cantidad_actual", "cantidad_inicial"]
                        )

                # =================================================
                # REGISTRAR CORRECCIÓN
                # =================================================
                correccion = CorreccionPTerminado.objects.create(
                    salida=salida,
                    detalle_salida=detalle,
                    tipo_correccion="eliminar",
                    producto_anterior=variacion_bloqueada,
                    cantidad_anterior=cantidad_anterior,
                    cantidad_nueva=Decimal("0.00"),
                    usuario=request.user
                )

                correccion_id = correccion.pk

                # =================================================
                # ELIMINAR DETALLE DE LA SALIDA
                # =================================================
                detalle.delete()

                programar_logs(
                    correccion, None, None,
                    cantidad_anterior, Decimal("0.00")
                )

                messages.success(request, "Producto eliminado correctamente.")

            else:
                registrar_rechazo("TIPO_CORRECCION_INVALIDO")
                messages.error(request, "Tipo de corrección no válido.")

    except DetalleSalidaPTerminado.DoesNotExist:
        registrar_rechazo("DETALLE_NO_DISPONIBLE")
        messages.error(
            request,
            "El detalle de la salida ya no se encuentra disponible."
        )

    except ValueError as e:
        logger_pt.warning(
            "Acción=CORREGIR_SALIDA_REVERTIDA | Usuario=%s | ID=%s | Salida_ID=%s | Detalle_ID=%s | Ruta_ID=%s | Tipo=%r | Motivo=%r",
            nombre_usuario, usuario_id, salida_id, detalle_id,
            ruta_id, tipo_correccion, str(e)
        )

    except Exception:
        logger_pt.exception(
            "Acción=CORREGIR_SALIDA_ERROR | Usuario=%s | ID=%s | Salida_ID=%s | Detalle_ID=%s | Ruta_ID=%s | Estado_aplicacion=%s | Tipo=%r",
            nombre_usuario, usuario_id, salida_id, detalle_id,
            ruta_id, estado_aplicacion, tipo_correccion
        )
        raise

    return redirect("detalle_salida", salida_id=salida_id)



@login_required
@requiere_roles("Producto Terminado")
@require_POST
def agregar_producto_salida(request, salida_id):
    """
    Agrega un producto a la salida de producto terminado del día actual.

    Valida la información recibida, verifica la disponibilidad del stock
    y comprueba que el producto no esté registrado previamente en la salida.

    Descuenta las existencias del almacén principal y, cuando el destino
    corresponde a una ruta cuya salida ya fue aplicada, actualiza también
    el inventario de su minibodega.

    Si la salida está pendiente de aplicar, únicamente modifica el
    inventario del almacén principal y los detalles de la salida.

    Finalmente, registra el nuevo detalle de salida y la corrección
    realizada en el historial correspondiente.

    Args:
        request (HttpRequest): Solicitud HTTP POST que contiene
            'producto_variacion_id' y 'cantidad'.
        salida_id (int): Identificador de la salida de producto
            terminado a la que se agregará el producto.

    Returns:
        HttpResponseRedirect: Redirige al detalle de la salida,
            mostrando un mensaje de éxito o error de validación.

    Notes:
        - Solo permite agregar productos a salidas del día actual.
        - Las salidas pendientes no modifican la minibodega.
        - Las salidas aplicadas actualizan ambos inventarios.
        - Las operaciones se realizan dentro de una transacción atómica.
        - Los logs de éxito se generan después de confirmar la transacción.
    """
    usuario_id = request.user.pk
    nombre_usuario = request.user.get_username()
    variacion_id = None
    ruta_id = None
    estado_aplicacion = None
    destino = None

    def registrar_rechazo(motivo):
        logger_pt.warning(
            "Acción=AGREGAR_PRODUCTO_SALIDA_RECHAZADO | Usuario=%s | ID=%s | Salida_ID=%s | Destino=%s | Ruta_ID=%s | Estado_aplicacion=%s | Variacion_ID=%s | Motivo=%s",
            nombre_usuario, usuario_id, salida_id, destino, ruta_id,
            estado_aplicacion, variacion_id, motivo
        )

    try:
        with transaction.atomic():
            salida = get_object_or_404(
                SalidaPTerminado.objects.select_for_update(), id=salida_id
            )

            ruta_id = salida.ruta_id
            estado_aplicacion = salida.estado_aplicacion
            destino = salida.destino

            # =====================================================
            # VALIDAR FECHA DE LA SALIDA
            # =====================================================
            if timezone.localtime(salida.fecha_salida).date() != timezone.localdate():
                registrar_rechazo("SALIDA_DE_OTRO_DIA")
                messages.error(request, "Solo se pueden agregar productos a salidas del día actual.")
                return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # VALIDAR DATOS RECIBIDOS
            # =====================================================
            try:
                variacion_id = int(request.POST.get("producto_variacion_id"))
                cantidad = Decimal(request.POST.get("cantidad"))
            except (TypeError, ValueError, InvalidOperation):
                registrar_rechazo("PRODUCTO_O_CANTIDAD_INVALIDA")
                messages.error(request, "El producto o la cantidad indicada no es válido.")
                return redirect("detalle_salida", salida_id=salida.id)

            if not cantidad.is_finite() or cantidad <= 0 or cantidad.as_tuple().exponent < -2:
                registrar_rechazo("CANTIDAD_INVALIDA")
                messages.error(request, "La cantidad debe ser mayor que cero y tener máximo dos decimales.")
                return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # DETERMINAR SI LA SALIDA AFECTA A LA MINIBODEGA
            # =====================================================
            minibodega = None

            if salida.destino == "opcion1":
                if not salida.ruta_id:
                    registrar_rechazo("SALIDA_SIN_RUTA")
                    messages.error(request, "La salida está marcada como Ruta, pero no tiene una ruta asignada.")
                    return redirect("detalle_salida", salida_id=salida.id)

                if salida.estado_aplicacion not in ["pendiente", "aplicada"]:
                    registrar_rechazo("ESTADO_APLICACION_INVALIDO")
                    messages.error(request, "La salida no tiene un estado de aplicación válido.")
                    return redirect("detalle_salida", salida_id=salida.id)

                if salida.estado_aplicacion == "aplicada":
                    minibodega = MiniBodega.objects.select_for_update().filter(
                        ruta_id=salida.ruta_id
                    ).first()

                    if not minibodega:
                        registrar_rechazo("MINIBODEGA_NO_ENCONTRADA")
                        messages.error(request, "No se encontró la MiniBodega correspondiente a esta ruta.")
                        return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # OBTENER VARIACIÓN
            # =====================================================
            variacion = ProductoVariacion.objects.select_for_update().select_related(
                "producto", "presentacion"
            ).filter(
                id=variacion_id,
                producto__estado=True,
                presentacion__estado=True
            ).first()

            if not variacion:
                registrar_rechazo("VARIACION_INEXISTENTE_O_INACTIVA")
                messages.error(request, "El producto seleccionado no existe o está inactivo.")
                return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # VALIDAR PRODUCTO DUPLICADO
            # =====================================================
            if DetalleSalidaPTerminado.objects.filter(
                salida_p_terminado=salida, producto_variacion=variacion
            ).exists():
                registrar_rechazo("VARIACION_YA_REGISTRADA")
                messages.error(request, "Este producto y presentación ya están registrados en la salida.")
                return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # VALIDAR STOCK PRINCIPAL
            # =====================================================
            if variacion.stock < cantidad:
                registrar_rechazo("STOCK_INSUFICIENTE")
                logger_pt.warning(
                    "Acción=AGREGAR_PRODUCTO_SALIDA_STOCK_INSUFICIENTE | Usuario=%s | ID=%s | Salida_ID=%s | Variacion_ID=%s | Solicitado=%s | Disponible=%s",
                    nombre_usuario, usuario_id, salida_id, variacion_id, cantidad, variacion.stock
                )
                messages.error(request, "No hay suficiente stock en el almacén para agregar este producto.")
                return redirect("detalle_salida", salida_id=salida.id)

            # =====================================================
            # DESCONTAR DEL ALMACÉN PRINCIPAL
            # =====================================================
            stock_anterior = variacion.stock

            variacion.stock -= cantidad
            variacion.save(update_fields=["stock"])

            datos_log_mb = None

            # =====================================================
            # ACTUALIZAR MINIBODEGA SI LA SALIDA ESTÁ APLICADA
            # =====================================================
            if minibodega:
                detalle_mb, creado = MiniBodegaDetalle.objects.select_for_update().get_or_create(
                    mini_bodega=minibodega,
                    producto_variacion=variacion,
                    defaults={
                        "cantidad_inicial": Decimal("0"),
                        "cantidad_actual": Decimal("0")
                    }
                )

                mb_actual_anterior = detalle_mb.cantidad_actual
                mb_inicial_anterior = detalle_mb.cantidad_inicial

                detalle_mb.cantidad_actual += cantidad
                detalle_mb.cantidad_inicial = detalle_mb.cantidad_actual

                detalle_mb.save(update_fields=[
                    "cantidad_actual", "cantidad_inicial"
                ])

                datos_log_mb = (
                    nombre_usuario, usuario_id, salida_id, ruta_id,
                    minibodega.pk, variacion_id, cantidad, creado,
                    mb_actual_anterior, detalle_mb.cantidad_actual,
                    mb_inicial_anterior, detalle_mb.cantidad_inicial
                )

            # =====================================================
            # REGISTRAR NUEVO DETALLE DE SALIDA
            # =====================================================
            detalle = DetalleSalidaPTerminado.objects.create(
                salida_p_terminado=salida,
                producto_variacion=variacion,
                cantidad=cantidad,
                precio_unitario=variacion.precio
            )

            # =====================================================
            # REGISTRAR HISTORIAL DE CORRECCIÓN
            # =====================================================
            correccion = CorreccionPTerminado.objects.create(
                salida=salida,
                detalle_salida=detalle,
                tipo_correccion="agregar",
                producto_nuevo=variacion,
                cantidad_nueva=cantidad,
                usuario=request.user
            )

            # =====================================================
            # REGISTRAR LOGS DESPUÉS DE CONFIRMAR LA TRANSACCIÓN
            # =====================================================
            datos_log = (
                nombre_usuario, usuario_id, salida_id, detalle.pk,
                correccion.pk, destino, ruta_id, estado_aplicacion,
                variacion_id, cantidad, stock_anterior, variacion.stock,
                minibodega.pk if minibodega else None
            )

            def registrar_logs(datos=datos_log, datos_mb=datos_log_mb):
                logger_pt.info(
                    "Acción=AGREGAR_PRODUCTO_SALIDA | Usuario=%s | ID=%s | Salida_ID=%s | Detalle_ID=%s | Correccion_ID=%s | Destino=%s | Ruta_ID=%s | Estado_aplicacion=%s | Variacion_ID=%s | Cantidad_agregada=%s | Stock_anterior=%s | Stock_nuevo=%s | MiniBodega_ID=%s",
                    *datos
                )

                if datos_mb is not None:
                    logger_pt.info(
                        "Acción=AGREGAR_PRODUCTO_SALIDA_MINIBODEGA | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s | Variacion_ID=%s | Cantidad=%s | Detalle_MB_creado=%s | Actual_anterior=%s | Actual_nueva=%s | Inicial_anterior=%s | Inicial_nueva=%s",
                        *datos_mb
                    )

            transaction.on_commit(registrar_logs, robust=True)

            messages.success(request, "Producto agregado correctamente a la salida.")

    except Http404:
        registrar_rechazo("SALIDA_NO_ENCONTRADA")
        messages.error(request, "Ocurrió un error al agregar el producto. No se realizaron cambios.")
        raise

    except Exception:
        logger_pt.exception(
            "Acción=AGREGAR_PRODUCTO_SALIDA_ERROR | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | Estado_aplicacion=%s | Variacion_ID=%s",
            nombre_usuario, usuario_id, salida_id, ruta_id,
            estado_aplicacion, variacion_id
        )
        messages.error(request, "Ocurrió un error al agregar el producto. No se realizaron cambios.")
        raise

    return redirect("detalle_salida", salida_id=salida_id)


# View de Presentacio de productos terminados----------------------------------------#


@login_required
@requiere_roles("Recursos Humanos")
def lista_presentaciones(request):
    """
    Muestra el listado de presentaciones de productos terminados.

    Por defecto, consulta únicamente las presentaciones activas.
    Permite incluir las presentaciones desactivadas mediante el
    parámetro GET 'mostrar_todos'.

    Args:
        request (HttpRequest): Solicitud HTTP con los filtros del listado.

    Returns:
        HttpResponse: Renderiza la lista de presentaciones y el estado
            del filtro utilizado.

    Ejemplo GET:
        ?mostrar_todos=1

    Notes:
        Requiere autenticación y el rol Recursos Humanos.
    """
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    if mostrar_todos:
        presentaciones = PresentacionProductoTerminado.objects.all()
    else:
        presentaciones = PresentacionProductoTerminado.objects.filter(estado=True)

    return render(request, 'ProductoTerminado/presentaciones/lista.html',
                  {'presentaciones': presentaciones, 'mostrar_todos': mostrar_todos})


@login_required
@requiere_roles("Recursos Humanos")
def crear_presentacion(request):
    """
    Permite registrar una nueva presentación de producto terminado.

    Muestra el formulario mediante GET y procesa los datos enviados
    por POST, incluyendo archivos adjuntos cuando corresponda.
    Si el formulario es válido, guarda la presentación y muestra
    un mensaje de confirmación.

    Args:
        request (HttpRequest): Solicitud HTTP con los datos y archivos
            de la nueva presentación.

    Returns:
        HttpResponse: Renderiza el formulario de creación.
        HttpResponseRedirect: Redirige al listado de presentaciones
            cuando el registro se completa correctamente.

    Notes:
        Requiere autenticación y el rol Recursos Humanos.
    """
    if request.method == 'POST':
        form = PresentacionProductoTerminadoForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Presentación creada correctamente.")
            return redirect('lista_presentaciones')
    else:
        form = PresentacionProductoTerminadoForm()
    return render(request, 'ProductoTerminado/presentaciones/crear.html', {'form': form})

@login_required
@requiere_roles("Recursos Humanos")
def editar_presentacion(request, pk):
    """
    Permite modificar una presentación de producto terminado existente.

    Recupera la presentación mediante su identificador y muestra
    un formulario con sus datos actuales. Cuando se envían datos
    válidos, actualiza la presentación y muestra una confirmación.

    Args:
        request (HttpRequest): Solicitud HTTP con los datos y archivos
            que se utilizarán para actualizar la presentación.
        pk (int): Identificador de la presentación que se editará.

    Returns:
        HttpResponse: Renderiza el formulario de edición.
        HttpResponseRedirect: Redirige al listado de presentaciones
            después de guardar los cambios correctamente.

    Raises:
        Http404: Si la presentación solicitada no existe.

    Notes:
        Requiere autenticación y el rol Recursos Humanos.
    """
    presentacion = get_object_or_404(PresentacionProductoTerminado, pk=pk)
    form = PresentacionProductoTerminadoForm(request.POST or None, request.FILES or None, instance=presentacion)
    if form.is_valid():
        form.save()
        messages.success(request, "Presentación actualizada correctamente.")
        return redirect('lista_presentaciones')
    return render(request, 'ProductoTerminado/presentaciones/editar.html', {'form': form, 'presentacion': presentacion})

@login_required
@requiere_roles("Recursos Humanos")
def eliminar_presentacion(request, pk):
    """
    Desactiva una presentación de producto terminado.

    Realiza una eliminación lógica estableciendo el campo 'estado'
    en False, conservando el registro y sus relaciones existentes
    en la base de datos.

    Args:
        request (HttpRequest): Solicitud HTTP que ejecuta la desactivación.
        pk (int): Identificador de la presentación que se desactivará.

    Returns:
        HttpResponseRedirect: Redirige al listado de presentaciones
            mostrando un mensaje de confirmación.

    Raises:
        Http404: Si la presentación solicitada no existe.

    Notes:
        - Requiere autenticación y el rol Recursos Humanos.
        - No elimina físicamente el registro de la base de datos.
    """
    presentacion = get_object_or_404(PresentacionProductoTerminado, pk=pk)
    presentacion.estado = False
    presentacion.save()
    messages.success(request, "Presentación desactivada correctamente.")
    return redirect('lista_presentaciones')



@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def historial_entradas(request):
    """
    Consulta el historial de entradas de producto terminado.

    Filtra las entradas por un rango de fechas y, opcionalmente, por
    el nombre de un producto registrado en sus detalles. La búsqueda
    no distingue mayúsculas y minúsculas e incluye todas las
    presentaciones del producto coincidente.

    Conserva la información del usuario responsable y anota si cada
    entrada tiene correcciones registradas en CorreccionPTerminado.
    Los resultados se ordenan de la fecha más reciente a la más antigua.

    Args:
        request (HttpRequest): Solicitud con los parámetros GET
            opcionales 'desde', 'hasta' y 'producto'.

    Returns:
        HttpResponse: Historial filtrado, fechas seleccionadas,
            producto buscado e indicador 'fue_corregida'.

    Notes:
        - Requiere autenticación y rol Producto Terminado o Recursos Humanos.
        - Sin fechas especificadas, consulta únicamente el día actual.
        - Sin producto especificado, muestra todas las entradas del período.
        - El filtro por producto evita duplicar entradas con varias coincidencias.
    """
    hoy = timezone.localdate()
    desde = request.GET.get("desde") or hoy.strftime("%Y-%m-%d")
    hasta = request.GET.get("hasta") or hoy.strftime("%Y-%m-%d")
    producto = request.GET.get("producto", "").strip()

    entradas = (
        EntradaPTerminado.objects
        .select_related("usuario")
        .annotate(
            fue_corregida=Exists(
                CorreccionPTerminado.objects.filter(entrada=OuterRef("pk"))
            )
        )
        .filter(fecha_entrada__date__gte=desde, fecha_entrada__date__lte=hasta)
    )

    if producto:
        entradas = entradas.filter(
            Exists(
                DetalleEntradaPTerminado.objects.filter(
                    entrada_p_terminado=OuterRef("pk"),
                    producto_variacion__producto__nombre__icontains=producto
                )
            )
        )

    entradas = entradas.order_by("-fecha_entrada")

    return render(request, "ProductoTerminado/entradas/historial_entradas.html", {
        "entradas": entradas,
        "desde": desde,
        "hasta": hasta,
        "producto": producto
    })


@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def detalle_entrada(request, entrada_id):
    """
    Muestra el detalle de una entrada de producto terminado.

    Consulta la información general de la entrada, sus productos,
    cantidades y presentaciones, además del historial de correcciones.

    Identifica si la entrada pertenece a un catálogo normal o especial
    (ML, Y, YML, YV, JP o N) para obtener únicamente las variaciones
    correspondientes a ese catálogo.

    También determina si la entrada fue registrada durante el día
    actual, proporcionando esta información al template para controlar
    las opciones de corrección.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar la entrada.
        entrada_id (int): Identificador de la entrada solicitada.

    Returns:
        HttpResponse: Renderiza el detalle de la entrada, sus productos,
            variaciones permitidas, historial de correcciones y el
            indicador 'es_hoy'.

    Raises:
        Http404: Si la entrada solicitada no existe.

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - Las variaciones se filtran según el catálogo identificado.
        - Las correcciones se ordenan por fecha e identificador.
    """
    entrada = get_object_or_404(
        EntradaPTerminado.objects.select_related("usuario"), id=entrada_id
    )

    detalles = DetalleEntradaPTerminado.objects.filter(
        entrada_p_terminado=entrada
    ).select_related(
        "producto_variacion", "producto_variacion__producto",
        "producto_variacion__presentacion"
    ).order_by("id")
    es_hoy = timezone.localtime(entrada.fecha_entrada).date() == timezone.localdate()

    # =========================================================
    # DETERMINAR CATÁLOGO DE LA ENTRADA
    # =========================================================
    prefijos_especiales = ["ML ", "Y ", "YML ", "YV ", "JP ", "N "]
    prefijo_especial = None

    for detalle in detalles:
        nombre_producto = detalle.producto_variacion.producto.nombre
        prefijo_especial = next(
            (p for p in prefijos_especiales if nombre_producto.startswith(p)), None
        )
        if prefijo_especial:
            break

    # =========================================================
    # OBTENER VARIACIONES PERMITIDAS
    # =========================================================
    variaciones = ProductoVariacion.objects.filter(
        producto__estado=True, presentacion__estado=True
    )

    if prefijo_especial:
        # Entrada especial
        variaciones = variaciones.filter(
            producto__nombre__startswith=prefijo_especial
        )
    else:
        # Entrada normal
        filtros_especiales = Q()
        for prefijo in prefijos_especiales:
            filtros_especiales |= Q(producto__nombre__startswith=prefijo)

        variaciones = variaciones.exclude(filtros_especiales)

    variaciones = variaciones.select_related(
        "producto", "presentacion"
    ).order_by("producto__nombre", "presentacion__nombre")

    # =========================================================
    # HISTORIAL DE CORRECCIONES
    # =========================================================
    correcciones = entrada.correcciones.select_related(
        "producto_anterior__producto",
        "producto_anterior__presentacion",
        "producto_nuevo__producto",
        "producto_nuevo__presentacion",
        "usuario"
    ).order_by("fecha_correccion", "id")

    return render(request, "ProductoTerminado/entradas/detalle_entrada.html", {
        "entrada": entrada,
        "detalles": detalles,
        "es_hoy": es_hoy,
        "variaciones": variaciones,
        "correcciones": correcciones
    })




@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def historial_salidas(request):
    """
    Muestra el historial de salidas de producto terminado.

    Permite filtrar por rango de fechas, nombre de producto y estado
    de aplicación, conservando el indicador de correcciones.

    Permite consultar todas las salidas pendientes sin importar
    su fecha de registro e identifica las salidas pendientes atrasadas.

    Determina los permisos de confirmación según el rol del usuario
    y la fecha de registro de cada salida.

    Notes:
        - Producto Terminado puede confirmar salidas del día actual.
        - Los administradores pueden confirmar salidas de días anteriores.
        - Recursos Humanos únicamente puede consultar las salidas.
        - Los contadores de pendientes son independientes de los filtros.
    """
    hoy = timezone.localdate()
    desde = request.GET.get("desde") or hoy.strftime("%Y-%m-%d")
    hasta = request.GET.get("hasta") or hoy.strftime("%Y-%m-%d")
    producto = request.GET.get("producto", "").strip()
    estado_aplicacion = request.GET.get("estado_aplicacion", "")
    ver_pendientes = request.GET.get("ver_pendientes") == "1"

    # =========================================================
    # PERMISOS DE CONFIRMACIÓN
    # =========================================================
    nombre_rol = request.user.rol.nombre if request.user.rol else ""

    es_administrador = (
        request.user.is_superuser or nombre_rol == "Administrador"
    )

    puede_confirmar = (
        es_administrador or nombre_rol == "Producto Terminado"
    )

    # =========================================================
    # CONTADORES GENERALES DE SALIDAS PENDIENTES
    # =========================================================
    pendientes = SalidaPTerminado.objects.filter(
        destino="opcion1",
        estado_aplicacion="pendiente"
    )

    total_pendientes = pendientes.count()

    total_pendientes_atrasadas = pendientes.filter(
        fecha_salida__date__lt=hoy
    ).count()

    total_pendientes_hoy = pendientes.filter(
        fecha_salida__date=hoy
    ).count()

    # =========================================================
    # CONSULTA PRINCIPAL
    # =========================================================
    salidas = (
        SalidaPTerminado.objects
        .select_related("usuario", "ruta", "usuario_aplicacion")
        .annotate(
            fue_corregida=Exists(
                CorreccionPTerminado.objects.filter(salida=OuterRef("pk"))
            )
        )
    )

    # =========================================================
    # FILTROS DE FECHA Y ESTADO DE APLICACIÓN
    # =========================================================
    if ver_pendientes:
        salidas = salidas.filter(
            destino="opcion1",
            estado_aplicacion="pendiente"
        )
        estado_aplicacion = "pendiente"

    else:
        salidas = salidas.filter(
            fecha_salida__date__gte=desde,
            fecha_salida__date__lte=hasta
        )

        if estado_aplicacion in ["pendiente", "aplicada", "no_aplica"]:
            salidas = salidas.filter(
                estado_aplicacion=estado_aplicacion
            )

    # =========================================================
    # FILTRO POR PRODUCTO
    # =========================================================
    if producto:
        salidas = salidas.filter(
            Exists(
                DetalleSalidaPTerminado.objects.filter(
                    salida_p_terminado=OuterRef("pk"),
                    producto_variacion__producto__nombre__icontains=producto
                )
            )
        )

    salidas = list(salidas.order_by("-fecha_salida"))

    # =========================================================
    # IDENTIFICAR SALIDAS ATRASADAS Y PERMISOS
    # =========================================================
    for salida in salidas:
        fecha_salida = timezone.localdate(salida.fecha_salida)

        salida.es_pendiente_atrasada = (
            salida.estado_aplicacion == "pendiente"
            and fecha_salida < hoy
        )

        salida.puede_confirmar = (
            puede_confirmar
            and salida.destino == "opcion1"
            and salida.ruta_id is not None
            and salida.estado_aplicacion == "pendiente"
            and (
                fecha_salida == hoy
                or (fecha_salida < hoy and es_administrador)
            )
        )

    return render(request, "ProductoTerminado/salidas/historial_salidas.html", {
        "salidas": salidas,
        "desde": desde,
        "hasta": hasta,
        "producto": producto,
        "estado_aplicacion": estado_aplicacion,
        "ver_pendientes": ver_pendientes,
        "total_pendientes": total_pendientes,
        "total_pendientes_hoy": total_pendientes_hoy,
        "total_pendientes_atrasadas": total_pendientes_atrasadas,
        "es_administrador": es_administrador,
        "puede_confirmar": puede_confirmar,
    })

@login_required
@requiere_roles("Producto Terminado")
@require_POST
def confirmar_salida_minibodega(request, salida_id):
    """
    Aplica una salida pendiente al inventario de una minibodega.

    Consulta la salida y sus detalles actuales, agregando las
    cantidades correspondientes al inventario de la minibodega
    asociada a la ruta.

    Las salidas del día pueden ser confirmadas por Producto Terminado
    o un Administrador. Las salidas de días anteriores únicamente
    pueden ser confirmadas por un Administrador o superusuario.

    Registra la fecha y el usuario que realizó la aplicación,
    evitando que una misma salida pueda aplicarse más de una vez.

    Args:
        request (HttpRequest): Solicitud HTTP de confirmación.
        salida_id (int): Identificador de la salida pendiente.

    Returns:
        HttpResponseRedirect: Redirige al historial de salidas.

    Notes:
        - Únicamente acepta solicitudes POST.
        - Solo permite confirmar salidas pendientes con destino Ruta.
        - No vuelve a descontar el stock de Producto Terminado.
        - No modifica el estado de apertura o cierre de una minibodega existente.
        - Utiliza los detalles actuales de la salida.
        - Realiza las operaciones dentro de una transacción atómica.
        - Los logs de éxito se generan después de confirmar la transacción.
    """
    usuario_id = request.user.pk
    nombre_usuario = request.user.get_username()
    ruta_id = None
    destino = None
    estado_anterior = None
    minibodega_id = None
    fecha_salida = None

    def registrar_rechazo(motivo):
        logger_pt.warning(
            "Acción=CONFIRMAR_SALIDA_RECHAZADA | Usuario=%s | ID=%s | Salida_ID=%s | Destino=%s | Ruta_ID=%s | Estado_aplicacion=%s | Fecha_salida=%s | Motivo=%s",
            nombre_usuario, usuario_id, salida_id, destino, ruta_id,
            estado_anterior, fecha_salida, motivo
        )

    try:
        with transaction.atomic():
            salida = get_object_or_404(
                SalidaPTerminado.objects.select_for_update(),
                id=salida_id
            )

            ruta_id = salida.ruta_id
            destino = salida.destino
            estado_anterior = salida.estado_aplicacion
            fecha_salida = timezone.localdate(salida.fecha_salida)

            # =========================================================
            # VALIDAR DESTINO Y ESTADO DE LA SALIDA
            # =========================================================
            if salida.destino != "opcion1" or not salida.ruta_id:
                registrar_rechazo("DESTINO_O_RUTA_INVALIDA")
                messages.error(request, "La salida no corresponde a una ruta válida.")
                return redirect("historial_salidasPT")

            if salida.estado_aplicacion != "pendiente":
                motivo = (
                    "SALIDA_YA_APLICADA"
                    if salida.estado_aplicacion == "aplicada"
                    else "ESTADO_APLICACION_INVALIDO"
                )
                registrar_rechazo(motivo)
                messages.error(request, "La salida no se encuentra pendiente de aplicar.")
                return redirect("historial_salidasPT")

            # =========================================================
            # VALIDAR FECHA Y PERMISOS
            # =========================================================
            hoy = timezone.localdate()

            es_administrador = (
                request.user.is_superuser or
                (
                    request.user.rol and
                    request.user.rol.nombre == "Administrador"
                )
            )

            if fecha_salida > hoy:
                registrar_rechazo("SALIDA_CON_FECHA_FUTURA")
                messages.error(request, "No se puede aplicar una salida con fecha futura.")
                return redirect("historial_salidasPT")

            if fecha_salida < hoy and not es_administrador:
                registrar_rechazo("SIN_PERMISOS_PARA_APLICAR_SALIDA_ATRASADA")
                messages.error(
                    request,
                    "Únicamente un administrador puede aplicar salidas de días anteriores."
                )
                return redirect("historial_salidasPT")

            # =========================================================
            # OBTENER LOS DETALLES ACTUALES DE LA SALIDA
            # =========================================================
            detalles = list(
                DetalleSalidaPTerminado.objects.select_for_update()
                .filter(salida_p_terminado=salida)
                .order_by("producto_variacion_id")
            )

            if not detalles:
                registrar_rechazo("SALIDA_SIN_PRODUCTOS")
                messages.error(request, "La salida no contiene productos para aplicar.")
                return redirect("historial_salidasPT")

            if any(detalle.cantidad <= 0 for detalle in detalles):
                registrar_rechazo("CANTIDADES_INVALIDAS")
                messages.error(request, "La salida contiene cantidades no válidas.")
                return redirect("historial_salidasPT")

            # =========================================================
            # OBTENER O CREAR LA MINIBODEGA
            # =========================================================
            ruta = salida.ruta

            minibodega, creada = MiniBodega.objects.select_for_update().get_or_create(
                ruta=ruta,
                defaults={
                    "fecha": hoy,
                    "usuario": ruta.usuario,
                    "vehiculo": ruta.vehiculo,
                    "estado": True
                }
            )

            minibodega_id = minibodega.pk
            usuario_mb_anterior_id = minibodega.usuario_id
            vehiculo_mb_anterior_id = minibodega.vehiculo_id
            asignacion_actualizada = False

            if not creada:
                if minibodega.usuario != ruta.usuario or minibodega.vehiculo != ruta.vehiculo:
                    minibodega.usuario = ruta.usuario
                    minibodega.vehiculo = ruta.vehiculo
                    minibodega.save()
                    asignacion_actualizada = True

            # =========================================================
            # APLICAR PRODUCTOS A LA MINIBODEGA
            # =========================================================
            detalles_log_mb = []

            for detalle in detalles:
                mb_detalle, creado = MiniBodegaDetalle.objects.select_for_update().get_or_create(
                    mini_bodega=minibodega,
                    producto_variacion_id=detalle.producto_variacion_id,
                    defaults={
                        "cantidad_inicial": Decimal("0.00"),
                        "cantidad_actual": Decimal("0.00")
                    }
                )

                actual_anterior = mb_detalle.cantidad_actual
                inicial_anterior = mb_detalle.cantidad_inicial

                mb_detalle.cantidad_actual += detalle.cantidad
                mb_detalle.cantidad_inicial = mb_detalle.cantidad_actual
                mb_detalle.save()

                detalles_log_mb.append((
                    detalle.pk, detalle.producto_variacion_id,
                    detalle.cantidad, creado, actual_anterior,
                    mb_detalle.cantidad_actual, inicial_anterior,
                    mb_detalle.cantidad_inicial
                ))

            # =========================================================
            # REGISTRAR LA APLICACIÓN DE LA SALIDA
            # =========================================================
            salida.estado_aplicacion = "aplicada"
            salida.fecha_aplicacion = timezone.now()
            salida.usuario_aplicacion = request.user

            salida.save(update_fields=[
                "estado_aplicacion",
                "fecha_aplicacion",
                "usuario_aplicacion"
            ])

            # =========================================================
            # PREPARAR LOGS DE CONFIRMACIÓN
            # =========================================================
            total_variaciones = len(detalles)
            total_cantidad = sum(detalle.cantidad for detalle in detalles)

            datos_log = (
                nombre_usuario, usuario_id, salida_id, ruta_id,
                minibodega_id, salida.usuario_id, estado_anterior,
                salida.estado_aplicacion, fecha_salida,
                timezone.localtime(salida.fecha_aplicacion).isoformat(),
                fecha_salida < hoy, total_variaciones, total_cantidad,
                creada, minibodega.estado
            )

            datos_asignacion = (
                nombre_usuario, usuario_id, salida_id, ruta_id,
                minibodega_id, usuario_mb_anterior_id,
                minibodega.usuario_id, vehiculo_mb_anterior_id,
                minibodega.vehiculo_id
            )

            # =========================================================
            # REGISTRAR LOGS DESPUÉS DE CONFIRMAR LA TRANSACCIÓN
            # =========================================================
            def registrar_logs_confirmacion(
                datos=datos_log,
                movimientos=tuple(detalles_log_mb),
                mb_creada=creada,
                asignacion_modificada=asignacion_actualizada,
                asignacion=datos_asignacion
            ):
                logger_pt.info(
                    "Acción=CONFIRMAR_SALIDA | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s | Usuario_registro_ID=%s | Estado_anterior=%s | Estado_nuevo=%s | Fecha_salida=%s | Fecha_aplicacion=%s | Salida_atrasada=%s | Variaciones=%s | Cantidad_total=%s | MiniBodega_creada=%s | MiniBodega_activa=%s | Stock_PT_modificado=False",
                    *datos
                )

                if mb_creada:
                    logger_pt.info(
                        "Acción=MINIBODEGA_CREADA_POR_CONFIRMACION | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s",
                        nombre_usuario, usuario_id, salida_id, ruta_id, minibodega_id
                    )

                if asignacion_modificada:
                    logger_pt.info(
                        "Acción=MINIBODEGA_ASIGNACION_ACTUALIZADA | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s | Repartidor_anterior_ID=%s | Repartidor_nuevo_ID=%s | Vehiculo_anterior_ID=%s | Vehiculo_nuevo_ID=%s",
                        *asignacion
                    )

                for detalle_id, variacion_id, cantidad, creado, actual_anterior, actual_nueva, inicial_anterior, inicial_nueva in movimientos:
                    logger_pt.info(
                        "Acción=DETALLE_CONFIRMACION_MINIBODEGA | Usuario=%s | ID=%s | Salida_ID=%s | Detalle_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s | Variacion_ID=%s | Cantidad_aplicada=%s | Detalle_MB_creado=%s | Actual_anterior=%s | Actual_nueva=%s | Inicial_anterior=%s | Inicial_nueva=%s",
                        nombre_usuario, usuario_id, salida_id, detalle_id,
                        ruta_id, minibodega_id, variacion_id, cantidad,
                        creado, actual_anterior, actual_nueva,
                        inicial_anterior, inicial_nueva
                    )

            transaction.on_commit(registrar_logs_confirmacion, robust=True)

    except Http404:
        registrar_rechazo("SALIDA_NO_ENCONTRADA")
        raise

    except Exception as e:
        logger_pt.exception(
            "Acción=CONFIRMAR_SALIDA_ERROR | Usuario=%s | ID=%s | Salida_ID=%s | Ruta_ID=%s | MiniBodega_ID=%s | Estado_anterior=%s",
            nombre_usuario, usuario_id, salida_id, ruta_id,
            minibodega_id, estado_anterior
        )
        messages.error(request, f"Error al aplicar la salida: {str(e)}")
        return redirect("historial_salidasPT")

    messages.success(
        request,
        f"La salida #{salida.id} se aplicó correctamente a la minibodega de {ruta.nombre}."
    )

    return redirect("historial_salidasPT")


@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def detalle_salida(request, salida_id):
    """
    Muestra el detalle de una salida de producto terminado.

    Consulta los productos, cantidades, presentaciones y el importe
    total de la salida, además de su historial de correcciones.

    Identifica si pertenece a un catálogo normal o especial para
    obtener las variaciones correspondientes y determina si la
    salida fue registrada durante el día actual.

    Muestra el estado de aplicación de la salida, la fecha y el
    usuario que la aplicó, cuando corresponda.

    Identifica las salidas pendientes de días anteriores.

    Permite editar la nota mediante POST, siempre que el usuario
    tenga los permisos necesarios.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar la salida
            o actualizar su nota.
        salida_id (int): Identificador de la salida solicitada.

    Returns:
        HttpResponse: Renderiza el detalle de la salida, sus productos,
            total, variaciones permitidas e historial de correcciones.
        HttpResponseRedirect: Redirige al detalle después de editar la nota.
        HttpResponseForbidden: Si el usuario no tiene permiso para editarla.

    Raises:
        Http404: Si la salida solicitada no existe.

    Ejemplo POST:
        accion: "editar_nota"
        nota: "Salida para reparto"

    Notes:
        - Requiere autenticación y el rol Producto Terminado,
          Recursos Humanos o Administrador para acceder.
        - La edición de notas requiere ser superusuario o tener
          el rol Administrador o Producto Terminado.
        - El indicador 'es_hoy' permite identificar las salidas
          registradas durante el día actual.
        - El indicador 'es_pendiente_atrasada' identifica las salidas
          pendientes registradas en días anteriores.
        - La confirmación de salidas se realiza exclusivamente
          desde el historial de salidas.
    """
    salida = get_object_or_404(
        SalidaPTerminado.objects.select_related(
            "usuario", "ruta", "usuario_aplicacion"
        ), id=salida_id
    )

    # =========================================================
    # EDITAR NOTA DE LA SALIDA
    # =========================================================
    if request.method == "POST" and request.POST.get("accion") == "editar_nota":
        if not request.user.is_superuser and (
            not request.user.rol or
            request.user.rol.nombre not in ["Administrador", "Producto Terminado"]
        ):
            return HttpResponseForbidden("No tienes permiso para editar la nota.")

        nueva_nota = request.POST.get("nota", "").strip()
        salida.nota = nueva_nota
        salida.save(update_fields=["nota"])
        messages.success(request, "La nota se actualizó correctamente.")
        return redirect("detalle_salida", salida_id=salida.id)

    detalles = DetalleSalidaPTerminado.objects.filter(
        salida_p_terminado=salida
    ).select_related(
        "producto_variacion", "producto_variacion__producto",
        "producto_variacion__presentacion"
    ).order_by("id")

    total_salida = sum(
        (detalle.subtotal for detalle in detalles if detalle.subtotal is not None),
        Decimal("0.00")
    )

    # =========================================================
    # FECHA Y ESTADO DE APLICACIÓN DE LA SALIDA
    # =========================================================
    hoy = timezone.localdate()
    fecha_salida = timezone.localdate(salida.fecha_salida)

    es_hoy = fecha_salida == hoy

    es_pendiente_atrasada = (
        salida.estado_aplicacion == "pendiente"
        and fecha_salida < hoy
    )

    # =========================================================
    # DETERMINAR CATÁLOGO DE LA SALIDA
    # =========================================================
    prefijos_especiales = ["ML ", "Y ", "YML ", "YV ", "JP ", "N "]
    prefijo_especial = None

    for detalle in detalles:
        nombre_producto = detalle.producto_variacion.producto.nombre
        for prefijo in prefijos_especiales:
            if nombre_producto.startswith(prefijo):
                prefijo_especial = prefijo
                break
        if prefijo_especial:
            break

    # =========================================================
    # OBTENER VARIACIONES PERMITIDAS
    # =========================================================
    if prefijo_especial:
        variaciones = ProductoVariacion.objects.filter(
            producto__estado=True,
            producto__nombre__startswith=prefijo_especial,
            presentacion__estado=True
        ).select_related(
            "producto", "presentacion"
        ).order_by("producto__nombre", "presentacion__nombre")
    else:
        variaciones = ProductoVariacion.objects.filter(
            producto__estado=True, presentacion__estado=True
        ).exclude(
            Q(producto__nombre__startswith="ML ") |
            Q(producto__nombre__startswith="Y ") |
            Q(producto__nombre__startswith="YML ") |
            Q(producto__nombre__startswith="YV ") |
            Q(producto__nombre__startswith="JP ") |
            Q(producto__nombre__startswith="N ")
        ).select_related(
            "producto", "presentacion"
        ).order_by("producto__nombre", "presentacion__nombre")

    # =========================================================
    # HISTORIAL DE CORRECCIONES
    # =========================================================
    correcciones = salida.correcciones.select_related(
        "producto_anterior__producto",
        "producto_anterior__presentacion",
        "producto_nuevo__producto",
        "producto_nuevo__presentacion",
        "usuario"
    ).order_by("fecha_correccion", "id")

    return render(request, "ProductoTerminado/salidas/detalle_salida.html", {
        "salida": salida,
        "detalles": detalles,
        "total_salida": total_salida,
        "es_hoy": es_hoy,
        "es_pendiente_atrasada": es_pendiente_atrasada,
        "variaciones": variaciones,
        "correcciones": correcciones,
    })

## Vistas de Producto Terminado para produccion

@login_required
@requiere_roles("Producto Terminado", "Producción")
def lista_productos_terminados(request):
    """
    Muestra el listado de productos terminados y sus variaciones.
    Consulta las variaciones pertenecientes a productos activos,
    incluyendo su categoría y presentación, y las organiza según
    el orden personalizado definido para el reporte diario de
    producto terminado.

    Los productos normales se muestran primero, respetando el orden
    establecido de productos y presentaciones. Posteriormente se
    muestran los productos no incluidos en el orden personalizado
    y, finalmente, los productos especiales (ML, Y, YML, YV, JP y N),
    agrupados por catálogo y ordenados según sus presentaciones.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar el listado
            de productos terminados.

    Returns:
        HttpResponse: Renderiza el listado de productos terminados
            con sus variaciones ordenadas mediante 'clave_orden'.

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Producción.
        - Solo incluye variaciones de productos activos.
        - Utiliza ORDEN_PRODUCTOS_REPORTE_DIARIO_PT y
          ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT para establecer
          el orden de los productos normales.
        - Utiliza ESPECIALES_REPORTE_DIARIO_PT para identificar
          y ordenar los catálogos especiales.
        - Los productos y presentaciones no definidos en los
          órdenes personalizados reciben una posición secundaria.
        - El ordenamiento se realiza en memoria mediante sort().
    """
    variaciones = list(ProductoVariacion.objects.filter(
        producto__estado=True
    ).select_related(
        'producto', 'producto__categoria_producto', 'presentacion'
    ))

    orden_productos = {nombre.upper(): i for i, nombre in enumerate(ORDEN_PRODUCTOS_REPORTE_DIARIO_PT)}
    orden_presentaciones = {nombre.upper(): i for i, nombre in enumerate(ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT)}
    prefijos = tuple(ESPECIALES_REPORTE_DIARIO_PT.keys())

    def clave_orden(variacion):
        nombre = variacion.producto.nombre.strip().upper()
        presentacion = variacion.presentacion.nombre.strip().upper()
        prefijo = nombre.split(maxsplit=1)[0]
        especial = prefijo in prefijos

        if especial:
            config = ESPECIALES_REPORTE_DIARIO_PT[prefijo]
            presentaciones_especiales = [p.upper() for p in config["presentaciones"]]
            orden_presentacion = presentaciones_especiales.index(presentacion) if presentacion in presentaciones_especiales else 999
            return (2, list(prefijos).index(prefijo), nombre, orden_presentacion, presentacion)

        return (
            0 if nombre in orden_productos else 1,
            orden_productos.get(nombre, 999),
            nombre,
            orden_presentaciones.get(presentacion, 999),
            presentacion
        )
    variaciones.sort(key=clave_orden)

    return render(request, 'Produccion/lista_produccion_productoT.html', {
        'variaciones': variaciones
    })




@login_required
@requiere_roles("Producto Terminado")
def realizar_corte_pt(request):
    """
    Permite registrar un corte de inventario de producto terminado.

    Muestra las variaciones de productos activos ordenadas según
    el catálogo personalizado de productos y presentaciones,
    colocando los productos especiales al final.

    Mediante POST, valida el stock real de cada variación y registra
    un corte con sus respectivos detalles, comparando las cantidades
    reales contra las existencias teóricas del sistema.

    Args:
        request (HttpRequest): Solicitud HTTP para mostrar el formulario
            o registrar un corte de inventario.

    Returns:
        HttpResponse: Renderiza el formulario de corte de inventario.
        HttpResponseRedirect: Redirige al listado de cortes cuando
            el registro se completa correctamente.

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Todas las variaciones deben tener un stock real válido
          y no negativo.
        - El corte y sus detalles se registran en una transacción atómica.
        - El estado inicial es 'correcto' y cambia a 'pendiente'
          si existe alguna diferencia entre el stock real y el teórico.
        - No modifica directamente las existencias de los productos.
    """
    variaciones = list(ProductoVariacion.objects.filter(
        producto__estado=True
    ).select_related('producto', 'presentacion'))

    # Orden personalizado de productos y presentaciones
    orden_productos = {
        nombre.upper(): i for i, nombre in enumerate(ORDEN_PRODUCTOS_REPORTE_DIARIO_PT)
    }
    orden_presentaciones = {
        nombre.upper(): i for i, nombre in enumerate(ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT)
    }
    prefijos_especiales = ("ML ", "Y ", "YML ", "YV ", "JP ", "N ")

    def clave_orden_corte(variacion):
        producto = variacion.producto.nombre.strip().upper()
        presentacion = variacion.presentacion.nombre.strip().upper()
        es_especial = producto.startswith(prefijos_especiales)

        return (
            1 if es_especial else 0,
            orden_productos.get(producto, len(orden_productos)),
            producto if producto not in orden_productos else '',
            orden_presentaciones.get(presentacion, len(orden_presentaciones)),
            presentacion
        )

    variaciones.sort(key=clave_orden_corte)

    if request.method == "POST":
        form = CorteInventarioPTerminadoForm(request.POST)

        if form.is_valid():
            # Validar el stock real de todos los productos
            stocks_reales = {}

            for variacion in variaciones:
                stock_real_str = request.POST.get(f'stock_real_{variacion.id}')

                if stock_real_str is None or stock_real_str == '':
                    messages.error(
                        request,
                        f"No se recibió el stock real de "
                        f"{variacion.producto.nombre} - {variacion.presentacion.nombre}."
                    )
                    return render(request, 'ProductoTerminado/cortes/realizar_corte.html', {
                        'form': form, 'variaciones': variaciones,
                    })

                try:
                    stock_real = Decimal(stock_real_str)
                except (InvalidOperation, ValueError):
                    messages.error(
                        request,
                        f"El stock real de "
                        f"{variacion.producto.nombre} - {variacion.presentacion.nombre} no es válido."
                    )
                    return render(request, 'ProductoTerminado/cortes/realizar_corte.html', {
                        'form': form, 'variaciones': variaciones,
                    })

                if stock_real < Decimal('0'):
                    messages.error(
                        request,
                        f"El stock real de "
                        f"{variacion.producto.nombre} - {variacion.presentacion.nombre} no puede ser negativo."
                    )
                    return render(request, 'ProductoTerminado/cortes/realizar_corte.html', {
                        'form': form, 'variaciones': variaciones,
                    })

                stocks_reales[variacion.id] = stock_real

            # Crear el corte únicamente cuando todos los valores sean válidos
            with transaction.atomic():
                corte = form.save(commit=False)
                corte.usuario = request.user
                corte.fecha = timezone.now()
                corte.estado = 'correcto'
                corte.save()

                requiere_ajuste = False

                for variacion in variaciones:
                    stock_teorico = variacion.stock
                    stock_real = stocks_reales[variacion.id]
                    diferencia = stock_real - stock_teorico
                    ajuste_necesario = diferencia != Decimal('0')

                    if ajuste_necesario:
                        requiere_ajuste = True

                    DetalleCorteInventarioPTerminado.objects.create(
                        corte_inventario=corte,
                        producto_variacion=variacion,
                        stock_teorico=stock_teorico,
                        stock_real=stock_real,
                        diferencia=diferencia,
                        ajuste_necesario=ajuste_necesario
                    )

                if requiere_ajuste:
                    corte.estado = 'pendiente'
                    corte.save()

            messages.success(request, "Corte de inventario registrado correctamente.")
            return redirect('lista_cortes_pt')
        else:
            messages.error(request, "Corrige los errores del formulario.")
    else:
        form = CorteInventarioPTerminadoForm()

    context = {'form': form, 'variaciones': variaciones}
    return render(request, 'ProductoTerminado/cortes/realizar_corte.html', context)





@login_required
@requiere_roles("Producto Terminado")
def lista_cortes_pt(request):
    """
    Muestra el historial de cortes de inventario de producto terminado.

    Consulta todos los cortes registrados, incluyendo la información
    del usuario responsable de cada uno.

    Los resultados se ordenan por fecha descendente, mostrando
    primero los cortes más recientes.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar
            el listado de cortes de inventario.

    Returns:
        HttpResponse: Renderiza el historial de cortes con sus
            respectivos datos y estados.

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Incluye todos los cortes, independientemente de su estado.
        - Utiliza select_related() para obtener la información
          del usuario asociado a cada corte.
    """
    cortes = CorteInventarioPTerminado.objects.all().select_related(
        'usuario'
    ).order_by('-fecha')

    return render(
        request,
        'ProductoTerminado/cortes/lista_cortes.html',
        {'cortes': cortes}
    )



@login_required
@requiere_roles("Producto Terminado")
def ajustar_inventario_pt(request, corte_id):
    """
    Permite consultar y aplicar los ajustes de un corte de inventario.

    Obtiene el corte solicitado y sus detalles, incluyendo los
    productos y presentaciones asociados, organizados mediante
    la función ordenar_detalles_corte_pt().

    Mediante POST, actualiza el stock de las variaciones que presentan
    diferencias, asignándoles la cantidad real registrada en el corte.

    Una vez procesados los detalles, cambia el estado del corte
    a 'ajustado' y muestra un mensaje de confirmación.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar
            o aplicar los ajustes de inventario.
        corte_id (int): Identificador del corte de inventario.

    Returns:
        HttpResponse: Renderiza el detalle del corte con los
            productos y diferencias registradas.
        HttpResponseRedirect: Redirige al listado de cortes
            después de aplicar los ajustes.

    Raises:
        Http404: Si el corte solicitado no existe.

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Solo modifica las variaciones cuya diferencia sea
          distinta de cero.
        - El stock se establece directamente al valor registrado
          en 'stock_real', sin sumar ni restar la diferencia.
        - El estado del corte cambia a 'ajustado' después del POST.
        - No comprueba el estado anterior del corte antes de aplicar
          los ajustes.
    """    
    corte = get_object_or_404(CorteInventarioPTerminado, id=corte_id)

    detalles = ordenar_detalles_corte_pt(
        corte.detallecorteinventariopterminado_set.all().select_related(
            'producto_variacion__producto',
            'producto_variacion__presentacion'
        )
    )

    if request.method == "POST":
        for detalle in detalles:
            if detalle.diferencia != Decimal('0'):
                variacion = detalle.producto_variacion
                variacion.stock = detalle.stock_real
                variacion.save()

        corte.estado = 'ajustado'
        corte.save()

        messages.success(request, "Ajuste realizado correctamente.")
        return redirect('lista_cortes_pt')

    context = {
        'corte': corte,
        'detalles': detalles,
    }
    return render(request, 'ProductoTerminado/cortes/ajuste_inventario.html', context)





@login_required
@requiere_roles("Producto Terminado")
def detalle_corte_pt(request, corte_id):
    """
    Muestra el detalle de un corte de inventario de producto terminado.

    Obtiene el corte solicitado y sus detalles, incluyendo los
    productos y presentaciones asociados a cada variación.

    Organiza los detalles mediante ordenar_detalles_corte_pt()
    antes de enviarlos al template para su visualización.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar el corte.
        corte_id (int): Identificador del corte de inventario.

    Returns:
        HttpResponse: Renderiza el detalle del corte con sus
            productos, presentaciones y cantidades registradas.

    Raises:
        Http404: Si el corte solicitado no existe.

    Notes:
        - Requiere autenticación y el rol Producto Terminado.
        - Permite consultar cortes independientemente de su estado.
        - Utiliza select_related() para obtener los productos
          y presentaciones asociados a cada detalle.
        - No modifica las existencias ni el estado del corte.
    """
    corte = get_object_or_404(CorteInventarioPTerminado, id=corte_id)

    detalles = ordenar_detalles_corte_pt(
        corte.detallecorteinventariopterminado_set.all().select_related(
            'producto_variacion__producto',
            'producto_variacion__presentacion'
        )
    )

    context = {
        'corte': corte,
        'detalles': detalles,
    }
    return render(request, 'ProductoTerminado/cortes/detalle_corte.html', context)




def ordenar_detalles_corte_pt(detalles):
    """
    Ordena los detalles de un corte de inventario de producto terminado.

    Aplica el orden personalizado de productos y presentaciones
    establecido para el reporte diario de producto terminado.

    Los productos normales se muestran primero, respetando el orden
    configurado. Los productos no incluidos en el catálogo de orden
    se organizan alfabéticamente y los productos especiales
    (ML, Y, YML, YV, JP y N) se colocan al final.

    Args:
        detalles (Iterable): Colección de detalles de corte que
            contienen una variación de producto terminado.

    Returns:
        list: Nueva lista de detalles ordenados según el producto,
            la presentación y su clasificación como especial.

    Notes:
        - Utiliza ORDEN_PRODUCTOS_REPORTE_DIARIO_PT para establecer
          el orden personalizado de productos.
        - Utiliza ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT para ordenar
          las presentaciones.
        - Identifica los productos especiales mediante sus prefijos.
        - Ignora diferencias entre mayúsculas y minúsculas, así
          como espacios al inicio y al final de los nombres.
        - Utiliza sorted() y no modifica la colección original.
    """
    orden_productos = {nombre.upper(): i for i, nombre in enumerate(ORDEN_PRODUCTOS_REPORTE_DIARIO_PT)}
    orden_presentaciones = {nombre.upper(): i for i, nombre in enumerate(ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT)}
    prefijos_especiales = ("ML ", "Y ", "YML ", "YV ", "JP ", "N ")

    def clave(detalle):
        variacion = detalle.producto_variacion
        producto = variacion.producto.nombre.strip().upper()
        presentacion = variacion.presentacion.nombre.strip().upper()
        es_especial = producto.startswith(prefijos_especiales)

        return (
            1 if es_especial else 0,
            orden_productos.get(producto, len(orden_productos)),
            producto if producto not in orden_productos else '',
            orden_presentaciones.get(presentacion, len(orden_presentaciones)),
            presentacion
        )

    return sorted(detalles, key=clave)



# PARA EL DASSBOAR
# Graficas prueba#


@api_view(['GET'])
def stock_productos(request):
    data = list(ProductoTerminado.objects.values(
        'nombre', 'stock', 'stock_min'
    ))
    return Response(data)

##Reporte semanal

@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def reporte_salidas_semanales_pt(request):
    """
    Genera un reporte semanal de salidas de producto terminado en formato JSON.

    Consulta las cantidades de productos terminados que salieron durante
    una o varias semanas seleccionadas, agrupándolas por variación
    de producto y presentación.

    Permite filtrar las salidas por destino y, cuando el destino
    es 'opcion1', también por ruta. Los resultados se organizan
    según el orden personalizado de productos y presentaciones.

    Args:
        request (HttpRequest): Solicitud HTTP con los parámetros
            opcionales 'destino', 'ruta' y 'semanas'.

    Returns:
        JsonResponse: Devuelve un objeto JSON con las semanas consultadas,
            el destino, la ruta, los productos y sus cantidades totales,
            además del orden de presentaciones.

    Ejemplo GET:
        ?destino=opcion1&ruta=3&semanas=2026-11-04,2026-11-11

    Estructura JSON:
        {
            "semanas": [{"inicio": "2026-11-04", "fin": "2026-11-10"}],
            "destino": "opcion1",
            "ruta": "3",
            "productos": [
                {
                    "producto_variacion_id": 1,
                    "producto": "PISTACHE",
                    "presentacion": "Chico",
                    "total_salido": 25.0,
                    "grupo": "NORMALES"
                }
            ],
            "orden_presentaciones": ["Minis", "Chico", "Mediano"]
        }

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - Si no se especifican semanas válidas, utiliza la semana
          actual, comenzando el miércoles.
        - Cada semana comprende siete días, de miércoles a martes.
        - Excluye los domingos del cálculo de salidas.
        - Solo considera detalles con cantidades mayores que cero.
        - Los destinos válidos son opcion1, opcion2, opcion3 y opcion4.
        - El filtro de ruta únicamente se aplica para opcion1
          y acepta identificadores del 1 al 11.
        - Agrupa las cantidades mediante Sum('cantidad').
        - Identifica los productos especiales por sus prefijos
          ML, Y, YML, YV, JP y N.
        - Devuelve las cantidades totales convertidas a float.
        - No modifica las existencias ni los registros de salidas.
    """
    destino = request.GET.get('destino', 'todos')
    destinos_validos = {'opcion1', 'opcion2', 'opcion3', 'opcion4'}
    if destino not in destinos_validos: destino = 'todos'

    ruta_param = request.GET.get('ruta', 'todas')
    ruta_id = int(ruta_param) if ruta_param.isdigit() and 1 <= int(ruta_param) <= 11 else None
    semanas = []
    for fecha_str in request.GET.get('semanas', '').split(','):
        try: semanas.append(datetime.strptime(fecha_str, '%Y-%m-%d').date())
        except ValueError: continue

    if not semanas:
        hoy = now().date()
        semanas = [hoy - timedelta(days=(hoy.weekday() - 2) % 7)]

    filtro_semanas = Q()
    for inicio in semanas:
        filtro_semanas |= Q(salida_p_terminado__fecha_salida__date__range=(inicio, inicio + timedelta(days=6))) & ~Q(salida_p_terminado__fecha_salida__date=inicio + timedelta(days=4))

    salidas = DetalleSalidaPTerminado.objects.filter(filtro_semanas, cantidad__gt=0)
    if destino in destinos_validos:
        salidas = salidas.filter(salida_p_terminado__destino=destino)
    if destino == 'opcion1' and ruta_id is not None:
        salidas = salidas.filter(salida_p_terminado__ruta_id=ruta_id)

    orden_productos = [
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
    orden_presentaciones = [
        "Minis", "Chico", "Mediano", "Grande", "125g", "250g",
        "500g", "1kg", "Kiosko", "Grande 150g", "Grande 140g", "Pieza"
    ]
    prefijos_especiales = ["ML ", "Y ", "YML ", "YV ", "JP ", "N "]
    mapa_productos = {nombre.upper(): i for i, nombre in enumerate(orden_productos)}
    mapa_presentaciones = {nombre.upper(): i for i, nombre in enumerate(orden_presentaciones)}

    productos = salidas.values(
        'producto_variacion_id',
        'producto_variacion__producto__nombre',
        'producto_variacion__presentacion__nombre'
    ).annotate(total_salidas=Sum('cantidad'))

    datos = []
    for item in productos:
        nombre = (item['producto_variacion__producto__nombre'] or '').strip()
        presentacion = (item['producto_variacion__presentacion__nombre'] or '').strip()
        nombre_mayus = nombre.upper()
        grupo = next((prefijo.strip() for prefijo in prefijos_especiales if nombre_mayus.startswith(prefijo)), 'NORMALES')
        datos.append({
            'producto_variacion_id': item['producto_variacion_id'],
            'producto': nombre,
            'presentacion': presentacion,
            'total_salido': float(item['total_salidas']),
            'grupo': grupo
        })

    datos.sort(key=lambda item: (
        mapa_productos.get(item['producto'].upper(), len(orden_productos)),
        item['producto'].upper() if item['producto'].upper() not in mapa_productos else '',
        mapa_presentaciones.get(item['presentacion'].upper(), len(orden_presentaciones)),
        item['presentacion'].upper()
    ))

    return JsonResponse({
        'semanas': [{'inicio': str(fecha), 'fin': str(fecha + timedelta(days=6))} for fecha in semanas],
        'destino': destino,
        'ruta': ruta_param if destino == 'opcion1' else 'todas',
        'productos': datos,
        'orden_presentaciones': orden_presentaciones
    })


@login_required
@requiere_roles("Producto Terminado","Recursos Humanos")
def detalle_salida_semanal_pt(request, producto_variacion_id):
    """
    Obtiene el desglose semanal de salidas de una variación de producto terminado.

    Consulta las salidas registradas durante una o varias semanas,
    agrupando las cantidades por repartidor y día de la semana.
    Permite filtrar por destino y ruta, excluyendo los domingos.

    Args:
        request (HttpRequest): Solicitud HTTP con los parámetros
            opcionales 'destino', 'ruta' y 'semanas'.
        producto_variacion_id (int): Identificador de la variación
            de producto terminado que se desea consultar.

    Returns:
        JsonResponse: Devuelve el identificador de la variación,
            las semanas consultadas, el destino y las cantidades
            distribuidas por repartidor y día.

    Ejemplo GET:
        ?destino=opcion1&ruta=3&semanas=2026-11-04,2026-11-11

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - Si no se especifican semanas válidas, utiliza la actual,
          comenzando el miércoles.
        - Cada semana comprende siete días, de miércoles a martes.
        - Excluye los domingos y las cantidades menores o iguales a cero.
        - Solo incluye salidas asociadas a rutas con un usuario asignado.
        - Agrupa las cantidades por repartidor y calcula su total.
        - No modifica las existencias ni los registros de salidas.
    """
    destino = request.GET.get('destino', 'opcion1')
    destinos_validos = {'opcion1', 'opcion2', 'opcion3', 'opcion4'}

    if destino not in destinos_validos:
        destino = 'opcion1'

    ruta_param = request.GET.get('ruta', 'todas')
    ruta_id = int(ruta_param) if ruta_param.isdigit() and 1 <= int(ruta_param) <= 11 else None
    semanas_param = request.GET.get('semanas', '')
    semanas = []

    if semanas_param:
        for fecha_str in semanas_param.split(','):
            try:
                fecha = datetime.strptime(fecha_str, '%Y-%m-%d').date()
                semanas.append(fecha)
            except ValueError:
                continue

    # Si no hay semanas, usar la actual
    if not semanas:
        hoy = now().date()
        dias_desde_miercoles = (hoy.weekday() - 2) % 7
        inicio_semana = hoy - timedelta(days=dias_desde_miercoles)
        semanas = [inicio_semana]

    # Construir filtro para todas las semanas
    filtros_semana = []

    for inicio_semana in semanas:
        fin_semana = inicio_semana + timedelta(days=6)
        domingo = inicio_semana + timedelta(days=4)

        filtros_semana.append(
            Q(salida_p_terminado__fecha_salida__date__range=(inicio_semana, fin_semana)) &
            ~Q(salida_p_terminado__fecha_salida__date=domingo)
        )

    filtro_semanas = filtros_semana[0]

    for filtro in filtros_semana[1:]:
        filtro_semanas |= filtro

    detalles = DetalleSalidaPTerminado.objects.filter(
        Q(producto_variacion_id=producto_variacion_id) &
        filtro_semanas &
        Q(salida_p_terminado__destino=destino) &
        Q(cantidad__gt=0)
    ).select_related('salida_p_terminado__ruta__usuario')

    if ruta_id is not None:
        detalles = detalles.filter(salida_p_terminado__ruta_id=ruta_id)

    repartidores = {}

    for detalle in detalles:
        salida = detalle.salida_p_terminado
        fecha = salida.fecha_salida.date()
        repartidor = None

        if salida.ruta and salida.ruta.usuario:
            repartidor = salida.ruta.usuario

        if repartidor is None:
            continue

        repartidor_id = repartidor.id

        if repartidor_id not in repartidores:
            repartidores[repartidor_id] = {
                'repartidor_id': repartidor_id,
                'repartidor': repartidor.get_full_name() or repartidor.username,
                'miercoles': 0,
                'jueves': 0,
                'viernes': 0,
                'sabado': 0,
                'lunes': 0,
                'martes': 0,
                'total': 0,
            }

        cantidad = float(detalle.cantidad)
        dia_semana = fecha.weekday()

        if dia_semana == 2:
            repartidores[repartidor_id]['miercoles'] += cantidad
        elif dia_semana == 3:
            repartidores[repartidor_id]['jueves'] += cantidad
        elif dia_semana == 4:
            repartidores[repartidor_id]['viernes'] += cantidad
        elif dia_semana == 5:
            repartidores[repartidor_id]['sabado'] += cantidad
        elif dia_semana == 0:
            repartidores[repartidor_id]['lunes'] += cantidad
        elif dia_semana == 1:
            repartidores[repartidor_id]['martes'] += cantidad

        repartidores[repartidor_id]['total'] += cantidad

    return JsonResponse({
        'producto_variacion_id': producto_variacion_id,
        'semanas': [
            {'inicio': str(fecha), 'fin': str(fecha + timedelta(days=6))}
            for fecha in semanas
        ],
        'destino': destino,
        'repartidores': list(repartidores.values()),
    })



@login_required
@requiere_roles("Producto Terminado","Recursos Humanos")
def resumen_destinos_salida_semanal_pt(request, producto_variacion_id):
    """
    Genera un resumen semanal de salidas de producto terminado por destino.

    Consulta las cantidades registradas de una variación de producto
    durante una o varias semanas, agrupándolas por destino y fecha.
    Distribuye las cantidades entre los días de operación y calcula
    los totales por destino, por día y el total general.

    Args:
        request (HttpRequest): Solicitud HTTP con el parámetro
            opcional 'semanas', que contiene fechas separadas por comas.
        producto_variacion_id (int): Identificador de la variación
            de producto terminado que se desea consultar.

    Returns:
        JsonResponse: Devuelve las semanas consultadas, las cantidades
            por destino y día, los totales diarios y el total general.

    Ejemplo GET:
        ?semanas=2026-11-04,2026-11-11

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - Si no se especifican semanas válidas, utiliza la actual,
          comenzando el miércoles.
        - Cada semana comprende siete días, de miércoles a martes.
        - Excluye los domingos y las cantidades menores o iguales a cero.
        - Agrupa las salidas por destino y fecha mediante Sum().
        - Los destinos son Ruta, Mitsu, Maestro y Otros.
        - Las cantidades se convierten a float para calcular los totales.
        - No modifica las existencias ni los registros de salidas.
    """
    semanas_param = request.GET.get('semanas', '')
    semanas = []

    if semanas_param:
        for fecha_str in semanas_param.split(','):
            try:
                fecha = datetime.strptime(fecha_str, '%Y-%m-%d').date()
                semanas.append(fecha)
            except ValueError:
                continue

    # Si no hay semanas seleccionadas, usar la actual
    if not semanas:
        hoy = now().date()
        dias_desde_miercoles = (hoy.weekday() - 2) % 7
        inicio_semana = hoy - timedelta(days=dias_desde_miercoles)
        semanas = [inicio_semana]

    # Construir filtros de semanas, excluyendo domingos
    filtros_semana = []

    for inicio_semana in semanas:
        fin_semana = inicio_semana + timedelta(days=6)
        domingo = inicio_semana + timedelta(days=4)

        filtros_semana.append(
            Q(salida_p_terminado__fecha_salida__date__range=(inicio_semana, fin_semana)) &
            ~Q(salida_p_terminado__fecha_salida__date=domingo)
        )

    filtro_semanas = filtros_semana[0]

    for filtro in filtros_semana[1:]:
        filtro_semanas |= filtro

    detalles = DetalleSalidaPTerminado.objects.filter(
        Q(producto_variacion_id=producto_variacion_id) &
        filtro_semanas &
        Q(cantidad__gt=0)
    ).values(
        'salida_p_terminado__destino',
        'salida_p_terminado__fecha_salida__date'
    ).annotate(total=Sum('cantidad'))

    dias = ['miercoles', 'jueves', 'viernes', 'sabado', 'lunes', 'martes']

    nombres_destinos = {
        'opcion1': 'Ruta',
        'opcion2': 'Mitsu',
        'opcion3': 'Maestro',
        'opcion4': 'Otros'
    }

    destinos = {}

    for codigo, nombre in nombres_destinos.items():
        destinos[codigo] = {
            'nombre': nombre,
            **{dia: 0 for dia in dias},
            'total': 0
        }

    dias_por_weekday = {
        2: 'miercoles',
        3: 'jueves',
        4: 'viernes',
        5: 'sabado',
        0: 'lunes',
        1: 'martes'
    }

    for item in detalles:
        codigo = item['salida_p_terminado__destino']
        fecha = item['salida_p_terminado__fecha_salida__date']

        if codigo not in destinos or fecha is None:
            continue

        dia = dias_por_weekday.get(fecha.weekday())

        if not dia:
            continue

        cantidad = float(item['total'])
        destinos[codigo][dia] += cantidad
        destinos[codigo]['total'] += cantidad

    totales_dias = {
        dia: sum(destino[dia] for destino in destinos.values())
        for dia in dias
    }

    total_general = sum(destino['total'] for destino in destinos.values())

    return JsonResponse({
        'producto_variacion_id': producto_variacion_id,
        'semanas': [
            {'inicio': str(fecha), 'fin': str(fecha + timedelta(days=6))}
            for fecha in semanas
        ],
        'destinos': list(destinos.values()),
        'totales_dias': totales_dias,
        'total': total_general
    })




@login_required
@requiere_roles("Producto Terminado","Recursos Humanos")
def semanas_disponibles_salidas_pt(request):
    """
    Obtiene las semanas operativas disponibles con salidas de producto terminado.

    Identifica la primera salida registrada con cantidad positiva y
    recorre las semanas desde esa fecha hasta la semana actual.
    Solo incluye aquellas semanas que contienen movimientos válidos,
    excluyendo los domingos.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar las
            semanas disponibles.

    Returns:
        JsonResponse: Devuelve una lista de semanas con sus fechas
            de inicio, fin y año correspondiente.

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - La semana operativa comprende de miércoles a martes.
        - Solo considera detalles con cantidades mayores que cero.
        - Excluye los movimientos registrados en domingo.
        - Si no existen salidas, devuelve una lista vacía.
        - Las semanas se presentan de la más reciente a la más antigua.
        - No modifica los registros ni las existencias de inventario.
    """
    primer_detalle = DetalleSalidaPTerminado.objects.filter(
        cantidad__gt=0
    ).order_by('salida_p_terminado__fecha_salida').first()

    if not primer_detalle:
        return JsonResponse({'semanas': []})

    primera_fecha = primer_detalle.salida_p_terminado.fecha_salida.date()
    hoy = now().date()

    # =========================================================
    # SEMANA OPERATIVA ACTUAL
    # Miércoles -> Martes
    # =========================================================
    dias_desde_miercoles = (hoy.weekday() - 2) % 7
    inicio_semana_actual = hoy - timedelta(days=dias_desde_miercoles)

    # =========================================================
    # PRIMERA SEMANA CONSIDERADA
    # =========================================================
    dias_desde_miercoles = (primera_fecha.weekday() - 2) % 7
    fecha_semana = primera_fecha - timedelta(days=dias_desde_miercoles)
    semanas = []

    # =========================================================
    # RECORRER SEMANAS
    # =========================================================
    while fecha_semana <= inicio_semana_actual:
        fin_semana = fecha_semana + timedelta(days=6)
        domingo = fecha_semana + timedelta(days=4)

        tiene_movimientos = DetalleSalidaPTerminado.objects.filter(
            salida_p_terminado__fecha_salida__date__range=(fecha_semana, fin_semana),
            cantidad__gt=0
        ).exclude(
            salida_p_terminado__fecha_salida__date=domingo
        ).exists()

        if tiene_movimientos:
            semanas.append({
                'inicio': str(fecha_semana),
                'fin': str(fin_semana),
                'anio': fecha_semana.year,
            })

        fecha_semana += timedelta(days=7)

    # Más reciente primero
    semanas.reverse()

    return JsonResponse({'semanas': semanas})


@login_required
@requiere_roles("Producto Terminado","Recursos Humanos")
def reporte_salidas_semanales_pt_html(request):
    """
    Muestra la página del reporte semanal de salidas de producto terminado.

    Renderiza el template correspondiente al reporte de salidas
    semanales, donde se presenta la interfaz para consultar
    la información de los movimientos de producto terminado.

    Args:
        request (HttpRequest): Solicitud HTTP para acceder
            a la página del reporte semanal.

    Returns:
        HttpResponse: Renderiza el template
            'ProductoTerminado/salidas/reporte_salidas_semanales.html'.

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - Esta vista únicamente renderiza el template.
        - No realiza consultas a la base de datos directamente.
        - No modifica las existencias ni los registros de salidas.
    """
    return render(
        request,
        'ProductoTerminado/salidas/reporte_salidas_semanales.html'
    )

#Reporte diario

@login_required
@requiere_roles("Administrador", "Producto Terminado", "Recursos Humanos")
def reporte_diario_pt_html(request):
    """
    Muestra la página del reporte diario de producto terminado.

    Renderiza el template correspondiente al reporte diario,
    proporcionando la fecha actual como valor predeterminado
    para la consulta de información.

    Args:
        request (HttpRequest): Solicitud HTTP para acceder
            a la página del reporte diario.

    Returns:
        HttpResponse: Renderiza el reporte diario de producto terminado
            con la fecha actual en el contexto 'fecha_actual'.

    Notes:
        - Requiere autenticación y el rol Administrador,
          Producto Terminado o Recursos Humanos.
        - Obtiene la fecha actual mediante timezone.localdate().
        - La fecha se proporciona en formato ISO (YYYY-MM-DD).
        - Esta vista únicamente renderiza el template.
        - No modifica las existencias ni los registros de inventario.
    """
    return render(request, "ProductoTerminado/reportes/reporte_diario_pt.html", {
        "fecha_actual": timezone.localdate().isoformat()
    })

ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT = [
    "Minis", "Chico", "Mediano", "Grande", "125g", "250g",
    "500g", "1kg", "Kiosko", "Grande 150g", "Grande 140g", "Pieza"
]

ORDEN_PRODUCTOS_REPORTE_DIARIO_PT = [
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
ESPECIALES_REPORTE_DIARIO_PT = {
    "ML": {
        "nombre": "Mega Lupita",
        "presentaciones": ["250g", "230g", "60g", "50g", "150g", "40g"]
    },
    "Y": {
        "nombre": "Yeos",
        "presentaciones": ["200g", "180g", "150g", "120g", "60g", "220g", "250g", "100g", "700g", "650g"]
    },
    "YML": {
        "nombre": "Super la merced",
        "presentaciones": ["20g", "70g", "80g", "60g", "65g", "100g", "50g", "45g", "40g", "200g", "150g", "180g", "220g", "500g"]
    },
    "YV": {
        "nombre": "Yeos Victoria",
        "presentaciones": ["200g", "180g", "150g", "220g", "60g", "100g", "250g", "700g", "650g"]
    },
    "JP": {
        "nombre": "Juaquin Perez",
        "presentaciones": ["750g", "250g", "150g"]
    },
    "N": {
        "nombre": "Norma",
        "presentaciones": ["620g", "600g"]
    }
}



@login_required
@requiere_roles("Producto Terminado", "Recursos Humanos")
def reporte_diario_pt_datos(request):
    """
    Genera los datos del reporte diario de producto terminado en formato JSON.

    Consulta las entradas o salidas registradas en una fecha específica,
    permitiendo filtrar las salidas por destino y separar los productos
    normales de los catálogos especiales.

    Agrupa las cantidades por producto y presentación, consulta el stock
    actual de las variaciones y calcula los totales correspondientes.

    Args:
        request (HttpRequest): Solicitud HTTP con los parámetros
            opcionales 'fecha', 'movimiento', 'destino',
            'tipo_producto' y 'especial'.

    Returns:
        JsonResponse: Devuelve los productos, cantidades por presentación,
            existencias actuales, variaciones existentes y totales.
        JsonResponse: Devuelve un error HTTP 400 cuando alguno de los
            parámetros obligatorios de validación es incorrecto.

    Ejemplo GET:
        ?fecha=2026-11-14&movimiento=salidas&destino=general&tipo_producto=normal

    Notes:
        - Requiere autenticación y el rol Producto Terminado
          o Recursos Humanos.
        - Permite consultar entradas y salidas de producto terminado.
        - El filtro de destino únicamente se aplica a las salidas.
        - Los productos especiales se identifican mediante
          ESPECIALES_REPORTE_DIARIO_PT.
        - Utiliza los órdenes personalizados de productos
          y presentaciones del reporte diario.
        - Solo incluye productos con movimientos registrados
          y presentaciones permitidas para el catálogo.
        - Consulta el stock actual sin modificarlo.
        - Las cantidades y existencias se devuelven como float.
    """
    fecha_texto = request.GET.get("fecha", timezone.localdate().isoformat())
    movimiento = request.GET.get("movimiento", "salidas")
    destino = request.GET.get("destino", "general")
    tipo_producto = request.GET.get("tipo_producto", "normal")
    especial_codigo = request.GET.get("especial", "ML")

    try:
        fecha = datetime.strptime(fecha_texto, "%Y-%m-%d").date()
    except ValueError:
        return JsonResponse({"error": "Formato de fecha inválido."}, status=400)

    if movimiento not in ("salidas", "entradas"):
        return JsonResponse({"error": "Movimiento inválido."}, status=400)

    destinos_validos = {"general", "opcion1", "opcion2", "opcion3", "opcion4"}
    if movimiento == "salidas" and destino not in destinos_validos:
        return JsonResponse({"error": "Destino inválido."}, status=400)

    if tipo_producto not in ("normal", "especial"):
        return JsonResponse({"error": "Tipo de producto inválido."}, status=400)

    if tipo_producto == "especial":
        if especial_codigo not in ESPECIALES_REPORTE_DIARIO_PT:
            return JsonResponse({"error": "Tienda especial inválida."}, status=400)

        especial = ESPECIALES_REPORTE_DIARIO_PT[especial_codigo]
        presentaciones = especial["presentaciones"]
        nombre_especial = especial["nombre"]
    else:
        especial_codigo = None
        nombre_especial = None
        presentaciones = ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT

    if movimiento == "entradas":
        detalles = DetalleEntradaPTerminado.objects.filter(
            entrada_p_terminado__fecha_entrada__date=fecha
        )
    else:
        detalles = DetalleSalidaPTerminado.objects.filter(
            salida_p_terminado__fecha_salida__date=fecha
        )
        if destino != "general":
            detalles = detalles.filter(salida_p_terminado__destino=destino)

    # Separación entre productos normales y especiales.
    if tipo_producto == "especial":
        detalles = detalles.filter(
            producto_variacion__producto__nombre__startswith=f"{especial_codigo} "
        )
    else:
        filtro_especiales = Q()
        for codigo in ESPECIALES_REPORTE_DIARIO_PT:
            filtro_especiales |= Q(
                producto_variacion__producto__nombre__startswith=f"{codigo} "
            )
        detalles = detalles.exclude(filtro_especiales)

    movimientos = detalles.values(
        "producto_variacion__producto_id",
        "producto_variacion__producto__nombre",
        "producto_variacion__presentacion__nombre"
    ).annotate(total=Sum("cantidad")).order_by()

    mapa_productos = {}
    cero = Decimal("0.00")

    for movimiento_item in movimientos:
        producto_id = movimiento_item["producto_variacion__producto_id"]
        nombre_producto = movimiento_item["producto_variacion__producto__nombre"]
        nombre_presentacion = movimiento_item["producto_variacion__presentacion__nombre"]
        cantidad = movimiento_item["total"] or cero

        if nombre_presentacion not in presentaciones:
            continue

        if producto_id not in mapa_productos:
            mapa_productos[producto_id] = {
                "id": producto_id,
                "producto": nombre_producto,
                "cantidades": {p: cero for p in presentaciones},
                "total": cero
            }

        mapa_productos[producto_id]["cantidades"][nombre_presentacion] += cantidad
        mapa_productos[producto_id]["total"] += cantidad

    indice_productos = {
        nombre.strip().upper(): indice
        for indice, nombre in enumerate(ORDEN_PRODUCTOS_REPORTE_DIARIO_PT)
    }

    def clave_orden_producto(item):
        nombre = item["producto"].strip().upper()

        if tipo_producto == "especial":
            prefijo = f"{especial_codigo} "
            if nombre.startswith(prefijo):
                nombre = nombre[len(prefijo):].strip()

        return (
            indice_productos.get(nombre, len(indice_productos)),
            nombre
        )

    productos_ordenados = sorted(mapa_productos.values(), key=clave_orden_producto)

    stocks = {
        (variacion.producto_id, variacion.presentacion.nombre): variacion.stock
        for variacion in ProductoVariacion.objects.select_related(
            "presentacion"
        ).filter(producto_id__in=mapa_productos.keys())
    }

    totales_presentaciones = {p: cero for p in presentaciones}
    total_general = cero
    filas = []

    for producto in productos_ordenados:
        cantidades = [float(producto["cantidades"][p]) for p in presentaciones]

        for presentacion in presentaciones:
            totales_presentaciones[presentacion] += producto["cantidades"][presentacion]

        total_general += producto["total"]

        filas.append({
            "id": producto["id"],
            "producto": producto["producto"],
            "cantidades": cantidades,
            "stocks": [
                float(stocks.get((producto["id"], p), cero))
                for p in presentaciones
            ],
            "variaciones_existentes": [
                (producto["id"], p) in stocks
                for p in presentaciones
            ],
            "total": float(producto["total"])
        })

    return JsonResponse({
        "fecha": fecha.isoformat(),
        "movimiento": movimiento,
        "destino": destino if movimiento == "salidas" else None,
        "tipo_producto": tipo_producto,
        "especial": especial_codigo,
        "nombre_especial": nombre_especial,
        "presentaciones": presentaciones,
        "productos": filas,
        "totales_presentaciones": [
            float(totales_presentaciones[p]) for p in presentaciones
        ],
        "total_general": float(total_general)
    })



def identificar_ruta_salida(salida):
    """
    Identifica la ruta de una salida de producto terminado.

    Reconoce las rutas 8 y 9 cuando están asignadas directamente
    en 'opcion1'. Para 'opcion4', identifica rutas en la nota
    mediante formatos como Ruta 2, Ruta 02, R 2, R2 o R. 2.

    Devuelve None si no encuentra una ruta única.
    """
    if salida.destino == "opcion1":
        return salida.ruta_id if salida.ruta_id in (8, 9) else None

    if salida.destino != "opcion4":
        return None

    nota = salida.nota or ""
    coincidencias = re.findall(
        r"\b(?:ruta|r\.?)\s*0?(1[01]|[1-9])\b",
        nota,
        re.IGNORECASE
    )
    rutas = set(map(int, coincidencias))

    if len(rutas) == 1:
        return rutas.pop()

    return None



def identificar_ruta_reporte(salida):
    """
    Identifica la ruta correspondiente a una salida para el reporte.

    - opcion1: reconoce las rutas 8 y 9 asignadas directamente.
    - opcion4: busca rutas del 1 al 11 dentro de la nota.
    - Acepta Ruta 2, Ruta 02, R 2, R2 y R. 2.
    - Mantiene las validaciones contra referencias ambiguas.
    - Excluye la ruta 8 cuando procede de Otros.
    - Permite la ruta 9 desde Otros para registros históricos.
    """
    if salida.destino == "opcion1":
        return salida.ruta_id if salida.ruta_id in (8, 9) else None

    if salida.destino != "opcion4":
        return None

    nota = salida.nota or ""
    patron_ruta = r"\b(?:ruta|r\.?)\s*0?(1[01]|[1-9])\b"

    rutas = {int(n) for n in re.findall(patron_ruta, nota, re.IGNORECASE)}

    if re.search(r"\brutas?\b", nota, re.IGNORECASE) and re.search(r"\b(?:son|cada)\b", nota, re.IGNORECASE):
        return None

    if re.search(r"\b(?:ruta|r\.?)\s*(?:que\s+son\s+la\s+)?\d+\s*,\s*\d+", nota, re.IGNORECASE):
        return None

    if len(rutas) != 1:
        return None

    numero = next(iter(rutas))
    return numero if numero != 8 else None



def obtener_datos_reporte_rutas(inicio, fin):
    """
    Obtiene y organiza los datos de salidas de producto terminado por ruta.

    Consulta las salidas registradas dentro de un rango de fechas,
    identifica la ruta correspondiente y agrupa las cantidades
    de productos por presentación y categoría.

    Args:
        inicio (date): Fecha inicial del período de consulta.
        fin (date): Fecha final del período de consulta.

    Returns:
        tuple: Contiene dos elementos:
            - resultado (dict): Información agrupada por las rutas 1 a 11,
              incluyendo productos normales, especiales, cantidades
              por presentación y totales correspondientes.
            - sin_identificar (list): Identificadores de las salidas
              con destino 'opcion4' cuya ruta no pudo determinarse.

    Notes:
        - El rango de fechas incluye ambos extremos.
        - Solo consulta salidas con destino 'opcion1' u 'opcion4'.
        - Identifica las rutas mediante identificar_ruta_reporte().
        - Agrupa las cantidades utilizando Sum().
        - Organiza los productos normales y especiales por separado.
        - Respeta el orden configurado de productos y presentaciones.
        - Calcula los totales por producto, presentación y grupo.
        - Incluye las rutas del 1 al 11, aunque no tengan movimientos.
        - Las salidas sin ruta identificada no se incluyen en los totales.
        - No modifica las existencias ni los registros de salidas.
    """
    salidas = SalidaPTerminado.objects.filter(
        fecha_salida__date__range=(inicio, fin),
        destino__in=["opcion1", "opcion4"]
    ).values("id", "destino", "ruta_id", "nota")

    rutas_salidas = {n: [] for n in range(1, 12)}
    sin_identificar = []

    for salida in salidas:
        class SalidaTemporal:
            pass
        obj = SalidaTemporal()
        obj.destino = salida["destino"]
        obj.ruta_id = salida["ruta_id"]
        obj.nota = salida["nota"]
        numero = identificar_ruta_reporte(obj)
        if numero:
            rutas_salidas[numero].append(salida["id"])
        elif salida["destino"] == "opcion4":
            sin_identificar.append(salida["id"])

    ids = [id_salida for lista in rutas_salidas.values() for id_salida in lista]
    detalles = DetalleSalidaPTerminado.objects.filter(
        salida_p_terminado_id__in=ids
    ).values(
        "salida_p_terminado_id",
        "producto_variacion__producto__nombre",
        "producto_variacion__presentacion__nombre"
    ).annotate(cantidad_total=Sum("cantidad"))

    indice = {nombre.upper(): i for i, nombre in enumerate(ORDEN_PRODUCTOS_REPORTE_DIARIO_PT)}
    datos = {n: defaultdict(lambda: defaultdict(lambda: Decimal("0"))) for n in range(1, 12)}
    ruta_por_salida = {sid: n for n, lista in rutas_salidas.items() for sid in lista}

    for detalle in detalles:
        ruta = ruta_por_salida[detalle["salida_p_terminado_id"]]
        nombre = detalle["producto_variacion__producto__nombre"]
        presentacion = detalle["producto_variacion__presentacion__nombre"]
        datos[ruta][nombre][presentacion] += detalle["cantidad_total"] or Decimal("0")

    resultado = {}
    for ruta in range(1, 12):
        grupos = []
        configuraciones = [("Normal", None, ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT)]
        configuraciones += [(v["nombre"], k, v["presentaciones"]) for k, v in ESPECIALES_REPORTE_DIARIO_PT.items()]

        for titulo, prefijo, presentaciones in configuraciones:
            productos = []
            for nombre, cantidades in datos[ruta].items():
                codigo = next((c for c in ESPECIALES_REPORTE_DIARIO_PT if nombre.upper().startswith(c + " ")), None)
                if codigo != prefijo:
                    continue
                valores = [cantidades[p] for p in presentaciones]
                if not any(valores):
                    continue
                nombre_orden = nombre[len(prefijo)+1:] if prefijo else nombre
                productos.append({"nombre": nombre, "valores": valores, "total": sum(valores), "orden": indice.get(nombre_orden.upper(), len(indice))})

            productos.sort(key=lambda p: (p["orden"], p["nombre"]))
            if productos:
                grupos.append({
                    "titulo": titulo,
                    "presentaciones": presentaciones,
                    "productos": productos,
                    "totales": [sum(p["valores"][i] for p in productos) for i in range(len(presentaciones))],
                    "total": sum(p["total"] for p in productos)
                })
        resultado[ruta] = grupos

    return resultado, sin_identificar


@login_required
@requiere_roles("Administrador", "Producto Terminado", "Recursos Humanos")
def reporte_semanal_rutas_html(request):
    """
    Muestra la página del reporte semanal de salidas por ruta.

    Renderiza el template correspondiente al reporte de rutas
    de producto terminado, proporcionando un rango de fechas
    predeterminado para consultar y generar el reporte.

    Args:
        request (HttpRequest): Solicitud HTTP para acceder
            a la página del reporte semanal por rutas.

    Returns:
        HttpResponse: Renderiza el template del reporte semanal
            con las fechas inicial y final en el contexto.

    Notes:
        - Requiere autenticación y el rol Administrador,
          Producto Terminado o Recursos Humanos.
        - Utiliza timezone.localdate() para obtener la fecha actual.
        - Establece como fecha inicial seis días antes de la actual.
        - Establece como fecha final la fecha actual.
        - Proporciona las fechas en formato ISO (YYYY-MM-DD).
        - El rango predeterminado comprende siete días naturales,
          sin ajustarse necesariamente a la semana operativa.
        - Esta vista únicamente renderiza el template.
        - No modifica las existencias ni los registros de salidas.
    """
    hoy = timezone.localdate()
    return render(request, "ProductoTerminado/reportes/reporte_semanal_rutas.html", {
        "fecha_inicio": (hoy - timedelta(days=6)).isoformat(),
        "fecha_fin": hoy.isoformat()
    })


@login_required
@requiere_roles("Administrador", "Producto Terminado", "Recursos Humanos")
def reporte_semanal_rutas_pdf(request):
    """
    Genera y descarga el reporte de salidas de producto terminado por ruta en PDF.

    Consulta las salidas registradas dentro de un rango de fechas,
    organiza los productos por ruta, categoría y presentación,
    y genera un documento PDF con las cantidades y totales correspondientes.

    Args:
        request (HttpRequest): Solicitud HTTP que contiene los parámetros
            GET 'inicio' y 'fin', con formato YYYY-MM-DD.

    Returns:
        HttpResponse: Archivo PDF descargable con el reporte de salidas
            correspondiente al período seleccionado.
        HttpResponseBadRequest: Respuesta HTTP 400 cuando las fechas
            son inválidas o la fecha inicial es posterior a la final.

    Ejemplo GET:
        ?inicio=2026-11-04&fin=2026-11-10

    Notes:
        - Requiere autenticación y el rol Administrador,
          Producto Terminado o Recursos Humanos.
        - Obtiene los datos mediante obtener_datos_reporte_rutas().
        - Genera el documento en formato A3 vertical.
        - Incluye las rutas del 1 al 11, cada una en una nueva página.
        - Separa los productos normales y especiales según su configuración.
        - Muestra las cantidades por presentación y los totales por grupo.
        - Indica cuando una ruta no tiene salidas registradas.
        - Agrega una sección para las salidas de Otros cuya ruta
          no pudo identificarse, sin incluirlas en los totales.
        - Utiliza ReportLab para construir el documento en memoria.
        - El archivo se descarga con el nombre
          'salidas_rutas_<inicio>_<fin>.pdf'.
        - No modifica las existencias ni los registros de salidas.
    """
    try:
        inicio = datetime.strptime(request.GET["inicio"], "%Y-%m-%d").date()
        fin = datetime.strptime(request.GET["fin"], "%Y-%m-%d").date()
    except (KeyError, ValueError):
        return HttpResponseBadRequest("Fechas inválidas.")
    if inicio > fin:
        return HttpResponseBadRequest("La fecha inicial no puede ser posterior a la final.")

    datos, sin_identificar = obtener_datos_reporte_rutas(inicio, fin)
    buffer = io.BytesIO()
    #documento = SimpleDocTemplate(buffer, pagesize=landscape(A3), rightMargin=12*mm, leftMargin=12*mm, topMargin=14*mm, bottomMargin=14*mm)
    documento = SimpleDocTemplate(buffer, pagesize=A3, rightMargin=10*mm, leftMargin=10*mm, topMargin=14*mm, bottomMargin=14*mm)
    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle("TituloRuta", parent=estilos["Heading2"], fontSize=13, spaceAfter=10)
    celda = ParagraphStyle("CeldaRuta", fontSize=7, leading=9)
    celda_encabezado = ParagraphStyle("CeldaEncabezadoRuta", parent=celda, textColor=colors.white, fontName="Helvetica-Bold")
    elementos = [
        Paragraph("OSMIT - REPORTE SEMANAL DE SALIDAS POR RUTA", estilos["Title"]),
        Paragraph(f"Periodo: {inicio:%d/%m/%Y} al {fin:%d/%m/%Y}", estilos["Normal"]),
        Spacer(1, 12)
    ]

    def numero(valor):
        return f"{valor:,.2f}".rstrip("0").rstrip(".")

    for ruta in range(1, 12):
        if ruta > 1:
            elementos.append(PageBreak())
        elementos.append(Paragraph(f"RUTA {ruta}", titulo))
        grupos = datos[ruta]
        if not grupos:
            elementos.append(Paragraph("Sin salidas registradas en este periodo.", estilos["Normal"]))
            continue

        for grupo in grupos:
            elementos.append(Paragraph(f"Productos: {escape(grupo['titulo'])}", estilos["Heading3"]))
            encabezado = ["Producto"] + grupo["presentaciones"] + ["Total"]
            filas = [[Paragraph(escape(str(h)), celda_encabezado) for h in encabezado]]

            for producto in grupo["productos"]:
                filas.append(
                    [Paragraph(escape(producto["nombre"]), celda)] +
                    [numero(v) if v else "-" for v in producto["valores"]] +
                    [numero(producto["total"])]
                )

            filas.append(["TOTAL GENERAL"] + [numero(v) for v in grupo["totales"]] + [numero(grupo["total"])])
            ancho = A3[0] - 20*mm
            ancho_producto = 42*mm
            #ancho = landscape(A3)[0] - 24*mm
            #ancho_producto = 52*mm
            ancho_otras = (ancho - ancho_producto) / (len(encabezado)-1)
            tabla = Table(filas, colWidths=[ancho_producto] + [ancho_otras]*(len(encabezado)-1), repeatRows=1, hAlign="LEFT")
            tabla.setStyle(TableStyle([
                ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#343a40")),
                ("TEXTCOLOR", (0,0), (-1,0), colors.white),
                ("BACKGROUND", (0,-1), (-1,-1), colors.HexColor("#e9ecef")),
                ("BACKGROUND", (-1,1), (-1,-2), colors.HexColor("#e9eff5")),
                ("GRID", (0,0), (-1,-1), 0.3, colors.HexColor("#cbd1d7")),
                ("FONTSIZE", (0,0), (-1,-1), 7),
                ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
                ("ALIGN", (1,1), (-1,-1), "CENTER"),
                ("FONTNAME", (0,-1), (-1,-1), "Helvetica-Bold"),
                ("BOTTOMPADDING", (0,0), (-1,-1), 6),
                ("TOPPADDING", (0,0), (-1,-1), 6)
            ]))
            elementos.append(tabla)
            elementos.append(Spacer(1, 14))

    if sin_identificar:
        elementos.append(PageBreak())
        elementos.append(Paragraph("SALIDAS DE OTROS SIN RUTA IDENTIFICADA", titulo))
        elementos.append(Paragraph(f"Se encontraron {len(sin_identificar)} salidas para revisión. No se sumaron a las rutas.", estilos["Normal"]))
        for salida in SalidaPTerminado.objects.filter(id__in=sin_identificar).order_by("fecha_salida"):
            elementos.append(Paragraph(f"Salida #{salida.id} - {escape(salida.nota or '(Sin nota)')}", estilos["Normal"]))

    documento.build(elementos)
    buffer.seek(0)
    respuesta = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    respuesta["Content-Disposition"] = f'attachment; filename="salidas_rutas_{inicio}_{fin}.pdf"'
    return respuesta


# ''''''''''''''''''''''''''''''''''''''''''''PARA EL DASHBOARD Graficas


def entradas_salidas_por_dia_terminado(request):
    """
    Obtiene las cantidades diarias de entradas y salidas de producto terminado.

    Consulta los movimientos registrados durante los últimos siete días,
    incluyendo la fecha actual, y agrupa las cantidades por día para
    representar su comportamiento en una gráfica.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar
            los movimientos diarios de producto terminado.

    Returns:
        JsonResponse: Devuelve las fechas, cantidades de entradas
            y cantidades de salidas correspondientes a cada día.

    Notes:
        - Consulta un período de siete días naturales, incluyendo hoy.
        - Agrupa los movimientos por fecha mediante TruncDate().
        - Calcula las cantidades totales utilizando Sum().
        - Las fechas se presentan en formato DD/MM.
        - Los días sin movimientos se representan con cero.
        - Convierte las cantidades a float para su representación.
        - No modifica las existencias ni los registros de inventario.
    """
    hoy = now().date()
    hace_7_dias = hoy - timedelta(days=6)
    dias = [hace_7_dias + timedelta(days=i) for i in range(7)]
    labels = [d.strftime("%d/%m") for d in dias]

    # Entradas por día (sumando cantidades)
    entradas = (
        DetalleEntradaPTerminado.objects
        .filter(entrada_p_terminado__fecha_entrada__date__range=(hace_7_dias, hoy))
        .annotate(fecha=TruncDate('entrada_p_terminado__fecha_entrada'))
        .values('fecha')
        .annotate(total=Sum('cantidad'))
        .order_by('fecha')
    )

    # Salidas por día (sumando cantidades)
    salidas = (
        DetalleSalidaPTerminado.objects
        .filter(salida_p_terminado__fecha_salida__date__range=(hace_7_dias, hoy))
        .annotate(fecha=TruncDate('salida_p_terminado__fecha_salida'))
        .values('fecha')
        .annotate(total=Sum('cantidad'))
        .order_by('fecha')
    )

    entradas_dict = {e['fecha']: float(e['total']) for e in entradas}
    salidas_dict = {s['fecha']: float(s['total']) for s in salidas}

    data_entradas = [entradas_dict.get(d, 0) for d in dias]
    data_salidas = [salidas_dict.get(d, 0) for d in dias]

    return JsonResponse({
        'labels': labels,
        'entradas': data_entradas,
        'salidas': data_salidas,
    })


def top_productos_mas_utilizados_terminado(request):
    """
    Obtiene los cinco productos terminados con mayor cantidad de salidas.

    Consulta las salidas registradas dentro del período establecido,
    agrupa las cantidades por producto y presentación, y selecciona
    las cinco variaciones con mayor movimiento.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar
            los productos con mayor cantidad de salidas.

    Returns:
        JsonResponse: Devuelve los nombres de los productos con sus
            presentaciones y las cantidades totales correspondientes.

    Notes:
        - Consulta desde siete días antes de hoy hasta la fecha actual.
        - El rango incluye ambos extremos.
        - Agrupa los movimientos por producto y presentación.
        - Calcula las cantidades acumuladas mediante Sum().
        - Ordena los resultados de mayor a menor cantidad de salidas.
        - Limita los resultados a cinco variaciones de producto.
        - Convierte las cantidades a float.
        - No modifica las existencias ni los registros de salidas.
    """
    hoy = now().date()
    hace_7_dias = hoy - timedelta(days=7)

    productos_top = (
        DetalleSalidaPTerminado.objects
        .filter(
            salida_p_terminado__fecha_salida__date__range=(hace_7_dias, hoy)
        )
        .values(
            'producto_variacion__producto__nombre',
            'producto_variacion__presentacion__nombre'
        )
        .annotate(total_salidas=Sum('cantidad'))
        .order_by('-total_salidas')[:5]
    )

    labels = [
        f"{item['producto_variacion__producto__nombre']} "
        f"({item['producto_variacion__presentacion__nombre']})"
        for item in productos_top
    ]

    data = [
        float(item['total_salidas'])
        for item in productos_top
    ]

    return JsonResponse({
        'labels': labels,
        'data': data
    })

def indicadores_de_produccion(request):
    """
    Obtiene los indicadores actuales de inventario y pedidos de producción.

    Consulta las variaciones de productos terminados activos para
    identificar existencias por debajo del mínimo y productos sin stock.
    También contabiliza los pedidos de producción pendientes y
    en proceso registrados durante la fecha actual.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar
            los indicadores de producción.

    Returns:
        JsonResponse: Devuelve los siguientes indicadores:
            - productos_bajo_min: Variaciones activas con stock positivo
              inferior al mínimo establecido.
            - productos_sin_stock: Variaciones activas con stock igual a cero.
            - pedidos_pendientes: Pedidos de producción pendientes de hoy.
            - pedidos_en_produccion: Pedidos en producción de hoy.

    Notes:
        - Solo considera variaciones de productos activos.
        - Compara las existencias con stock_min mediante F().
        - Los productos bajo mínimo deben tener stock mayor que cero.
        - Los pedidos se filtran por estado y fecha actual.
        - Utiliza count() para calcular los indicadores.
        - No modifica inventarios ni estados de pedidos.
    """
    hoy = now().date()
    variaciones_activas = ProductoVariacion.objects.filter(producto__estado=True)

    productos_bajo_min = variaciones_activas.filter(
        stock__lt=F('stock_min'),
        stock__gt=0
    ).count()

    productos_sin_stock = variaciones_activas.filter(stock=0).count()

    pedidos_pendientes = PedidoProduccion.objects.filter(
        estado='pendiente', fecha_pedido__date=hoy
    ).count()

    pedidos_en_produccion = PedidoProduccion.objects.filter(
        estado='en_produccion', fecha_pedido__date=hoy
    ).count()

    return JsonResponse({
        'productos_bajo_min': productos_bajo_min,
        'productos_sin_stock': productos_sin_stock,
        'pedidos_pendientes': pedidos_pendientes,
        'pedidos_en_produccion': pedidos_en_produccion,
    })




def api_indicadores_pt(request):
    """
    Obtiene los indicadores generales del inventario de producto terminado.

    Calcula la cantidad de variaciones activas, productos bajo mínimo,
    productos sin stock, pedidos pendientes y el valor monetario total
    del inventario disponible.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar los indicadores.

    Returns:
        JsonResponse: Indicadores generales y valor total del inventario.

    Notes:
        - Solo considera variaciones pertenecientes a productos activos.
        - El valor total se calcula multiplicando stock por precio.
        - No modifica inventarios ni registros de pedidos.
    """
    variaciones = ProductoVariacion.objects.filter(producto__estado=True)
    total_productos = variaciones.count()
    productos_bajo_min = variaciones.filter(stock__lte=F('stock_min'), stock__gt=0).count()
    productos_sin_stock = variaciones.filter(stock__lte=0).count()
    pedidos_pendientes = PedidoReabastecimiento.objects.filter(estado=True).count()

    valor_total_stock = variaciones.aggregate(
        total=Sum(
            ExpressionWrapper(
                F('stock') * F('precio'),
                output_field=DecimalField(max_digits=18, decimal_places=2)
            )
        )
    )['total'] or Decimal('0.00')

    return JsonResponse({
        'total_productos': total_productos,
        'productos_bajo_min': productos_bajo_min,
        'productos_sin_stock': productos_sin_stock,
        'pedidos_pendientes': pedidos_pendientes,
        'valor_total_stock': float(valor_total_stock)
    })




#####
"""Reporte de salidas para pedido automatico"""
####

import io
import re
from collections import defaultdict, Counter
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from django.contrib.auth.decorators import login_required

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

FECHA_INICIO_PEDIDOS_HABITUALES = date(2026, 10, 13)
FRECUENCIA_MINIMA_PEDIDOS_HABITUALES = Decimal("50")

DIAS_PEDIDOS_HABITUALES = [
    (2, "Miércoles"),
    (3, "Jueves"),
    (4, "Viernes"),
    (5, "Sábado"),
    (0, "Lunes"),
    (1, "Martes")
]

def identificar_ruta_pedido_habitual(salida, rutas_por_id, rutas_por_numero):
    nota = salida.nota or ""

    if salida.destino not in ("opcion1", "opcion4"):
        return None, f"Destino {salida.get_destino_display()}"

    if re.search(r"\bespecial(?:es)?\b", nota, re.IGNORECASE):
        return None, "Pedido especial"

    if salida.destino == "opcion1":
        numero = rutas_por_id.get(salida.ruta_id)
        return (numero, None) if numero else (None, "Ruta no identificada")

    patron = r"\b(?:ruta|r\.?)\s*0?(1[01]|[1-9])\b"
    numeros = {int(n) for n in re.findall(patron, nota, re.IGNORECASE)}

    if re.search(r"\brutas?\b", nota, re.IGNORECASE) and re.search(r"\b(?:son|cada)\b", nota, re.IGNORECASE):
        return None, "Referencia a varias rutas"

    if re.search(r"\b(?:ruta|r\.?)\s*\d+\s*[,/y]\s*\d+", nota, re.IGNORECASE):
        return None, "Referencia a varias rutas"

    if len(numeros) > 1:
        return None, "Referencia a varias rutas"

    if not numeros:
        return None, "Ruta no identificada"

    numero = next(iter(numeros))

    if numero not in rutas_por_numero:
        return None, "Ruta no registrada"

    return numero, None

def obtener_datos_pedidos_habituales():
    inicio = FECHA_INICIO_PEDIDOS_HABITUALES
    fin = timezone.localdate()
    cero = Decimal("0")

    rutas_por_id = {}
    rutas_por_numero = {}

    for ruta in Ruta.objects.all():
        coincidencia = re.fullmatch(r"Ruta\s+0?(1[01]|[1-9])", ruta.nombre.strip(), re.IGNORECASE)
        if coincidencia:
            numero = int(coincidencia.group(1))
            rutas_por_id[ruta.id] = numero
            rutas_por_numero[numero] = ruta.nombre

    salidas = list(SalidaPTerminado.objects.filter(
        fecha_salida__date__range=(inicio, fin)
    ).order_by("fecha_salida", "id"))

    salidas_clasificadas = {}
    salidas_excluidas = []
    salidas_por_id = {salida.id: salida for salida in salidas}
    detalles_excluidos = []
    estadisticas = Counter()

    def excluir_salida(salida, motivo):
        salidas_excluidas.append({
            "id": salida.id,
            "fecha": timezone.localtime(salida.fecha_salida),
            "destino": salida.get_destino_display(),
            "nota": salida.nota or "(Sin nota)",
            "motivo": motivo
        })
        estadisticas[motivo] += 1

    # Clasificar las salidas por ruta y fecha.
    for salida in salidas:
        ruta, motivo = identificar_ruta_pedido_habitual(
            salida, rutas_por_id, rutas_por_numero
        )

        if motivo:
            excluir_salida(salida, motivo)
            continue

        fecha = timezone.localtime(salida.fecha_salida).date()

        if fecha.weekday() == 6:
            excluir_salida(salida, "Salida de domingo")
            continue

        salidas_clasificadas[salida.id] = (ruta, fecha)

    # Consultar los detalles definitivos de las salidas.
    detalles = DetalleSalidaPTerminado.objects.filter(
        salida_p_terminado_id__in=salidas_clasificadas
    ).values(
        "id",
        "salida_p_terminado_id",
        "producto_variacion_id",
        "producto_variacion__producto_id",
        "producto_variacion__producto__nombre",
        "producto_variacion__presentacion__nombre",
        "cantidad"
    )

    pedidos_diarios = defaultdict(lambda: defaultdict(Decimal))
    salidas_con_detalles = set()
    salidas_con_productos_validos = set()
    informacion_productos = {}

    # Agrupar cantidades por ruta, fecha, producto y presentación.
    for detalle in detalles.iterator():
        salida_id = detalle["salida_p_terminado_id"]
        ruta, fecha = salidas_clasificadas[salida_id]
        salidas_con_detalles.add(salida_id)

        producto_id = detalle["producto_variacion__producto_id"]
        nombre = detalle["producto_variacion__producto__nombre"]
        presentacion = detalle["producto_variacion__presentacion__nombre"]
        cantidad = detalle["cantidad"] or cero

        es_especial = any(
            nombre.upper().startswith(f"{codigo} ")
            for codigo in ESPECIALES_REPORTE_DIARIO_PT
        )

        motivo = None

        if es_especial:
            motivo = "Producto de catálogo especial"
        elif presentacion not in ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT:
            motivo = "Presentación fuera del catálogo normal"
        elif cantidad <= cero:
            motivo = "Cantidad no positiva"

        if motivo:
            detalles_excluidos.append({
                "id": detalle["id"],
                "salida_id": salida_id,
                "producto": nombre,
                "presentacion": presentacion,
                "cantidad": cantidad,
                "motivo": motivo
            })
            continue

        clave = (producto_id, presentacion)
        informacion_productos[producto_id] = nombre
        pedidos_diarios[(ruta, fecha)][clave] += cantidad
        salidas_con_productos_validos.add(salida_id)

    # Excluir salidas vacías o sin productos del catálogo normal.
    for salida_id in salidas_clasificadas:
        if salida_id not in salidas_con_detalles:
            excluir_salida(salidas_por_id[salida_id], "Salida sin detalles")
        elif salida_id not in salidas_con_productos_validos:
            excluir_salida(salidas_por_id[salida_id], "Salida sin productos válidos")

    # Agrupar los pedidos diarios por día de la semana y ruta.
    pedidos_por_dia = defaultdict(list)

    for (ruta, fecha), productos in pedidos_diarios.items():
        pedidos_por_dia[(fecha.weekday(), ruta)].append(productos)

    indice_productos = {
        nombre.strip().upper(): indice
        for indice, nombre in enumerate(ORDEN_PRODUCTOS_REPORTE_DIARIO_PT)
    }

    presentaciones = ORDEN_PRESENTACIONES_REPORTE_DIARIO_PT
    resultado = {}
    variaciones_no_habituales = 0

    # Calcular frecuencia y mediana para cada día y ruta.
    for dia, nombre_dia in DIAS_PEDIDOS_HABITUALES:
        resultado[dia] = {}

        for ruta in range(1, 12):
            pedidos = pedidos_por_dia[(dia, ruta)]
            total_dias = len(pedidos)
            mapa_productos = {}

            claves = {
                clave
                for pedido in pedidos
                for clave in pedido
            }

            for producto_id, presentacion in claves:
                cantidades = [
                    pedido.get((producto_id, presentacion), cero)
                    for pedido in pedidos
                ]

                dias_solicitados = sum(cantidad > cero for cantidad in cantidades)
                frecuencia = Decimal(dias_solicitados) * 100 / Decimal(total_dias)

                if frecuencia < FRECUENCIA_MINIMA_PEDIDOS_HABITUALES:
                    variaciones_no_habituales += 1
                    continue

                cantidad_habitual = median(cantidades).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )

                if cantidad_habitual <= cero:
                    variaciones_no_habituales += 1
                    continue

                if producto_id not in mapa_productos:
                    mapa_productos[producto_id] = {
                        "nombre": informacion_productos[producto_id],
                        "cantidades": {p: cero for p in presentaciones}
                    }

                mapa_productos[producto_id]["cantidades"][presentacion] = cantidad_habitual

            productos = []

            for producto in mapa_productos.values():
                valores = [producto["cantidades"][p] for p in presentaciones]

                productos.append({
                    "nombre": producto["nombre"],
                    "valores": valores,
                    "total": sum(valores, cero)
                })

            productos.sort(key=lambda p: (
                indice_productos.get(p["nombre"].strip().upper(), len(indice_productos)),
                p["nombre"]
            ))

            totales = [
                sum((p["valores"][i] for p in productos), cero)
                for i in range(len(presentaciones))
            ]

            resultado[dia][ruta] = {
                "nombre_dia": nombre_dia,
                "total_dias": total_dias,
                "productos": productos,
                "totales": totales,
                "total": sum(totales, cero)
            }

    salidas_excluidas.sort(key=lambda s: (s["fecha"], s["id"]))

    return {
        "inicio": inicio,
        "fin": fin,
        "datos": resultado,
        "presentaciones": presentaciones,
        "salidas_excluidas": salidas_excluidas,
        "detalles_excluidos": detalles_excluidos,
        "estadisticas": dict(estadisticas),
        "total_salidas": len(salidas),
        "total_salidas_validas": len(salidas_con_productos_validos),
        "total_salidas_excluidas": len(salidas_excluidas),
        "total_pedidos_diarios": len(pedidos_diarios),
        "variaciones_no_habituales": variaciones_no_habituales
    }


@login_required
@requiere_roles("Administrador")
def reporte_pedidos_habituales_pdf(request):
    reporte=obtener_datos_pedidos_habituales()
    inicio=reporte["inicio"]
    fin=reporte["fin"]
    presentaciones=reporte["presentaciones"]

    buffer=io.BytesIO()
    documento=SimpleDocTemplate(
        buffer,pagesize=A3,
        rightMargin=10*mm,leftMargin=10*mm,
        topMargin=14*mm,bottomMargin=14*mm,
        tittle="OSMIT - Pedidos habituales por ruta",
        author="JP"
    )

    estilos=getSampleStyleSheet()
    titulo = ParagraphStyle(
        "TituloPedidoHabitual", parent=estilos["Heading2"],
        fontSize=14, leading=17, spaceAfter=8
    )
    celda = ParagraphStyle(
        "CeldaPedidoHabitual", fontSize=8, leading=10
    )
    celda_encabezado = ParagraphStyle(
        "EncabezadoPedidoHabitual", parent=celda,
        fontSize=8, leading=10, alignment=1,
        textColor=colors.white, fontName="Helvetica-Bold"
    )
    ancho=documento.width-12
    elementos=[]

    def numero(valor):
        return f"{valor:,.2f}".rstrip("0").rstrip(".")

    def crear_tabla(filas, anchos, totales=False):
        tabla = Table(filas, colWidths=anchos, repeatRows=1, hAlign="LEFT")
        instrucciones = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#343a40")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f6f7")]),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd1d7")),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 0), (-1, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4)
        ]

        if totales:
            instrucciones += [
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e9ecef")),
                ("BACKGROUND", (-1, 1), (-1, -2), colors.HexColor("#e9eff5")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("FONTNAME", (-1, 1), (-1, -1), "Helvetica-Bold"),
                ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#343a40"))
            ]

        tabla.setStyle(TableStyle(instrucciones))
        return tabla

    def encabezado_tabla(textos):
        return [Paragraph(escape(str(texto)), celda_encabezado) for texto in textos]

    # =========================================================
    # METODOLOGÍA
    # =========================================================
    elementos.append(Paragraph(
        "OSMIT - REPORTE DE PEDIDOS HABITUALES POR RUTA",
        estilos["Title"]
    ))
    elementos.append(Paragraph(
        f"Perirodo analizado: {inicio:%d/%m/%Y} al {fin:%d/%m/%Y}",
        estilos["Normal"]
    ))
    elementos.append(Spacer(1,14))
    elementos.append(Paragraph("Objetivo del reporte",titulo))
    elementos.append(Paragraph(
        "Identificar los productos y cantidades que habitualmente se solicitan "
        "en cada ruta y día de la semana, utilizando el historial acumulado "
        "de salidas de producto terminado.",
        estilos["Normal"]
    ))
    elementos.append(Spacer(1,12))
    elementos.append(Paragraph("Criterios de selección", titulo))

    criterios = [
        "La fecha inicial es fija: 13 de octubre de 2026.",
        "La fecha final corresponde al día de generación del documento.",
        "Se incluyen las salidas destinadas directamente a rutas.",
        "Se incluyen las salidas de Otros cuya nota identifica una única ruta.",
        "Se incluyen los agregados, cambios y detalles corregidos.",
        "Se utilizan los detalles definitivos sin volver a aplicar las correcciones.",
        "Se excluyen los pedidos especiales, Mitsu, Maestro y salidas sin ruta identificable.",
        "Se excluyen las salidas sin detalles o sin productos válidos.",
        "Se excluyen los productos pertenecientes a catálogos especiales.",
        "Se utiliza la fecha original de registro de cada salida, sin desplazar días.",
        "Se agrupan todas las salidas de una misma ruta y fecha.",
        "No se incluyen los domingos.",
        "Los días sin pedidos registrados no se consideran en el cálculo.",
        "Los días con pedido registrado pero sin determinado producto se consideran con cantidad cero."
    ]

    for criterio in criterios:
        elementos.append(Paragraph(
            f"-{escape(criterio)}",estilos["Normal"]
        ))
        elementos.append(Spacer(1,4))

    elementos.append(Spacer(1,12))
    elementos.append(Paragraph("Formulas utilizadas",titulo))
    formulas = [
        (
            "1. Cantidad diaria",
            "Cantidad diaria = suma de las cantidades del mismo producto "
            "y presentación para una misma ruta y fecha."
        ),
        (
            "2. Frecuencia de solicitud",
            "Frecuencia (%) = (días en los que se solicitó el producto / "
            "total de días analizados) x 100."
        ),
        (
            "3. Selección de productos habituales",
            f"Se consideran los productos con una frecuencia igual o superior "
            f"al {FRECUENCIA_MINIMA_PEDIDOS_HABITUALES}%."
        ),
        (
            "4. Mediana",
            "Se ordenan las cantidades diarias de menor a mayor. Si el número "
            "de observaciones es impar, se toma el valor central. Si es par, "
            "se calcula el promedio de los dos valores centrales."
        ),
        (
            "5. Cantidad sugerida",
            "La mediana se redondea al entero más cercano. Los valores "
            "terminados en 0.5 se redondean hacia arriba. "
            "Las cantidades iguales a cero no se incluyen."
        )
    ]
    for nombre, explicacion in formulas:
        elementos.append(Paragraph(nombre, estilos["Heading3"]))
        elementos.append(Paragraph(explicacion, estilos["Normal"]))
        elementos.append(Spacer(1, 6))

    elementos.append(Paragraph("Ejemplo de cálculo",titulo))
    elementos.append(Paragraph(
        "Cantidades registradas: 10, 10, 12, 10, 15, 10 y 10.",
        estilos["Normal"]
    ))
    elementos.append(Paragraph(
        "Frecuencia: (7 / 7) x 100 = 100%.",
        estilos["Normal"]
    ))
    elementos.append(Paragraph(
        "Cantidades ordenadas: 10, 10, 10, 10, 10, 12 y 15.",
        estilos["Normal"]
    ))
    elementos.append(Paragraph(
        "Mediana y cantidad sugerida: 10 piezas.",
        estilos["Normal"]
    ))
    # =========================================================
    # RESUMEN DEL ANÁLISIS
    # =========================================================
    elementos.append(PageBreak())
    elementos.append(Paragraph("RESUMEN DEL ANÁLISIS", titulo))

    filas_resumen = [
        encabezado_tabla(["Concepto", "Cantidad"]),
        ["Salidas registradas", reporte["total_salidas"]],
        ["Salidas utilizadas", reporte["total_salidas_validas"]],
        ["Salidas excluidas", reporte["total_salidas_excluidas"]],
        ["Pedidos diarios agrupados", reporte["total_pedidos_diarios"]],
        ["Detalles de productos excluidos", len(reporte["detalles_excluidos"])],
        ["Combinaciones no habituales", reporte["variaciones_no_habituales"]],
        ["Tablas de pedidos habituales", len(DIAS_PEDIDOS_HABITUALES) * 11]
    ]

    elementos.append(crear_tabla(
        filas_resumen, [ancho * 0.75, ancho * 0.25]
    ))
    elementos.append(Spacer(1, 14))
    elementos.append(Paragraph("Motivos de exclusión", titulo))

    filas_motivos = [encabezado_tabla(["Motivo", "Salidas"])]

    for motivo, cantidad in sorted(reporte["estadisticas"].items()):
        filas_motivos.append([motivo, cantidad])

    filas_motivos.append([
        "TOTAL", reporte["total_salidas_excluidas"]
    ])

    elementos.append(crear_tabla(
        filas_motivos, [ancho * 0.75, ancho * 0.25], totales=True
    ))
    elementos.append(Spacer(1, 14))
    elementos.append(Paragraph("Días analizados por ruta", titulo))

    filas_dias = [encabezado_tabla(
        ["Ruta"] + [nombre for _, nombre in DIAS_PEDIDOS_HABITUALES] + ["Total"]
    )]

    for ruta in range(1, 12):
        cantidades = [
            reporte["datos"][dia][ruta]["total_dias"]
            for dia, _ in DIAS_PEDIDOS_HABITUALES
        ]
        filas_dias.append([f"Ruta {ruta}"] + cantidades + [sum(cantidades)])

    elementos.append(crear_tabla(
        filas_dias, [ancho / 8] * 8
    ))

    # =========================================================
    # PEDIDOS HABITUALES POR DÍA Y RUTA
    # =========================================================
    for dia, nombre_dia in DIAS_PEDIDOS_HABITUALES:
        for ruta in range(1, 12):
            elementos.append(PageBreak())
            elementos.append(Paragraph(
                f"{nombre_dia.upper()} - RUTA {ruta}", estilos["Title"]
            ))

            datos = reporte["datos"][dia][ruta]

            elementos.append(Paragraph(
                f"Periodo: {inicio:%d/%m/%Y} al {fin:%d/%m/%Y}",
                estilos["Normal"]
            ))
            elementos.append(Paragraph(
                f"Pedidos diarios analizados: {datos['total_dias']}",
                estilos["Normal"]
            ))
            elementos.append(Paragraph(
                f"Frecuencia mínima: {FRECUENCIA_MINIMA_PEDIDOS_HABITUALES}%",
                estilos["Normal"]
            ))
            elementos.append(Spacer(1, 14))

            encabezado = ["Producto"] + presentaciones + ["Total"]
            filas = [encabezado_tabla(encabezado)]

            for producto in datos["productos"]:
                filas.append(
                    [Paragraph(escape(producto["nombre"]), celda)] +
                    [numero(v) if v else "-" for v in producto["valores"]] +
                    [numero(producto["total"])]
                )

            filas.append(
                ["TOTAL GENERAL"] +
                [numero(v) for v in datos["totales"]] +
                [numero(datos["total"])]
            )

            ancho_producto = 42*mm
            ancho_otras = (ancho - ancho_producto) / (len(encabezado) - 1)

            elementos.append(crear_tabla(
                filas,
                [ancho_producto] + [ancho_otras] * (len(encabezado) - 1),
                totales=True
            ))

            if not datos["productos"]:
                elementos.append(Spacer(1, 8))
                elementos.append(Paragraph(
                    "No se encontraron productos que cumplan los criterios.",
                    estilos["Normal"]
                ))

            elementos.append(Spacer(1, 12))
            elementos.append(Paragraph(
                f"Total de piezas sugeridas: {numero(datos['total'])}",
                estilos["Heading3"]
            ))

    # =========================================================
    # ANEXO DE SALIDAS EXCLUIDAS
    # =========================================================
    elementos.append(PageBreak())
    elementos.append(Paragraph("ANEXO - SALIDAS EXCLUIDAS", titulo))
    elementos.append(Paragraph(
        f"Total de salidas no consideradas: {reporte['total_salidas_excluidas']}. "
        "Estos registros no se utilizaron para calcular los pedidos habituales.",
        estilos["Normal"]
    ))
    elementos.append(Spacer(1, 12))

    filas_excluidas = [encabezado_tabla([
        "ID", "Fecha", "Destino", "Nota", "Motivo de exclusión"
    ])]

    for salida in reporte["salidas_excluidas"]:
        filas_excluidas.append([
            str(salida["id"]),
            salida["fecha"].strftime("%d/%m/%Y %H:%M"),
            Paragraph(escape(salida["destino"]), celda),
            Paragraph(escape(salida["nota"]), celda),
            Paragraph(escape(salida["motivo"]), celda)
        ])

    elementos.append(crear_tabla(
        filas_excluidas,
        [ancho * p for p in (0.07, 0.16, 0.12, 0.39, 0.26)]
    ))

    # =========================================================
    # ANEXO DE DETALLES EXCLUIDOS
    # =========================================================
    if reporte["detalles_excluidos"]:
        elementos.append(PageBreak())
        elementos.append(Paragraph("ANEXO - DETALLES EXCLUIDOS", titulo))
        elementos.append(Paragraph(
            "Productos que no se utilizaron por pertenecer a catálogos "
            "especiales, presentaciones no permitidas o cantidades no positivas.",
            estilos["Normal"]
        ))
        elementos.append(Spacer(1, 12))

        filas_detalles = [encabezado_tabla([
            "Detalle", "Salida", "Producto", "Presentación", "Cantidad", "Motivo"
        ])]

        for detalle in reporte["detalles_excluidos"]:
            filas_detalles.append([
                str(detalle["id"]),
                str(detalle["salida_id"]),
                Paragraph(escape(detalle["producto"]), celda),
                Paragraph(escape(detalle["presentacion"]), celda),
                numero(detalle["cantidad"]),
                Paragraph(escape(detalle["motivo"]), celda)
            ])

        elementos.append(crear_tabla(
            filas_detalles,
            [ancho * p for p in (0.08, 0.08, 0.27, 0.13, 0.10, 0.34)]
        ))

    # =========================================================
    # PIE DE PÁGINA
    # =========================================================
    def pie_pagina(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#6c757d"))
        canvas.drawString(10*mm, 7*mm, "OSMIT - Pedidos habituales por ruta")
        canvas.drawRightString(A3[0] - 10*mm, 7*mm, f"Página {doc.page}")
        canvas.restoreState()

    documento.build(
        elementos, onFirstPage=pie_pagina, onLaterPages=pie_pagina
    )

    buffer.seek(0)
    respuesta = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    respuesta["Content-Disposition"] = (
        f'attachment; filename="pedidos_habituales_{inicio}_{fin}.pdf"'
    )
    return respuesta
