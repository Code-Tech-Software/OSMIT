# =========================================================
# LIBRERÍAS DE PYTHON
# =========================================================
from datetime import date, timedelta
from decimal import Decimal

# =========================================================
# DJANGO
# =========================================================
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Prefetch, Sum
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.timezone import now
from django.views.decorators.http import require_GET, require_POST

# =========================================================
# LIBRERÍAS EXTERNAS
# =========================================================
import pusher

# =========================================================
# MODELOS
# =========================================================
from . import models
from .models import (
    CategoriaProducto, CorteInventarioGranel, DetalleCorteInventarioGranel,
    DetalleDevolucionGranel, DetalleEntradaGranel, DetallePedidoProduccion,
    DetalleSalidaGranel, DevolucionGranel, EntradaGranel, Lote,
    PedidoProduccion, ProductoGranel, Proveedor, SalidaGranel
)

# =========================================================
# FORMULARIOS
# =========================================================
from .forms import (
    CategoriaProductoForm, CorteInventarioForm, DevolucionGranelForm,
    PedidoProduccionForm, ProductoGranelForm, ProveedorForm, SalidaGranelForm
)

# =========================================================
# DECORADORES Y UTILIDADES
# =========================================================
from Usuario.decorators import requiere_roles, solo_administrador
from .utils.lotes import obtener_siguiente_numero_lote
# REGISTRO DE ENTRADAS

@login_required
@requiere_roles("Producto a Granel")
def agregar_producto_granel(request):
    """
    Registra un nuevo producto a granel y su inventario inicial.
    Procesa el formulario de creacion de productoy, cuando se
    proporciona un stock inicial mayor a cero, genera automaticamnete
    su primer lote y el registro de entrada correspondiente.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que continue
        los datos del producto y los archivos asociados.
    Returns:
        HttpResponse: Renderiza el formulario de creación del producto.
        HttpResponseRedirect: Redirige al listado de productos a granel
            cuando el registro se completa correctamente.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Permite registrar productos con stock inicial igual a cero.
        - Si el stock es mayor que cero, crea una entrada y su primer lote.
        - Calcula la caducidad utilizando el tiempo definido en el producto.
        - Obtiene el número de lote mediante obtener_siguiente_numero_lote().
        - Registra la cantidad inicial en el lote y su detalle de entrada.
        - Utiliza una transacción atómica para guardar los registros.
        - Muestra un mensaje de éxito al completar el registro.
    """
    if request.method == "POST":
        form = ProductoGranelForm(request.POST, request.FILES)
        if form.is_valid():
            with transaction.atomic():
                producto = form.save()
                if producto.stock > 0:
                    fecha_entrada = timezone.now()
                    fecha_caducidad = (fecha_entrada + timedelta(days=producto.tiempo_caducidad)).date()
                    numero_lote = obtener_siguiente_numero_lote(producto.id)

                    entrada = EntradaGranel.objects.create(
                        usuario=request.user,
                        nota="Creación de producto con stock inicial"
                    )
                    lote = Lote.objects.create(
                        producto_granel=producto,
                        numero_lote=numero_lote,
                        cantidad=producto.stock,
                        fecha_entrada=fecha_entrada,
                        fecha_caducidad=fecha_caducidad
                    )
                    DetalleEntradaGranel.objects.create(
                        entrada_granel=entrada,
                        producto_granel=producto,
                        lote=lote,
                        cantidad=producto.stock
                    )

            messages.success(request, "Producto agregado correctamente.")
            return redirect('listar_productos_granel')
    else:
        form = ProductoGranelForm()
    return render(request, 'ProductoGranel/agregar_producto_granel.html', {'form': form})


@login_required
@requiere_roles("Producto a Granel")
def registrar_entrada(request):
    """
    Registra entradas de inventario de productos a granel mediante lotes.

    Obtiene los productos activos y procesa las cantidades ingresadas
    para cada uno. Permite establecer manualmente una fecha de caducidad
    o calcularla automáticamente utilizando el tiempo de caducidad
    configurado en el producto.

    Cuando existen cantidades válidas, crea una entrada de inventario,
    genera un lote independiente por producto y registra los detalles
    correspondientes. Finalmente, incrementa las existencias generales
    de cada producto.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            la nota, las cantidades y las fechas de caducidad opcionales.

    Returns:
        HttpResponse: Renderiza el formulario de registro de entradas
            con los productos activos y los mensajes de validación.
        HttpResponseRedirect: Redirige al formulario de entradas
            cuando el registro se completa correctamente.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Solo procesa productos activos con cantidades positivas y finitas.
        - Permite registrar fechas de caducidad manuales por producto.
        - Rechaza fechas manuales inválidas o anteriores al día actual.
        - Si no se proporciona una fecha manual, calcula la caducidad
          utilizando el tiempo configurado para cada producto.
        - Genera un número de lote mediante obtener_siguiente_numero_lote().
        - Crea un lote independiente por cada producto registrado.
        - Incrementa el stock mediante una expresión F() de Django.
        - Ejecuta la creación de la entrada, los lotes y la actualización
          de existencias dentro de una transacción atómica.
        - No registra entradas cuando todas las cantidades son inválidas
          o menores o iguales a cero.
    """
    productos = ProductoGranel.objects.filter(estado=True)

    if request.method == "POST":
        nota = request.POST.get('nota', '')
        cantidades_validas = []
        fecha_entrada = timezone.now()

        for producto in productos:
            cantidad_str = request.POST.get(f'cantidad_{producto.id}', '0')
            try:
                cantidad = Decimal(cantidad_str)
            except Exception:
                cantidad = Decimal('0')

            if not cantidad.is_finite() or cantidad <= 0:
                continue

            fecha_manual = request.POST.get(f'fecha_caducidad_{producto.id}', '').strip()
            if fecha_manual:
                try:
                    fecha_caducidad = date.fromisoformat(fecha_manual)
                except ValueError:
                    messages.error(request, f"Fecha de caducidad inválida para {producto.nombre}.")
                    return render(request, 'ProductoGranel/entradas/registrar_entrada.html', {'productos': productos})
                if fecha_caducidad < timezone.localdate():
                    messages.error(request, f"La caducidad de {producto.nombre} no puede ser anterior a hoy.")
                    return render(request, 'ProductoGranel/entradas/registrar_entrada.html', {'productos': productos})
            else:
                fecha_caducidad = (fecha_entrada + timedelta(days=producto.tiempo_caducidad)).date()

            cantidades_validas.append((producto, cantidad, fecha_caducidad))

        if not cantidades_validas:
            messages.error(request, "Debes ingresar al menos una cantidad mayor a 0.")
            return render(request, 'ProductoGranel/entradas/registrar_entrada.html', {'productos': productos})

        with transaction.atomic():
            entrada = EntradaGranel.objects.create(usuario=request.user, nota=nota)

            for producto, cantidad, fecha_caducidad in cantidades_validas:
                numero_lote = obtener_siguiente_numero_lote(producto.id)

                lote = Lote.objects.create(
                    producto_granel=producto,
                    numero_lote=numero_lote,
                    cantidad=cantidad,
                    fecha_entrada=fecha_entrada,
                    fecha_caducidad=fecha_caducidad
                )
                DetalleEntradaGranel.objects.create(
                    entrada_granel=entrada,
                    producto_granel=producto,
                    lote=lote,
                    cantidad=cantidad
                )
                ProductoGranel.objects.filter(pk=producto.id).update(stock=F('stock') + cantidad)

        messages.success(request, "Entrada registrada exitosamente.")
        return redirect('registrar_entrada')

    return render(request, 'ProductoGranel/entradas/registrar_entrada.html', {'productos': productos})


# -----------------------SALIDA


@login_required
@requiere_roles("Producto a Granel")
def registrar_salida(request):
    """
    Registra salidas de inventario de productos a granel utilizando FIFO.

    Obtiene los productos activos y permite capturar las cantidades
    que se retirarán del inventario. Antes de registrar la salida,
    verifica que las cantidades solicitadas no superen las existencias
    disponibles en los lotes activos de cada producto.

    Una vez validado el formulario, registra la salida y distribuye
    las cantidades solicitadas entre los lotes activos, comenzando
    por aquellos con la fecha de entrada más antigua (FIFO).

    Durante el proceso, descuenta las cantidades utilizadas, registra
    un detalle de salida por cada lote involucrado y marca como
    agotados los lotes cuya cantidad llega a cero.

    Finalmente, recalcula las existencias generales de cada producto
    a partir de sus lotes activos.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos del formulario y las cantidades a retirar
            de cada producto.

    Returns:
        HttpResponse: Renderiza el formulario de salidas junto con
            los productos activos y los mensajes de validación.
        HttpResponseRedirect: Redirige al formulario de salidas
            cuando se registra correctamente al menos un producto.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Solo procesa cantidades mayores que cero.
        - Calcula el stock disponible utilizando únicamente lotes
          cuyo estado sea 'activo'.
        - Impide registrar salidas cuando alguna cantidad solicitada
          supera el stock disponible del producto correspondiente.
        - Utiliza FIFO según la fecha de entrada de los lotes.
        - Puede distribuir una misma cantidad entre varios lotes.
        - Marca inmediatamente como 'agotado' cualquier lote
          cuya cantidad llegue a cero.
        - Registra los movimientos en DetalleSalidaGranel,
          conservando la referencia al lote utilizado.
        - Recalcula el stock general después de procesar cada producto.
        - Si no se procesa ningún producto, elimina el registro
          principal de salida y muestra un mensaje de error.
        - No utiliza una transacción atómica explícita para agrupar
          todo el proceso de salida.
    """
    productos = ProductoGranel.objects.filter(estado=True)

    if request.method == "POST":
        salida_form = SalidaGranelForm(request.POST)
        cantidades = {}  # Guardará las cantidades solicitadas por producto

        # Verificar que las cantidades solicitadas no excedan el stock de cada producto (sólo considerando lotes activos)
        error = False
        for producto in productos:
            cantidad_str = request.POST.get(f'cantidad_{producto.id}', '0')
            try:
                cantidad = Decimal(cantidad_str)
            except Exception:
                cantidad = Decimal('0')

            if cantidad > 0:
                # Calcular el stock disponible solo en lotes activos
                stock_activo = Lote.objects.filter(
                    producto_granel=producto,
                    estado_lote='activo'
                ).aggregate(total=Sum('cantidad'))['total'] or Decimal('0')

                if cantidad > stock_activo:
                    messages.error(
                        request,
                        f"No hay stock suficiente para {producto.nombre}. Stock actual (lotes activos): {stock_activo}"
                    )
                    error = True
                else:
                    cantidades[producto.id] = cantidad

        if error:
            return render(request, 'ProductoGranel/salidas/salida_granel.html',
                          {'salida_form': salida_form, 'productos': productos})

        if salida_form.is_valid():
            salida = salida_form.save(commit=False)
            salida.usuario = request.user
            salida.fecha_salida = timezone.now()
            salida.save()

            productos_procesados = False  # Bandera para saber si se procesó al menos un producto

            # Procesar la salida para cada producto que tenga cantidad solicitada
            for producto in productos:
                cantidad = cantidades.get(producto.id, Decimal('0'))
                if cantidad > 0:
                    cantidad_restante = cantidad
                    # Se obtienen los lotes activos ordenados por fecha de entrada (FIFO)
                    lotes = Lote.objects.filter(
                        producto_granel=producto,
                        estado_lote='activo'
                    ).order_by('fecha_entrada')

                    for lote in lotes:
                        if cantidad_restante <= 0:
                            break

                        # Si el lote tiene suficiente cantidad para cubrir la cantidad restante
                        if lote.cantidad >= cantidad_restante:
                            lote.cantidad -= cantidad_restante
                            # Si el lote queda en 0, se marca inmediatamente como agotado
                            if lote.cantidad == Decimal('0'):
                                lote.estado_lote = 'agotado'
                            lote.save()
                            DetalleSalidaGranel.objects.create(
                                salida_granel=salida,
                                producto_granel=producto,
                                lote=lote,
                                cantidad=cantidad_restante
                            )
                            cantidad_restante = Decimal('0')
                        else:
                            # Si el lote no tiene suficiente cantidad, se utiliza todo el lote
                            cantidad_a_usar = lote.cantidad
                            cantidad_restante -= cantidad_a_usar
                            lote.cantidad = Decimal('0')
                            lote.estado_lote = 'agotado'
                            lote.save()
                            DetalleSalidaGranel.objects.create(
                                salida_granel=salida,
                                producto_granel=producto,
                                lote=lote,
                                cantidad=cantidad_a_usar
                            )

                    # Actualizar el stock del producto recalculándolo a partir de los lotes activos
                    nuevo_stock = Lote.objects.filter(
                        producto_granel=producto,
                        estado_lote='activo'
                    ).aggregate(total=Sum('cantidad'))['total'] or Decimal('0')
                    producto.stock = nuevo_stock
                    producto.save()
                    productos_procesados = True

            if productos_procesados:
                messages.success(request, "Salida registrada correctamente.")
                return redirect('registrar_salida')
            else:
                salida.delete()
                messages.error(request, "No se registró ninguna salida, revisa las cantidades ingresadas.")

    else:
        salida_form = SalidaGranelForm()

    return render(request, 'ProductoGranel/salidas/salida_granel.html',
                  {'salida_form': salida_form, 'productos': productos})


