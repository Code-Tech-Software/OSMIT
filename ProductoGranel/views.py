from . import models
from .models import PedidoProduccion, DetallePedidoProduccion, ProductoGranel, SalidaGranel, DetalleSalidaGranel, Lote, \
    EntradaGranel, DetalleEntradaGranel, DevolucionGranel, DetalleDevolucionGranel, DetalleCorteInventarioGranel, \
    CorteInventarioGranel, CategoriaProducto, Proveedor
from .forms import ProductoGranelForm, SalidaGranelForm, PedidoProduccionForm, DevolucionGranelForm, \
    CorteInventarioForm, CategoriaProductoForm, ProveedorForm
from django.db import transaction
from decimal import Decimal
from django.utils import timezone
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Sum
from datetime import timedelta
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from .models import ProductoGranel
from .forms import ProductoGranelForm
from django.views.decorators.http import require_POST
from Usuario.decorators import requiere_roles,solo_administrador
from .utils.lotes import obtener_siguiente_numero_lote
from datetime import date
from django.db.models import Prefetch
from django.utils.dateparse import parse_date
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.db.models import Count
from django.db.models.functions import TruncDate
from datetime import date, timedelta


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
    Vista para listar los pedidos de producción.
    Se muestran todos los pedidos ordenados por fecha, de modo que los más recientes aparezcan primero.
    """
    pedidos = PedidoProduccion.objects.all().order_by('-fecha_pedido')[:100]  # Solo consulta 100
    return render(request, 'ProductoGranel/pedidos/lista_pedidos.html', {'pedidos': pedidos})


@login_required
@requiere_roles("Producción")
def lista_pedidos_produccion(request):
    """
    Vista para listar los pedidos de producción.
    Se muestran todos los pedidos ordenados por fecha, de modo que los más recientes aparezcan primero.
    """
    pedidos = PedidoProduccion.objects.all().order_by('-fecha_pedido')[:100]  # Solo consulta 100
    return render(request, 'Produccion/lista_pedidos.html', {'pedidos': pedidos})


@login_required
def aceptar_pedido_produccion(request, pedido_id):
    """
    Vista para aceptar un pedido de producción.
    Se valida que exista stock suficiente en los lotes activos para cada producto, se descuenta utilizando
    la lógica FIFO (por lotes) y se registra la salida correspondiente.
    Finalmente, se actualiza el pedido a 'en_produccion' y se marca como procesado.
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
    pedido = get_object_or_404(PedidoProduccion, pk=pedido_id)
    if pedido.estado == 'pendiente':
        pedido.estado = 'rechazado'
        pedido.save()
        messages.success(request, f'El pedido #{pedido.id} fue rechazado correctamente.')
    else:
        messages.error(request, 'Este pedido no puede ser rechazado.')
    return redirect('lista_pedidos')  # Reemplaza con el nombre de la vista actual


from django.conf import settings
import pusher