@login_required
@requiere_roles("Producción")
def registrar_pedido_produccion(request):
    """
    Registra pedidos de producción utilizando productos a granel.

    Obtiene los productos activos y permite ingresar las cantidades
    solicitadas para cada uno. Antes de registrar el pedido, verifica
    que las cantidades sean mayores que cero y que no superen
    las existencias disponibles de cada producto.

    Una vez validado el formulario, crea un pedido de producción
    con estado 'pendiente' y registra los detalles correspondientes
    a los productos solicitados.

    Finalmente, intenta enviar una notificación mediante Pusher
    para informar que se ha registrado un nuevo pedido.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos del pedido y las cantidades solicitadas
            para cada producto.

    Returns:
        HttpResponse: Renderiza el formulario de pedidos de producción
            con los productos activos y los mensajes de validación.
        HttpResponseRedirect: Redirige al formulario de pedidos
            cuando el registro se completa correctamente.

    Notes:
        - Requiere autenticación y el rol Producción.
        - Solo permite solicitar productos a granel activos.
        - Procesa únicamente cantidades mayores que cero.
        - Verifica que las cantidades no superen el stock registrado
          en ProductoGranel.
        - Rechaza el registro cuando existen cantidades superiores
          al stock disponible o no se solicita ningún producto.
        - Asigna el usuario y la fecha actual al pedido.
        - Establece el estado inicial como 'pendiente'
          y el campo procesado como False.
        - Registra un DetallePedidoProduccion por cada producto solicitado.
        - Envía una notificación al canal 'pedidos-channel'
          mediante el evento 'nuevo-pedido' de Pusher.
        - Si falla el envío de la notificación, registra el error
          en consola sin interrumpir el registro del pedido.
        - No descuenta existencias al registrar el pedido.
        - No utiliza una transacción atómica explícita para agrupar
          la creación del pedido y sus detalles.
    """
    productos = ProductoGranel.objects.filter(estado=True)

    if request.method == "POST":
        pedido_form = PedidoProduccionForm(request.POST)
        cantidades = {}  # Almacena la cantidad solicitada para cada producto

        error = False  # Bandera para detectar errores de cantidad
        for producto in productos:
            cantidad_str = request.POST.get(f'cantidad_{producto.id}', '0')
            try:
                cantidad = Decimal(cantidad_str)
            except Exception:
                cantidad = Decimal('0')
            # Si se ingresó cantidad mayor a cero, se valida contra el stock actual
            if cantidad > 0:
                if cantidad > producto.stock:
                    messages.error(
                        request,
                        f"Para el producto {producto.nombre} la cantidad solicitada ({cantidad}) supera el stock disponible ({producto.stock})."
                    )
                    error = True
                else:
                    cantidades[producto.id] = cantidad

        # Si ningún producto tiene cantidad o hay errores, se muestra mensaje y se vuelve a renderizar
        if error or not cantidades:
            if not cantidades and not error:
                messages.error(request, "Debes ingresar al menos una cantidad mayor a 0 para algún producto.")
            return render(request, 'ProductoGranel/pedidos/pedido_produccion.html',
                          {'pedido_form': pedido_form, 'productos': productos})

        if pedido_form.is_valid():
            pedido = pedido_form.save(commit=False)
            pedido.usuario = request.user
            pedido.fecha_pedido = timezone.now()
            pedido.estado = 'pendiente'
            pedido.procesado = False
            pedido.save()

            # Crear los detalles del pedido para cada producto que tenga cantidad ingresada
            for producto in productos:
                cantidad = cantidades.get(producto.id, Decimal('0'))
                if cantidad > 0:
                    DetallePedidoProduccion.objects.create(
                        pedido_produccion=pedido,
                        producto_granel=producto,
                        usuario=request.user,
                        cantidad=cantidad
                    )

            # Enviar notificación a través de Pusher
            try:
                pusher_client = get_pusher_client()
                pusher_client.trigger(
                    'pedidos-channel',
                    'nuevo-pedido',
                    {
                        'message': 'Nuevo pedido registrado',
                        'pedido_id': pedido.id,
                        'usuario': request.user.username,
                        'fecha': pedido.fecha_pedido.strftime("%Y-%m-%d %H:%M:%S")
                    }
                )
            except Exception as e:
                # Puedes registrar el error para depuración, sin detener la app
                print(f"Error al enviar notificación Pusher: {e}")

            messages.success(request, "Pedido de producción registrado correctamente en estado 'pendiente'.")
            return redirect('registrar_pedido_produccion')  # Ajusta la ruta según tu proyecto
    else:
        pedido_form = PedidoProduccionForm()

    return render(request, 'ProductoGranel/pedidos/pedido_produccion.html',
                  {'pedido_form': pedido_form, 'productos': productos})


@login_required
@requiere_roles("Producto a Granel")
def lista_pedidos(request):
    """
    Muestra el listado de pedidos de producción para Producto a Granel.

    Consulta los 100 pedidos de producción más recientes, ordenados
    por fecha de registro de manera descendente, y los presenta
    en el listado correspondiente al módulo Producto a Granel.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar
            el listado de pedidos de producción.

    Returns:
        HttpResponse: Renderiza el template de pedidos de Producto
            a Granel con los registros obtenidos.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Consulta los pedidos registrados en PedidoProduccion.
        - Ordena los resultados por fecha_pedido descendente.
        - Limita la consulta a un máximo de 100 pedidos.
        - No aplica filtros por estado, usuario ni fecha.
        - No modifica los pedidos ni sus detalles.
    """
    pedidos = PedidoProduccion.objects.all().order_by('-fecha_pedido')[:100]  # Solo consulta 100
    return render(request, 'ProductoGranel/pedidos/lista_pedidos.html', {'pedidos': pedidos})


@login_required
@requiere_roles("Producción")
def lista_pedidos_produccion(request):
    """
    Muestra el listado de pedidos de producción para el área de Producción.

    Obtiene los pedidos de producción correspondientes a la fecha
    seleccionada, ordenados por fecha de registro de manera descendente.
    Si no se proporciona una fecha, consulta los pedidos del día actual.

    Args:
        request (HttpRequest): Solicitud HTTP para consultar
            el listado de pedidos de producción.

    Returns:
        HttpResponse: Renderiza el template de Producción con
            los pedidos obtenidos y la fecha seleccionada.

    Notes:
        - Requiere autenticación y el rol Producción.
        - Consulta los pedidos registrados en PedidoProduccion.
        - Por defecto, muestra únicamente los pedidos del día actual.
        - Permite consultar pedidos de una fecha específica.
        - Ordena los resultados por fecha_pedido descendente.
        - No aplica un límite máximo de pedidos.
        - No aplica filtros por estado ni usuario.
        - No modifica los pedidos ni sus detalles.
    """
    hoy = timezone.localdate()
    fecha_param = request.GET.get('fecha', '')

    try:
        fecha_seleccionada = parse_date(fecha_param) if fecha_param else hoy
    except ValueError:
        fecha_seleccionada = hoy

    if fecha_seleccionada is None:
        fecha_seleccionada = hoy

    pedidos = (
        PedidoProduccion.objects
        .filter(fecha_pedido__date=fecha_seleccionada)
        .select_related('usuario')
        .prefetch_related('detallepedidoproduccion_set__producto_granel')
        .order_by('-fecha_pedido')
    )

    return render(request, 'Produccion/lista_pedidos.html', {
        'pedidos': pedidos,
        'fecha_seleccionada': fecha_seleccionada,
        'hoy': hoy
    })


@login_required
def aceptar_pedido_produccion(request, pedido_id):
    """
    Acepta un pedido de producción y descuenta el inventario a granel mediante FIFO.

    Obtiene el pedido solicitado y verifica que se encuentre en estado
    'pendiente'. Posteriormente, valida que cada producto solicitado
    tenga existencias suficientes en sus lotes activos.

    Si las validaciones son correctas, registra una salida de inventario
    destinada a Producción y descuenta las cantidades solicitadas,
    utilizando primero los lotes con fecha de entrada más antigua (FIFO).

    Durante el proceso, registra los detalles de salida asociados a cada
    lote, marca como agotados aquellos cuya cantidad llega a cero y
    recalcula las existencias generales de cada producto.

    Finalmente, actualiza el pedido al estado 'en_produccion' y establece
    su campo procesado en True.

    Args:
        request (HttpRequest): Solicitud HTTP del usuario que acepta
            el pedido de producción.
        pedido_id (int): Identificador del pedido que se desea aceptar.

    Returns:
        HttpResponseRedirect: Redirige al listado de pedidos después
            de procesar la solicitud o detectar algún error.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No establece una restricción de rol específica en esta vista.
        - Solo permite aceptar pedidos con estado 'pendiente'.
        - Verifica las existencias utilizando únicamente lotes activos.
        - Rechaza el pedido si algún producto no tiene stock suficiente.
        - Genera un registro en SalidaGranel con destino 'Produccion'.
        - Utiliza FIFO según la fecha de entrada de los lotes.
        - Permite descontar cantidades de varios lotes para un mismo producto.
        - Registra cada movimiento en DetalleSalidaGranel.
        - Marca los lotes sin existencias como 'agotado'.
        - Recalcula el stock general a partir de los lotes activos.
        - Actualiza el pedido a 'en_produccion' y procesado=True.
        - Ejecuta las modificaciones dentro de una transacción atómica.
        - Si ocurre una excepción durante la transacción, revierte
          las modificaciones realizadas y muestra un mensaje de error.
        - No envía notificaciones mediante Pusher.
    """
    pedido = get_object_or_404(PedidoProduccion, id=pedido_id)

    # Solo se procesan pedidos pendientes
    if pedido.estado != 'pendiente':
        messages.error(request, "Solo se pueden aceptar pedidos en estado pendiente.")
        return redirect('lista_pedidos')

    detalles = pedido.detallepedidoproduccion_set.all()

    # Verificar stock de cada detalle utilizando solo los lotes activos
    for detalle in detalles:
        stock_activo = Lote.objects.filter(
            producto_granel=detalle.producto_granel,
            estado_lote='activo'
        ).aggregate(total=Sum('cantidad'))['total'] or Decimal('0')
        if detalle.cantidad > stock_activo:
            messages.error(
                request,
                f"Stock insuficiente para {detalle.producto_granel.nombre} en lotes activos. Stock actual: {stock_activo}"
            )
            return redirect('lista_pedidos')

    try:
        with transaction.atomic():
            # Registrar la salida asociada al pedido
            salida = SalidaGranel.objects.create(
                usuario=request.user,
                destino="Produccion",
                nota=f"Salida generada por pedido de producción {pedido.id}",
                fecha_salida=timezone.now()
            )

            for detalle in detalles:
                producto = detalle.producto_granel
                cantidad_a_descontar = detalle.cantidad

                # Obtener los lotes activos ordenados por fecha de entrada (FIFO)
                lotes = Lote.objects.filter(
                    producto_granel=producto,
                    estado_lote='activo'
                ).order_by('fecha_entrada')

                for lote in lotes:
                    if cantidad_a_descontar <= Decimal('0'):
                        break

                    cantidad_del_lote = min(cantidad_a_descontar, lote.cantidad)
                    lote.cantidad -= cantidad_del_lote

                    # Si el lote queda en cero, actualizar el estado a 'agotado'
                    if lote.cantidad == Decimal('0'):
                        lote.estado_lote = 'agotado'
                    lote.save()

                    # Registrar detalle de salida
                    DetalleSalidaGranel.objects.create(
                        salida_granel=salida,
                        producto_granel=producto,
                        lote=lote,
                        cantidad=cantidad_del_lote
                    )
                    cantidad_a_descontar -= cantidad_del_lote

                # Actualizar el stock total del producto basado en los lotes activos
                nuevo_stock = Lote.objects.filter(
                    producto_granel=producto,
                    estado_lote='activo'
                ).aggregate(total=Sum('cantidad'))['total'] or Decimal('0')
                producto.stock = nuevo_stock
                producto.save()

            # Actualizar el pedido: marcarlo como procesado y cambiar el estado
            pedido.estado = 'en_produccion'
            pedido.procesado = True
            pedido.save()

        messages.success(request, f"El pedido {pedido.id} ha sido aceptado y el stock actualizado.")
    except Exception as e:
        messages.error(request, f"Ocurrió un error al procesar el pedido: {str(e)}")
    return redirect('lista_pedidos')


@require_POST
def rechazar_pedido_produccion(request, pedido_id):
    """
    Rechaza un pedido de producción que se encuentre en estado pendiente.

    Obtiene el pedido mediante su identificador y verifica que su estado
    actual sea 'pendiente'. Si cumple esta condición, cambia su estado
    a 'rechazado' y guarda la modificación en la base de datos.

    Si el pedido se encuentra en otro estado, impide el rechazo
    y muestra un mensaje de error.

    Args:
        request (HttpRequest): Solicitud HTTP POST utilizada para
            rechazar el pedido de producción.
        pedido_id (int): Identificador del pedido que se desea rechazar.

    Returns:
        HttpResponseRedirect: Redirige al listado de pedidos de producción
            después de procesar la solicitud.

    Notes:
        - Solo permite solicitudes mediante el método POST.
        - Obtiene el pedido utilizando get_object_or_404().
        - Solo permite rechazar pedidos con estado 'pendiente'.
        - Cambia el estado del pedido a 'rechazado'.
        - Muestra un mensaje de éxito o error según corresponda.
        - No elimina el pedido ni sus detalles.
        - No modifica las existencias del inventario.
        - No modifica el campo procesado del pedido.
        - No establece restricciones de autenticación ni de rol
          directamente mediante decoradores en esta vista.
    """
    pedido = get_object_or_404(PedidoProduccion, pk=pedido_id)
    if pedido.estado == 'pendiente':
        pedido.estado = 'rechazado'
        pedido.save()
        messages.success(request, f'El pedido #{pedido.id} fue rechazado correctamente.')
    else:
        messages.error(request, 'Este pedido no puede ser rechazado.')
    return redirect('lista_pedidos')  # Reemplaza con el nombre de la vista actual




def get_pusher_client():
    """
    Crea y configura un cliente de Pusher para enviar notificaciones en tiempo real.

    Inicializa una instancia de Pusher utilizando las credenciales
    y la configuración definidas en settings.py de Django.
    Establece una conexión segura mediante SSL para permitir
    el envío de eventos a los canales configurados.

    Returns:
        pusher.Pusher: Instancia configurada del cliente Pusher,
            lista para enviar eventos y notificaciones.

    Notes:
        - Obtiene las credenciales desde la configuración de Django.
        - Utiliza PUSHER_APP_ID, PUSHER_KEY y PUSHER_SECRET.
        - Configura el clúster mediante PUSHER_CLUSTER.
        - Habilita SSL para las comunicaciones con Pusher.
        - No envía notificaciones directamente.
        - No verifica la conexión al crear la instancia.
        - Puede utilizarse desde distintas vistas del sistema
          para enviar eventos en tiempo real.
    """
    return pusher.Pusher(
        app_id=settings.PUSHER_APP_ID,
        key=settings.PUSHER_KEY,
        secret=settings.PUSHER_SECRET,
        cluster=settings.PUSHER_CLUSTER,
        ssl=True
    )


# ----------------------------------------------------------------------------------------------------------------------DEVOLUCIONES
##Checar la devolucion eh


@login_required
@requiere_roles("Producto a Granel")
def registrar_devolucion(request, salida_id):
    """
    Registra devoluciones de productos a granel asociados a una salida.

    Obtiene la salida correspondiente y verifica que pertenezca al día
    actual. Permite consultar devoluciones de días anteriores, pero
    únicamente autoriza registrar nuevas devoluciones de salidas de hoy.

    Consulta los detalles de la salida y calcula las cantidades previamente
    devueltas de cada producto y lote para determinar cuánto puede
    devolverse sin superar la cantidad originalmente retirada.

    Al recibir una solicitud POST válida, registra la devolución y sus
    detalles, actualizando los lotes y las existencias según el estado
    de los productos devueltos.

    Los productos sin defecto se reincorporan al inventario, mientras
    que los productos marcados como defectuosos provocan que su lote
    pase al estado 'inspeccion', sin incrementar las existencias.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos de la devolución, las cantidades y los indicadores
            de productos defectuosos.
        salida_id (int): Identificador de la salida de inventario
            a la que corresponde la devolución.

    Returns:
        HttpResponse: Renderiza el formulario de devolución con los
            detalles de la salida, las cantidades previamente devueltas
            y la disponibilidad para registrar devoluciones.
        HttpResponseRedirect: Redirige al listado de salidas después
            de registrar correctamente la devolución o a la misma
            vista cuando se intenta modificar una salida anterior.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Solo permite registrar devoluciones de salidas del día actual.
        - Permite consultar el formulario de salidas anteriores.
        - Calcula las cantidades ya devueltas por producto y lote.
        - Solo procesa cantidades mayores que cero.
        - Impide devolver cantidades superiores a las disponibles
          después de descontar devoluciones anteriores.
        - Registra cada movimiento en DetalleDevolucionGranel.
        - Los productos sin defecto incrementan la cantidad del lote
          y el stock general del producto.
        - Reactiva los lotes que no estén activos cuando reciben
          devoluciones sin defecto.
        - Los productos marcados como defectuosos cambian el estado
          de su lote a 'inspeccion', sin incrementar el inventario.
        - Utiliza transaction.atomic() para agrupar las operaciones.
        - Si ocurre una excepción durante el registro, revierte
          los cambios realizados dentro de la transacción.
        - Muestra mensajes de éxito o error según el resultado.
    """
    salida = get_object_or_404(SalidaGranel, id=salida_id)

    es_hoy = timezone.localtime(salida.fecha_salida).date() == timezone.localdate()

    if request.method == "POST" and not es_hoy:
        messages.error(request, "No puedes registrar devoluciones de salidas anteriores.")
        return redirect('registrar_devolucion', salida_id=salida.id)

    detalles_salida = salida.detallesalidagranel_set.all()

    # Calcular la cantidad ya devuelta para cada detalle.
    for detalle in detalles_salida:
        resultado = DetalleDevolucionGranel.objects.filter(
            devolucion_granel__salida_granel=salida,
            producto_granel=detalle.producto_granel,
            lote=detalle.lote
        ).aggregate(total=Sum('cantidad'))
        detalle.ya_devolvido = resultado['total'] or Decimal('0')

    if request.method == "POST":
        devolucion_form = DevolucionGranelForm(request.POST)
        if devolucion_form.is_valid():
            try:
                with transaction.atomic():
                    cantidades_validas = False
                    detalles_creados = []

                    # Crear la devolución (aún no se guarda).
                    devolucion = devolucion_form.save(commit=False)
                    devolucion.usuario = request.user
                    devolucion.salida_granel = salida
                    devolucion.fecha_devolucion = timezone.now()

                    for detalle in detalles_salida:
                        cantidad_str = request.POST.get(f'cantidad_{detalle.id}', '0')
                        try:
                            cantidad_devolver = Decimal(cantidad_str)
                        except Exception:
                            cantidad_devolver = Decimal('0')

                        if cantidad_devolver <= 0:
                            continue

                        cantidades_validas = True
                        defecto = request.POST.get(f'defecto_{detalle.id}', None) is not None

                        resultado = DetalleDevolucionGranel.objects.filter(
                            devolucion_granel__salida_granel=salida,
                            producto_granel=detalle.producto_granel,
                            lote=detalle.lote
                        ).aggregate(total=Sum('cantidad'))
                        ya_devolvido = resultado['total'] or Decimal('0')
                        cantidad_maxima = detalle.cantidad - ya_devolvido

                        if cantidad_devolver > cantidad_maxima:
                            messages.error(
                                request,
                                f"Para el producto {detalle.producto_granel.nombre} (lote {detalle.lote.id}) "
                                f"solo se puede devolver hasta {cantidad_maxima} "
                                f"{detalle.producto_granel.unidad_medida}."
                            )
                            raise Exception("Cantidad a devolver excede lo permitido.")

                        detalles_creados.append({
                            'detalle': detalle,
                            'cantidad': cantidad_devolver,
                            'defecto': defecto
                        })

                    if not cantidades_validas:
                        messages.error(
                            request,
                            "Debe ingresar al menos una cantidad mayor a 0 para registrar una devolución."
                        )
                        raise Exception("Sin cantidades válidas.")

                    # Guardar devolución principal.
                    devolucion.save()

                    # Procesar y guardar los detalles válidos.
                    for item in detalles_creados:
                        detalle = item['detalle']
                        cantidad_devolver = item['cantidad']
                        defecto = item['defecto']

                        DetalleDevolucionGranel.objects.create(
                            devolucion_granel=devolucion,
                            usuario=request.user,
                            producto_granel=detalle.producto_granel,
                            lote=detalle.lote,
                            cantidad=cantidad_devolver
                        )

                        if defecto:
                            detalle.lote.estado_lote = 'inspeccion'
                        else:
                            detalle.lote.cantidad += cantidad_devolver
                            if detalle.lote.estado_lote != 'activo':
                                detalle.lote.estado_lote = 'activo'
                            detalle.producto_granel.stock += cantidad_devolver
                            detalle.producto_granel.save()

                        detalle.lote.save()

                    messages.success(request, "Devolución registrada correctamente.")
                    return redirect('lista_salidas')
            except Exception as e:
                messages.error(request, f"Ocurrió un error al registrar la devolución: {str(e)}")
        else:
            messages.error(request, "Corrige los errores en el formulario.")
    else:
        devolucion_form = DevolucionGranelForm()

    context = {
        'salida': salida,
        'detalles_salida': detalles_salida,
        'devolucion_form': devolucion_form,
        'es_hoy': es_hoy,
    }
    return render(request, 'ProductoGranel/devoluciones/registrar_devolucion.html', context)