def get_pusher_client():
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
    Registra devoluciones únicamente de salidas del día actual.
    Conserva las validaciones de cantidades, lotes y stock.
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
    Muestra las salidas de la fecha seleccionada (hoy por defecto).
    Solo permite registrar devoluciones de salidas del día actual.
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
    Vista para realizar el corte de inventario.
    Se listan todos los productos activos y se muestra el stock teórico.
    El operario ingresa el stock real y se calcula la diferencia.
    Si al finalizar el corte ninguna diferencia es encontrada, se marca como 'correcto'.
    De lo contrario, se marca como 'pendiente' (requiere ajuste).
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
    Vista para listar los cortes de inventario.
    Un corte requiere ajuste si su estado es 'pendiente'.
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
    Ajusta el inventario según el stock real del corte.
    Si no existen lotes activos y hay stock positivo, crea un lote
    con numeración consecutiva independiente por producto.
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
    Vista para mostrar los detalles de un corte de inventario.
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
    Lista productos a granel con sus lotes disponibles,
    conservando el filtro de productos activos e inactivos.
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
    Permite editar un producto a granel existente.
    """
    producto = get_object_or_404(ProductoGranel, pk=pk)
    if request.method == 'POST':
        form = ProductoGranelForm(request.POST, request.FILES, instance=producto)
        if form.is_valid():
            form.save()
            messages.success(request, "Producto actualizado correctamente.")  # esto para las notificaciones
            return redirect('listar_productos_granel')
    else:
        form = ProductoGranelForm(instance=producto)
    return render(request, 'ProductoGranel/productos/editar_producto.html', {'form': form})


@login_required
def eliminar_producto_granel(request, pk):
    """
    Elimina lógicamente un producto a granel cambiando su estado a False.
    """
    producto = get_object_or_404(ProductoGranel, pk=pk)
    producto.estado = False
    producto.save()
    messages.success(request, "Producto desactivado correctamente.")
    return redirect('listar_productos_granel')


# CATEGORIAS DE PRODUCTOS--------------------------------------------------------------------------------

def lista_categorias(request):
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    if mostrar_todos:
        categorias = CategoriaProducto.objects.all()
    else:
        categorias = CategoriaProducto.objects.filter(estado=True)

    return render(request, 'ProductoGranel/categorias/lista.html',
                  {'categorias': categorias, 'mostrar_todos': mostrar_todos})


def crear_categoria(request):
    if request.method == 'POST':
        form = CategoriaProductoForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Categoría de Productos creada correctamente.")
            return redirect('lista_categorias')
    else:
        form = CategoriaProductoForm()
    return render(request, 'ProductoGranel/categorias/crear.html', {'form': form})


def editar_categoria(request, pk):
    categoria = get_object_or_404(CategoriaProducto, pk=pk)
    form = CategoriaProductoForm(request.POST or None, request.FILES or None, instance=categoria)
    if form.is_valid():
        form.save()
        messages.success(request, "Categoría de Productos actualizada correctamente.")
        return redirect('lista_categorias')
    return render(request, 'ProductoGranel/categorias/editar.html', {'form': form, 'categoria': categoria})


def eliminar_categoria(request, pk):
    categoria = get_object_or_404(CategoriaProducto, pk=pk)
    categoria.estado = False
    categoria.save()
    messages.success(request, "Categoría de Productos desactivada correctamente.")
    return redirect('lista_categorias')


# ==========-------------------------------------------------------------------------PROVEEDORES DE PRODUCTO A GRANEL#
def lista_proveedores(request):
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    if mostrar_todos:
        proveedores = Proveedor.objects.all()
    else:
        proveedores = Proveedor.objects.filter(estado=True)

    return render(request, 'ProductoGranel/proveedores/lista.html',
                  {'proveedores': proveedores, 'mostrar_todos': mostrar_todos})


def crear_proveedor(request):
    if request.method == 'POST':
        form = ProveedorForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Proveedor creado correctamente.")
            return redirect('lista_proveedores')
    else:
        form = ProveedorForm()
    return render(request, 'ProductoGranel/proveedores/crear.html', {'form': form})


def editar_proveedor(request, pk):
    proveedor = get_object_or_404(Proveedor, pk=pk)
    form = ProveedorForm(request.POST or None, instance=proveedor)
    if form.is_valid():
        form.save()
        messages.success(request, "Proveedor actualizado correctamente.")
        return redirect('lista_proveedores')
    return render(request, 'ProductoGranel/proveedores/editar.html', {'form': form, 'proveedor': proveedor})


def eliminar_proveedor(request, pk):
    proveedor = get_object_or_404(Proveedor, pk=pk)
    proveedor.estado = False
    proveedor.save()
    messages.success(request, "Proveedor desactivado correctamente.")
    return redirect('lista_proveedores')


# ''''''''''''''''''''''''''''''''''''''''''''PARA EL DAHBOAR

from datetime import timedelta
from django.utils.timezone import now
from django.db.models.functions import TruncDate
from django.http import JsonResponse


def entradas_salidas_por_dia(request):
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


def top_productos_mas_utilizados(request):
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


from django.db.models import F, Sum, DecimalField, ExpressionWrapper


def indicadores_dashboard(request):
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
    Retorna JSON con lista de productos bajo stock mínimo y sin stock,
    incluyendo datos del proveedor.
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


def lista_productos_granel(request):
    # Filtra los productos cuyo estado es True
    productos = ProductoGranel.objects.filter(estado=True)
    return render(request, 'Produccion/lista_produccion_productoG.html', {'productos': productos})


# Lista de pedidos el dia de Hoy
from django.views.decorators.http import require_GET


@login_required
@require_GET
def pedidos_hoy_json(request):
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