@login_required
@requiere_roles("Producto a Granel")
def lista_salidas(request):
    """
    Muestra el historial de salidas  deproductios por fecha.
    Obtiene las calidas de inventario correspondientes a la fecha
    seleccionada mediante el parametro GET ''fecha. Si no se proporciona
    una fecha, utiliza el dia actual de forma predeterminada.

    Valida el formato de la fecha recibiday, si es invalida,
    utiliza la fecha actual. Consulta las salidas coreespondientes,
    incluyebdio la informacion de sus usuarios, y las ordena 
    desde la mas reciente hasta la mas antigua.

    Tambien determina si la fecha seleccionada corresponde al dia
    act6ual para indicar al tempalte si se permite registrar devoluciones .
    Args:
        request (HttpRequest): Solicitud HTTP que puede incluir
            el parámetro GET 'fecha' en formato YYYY-MM-DD.
    Returns:
        HttpResponse: Renderiza el listado de salidas con los
            siguientes datos:
            - salidas: Registros correspondientes a la fecha seleccionada.
            - fecha_seleccionada: Fecha utilizada para filtrar las salidas.
            - hoy: Fecha actual según la zona horaria de Django.
            - permite_devoluciones: Indica si la fecha seleccionada es hoy.

    Ejemplo de parámetro GET:
        ?fecha=2026-11-17

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Muestra las salidas del día actual de forma predeterminada.
        - Permite consultar salidas de fechas anteriores.
        - Si la fecha proporcionada es inválida, utiliza la fecha actual.
        - Filtra las salidas mediante el campo fecha_salida.
        - Ordena los resultados por fecha de salida descendente.
        - Utiliza select_related('usuario') para obtener la información
          del usuario asociado en la misma consulta.
        - No limita la cantidad de registros obtenidos.
        - No modifica las salidas ni las existencias del inventario.
        - La variable permite_devoluciones solo informa al template;
          esta vista no registra ni bloquea devoluciones directamente.
    """
    hoy = timezone.localdate()
    fecha_str = request.GET.get('fecha', hoy.isoformat())

    try:
        fecha_seleccionada = date.fromisoformat(fecha_str)
    except ValueError:
        fecha_seleccionada = hoy

    salidas = SalidaGranel.objects.filter(
        fecha_salida__date=fecha_seleccionada
    ).select_related('usuario').order_by('-fecha_salida')

    return render(request, 'ProductoGranel/devoluciones/lista_salidas.html', {
        'salidas': salidas,
        'fecha_seleccionada': fecha_seleccionada,
        'hoy': hoy,
        'permite_devoluciones': fecha_seleccionada == hoy
    })


# --------------------------------------------------------------------------------------------------------------------------------------------------Corte


@login_required
@requiere_roles("Producto a Granel")
def realizar_corte(request):
    """
    Registra un corte de inventario de productos a granel.

    Obtiene todos los productos activos y permite comparar las existencias
    teóricas registradas en el sistema con las cantidades reales
    capturadas durante el conteo físico del inventario.

    Al recibir una solicitud POST válida, crea el registro principal
    del corte y genera un detalle por cada producto activo, calculando
    la diferencia entre el stock real y el stock teórico.

    Si todos los productos presentan diferencias iguales a cero,
    el corte conserva el estado 'correcto'. En caso de detectar
    al menos una diferencia, cambia su estado a 'pendiente'
    para indicar que requiere un ajuste de inventario.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos del corte y las cantidades reales de cada producto.

    Returns:
        HttpResponse: Renderiza el formulario de corte de inventario
            junto con los productos activos.
        HttpResponseRedirect: Redirige al listado de cortes cuando
            el registro se completa correctamente.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Solo incluye productos a granel activos.
        - Utiliza el stock actual del producto como cantidad teórica.
        - Obtiene el stock real mediante el campo stock_real_<id>.
        - Si una cantidad no se proporciona o no puede convertirse
          a Decimal, utiliza cero como valor predeterminado.
        - Calcula la diferencia como stock_real - stock_teorico.
        - Registra un DetalleCorteInventarioGranel por cada producto activo.
        - Marca ajuste_necesario=True cuando existe alguna diferencia.
        - Establece el estado 'correcto' cuando no existen diferencias.
        - Establece el estado 'pendiente' cuando se requiere un ajuste.
        - No modifica directamente las existencias del inventario.
        - No utiliza una transacción atómica explícita para agrupar
          la creación del corte y sus detalles.
    """
    productos = ProductoGranel.objects.filter(estado=True)

    if request.method == "POST":
        form = CorteInventarioForm(request.POST)
        if form.is_valid():
            # Crear el registro principal del corte
            corte = form.save(commit=False)
            corte.usuario = request.user
            corte.fecha = timezone.now()

            # Inicialmente asumimos que es correcto
            corte.estado = 'correcto'
            corte.save()

            # Variable para determinar si existe alguna diferencia
            requiere_ajuste = False

            # Por cada producto, obtener el stock teórico y el ingresado
            for producto in productos:
                stock_teorico = producto.stock  # stock del sistema
                stock_real_str = request.POST.get(f'stock_real_{producto.id}', '0')
                try:
                    stock_real = Decimal(stock_real_str)
                except Exception:
                    stock_real = Decimal('0')

                diferencia = stock_real - stock_teorico
                ajuste_necesario = diferencia != 0
                if ajuste_necesario:
                    requiere_ajuste = True

                # Crear el detalle del corte para este producto
                DetalleCorteInventarioGranel.objects.create(
                    corte_inventario=corte,
                    producto_granel=producto,
                    stock_teorico=stock_teorico,
                    stock_real=stock_real,
                    diferencia=diferencia,
                    ajuste_necesario=ajuste_necesario
                )

            # Si existe alguna diferencia, marcamos el corte como pendiente para ajuste
            if requiere_ajuste:
                corte.estado = 'pendiente'
                corte.save()

            messages.success(request, "Corte de inventario registrado correctamente.")
            return redirect('lista_cortes')
        else:
            messages.error(request, "Corrige los errores del formulario.")
    else:
        form = CorteInventarioForm()

    context = {
        'form': form,
        'productos': productos,
    }
    return render(request, 'ProductoGranel/cortes/realizar_corte.html', context)


@login_required
@requiere_roles("Producto a Granel")
def lista_cortes(request):
    """
    Muestra el historial de cortes de inventario de productos a granel.

    Consulta todos los cortes de inventario registrados en el sistema
    y los ordena por fecha descendente, mostrando primero los más recientes.

    Para cada corte, determina si requiere un ajuste de inventario
    mediante la evaluación de su estado. Cuando el estado es 'pendiente',
    establece el atributo temporal requiere_ajuste en True; en caso
    contrario, lo establece en False.

    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            el historial de cortes de inventario.

    Returns:
        HttpResponse: Renderiza el listado de cortes de inventario
            con los registros obtenidos y su indicador de ajuste.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Consulta todos los registros de CorteInventarioGranel.
        - Ordena los cortes por fecha descendente.
        - No aplica filtros por fecha, usuario ni estado.
        - No limita la cantidad de registros consultados.
        - Establece requiere_ajuste=True si el estado es 'pendiente'.
        - Establece requiere_ajuste=False para cualquier otro estado.
        - El atributo requiere_ajuste se asigna temporalmente a cada
          objeto y no se guarda en la base de datos.
        - No modifica los cortes ni las existencias del inventario.
    """
    cortes = CorteInventarioGranel.objects.all().order_by('-fecha')
    for corte in cortes:
        corte.requiere_ajuste = (corte.estado == 'pendiente')
    context = {
        'cortes': cortes,
    }
    return render(request, 'ProductoGranel/cortes/lista_cortes.html', context)



@login_required
@requiere_roles("Producto a Granel")
def ajustar_inventario(request, corte_id):
    """
    Ajusta las existencias de productos a granel segun un corte de inventario.

    Obtiene el corte de inventario y sus detalles para identificar
    los productos que presentan diferencias entre el stock teorico
    y el stock real registrado durante el conteo fisico.

    Al recibir una solicitud POST, verifica que el corte no haya sido 
    ajustado anteriormente. Para cada producto con diferencia  distinta 
    de cero, actualiza su stock general y calcula la diferencia entre
    el stock real y la cantidad acumulada en sus lotes activos.

    Si existen lotes activos, aplica la diferencia calculada al ultimo
    lote segun el orden por fecha de entrada e identificador.
    Si no existen lotes activos y el stock real es positivo, genera 
    un nuevo lote con numeracion consecutiva y fecha de caducidad
    calcualda a partir de la fecha de corte.
    finalmente marca el corte como 'ajustado' para evitar que se procese nuevamente

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST utilizada
            para consultar o ejecutar el ajuste de inventario.
        corte_id (int): Identificador del corte de inventario
            que se desea ajustar.

    Returns:
        HttpResponse: Renderiza el formulario de ajuste con
            la información del corte y sus detalles.
        HttpResponseRedirect: Redirige al listado de cortes después
            de realizar el ajuste o detectar que ya fue procesado.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Utiliza select_for_update() para bloquear el registro del corte
          durante su procesamiento.
        - Impide repetir el ajuste cuando el estado es 'ajustado'.
        - Solo procesa detalles cuya diferencia sea distinta de cero.
        - Actualiza el stock general utilizando el stock real del corte.
        - Calcula las existencias de lotes considerando únicamente
          aquellos cuyo estado_lote sea 'activo'.
        - Aplica la diferencia al último lote activo disponible.
        - Si no existen lotes activos y el stock real es positivo,
          crea un nuevo lote con estado 'activo'.
        - Obtiene la numeración mediante obtener_siguiente_numero_lote().
        - Calcula la caducidad del nuevo lote utilizando la fecha
          del corte y el tiempo de caducidad del producto.
        - Marca el corte como 'ajustado' al finalizar.
        - Ejecuta las modificaciones dentro de transaction.atomic().
        - No crea registros adicionales de entradas o salidas.
    """
    corte = get_object_or_404(CorteInventarioGranel, id=corte_id)
    detalles = corte.detallecorteinventariogranel_set.all()

    if request.method == "POST":
        with transaction.atomic():
            corte = CorteInventarioGranel.objects.select_for_update().get(pk=corte_id)

            if corte.estado == 'ajustado':
                messages.warning(request, "Este corte ya fue ajustado anteriormente.")
                return redirect('lista_cortes')

            for detalle in detalles:
                if detalle.diferencia == Decimal('0'):
                    continue

                producto = detalle.producto_granel
                producto.stock = detalle.stock_real
                producto.save(update_fields=['stock'])

                lotes = Lote.objects.filter(
                    producto_granel=producto,
                    estado_lote='activo'
                ).order_by('fecha_entrada', 'id')

                total_lotes = sum(
                    (lote.cantidad for lote in lotes),
                    Decimal('0')
                )
                diferencia_lote = detalle.stock_real - total_lotes
                ultimo_lote = lotes.last()

                if ultimo_lote:
                    ultimo_lote.cantidad += diferencia_lote
                    ultimo_lote.save(update_fields=['cantidad'])
                elif detalle.stock_real > 0:
                    fecha_entrada = corte.fecha
                    fecha_caducidad = (
                        fecha_entrada + timedelta(days=producto.tiempo_caducidad)
                    ).date()
                    numero_lote = obtener_siguiente_numero_lote(producto.id)

                    Lote.objects.create(
                        producto_granel=producto,
                        numero_lote=numero_lote,
                        cantidad=detalle.stock_real,
                        fecha_entrada=fecha_entrada,
                        fecha_caducidad=fecha_caducidad,
                        estado=True,
                        estado_lote='activo'
                    )

            corte.estado = 'ajustado'
            corte.save(update_fields=['estado'])

        messages.success(request, "Ajuste realizado correctamente.")
        return redirect('lista_cortes')

    return render(request, 'ProductoGranel/cortes/ajuste_inventario.html', {
        'corte': corte,
        'detalles': detalles
    })



@login_required
@requiere_roles("Producto a Granel")
def detalle_corte(request, corte_id):
    """
    Muestra la información detallada de un corte de inventario a granel.

    Obtiene el corte de inventario correspondiente al identificador
    proporcionado y consulta todos los detalles asociados mediante
    la relación inversa del modelo DetalleCorteInventarioGranel.

    Permite visualizar los productos incluidos en el corte, junto
    con sus existencias teóricas, cantidades reales, diferencias
    registradas e indicadores de ajuste.

    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            la información del corte de inventario.
        corte_id (int): Identificador del corte que se desea consultar.

    Returns:
        HttpResponse: Renderiza la página de detalle del corte con
            los siguientes datos:
            - corte: Registro principal del corte de inventario.
            - detalles: Registros asociados al corte seleccionado.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Utiliza get_object_or_404() para obtener el corte solicitado.
        - Devuelve un error HTTP 404 si el corte no existe.
        - Consulta los detalles mediante la relación inversa
          detallecorteinventariogranel_set.
        - No aplica filtros adicionales a los detalles consultados.
        - No modifica el estado del corte ni las existencias.
        - No realiza ajustes de inventario.
        - Su función es exclusivamente consultar y mostrar información.
    """
    corte = get_object_or_404(CorteInventarioGranel, id=corte_id)
    # Se asume que la relación reversa es 'detallecorteinventariogranel_set'
    detalles = corte.detallecorteinventariogranel_set.all()
    context = {
        'corte': corte,
        'detalles': detalles,
    }
    return render(request, 'ProductoGranel/cortes/detalle_corte.html', context)


@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def listar_productos_granel(request):
    """
    Muestra el listado de productos a granel y sus lotes disponibles.

    Consulta los productos registrados en el sistema, incluyendo
    la información de su categoría y proveedor. De forma predeterminada,
    muestra únicamente los productos activos, pero permite incluir
    también los inactivos mediante el parámetro GET 'mostrar_todos'.

    Para cada producto, obtiene los lotes disponibles que tienen
    existencias mayores que cero, están habilitados y presentan
    el estado 'activo'. Los lotes se ordenan por fecha de caducidad,
    fecha de entrada e identificador, de forma ascendente.

    Utiliza consultas optimizadas para recuperar las relaciones
    de categoría, proveedor y lotes, evitando consultas individuales
    innecesarias al recorrer los productos.

    Args:
        request (HttpRequest): Solicitud HTTP que puede incluir
            el parámetro GET 'mostrar_todos' para controlar
            la visualización de productos activos e inactivos.

    Returns:
        HttpResponse: Renderiza el listado de productos a granel
            con los siguientes datos:
            - productos: Productos obtenidos con su categoría,
              proveedor y lotes disponibles precargados.
            - mostrar_todos: Indicador booleano que determina
              si se incluyen productos inactivos.

    Notes:
        - Requiere autenticación y los roles Producto a Granel
          o Recursos Humanos.
        - Muestra únicamente productos activos de forma predeterminada.
        - Incluye productos inactivos cuando mostrar_todos=1.
        - Solo considera lotes con cantidad mayor que cero.
        - Excluye lotes deshabilitados o cuyo estado_lote
          sea diferente de 'activo'.
        - Ordena los lotes por caducidad, entrada e identificador.
        - Utiliza select_related() para categoría y proveedor.
        - Utiliza Prefetch() para cargar los lotes disponibles.
        - Almacena los lotes precargados en el atributo temporal
          lotes_disponibles de cada producto.
        - No excluye productos que carezcan de lotes disponibles.
        - No modifica productos, lotes ni existencias.
    """
    mostrar_todos = request.GET.get('mostrar_todos') == '1'
    lotes_disponibles = Lote.objects.filter(
        cantidad__gt=0,
        estado=True,
        estado_lote='activo'
    ).order_by('fecha_caducidad', 'fecha_entrada', 'id')

    productos = ProductoGranel.objects.select_related(
        'categoria_producto', 'proveedor'
    ).prefetch_related(
        Prefetch('lote_set', queryset=lotes_disponibles, to_attr='lotes_disponibles')
    )

    if not mostrar_todos:
        productos = productos.filter(estado=True)

    return render(request, 'ProductoGranel/productos/listar_productos.html', {
        'productos': productos,
        'mostrar_todos': mostrar_todos
    })


@login_required
@requiere_roles("Producto a Granel")
def editar_producto_granel(request, pk):
    """
    Permite consultar y editar la información de un producto a granel
    sin modificar directamente su stock.

    Obtiene el producto correspondiente al identificador proporcionado
    y carga sus datos actuales en el formulario ProductoGranelForm.

    Al recibir una solicitud POST, procesa los datos enviados y los
    archivos adjuntos, valida la información y guarda únicamente los
    campos modificados, excluyendo el stock del producto.

    Si la actualización se completa correctamente, muestra una
    notificación de éxito y redirige al listado de productos a granel.
    Si el formulario contiene errores, vuelve a mostrarlo para
    permitir su corrección.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos y archivos necesarios para editar el producto.
        pk (int): Identificador del producto a granel que se desea editar.

    Returns:
        HttpResponse: Renderiza el formulario de edición con los datos
            actuales del producto o los errores de validación.
        HttpResponseRedirect: Redirige al listado de productos a granel
            cuando la actualización se realiza correctamente.

    Notes:
        - Requiere autenticación y el rol Producto a Granel.
        - Utiliza get_object_or_404() para obtener el producto.
        - Devuelve HTTP 404 si el producto solicitado no existe.
        - Utiliza ProductoGranelForm para validar y actualizar los datos.
        - Procesa archivos adjuntos mediante request.FILES.
        - Actualiza el registro existente mediante instance=producto.
        - Solo guarda los cambios cuando el formulario es válido.
        - Utiliza update_fields para actualizar únicamente los campos modificados.
        - Excluye el campo stock de los campos que pueden actualizarse.
        - Permite consultar el stock actual sin modificarlo.
        - Evita sobrescribir el stock por movimientos simultáneos de inventario.
        - El stock debe modificarse mediante entradas, salidas,
          devoluciones o ajustes de inventario.
        - Muestra una notificación de éxito después de actualizar.
        - No crea un nuevo producto ni elimina el existente.
        - No modifica directamente los lotes asociados al producto.
        - No utiliza una transacción atómica explícita.
    """
    producto = get_object_or_404(ProductoGranel, pk=pk)

    if request.method == 'POST':
        form = ProductoGranelForm(request.POST, request.FILES, instance=producto)

        if form.is_valid():
            producto = form.save(commit=False)

            campos_editables = [
                campo for campo in form.changed_data
                if campo != 'stock'
            ]

            if campos_editables:
                producto.save(update_fields=campos_editables)

            messages.success(request, "Producto actualizado correctamente.")
            return redirect('listar_productos_granel')
    else:
        form = ProductoGranelForm(instance=producto)

    return render(request, 'ProductoGranel/productos/editar_producto.html', {
        'form': form
    })


@login_required
@requiere_roles("Producto a Granel")
def eliminar_producto_granel(request, pk):
    """
    Desactiva logicamente un producto a granel existente.
    Obtienen el producto  correspondiente al identificador proporcionado
    y modifica su campo estado a False, marcandolo como ianctivo
    sin eliminar fisicamnete su registro de la base de datos.

    Una vez guardado el cambio, muestra una notificacion de exito
    y redirige al listado de productos a granel.
    Args:
        request (HttpRequest): Solicitud HTTP utilizada para ejecutar
            la desactivación del producto.
        pk (int): Identificador del producto a granel que se desea
            desactivar.

    Returns:
        HttpResponseRedirect: Redirige al listado de productos a granel
            después de guardar la desactivación.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene una restricción de roles específica.
        - Utiliza get_object_or_404() para obtener el producto.
        - Devuelve HTTP 404 si el producto solicitado no existe.
        - Realiza una eliminación lógica mediante estado=False.
        - Conserva el registro del producto en la base de datos.
        - No elimina ni modifica directamente sus lotes asociados.
        - No modifica las existencias del inventario.
        - No comprueba si el producto ya estaba desactivado.
        - Guarda el cambio mediante producto.save().
        - Muestra una notificación de éxito al finalizar.
        - No utiliza una transacción atómica explícita.
    """
    producto = get_object_or_404(ProductoGranel, pk=pk)
    producto.estado = False
    producto.save()
    messages.success(request, "Producto desactivado correctamente.")
    return redirect('listar_productos_granel')


# CATEGORIAS DE PRODUCTOS--------------------------------------------------------------------------------
@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def lista_categorias(request):
    """
    Muestra el listado de categorías de productos a granel.

    Consulta las categorías registradas en el sistema y permite
    filtrar su visualización según su estado. De forma predeterminada,
    muestra únicamente las categorías activas, pero permite incluir
    también las inactivas mediante el parámetro GET 'mostrar_todos'.

    Args:
        request (HttpRequest): Solicitud HTTP que puede incluir
            el parámetro GET 'mostrar_todos' para controlar
            la visualización de categorías activas e inactivas.

    Returns:
        HttpResponse: Renderiza el listado de categorías con
            los siguientes datos:
            - categorias: Categorías obtenidas según el filtro aplicado.
            - mostrar_todos: Indicador booleano que determina
              si se incluyen las categorías inactivas.

    Notes:
        - Muestra únicamente categorías activas de forma predeterminada.
        - Incluye categorías activas e inactivas cuando mostrar_todos=1.
        - Utiliza CategoriaProducto.objects.all() para consultar
          todas las categorías cuando se habilita el filtro.
        - Utiliza estado=True para consultar solo categorías activas.
        - No aplica un ordenamiento explícito a los resultados.
        - No modifica ni elimina registros de categorías.
        - Su función es exclusivamente consultar y mostrar información.
    """
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    if mostrar_todos:
        categorias = CategoriaProducto.objects.all()
    else:
        categorias = CategoriaProducto.objects.filter(estado=True)

    return render(request, 'ProductoGranel/categorias/lista.html',
                  {'categorias': categorias, 'mostrar_todos': mostrar_todos})

@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def crear_categoria(request):
    """
    Permite registrar nuevas categorías de productos a granel.

    Muestra un formulario para capturar la información de una nueva
    categoría. Al recibir una solicitud POST, procesa los datos
    enviados y los archivos adjuntos mediante CategoriaProductoForm.

    Si el formulario es válido, guarda la nueva categoría en la
    base de datos, muestra una notificación de éxito y redirige
    al listado de categorías.

    Si existen errores de validación, vuelve a mostrar el formulario
    con los datos capturados para permitir su corrección.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos y archivos necesarios para crear la categoría.

    Returns:
        HttpResponse: Renderiza el formulario de creación de categorías
            cuando se accede mediante GET o existen errores de validación.
        HttpResponseRedirect: Redirige al listado de categorías cuando
            el registro se completa correctamente.

    Notes:
        - Utiliza CategoriaProductoForm para validar los datos.
        - Procesa archivos adjuntos mediante request.FILES.
        - Solo guarda la categoría cuando el formulario es válido.
        - Crea un nuevo registro mediante form.save().
        - Muestra una notificación de éxito después del registro.
        - No modifica ni elimina categorías existentes.
        - No realiza modificaciones directas sobre productos o lotes.
        - No utiliza una transacción atómica explícita.
    """
    if request.method == 'POST':
        form = CategoriaProductoForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Categoría de Productos creada correctamente.")
            return redirect('lista_categorias')
    else:
        form = CategoriaProductoForm()
    return render(request, 'ProductoGranel/categorias/crear.html', {'form': form})

@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def editar_categoria(request, pk):
    """
    Permite consultar y editar una categoría de productos a granel.
    Obtiene la categoría correspondiente al identificador proporcionado
    y carga su información actual mediante CategoriaProductoForm.
    Al recibir una solicitud POST, valida los datos y archivos adjuntos.
    Si el formulario es válido, actualiza el registro existente, muestra
    una notificación de éxito y redirige al listado de categorías.

    Si existen errores de validación, vuelve a mostrar el formulario
    con los datos enviados para permitir su corrección.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos necesarios para editar la categoría.
        pk (int): Identificador de la categoría que se desea modificar.

    Returns:
        HttpResponse: Renderiza el formulario de edición con los datos
            de la categoría o los errores de validación.
        HttpResponseRedirect: Redirige al listado de categorías cuando
            la actualización se completa correctamente.

    Notes:
        - Requiere autenticación y alguno de los roles
          Producto a Granel o Recursos Humanos.
        - Utiliza get_object_or_404() para obtener la categoría.
        - Devuelve HTTP 404 si la categoría no existe.
        - Valida los datos mediante CategoriaProductoForm.
        - Procesa archivos adjuntos mediante request.FILES.
        - Actualiza el registro existente mediante instance=categoria.
        - Solo guarda los cambios cuando el formulario es válido.
        - Muestra una notificación de éxito después de actualizar.
        - No crea nuevas categorías ni elimina las existentes.
        - No modifica directamente los productos asociados.
    """
    categoria = get_object_or_404(CategoriaProducto, pk=pk)
    form = CategoriaProductoForm(request.POST or None, request.FILES or None, instance=categoria)
    if form.is_valid():
        form.save()
        messages.success(request, "Categoría de Productos actualizada correctamente.")
        return redirect('lista_categorias')
    return render(request, 'ProductoGranel/categorias/editar.html', {'form': form, 'categoria': categoria})

@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def eliminar_categoria(request, pk):
    """
    Desactiva logicamente una categoria de productsoa granel.
    Obtiene la categoria correspondiente al identificador proporcionado
    y modifica su campo estado a False, marcandole como inactiva 
    sin eliminar fisicamente su registro de la base de datos.

    Una vez guardado el cambio, muestra una notificacion de exito 
    y redirige al listado de categorias
    Args:
        request (HttpRequest): Solicitud HTTP utilizada para ejecutar
            la desactivación de la categoría.
        pk (int): Identificador de la categoría que se desea desactivar.

    Returns:
        HttpResponseRedirect: Redirige al listado de categorías
            después de guardar la desactivación.

    Notes:
        - Requiere autenticación y alguno de los roles
          Producto a Granel o Recursos Humanos.
        - Utiliza get_object_or_404() para obtener la categoría.
        - Devuelve HTTP 404 si la categoría solicitada no existe.
        - Realiza una eliminación lógica mediante estado=False.
        - Conserva el registro de la categoría en la base de datos.
        - No elimina ni modifica directamente los productos asociados.
        - No modifica las existencias ni los lotes del inventario.
        - No comprueba si la categoría ya estaba desactivada.
        - Guarda los cambios mediante categoria.save().
        - Muestra una notificación de éxito al finalizar.
        - No utiliza una transacción atómica explícita.
    """
    categoria = get_object_or_404(CategoriaProducto, pk=pk)
    categoria.estado = False
    categoria.save()
    messages.success(request, "Categoría de Productos desactivada correctamente.")
    return redirect('lista_categorias')


# ==========-------------------------------------------------------------------------PROVEEDORES DE PRODUCTO A GRANEL#
@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def lista_proveedores(request):
    """
    Muestra el listado de proveedores de productos a granel.
    Consulta los proveedores registrados en el sistema y permite 
    filtrar su visualizacion segun su estado. De forma predeterminada,
    muestra unicamente los proveedores activos, pero permite incluir
    tambien los inactivos mediante el parametro GET 'mostrar_todos'.
    Args:
        request (HttpRequest): Solicitud HTTP que puede incluir
            el parámetro GET 'mostrar_todos' para controlar
            la visualización de proveedores activos e inactivos.

    Returns:
        HttpResponse: Renderiza el listado de proveedores con
            los siguientes datos:
            - proveedores: Registros obtenidos según el filtro aplicado.
            - mostrar_todos: Indicador booleano que determina
              si se incluyen los proveedores inactivos.

    Notes:
        - Requiere autenticación y alguno de los roles
          Producto a Granel o Recursos Humanos.
        - Muestra únicamente proveedores activos de forma predeterminada.
        - Incluye proveedores activos e inactivos cuando mostrar_todos=1.
        - Utiliza Proveedor.objects.all() para consultar todos
          los proveedores cuando se habilita el filtro.
        - Utiliza estado=True para consultar solo proveedores activos.
        - No aplica un ordenamiento explícito a los resultados.
        - No limita la cantidad de registros consultados.
        - No modifica ni elimina registros de proveedores.
        - No realiza modificaciones sobre productos o inventarios.
        - Su función es exclusivamente consultar y mostrar información.
    """
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    if mostrar_todos:
        proveedores = Proveedor.objects.all()
    else:
        proveedores = Proveedor.objects.filter(estado=True)

    return render(request, 'ProductoGranel/proveedores/lista.html',
                  {'proveedores': proveedores, 'mostrar_todos': mostrar_todos})

@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def crear_proveedor(request):
    """
    Permite registrar nuevos proveedores de productso a granel.
    Muestra un formulario para capturar la informacion de un nuevo
    proveedor. Al recibir una solicitud POST, procesa y valida
    los datos enviados mediante ProveedorForm.

    Si el formulario es valido, guarda el nuevo proveedor en la 
    base de datos, muestra una notificacion de exito y redirige 
    al listado de proveedores.
    Si existen errores de validadcion, vuelve a mostrar el formulario
    con los datos capturados para permitir su correccion.
    
    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos necesarios para registrar un proveedor.

    Returns:
        HttpResponse: Renderiza el formulario de creación de proveedores
            cuando se accede mediante GET o existen errores de validación.
        HttpResponseRedirect: Redirige al listado de proveedores cuando
            el registro se completa correctamente.

    Notes:
        - Requiere autenticación y alguno de los roles
          Producto a Granel o Recursos Humanos.
        - Utiliza ProveedorForm para validar los datos recibidos.
        - Solo procesa el formulario cuando la solicitud es POST.
        - Solo guarda el proveedor cuando el formulario es válido.
        - Crea un nuevo registro mediante form.save().
        - Muestra una notificación de éxito después del registro.
        - No modifica ni elimina proveedores existentes.
        - No modifica directamente productos, lotes ni existencias.
        - No procesa archivos adjuntos mediante request.FILES.
        - No utiliza una transacción atómica explícita.
    """
    if request.method == 'POST':
        form = ProveedorForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Proveedor creado correctamente.")
            return redirect('lista_proveedores')
    else:
        form = ProveedorForm()
    return render(request, 'ProductoGranel/proveedores/crear.html', {'form': form})

@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def editar_proveedor(request, pk):
    """
    Permite consultar y editar la información de un proveedor existente.

    Obtiene el proveedor correspondiente al identificador proporcionado
    y carga su información actual mediante ProveedorForm.

    Al recibir una solicitud POST, valida los datos enviados y, si el
    formulario es válido, actualiza el registro existente, muestra
    una notificación de éxito y redirige al listado de proveedores.

    Si existen errores de validación, vuelve a mostrar el formulario
    con los datos capturados para permitir su corrección.

    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos necesarios para editar el proveedor.
        pk (int): Identificador del proveedor que se desea modificar.

    Returns:
        HttpResponse: Renderiza el formulario de edición con los datos
            actuales del proveedor o los errores de validación.
        HttpResponseRedirect: Redirige al listado de proveedores cuando
            la actualización se completa correctamente.

    Notes:
        - Requiere autenticación y alguno de los roles
          Producto a Granel o Recursos Humanos.
        - Utiliza get_object_or_404() para obtener el proveedor.
        - Devuelve HTTP 404 si el proveedor solicitado no existe.
        - Utiliza ProveedorForm para validar los datos recibidos.
        - Actualiza el registro existente mediante instance=proveedor.
        - Solo guarda los cambios cuando el formulario es válido.
        - Muestra una notificación de éxito después de actualizar.
        - No crea nuevos proveedores ni elimina los existentes.
        - No modifica directamente productos, lotes ni existencias.
        - No procesa archivos adjuntos mediante request.FILES.
        - No utiliza una transacción atómica explícita.
    """
    proveedor = get_object_or_404(Proveedor, pk=pk)
    form = ProveedorForm(request.POST or None, instance=proveedor)
    if form.is_valid():
        form.save()
        messages.success(request, "Proveedor actualizado correctamente.")
        return redirect('lista_proveedores')
    return render(request, 'ProductoGranel/proveedores/editar.html', {'form': form, 'proveedor': proveedor})

@login_required
@requiere_roles("Producto a Granel", "Recursos Humanos")
def eliminar_proveedor(request, pk):
    """
    Desactiva logicamnete un proveedor existente.

    Obtiene el proveedor correspondiente al identificador proporcionado
    y modifica su campo esta a false, marcandolo como inactivo
    sin elimiar fiscamnete su registro de la base de datos.

    una vez guardado el cambio muerstra una notificacion de exito y redirige al lsitado de proveedores.

    Args:
        request (HttpRequest): Solicitud HTTP utilizada para ejecutar
            la desactivación del proveedor.
        pk (int): Identificador del proveedor que se desea desactivar.

    Returns:
        HttpResponseRedirect: Redirige al listado de proveedores
            después de guardar la desactivación.

    Notes:
        - Requiere autenticación y alguno de los roles
          Producto a Granel o Recursos Humanos.
        - Utiliza get_object_or_404() para obtener el proveedor.
        - Devuelve HTTP 404 si el proveedor solicitado no existe.
        - Realiza una eliminación lógica mediante estado=False.
        - Conserva el registro del proveedor en la base de datos.
        - No elimina ni modifica directamente los productos asociados.
        - No modifica las existencias ni los lotes del inventario.
        - No comprueba si el proveedor ya estaba desactivado.
        - Guarda los cambios mediante proveedor.save().
        - Muestra una notificación de éxito al finalizar.
        - No restringe explícitamente el método HTTP de la solicitud.
        - No utiliza una transacción atómica explícita.

    """
    proveedor = get_object_or_404(Proveedor, pk=pk)
    proveedor.estado = False
    proveedor.save()
    messages.success(request, "Proveedor desactivado correctamente.")
    return redirect('lista_proveedores')


# ''''''''''''''''''''''''''''''''''''''''''''PARA EL DAHBOAR


@login_required
def entradas_salidas_por_dia(request):
    """
    Obtiene las cantidades de entradas y salidas de productos a granel
    correspondientes a los ultimos 7 dias.
    Genera un intervalo de siete dias, incluyendo la fecha actual,
    y conuslta los detalles de entradas y salidas registradas durante
    dicho periodo.
    Agrupa los moviminetos por fecha mediante  TrunDate y calcula 
    la cantidad total de productos ingresados y retirados cada dia 
    mediante la funcion de agregacion Sum.
    Convierte los resultados a los valores numericos de tipo float y 
    asigna cero a los dias que no presentan moviminetos, garantizando
    que ambas series contengan siete valores en orden cronologico.

    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            los movimientos de inventario de los últimos siete días.

    Returns:
        JsonResponse: Respuesta JSON con los siguientes datos:
            - labels: Fechas del periodo en formato DD/MM.
            - entradas: Cantidades totales ingresadas por día.
            - salidas: Cantidades totales retiradas por día.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Considera los últimos siete días, incluyendo el día actual.
        - Consulta los modelos DetalleEntradaGranel y DetalleSalidaGranel.
        - Agrupa los movimientos por fecha mediante TruncDate.
        - Suma las cantidades registradas mediante Sum.
        - Convierte los totales obtenidos a valores de tipo float.
        - Asigna cero a los días sin movimientos.
        - No distingue entre productos, categorías o unidades de medida.
        - No considera las devoluciones como movimientos de entrada.
        - Proporciona datos para la generación de gráficas del dashboard.
        - No modifica registros ni existencias del inventario.
    """
    hoy = now().date()
    hace_7_dias = hoy - timedelta(days=6)
    dias = [hace_7_dias + timedelta(days=i) for i in range(7)]
    labels = [d.strftime("%d/%m") for d in dias]

    # Entradas por día (sumando cantidades)
    entradas = (
        DetalleEntradaGranel.objects
        .filter(entrada_granel__fecha_entrada__date__range=(hace_7_dias, hoy))
        .annotate(fecha=TruncDate('entrada_granel__fecha_entrada'))
        .values('fecha')
        .annotate(total=Sum('cantidad'))
        .order_by('fecha')
    )

    # Salidas por día (sumando cantidades)
    salidas = (
        DetalleSalidaGranel.objects
        .filter(salida_granel__fecha_salida__date__range=(hace_7_dias, hoy))
        .annotate(fecha=TruncDate('salida_granel__fecha_salida'))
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

@login_required
def top_productos_mas_utilizados(request):
    """
    Obtienelos cinco productos a granel con mayor cantidad de salidas
    durante el peridod de consulta.
    Consulta los detalles de las salidas registradas desde siete dias 
    antes de la fecha actual hasta el dia de hoy, considerando
    unicamnente los productos que se encuantran activos.
    Agrupa los movimientos por nombre del producto y calcula la 
    cantidad total retirada mediante la funcion de agregacion Sum.
    Ordena los resultados de mayor a menor cantidad y limita 
    la consulta a los primeros cinco productos.
    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            los productos con mayor cantidad de salidas.

    Returns:
        JsonResponse: Respuesta JSON con los siguientes datos:
            - labels: Nombres de los productos con mayores salidas.
            - data: Cantidades totales retiradas de cada producto,
              representadas mediante valores de tipo float.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Considera únicamente productos a granel activos.
        - Consulta los movimientos del modelo DetalleSalidaGranel.
        - Agrupa los resultados por nombre del producto.
        - Calcula las cantidades totales mediante Sum.
        - Ordena los productos por cantidad de salidas descendente.
        - Devuelve un máximo de cinco productos.
        - No distingue entre unidades de medida.
        - No descuenta las devoluciones de las cantidades retiradas.
        - Proporciona datos para la generación de gráficas del dashboard.
        - No modifica registros, lotes ni existencias del inventario.
    """
    hoy = now().date()
    hace_7_dias = hoy - timedelta(days=7)

    productos_top = (
        DetalleSalidaGranel.objects
        .filter(
            salida_granel__fecha_salida__date__range=(hace_7_dias, hoy),
            producto_granel__estado=True
        )
        .values('producto_granel__nombre')
        .annotate(total_salidas=Sum('cantidad'))
        .order_by('-total_salidas')[:5]
    )

    labels = [item['producto_granel__nombre'] for item in productos_top]
    data = [float(item['total_salidas']) for item in productos_top]

    return JsonResponse({
        'labels': labels,
        'data': data
    })




@login_required
def indicadores_dashboard(request):
    """
    Obtiene los indicadores generales del dasboard de productos a granel.

    Fonsulta los productos activos para calcular la cantidad total
    de productos registrados, los productos con existencia iguales
    o inferiores al stock minimo y aquellos que no tienen existencias.
    Tambi9en contabiliza los pedidos de produccion pendientes dentro
    de los ultimos 100 pedidos registrados, ordenados por identificador
    descendente.
    Calcula el valor monetario total del inventario multiplicando
    las existencias actuales de cada producto activo por su costo
    unitario y sumando los resultados obtenidos
    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            los indicadores generales del inventario a granel.

    Returns:
        JsonResponse: Respuesta JSON con los siguientes indicadores:
            - total_productos: Cantidad total de productos activos.
            - productos_bajo_min: Cantidad de productos con stock
              positivo e igual o inferior al stock mínimo.
            - productos_sin_stock: Cantidad de productos con stock cero.
            - pedidos_pendientes: Cantidad de pedidos pendientes
              dentro de los últimos 100 pedidos registrados.
            - valor_total_stock: Valor monetario total de las
              existencias de los productos activos.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Considera únicamente productos a granel activos.
        - Incluye productos cuyo stock es igual al stock mínimo.
        - Excluye los productos sin existencias del indicador bajo mínimo.
        - Utiliza expresiones F() para comparar campos del modelo.
        - Limita la consulta de pedidos a los últimos 100 identificadores.
        - Utiliza ExpressionWrapper y DecimalField para calcular
          el valor monetario de las existencias.
        - Calcula el valor total del inventario mediante Sum.
        - Devuelve cero cuando no existe un valor total calculado.
        - Utiliza el stock general del producto, sin consultar
          directamente las cantidades de sus lotes.
        - Proporciona los indicadores para las tarjetas del dashboard.
        - No modifica registros, pedidos, lotes ni existencias.

    """
    productos_activos = ProductoGranel.objects.filter(estado=True)

    total_productos = productos_activos.count()
    # Productos con stock < stock_min, pero excluyendo los que tienen stock == 0
    productos_bajo_min = productos_activos.filter(
        stock__lte=F('stock_min'),  # Cambiado < a <=
        stock__gt=0
    ).count()

    # Productos sin stock
    productos_sin_stock = productos_activos.filter(stock=0).count()

    # Pedidos pendientes
    ultimos_pedidos_ids = PedidoProduccion.objects.order_by('-id').values_list('id', flat=True)[:100]
    pedidos_pendientes = PedidoProduccion.objects.filter(id__in=ultimos_pedidos_ids, estado='pendiente').count()

    # Valor total del stock (stock * costo), solo para productos activos
    productos_con_valor = productos_activos.annotate(
        valor_total=ExpressionWrapper(
            F('stock') * F('costo'),
            output_field=DecimalField()
        )
    )
    valor_total_stock = productos_con_valor.aggregate(total=Sum('valor_total'))['total'] or 0

    return JsonResponse({
        'total_productos': total_productos,
        'productos_bajo_min': productos_bajo_min,
        'productos_sin_stock': productos_sin_stock,
        'pedidos_pendientes': pedidos_pendientes,
        'valor_total_stock': valor_total_stock,
    })


@login_required
def recursos_humanos_json(request):
    """
    Obtiene los productos a granel con existencias inferiores al stock
    minimo o sin existencias, incluyendo la informacion de sus proveddores.
    Consulta unicamnete los productos activos y los clasiica en 2 grupos:
    productos con stock positivo inferior al minimo establecido
    y productos cuyo stock es igual a cero .
    Optimiza las consultas meidnate select_related para obtener
    la informacion de los proveedores y las categorias asociadas,
    evitando consultas adicionales por cada producto.
    Serializa los resultados mediante una funcion interna que convierte 
    las existencias a valores de tipo float e incluye los datos de 
    contacto del proveedor
    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            los productos que requieren atención por falta de existencias.

    Returns:
        JsonResponse: Respuesta JSON con los siguientes datos:
            - bajo_stock: Lista de productos con existencias positivas
              inferiores al stock mínimo.
            - sin_stock: Lista de productos sin existencias.

        Cada producto incluye su nombre, categoría, stock actual,
        stock mínimo, proveedor, teléfono y correo electrónico.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Considera únicamente productos a granel activos.
        - Excluye los productos cuyo stock es igual al stock mínimo.
        - Utiliza expresiones F() para comparar las existencias.
        - Optimiza las consultas mediante select_related().
        - Convierte el stock y stock mínimo a valores de tipo float.
        - Asigna cadenas vacías cuando el proveedor no tiene
          teléfono o correo electrónico registrado.
        - Utiliza ensure_ascii=False para conservar los caracteres
          especiales y acentos en la respuesta JSON.
        - No establece un orden explícito para los resultados.
        - No consulta directamente las existencias de los lotes.
        - No modifica productos, proveedores ni existencias.
    """
    bajo_qs = ProductoGranel.objects.filter(
        estado=True,
        stock__lt=F('stock_min'),
        stock__gt=0
    ).select_related('proveedor', 'categoria_producto')

    sin_qs = ProductoGranel.objects.filter(
        estado=True,
        stock=0
    ).select_related('proveedor', 'categoria_producto')

    def serialize(qs):
        return [
            {
                'nombre': p.nombre,
                'categoria': p.categoria_producto.nombre,
                'stock': float(p.stock),
                'stock_min': float(p.stock_min),
                'proveedor': p.proveedor.nombre,
                'telefono': p.proveedor.telefono or '',
                'correo': p.proveedor.correo or '',
            }
            for p in qs
        ]

    return JsonResponse({
        'bajo_stock': serialize(bajo_qs),
        'sin_stock': serialize(sin_qs),
    }, json_dumps_params={'ensure_ascii': False})

@login_required
def lista_productos_granel(request):
    """
    Muestra el listado de productos a granel activos en el módulo
    de Producción.

    Consulta los registros del modelo ProductoGranel cuyo campo
    estado es igual a True y envía los resultados al template
    correspondiente para su visualización.

    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            el listado de productos a granel.

    Returns:
        HttpResponse: Renderiza el template
            Produccion/lista_produccion_productoG.html con el listado
            de productos activos.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Considera únicamente productos a granel activos.
        - Incluye productos independientemente de su stock actual.
        - No establece un orden explícito para los resultados.
        - No aplica filtros adicionales ni paginación.
        - No consulta directamente las existencias de los lotes.
        - No modifica registros ni existencias del inventario.
    """
    productos = ProductoGranel.objects.filter(estado=True)
    return render(request, 'Produccion/lista_produccion_productoG.html', {'productos': productos})


# Lista de pedidos el dia de Hoy



@login_required
@require_GET
def pedidos_hoy_json(request):
    """
    Obtiene los pedidos de producción registrados durante el día actual
    junto con sus respectivos detalles en formato JSON.

    Consulta los pedidos cuya fecha de registro corresponde al día
    actual y los ordena de forma descendente por fecha, mostrando
    primero los más recientes.

    Para cada pedido, obtiene los detalles de los productos solicitados,
    incluyendo su nombre, cantidad, unidad de medida y usuario asociado.
    Utiliza select_related para optimizar la consulta de los productos
    a granel relacionados con cada detalle.

    Args:
        request (HttpRequest): Solicitud HTTP GET utilizada para consultar
            los pedidos de producción del día actual.

    Returns:
        JsonResponse: Lista de pedidos de producción que incluye:
            - id: Identificador del pedido.
            - fecha: Fecha y hora en formato YYYY-MM-DD HH:MM.
            - usuario: Nombre del usuario asociado al pedido.
            - nota: Observaciones registradas en el pedido.
            - estado: Nombre descriptivo del estado del pedido.
            - detalles: Lista de productos solicitados, incluyendo
              nombre, cantidad, unidad de medida y usuario asociado.

    Notes:
        - Requiere que el usuario esté autenticado.
        - Solo permite solicitudes HTTP GET.
        - Devuelve HTTP 405 si se utiliza otro método HTTP.
        - No tiene restricciones de roles específicas.
        - Considera únicamente los pedidos registrados el día actual.
        - Incluye pedidos independientemente de su estado.
        - Ordena los pedidos del más reciente al más antiguo.
        - Convierte las cantidades solicitadas a valores de tipo float.
        - Utiliza get_estado_display() para obtener el estado descriptivo.
        - Utiliza first_name para mostrar el nombre de los usuarios.
        - Utiliza safe=False para devolver una lista como respuesta JSON.
        - Devuelve una lista vacía si no existen pedidos durante el día.
        - No modifica pedidos, productos, lotes ni existencias.
    """
    hoy = now().date()
    pedidos = PedidoProduccion.objects.filter(fecha_pedido__date=hoy).order_by('-fecha_pedido')

    data = []
    for pedido in pedidos:
        detalles = DetallePedidoProduccion.objects.filter(pedido_produccion=pedido).select_related('producto_granel')
        detalles_data = [
            {
                "producto": detalle.producto_granel.nombre,
                "cantidad": float(detalle.cantidad),
                "unidad": detalle.producto_granel.unidad_medida,
                "usuario": detalle.usuario.first_name,
            }
            for detalle in detalles
        ]
        data.append({
            "id": pedido.id,
            "fecha": pedido.fecha_pedido.strftime('%Y-%m-%d %H:%M'),
            "usuario": pedido.usuario.first_name,
            "nota": pedido.nota,
            "estado": pedido.get_estado_display(),
            "detalles": detalles_data,
        })

    return JsonResponse(data, safe=False)

@login_required
def historial_entradas(request):
    """
    Muestra el historial de netradas de productos a granel
    correspondientes a una fecha seleccionada.
    Obtienen la fecha de consulta mediante el parametor GET fecha
    y utiliza la fecha actual como valor predeterminado cuando
    no se porporciona una fecha, no se reconoce su formato 
    o corresponde a un dia futuro
    Consulta las entradas registradas durante la fecfha seleccionada,
    optimiza la obtencion del usuario asociado mediante select_related
    y ordena lso resultados del mas reciente al mas antiguo

    Args:
        request (HttpRequest): Solicitud HTTP que puede contener
            el parámetro 'fecha' en formato YYYY-MM-DD.

    Returns:
        HttpResponse: Renderiza el template
            ProductoGranel/historial/entradas.html con los siguientes datos:
            - entradas: Listado de entradas de la fecha seleccionada.
            - fecha_seleccionada: Fecha utilizada para filtrar las entradas.
            - hoy: Fecha actual según la zona horaria configurada.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza timezone.localdate() para obtener la fecha actual.
        - Utiliza parse_date() para interpretar la fecha recibida.
        - No permite consultar fechas posteriores al día actual.
        - Consulta únicamente las entradas de la fecha seleccionada.
        - Optimiza la consulta del usuario mediante select_related().
        - Ordena las entradas por fecha descendente.
        - No aplica paginación a los resultados.
        - No consulta directamente los detalles de las entradas.
        - No modifica registros, productos, lotes ni existencias.
    """
    hoy = timezone.localdate()
    fecha_parametro = request.GET.get('fecha')
    fecha_seleccionada = parse_date(fecha_parametro) if fecha_parametro else hoy

    if fecha_seleccionada is None or fecha_seleccionada > hoy:
        fecha_seleccionada = hoy

    entradas = EntradaGranel.objects.filter(
        fecha_entrada__date=fecha_seleccionada
    ).select_related('usuario').order_by('-fecha_entrada')

    return render(request, 'ProductoGranel/historial/entradas.html', {
        'entradas': entradas,
        'fecha_seleccionada': fecha_seleccionada,
        'hoy': hoy
    })


@login_required
def fechas_entradas_granel(request):
    """
    Obtiene las fechas de un mes determiando en las que se registraron
    entradas de productos a granel y la cantidad de registros por día.

    Recibe el año y el mes mediante parámetros GET, utilizando los
    valores correspondientes a la fecha actual cuando no se proporcionan.

    Calcula el intervalo comprendido entre el primer día del mes
    seleccionado y el primer día del mes siguiente, contemplando
    el cambio de año cuando se consulta diciembre.

    Agrupa las entradas por fecha mediante TruncDate y contabiliza
    los registros de cada día utilizando la función de agregación Count.

    Args:
        request (HttpRequest): Solicitud HTTP que puede contener
            los siguientes parámetros GET:
            - anio (int): Año que se desea consultar.
            - mes (int): Mes que se desea consultar, entre 1 y 12.

    Returns:
        JsonResponse: Respuesta JSON con un diccionario 'fechas',
            cuyas claves corresponden a las fechas en formato YYYY-MM-DD
            y cuyos valores representan la cantidad de entradas
            registradas durante cada día.
        JsonResponse: Respuesta con código HTTP 400 cuando el mes
            o el año proporcionados son inválidos.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza timezone.localdate() para obtener la fecha actual.
        - Valida los parámetros de año y mes recibidos.
        - Controla las excepciones ValueError, TypeError y OverflowError.
        - Contempla correctamente la transición entre diciembre y enero.
        - Utiliza un intervalo de fechas con límite superior exclusivo.
        - Agrupa los registros por día mediante TruncDate.
        - Contabiliza registros de entradas, no cantidades de productos.
        - Ordena los resultados cronológicamente.
        - Incluye únicamente fechas que presentan entradas registradas.
        - Devuelve un diccionario vacío si no existen entradas en el mes.
        - No restringe la consulta de meses o años futuros.
        - No modifica registros, productos, lotes ni existencias.
    """
    hoy = timezone.localdate()
    try:
        anio = int(request.GET.get('anio', hoy.year))
        mes = int(request.GET.get('mes', hoy.month))
        inicio = date(anio, mes, 1)
        fin = date(anio + 1, 1, 1) if mes == 12 else date(anio, mes + 1, 1)
    except (ValueError, TypeError, OverflowError):
        return JsonResponse({'error': 'Mes o año inválido'}, status=400)

    fechas = (
        EntradaGranel.objects.filter(fecha_entrada__date__gte=inicio, fecha_entrada__date__lt=fin)
        .annotate(dia=TruncDate('fecha_entrada'))
        .values('dia')
        .annotate(total=Count('id'))
        .order_by('dia')
    )

    return JsonResponse({
        'fechas': {registro['dia'].isoformat(): registro['total'] for registro in fechas}
    })


@login_required
def detalle_historial_entrada(request,entrada_id):
    """
    Muestra la información detallada de una entrada de productos a granel
    registrada en el historial de movimientos.

    Obtiene la entrada correspondiente al identificador proporcionado
    y consulta todos los detalles asociados a dicho registro.

    Optimiza las consultas mediante select_related para obtener
    la información de los productos a granel y sus respectivos
    proveedores, evitando consultas adicionales al acceder a estos datos.

    Args:
        request (HttpRequest): Solicitud HTTP utilizada para consultar
            el detalle de una entrada de productos a granel.
        entrada_id (int): Identificador de la entrada que se desea consultar.

    Returns:
        HttpResponse: Renderiza el template
            ProductoGranel/historial/detalle_entrada.html con los
            siguientes datos:
            - entrada: Registro principal de la entrada.
            - detalles: Listado de los detalles asociados a la entrada.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza get_object_or_404() para obtener la entrada.
        - Devuelve HTTP 404 si la entrada solicitada no existe.
        - Consulta los detalles mediante DetalleEntradaGranel.
        - Optimiza las consultas de productos y proveedores
          mediante select_related().
        - No establece un orden explícito para los detalles.
        - No restringe la consulta según la fecha de la entrada.
        - No carga explícitamente los lotes mediante select_related().
        - No modifica registros, productos, lotes ni existencias.
    """
    entrada=get_object_or_404(
        EntradaGranel,
        id=entrada_id
    )

    detalles=DetalleEntradaGranel.objects.filter(
        entrada_granel=entrada
    ).select_related(
        'producto_granel',
        'producto_granel__proveedor'
    )

    return render(
        request,
        'ProductoGranel/historial/detalle_entrada.html',
        {
            'entrada': entrada,
            'detalles': detalles
        }
    )