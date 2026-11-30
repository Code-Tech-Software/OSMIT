from django.db import transaction

from ProductoGranel.models import User
from ProductoTerminado.models import Vehiculo, Ruta, Cliente, ClienteDiasVisita, DetalleSalidaPTerminado, InventarioRuta, SalidaPTerminado
from VehiculosRutas.forms import VehiculoForm, ClienteDiasVisitaForm,ClienteDiasVisitaFormSet
from .forms import ClienteForm
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from .forms import RutaForm
from django.contrib import messages
from django.template.loader import get_template
from xhtml2pdf import pisa
from django.http import HttpResponse
from datetime import date, timedelta
from django.db.models import Q, OuterRef, Subquery, IntegerField
from django.db.models.functions import Coalesce
from django.utils import timezone
from urllib.parse import urlencode


@login_required
def listar_vehiculos(request):
    """
    Muestra el listado de vehiculos registrados en el sistema,
    permitiendo consultar unicamente los activos o todos los existentes.
    Obtiene el parametro GET 'mostrar_todos' para determinar si deben
    incluirse los vehiculos inactivos. De manera predeterminada,
    consulta unicamente aquellos cuyo campo estado es igual a True.

    Args:
        request (HttpRequest): Solicitud HTTP que puede contener
            el parámetro 'mostrar_todos' con valor '1' para incluir
            todos los vehículos registrados.

    Returns:
        HttpResponse: Renderiza el template
            VehiculosRutas/vehiculos/listar_vehiculos.html con los
            siguientes datos:
            - vehiculos: Listado de vehículos según el filtro aplicado.
            - mostrar_todos: Valor booleano que indica si se incluyen
              los vehículos inactivos.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Muestra únicamente los vehículos activos de forma predeterminada.
        - Permite consultar vehículos activos e inactivos.
        - Utiliza el campo estado para filtrar los registros.
        - No establece un orden explícito para los resultados.
        - No aplica paginación ni filtros adicionales.
        - No modifica ni elimina registros de vehículos.
        - No modifica las rutas ni las minibodegas asociadas.
    """
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    if mostrar_todos:
        vehiculos = Vehiculo.objects.all()
    else:
        vehiculos = Vehiculo.objects.filter(estado=True)

    return render(request, 'VehiculosRutas/vehiculos/listar_vehiculos.html',
                  {'vehiculos': vehiculos, 'mostrar_todos': mostrar_todos})


@login_required
def agregar_vehiculo(request):
    """
    Permite agregar un nuevo vehículo.

    Muestra un fromulario para capturar la informacion del vehiculo.
    Al recibir una solicitud POST, procesa los datos y archivos
    enviados mediante VehiculoForm.

    Si el formulario es valido, guarda el nuevo vehiculo en la base
    de datos, muestra una notificacion de exito y redirige al listado}
    de vehiculos.
    Si existen erroresde validacion, vuelve a mostrar el formulario 
    con los datos capturados para permitir su correcion.
    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos y archivos necesarios para registrar un vehículo.

    Returns:
        HttpResponse: Renderiza el template
            VehiculosRutas/vehiculos/agregar_vehiculo.html con el
            formulario de registro o los errores de validación.
        HttpResponseRedirect: Redirige al listado de vehículos cuando
            el registro se completa correctamente.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza VehiculoForm para validar los datos recibidos.
        - Procesa los datos enviados mediante request.POST.
        - Permite recibir archivos mediante request.FILES.
        - Solo guarda el vehículo cuando el formulario es válido.
        - Crea un nuevo registro mediante form.save().
        - Muestra una notificación de éxito después del registro.
        - No modifica ni elimina vehículos existentes.
        - No asigna directamente rutas ni minibodegas al vehículo.
        - No utiliza una transacción atómica explícita.
    """
    if request.method == 'POST':
        form = VehiculoForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Vehículo agregado correctamente.")
            return redirect('listar_vehiculos')
    else:
        form = VehiculoForm()
    return render(request, 'VehiculosRutas/vehiculos/agregar_vehiculo.html', {'form': form})


@login_required
def editar_vehiculo(request, pk):
    """
    Permite consultar y actuliazar la informacion de un vehiculo
    existente en el sistema.
    Obtiene el vehiculo correspondiente al identificador proporcionado
    y carga su informacion actual mediante vehiculoForm.
    Al recibir una solicitud POST, procesa y valida los datos y
    archivos enviados. Si el formulario es valido, guarda los cambios,
    muestra una notificacion de exito y redirige al lsiatdo de vehiculos.
    Si existen errores de validacion, vuelve a mostrar el formulario
    con los datos capturados para permitir su correción.
    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos y archivos necesarios para actualizar el vehículo.
        pk (int): Identificador del vehículo que se desea modificar.

    Returns:
        HttpResponse: Renderiza el template
            VehiculosRutas/vehiculos/editar_vehiculo.html con el
            formulario de edición o los errores de validación.
        HttpResponseRedirect: Redirige al listado de vehículos cuando
            la actualización se completa correctamente.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza get_object_or_404() para obtener el vehículo.
        - Devuelve HTTP 404 si el vehículo solicitado no existe.
        - Utiliza VehiculoForm para validar los datos recibidos.
        - Procesa los datos enviados mediante request.POST.
        - Permite recibir archivos mediante request.FILES.
        - Utiliza instance=vehiculo para actualizar el registro existente.
        - Solo guarda los cambios cuando el formulario es válido.
        - Muestra una notificación de éxito después de la actualización.
        - Permite editar vehículos activos e inactivos.
        - No crea nuevos vehículos ni elimina los existentes.
        - No modifica directamente las rutas ni minibodegas asociadas.
        - No utiliza una transacción atómica explícita.
    """
    vehiculo = get_object_or_404(Vehiculo, pk=pk)
    if request.method == 'POST':
        form = VehiculoForm(request.POST, request.FILES, instance=vehiculo)
        if form.is_valid():
            form.save()
            messages.success(request, "Vehículo actualizado correctamente.")
            return redirect('listar_vehiculos')
    else:
        form = VehiculoForm(instance=vehiculo)
    return render(request, 'VehiculosRutas/vehiculos/editar_vehiculo.html', {'form': form})


@login_required
def eliminar_vehiculo(request, pk):
    """
    Realiza la eliminacion logica de un vehiculo registrado en el sistema.
    Obtiene el vehiculo correspondiente al identificador proporcionado
    y modifica su campo estado a False, marcandolo como inactivo
    sin eliminar fisicamente su registro de la base de datos.
    Una vez guardado el cambio, muestra una notificacion de exito
    y redirige al listado de vehiculos.
    Args:
        request (HttpRequest): Solicitud HTTP utilizada para ejecutar
            la desactivación del vehículo.
        pk (int): Identificador del vehículo que se desea desactivar.

    Returns:
        HttpResponseRedirect: Redirige al listado de vehículos
            después de guardar correctamente la desactivación.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza get_object_or_404() para obtener el vehículo.
        - Devuelve HTTP 404 si el vehículo solicitado no existe.
        - Realiza una eliminación lógica mediante estado=False.
        - Conserva el registro del vehículo en la base de datos.
        - No comprueba si el vehículo ya se encuentra desactivado.
        - No verifica si el vehículo tiene una ruta asignada.
        - No modifica directamente las rutas ni minibodegas asociadas.
        - Guarda los cambios mediante vehiculo.save().
        - Muestra una notificación de éxito después de la desactivación.
        - No restringe explícitamente el método HTTP de la solicitud.
        - No utiliza una transacción atómica explícita.
    """
    vehiculo = get_object_or_404(Vehiculo, pk=pk)
    vehiculo.estado = False
    vehiculo.save()
    messages.success(request, "Vehículo desactivado correctamente.")
    return redirect('listar_vehiculos')


# ------------------------------------------------RUTAS

@login_required
def listar_rutas(request):
    """
    Muestra el listado de rutas registrado en el sistema,
    permitiendo consultar unicamente las actividades o todas las existentes.
    Obtiene el parametro GET 'mostrar_todos' para determinar si deben
    incluirse las rutas inactivas.De manera predeterminada, consulta
    unicamente aquellas cuyo campo estado es igaul a True.
    Args:
        request (HttpRequest): Solicitud HTTP que puede contener
            el parámetro 'mostrar_todos' con valor '1' para incluir
            todas las rutas registradas.

    Returns:
        HttpResponse: Renderiza el template
            VehiculosRutas/rutas/listar_rutas.html con los siguientes datos:
            - rutas: Listado de rutas según el filtro aplicado.
            - mostrar_todos: Valor booleano que indica si se incluyen
              las rutas inactivas.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Muestra únicamente las rutas activas de forma predeterminada.
        - Permite consultar rutas activas e inactivas.
        - Utiliza el campo estado para filtrar los registros.
        - No establece un orden explícito para los resultados.
        - No aplica paginación ni filtros adicionales.
        - No modifica ni elimina registros de rutas.
        - No modifica los vehículos, clientes ni minibodegas asociados.
    """
    mostrar_todos = request.GET.get('mostrar_todos') == '1'
    if mostrar_todos:
        rutas = Ruta.objects.all()
    else:
        rutas = Ruta.objects.filter(estado=True)

    return render(request, 'VehiculosRutas/rutas/listar_rutas.html', {'rutas': rutas, 'mostrar_todos': mostrar_todos})


@login_required
def agregar_ruta(request):
    """
    Permite registrar una nueva ruta en el sistema.
    Muestra un formulario para capturar la informacion de la ruta.
    Al recibir una solicitud POST, procesa y valida los datos
    enciados mediante RutaForm.
    Si el fromulario es valido, guarda la nueva ruta en la base 
    de datos, muestra una notificacion de exito y redirige al 
    listado de rutas.
    Si existen errores de validacion, vuelve a mostrar el formulario
    con los datos capturados para permitir su correcion.
    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos necesarios para registrar una nueva ruta.

    Returns:
        HttpResponse: Renderiza el template
            VehiculosRutas/rutas/agregar_ruta.html con el formulario
            de registro o los errores de validación.
        HttpResponseRedirect: Redirige al listado de rutas cuando
            el registro se completa correctamente.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza RutaForm para validar los datos recibidos.
        - Procesa los datos enviados mediante request.POST.
        - Muestra un formulario vacío cuando la solicitud no es POST.
        - Solo guarda la ruta cuando el formulario es válido.
        - Crea un nuevo registro mediante form.save().
        - Muestra una notificación de éxito después del registro.
        - No modifica ni elimina rutas existentes.
        - No procesa archivos adjuntos mediante request.FILES.
        - No crea directamente vehículos, clientes ni minibodegas.
        - No utiliza una transacción atómica explícita.
    """
    if request.method == 'POST':
        form = RutaForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Ruta agregada correctamente.")
            return redirect('listar_rutas')
    else:
        form = RutaForm()
    return render(request, 'VehiculosRutas/rutas/agregar_ruta.html', {'form': form})


@login_required
def editar_ruta(request, pk):
    """
    Permite consultar y actualizarla informacion de una ruta
    existente en el sistema.
    Obtiene la ruta correspondinte al identificador proporcionado
    y carga su informacion actual mediante RutaForm.
    Al recibir una solicitud POST, procesa y valida los datos
    enciados.Si el formulario es valido, guarda los cambios,
    Muestra una notificacion de exito y redirige al listado de rutas.
    Si existen errores de validadcion, vuelve a mostara el formulario
    con los datos capturados para permitir su corrección.
    Args:
        request (HttpRequest): Solicitud HTTP GET o POST que contiene
            los datos necesarios para actualizar la ruta.
        pk (int): Identificador de la ruta que se desea modificar.

    Returns:
        HttpResponse: Renderiza el template
            VehiculosRutas/rutas/editar_ruta.html con el formulario
            de edición o los errores de validación.
        HttpResponseRedirect: Redirige al listado de rutas cuando
            la actualización se completa correctamente.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza get_object_or_404() para obtener la ruta.
        - Devuelve HTTP 404 si la ruta solicitada no existe.
        - Utiliza RutaForm para validar los datos recibidos.
        - Procesa los datos enviados mediante request.POST.
        - Utiliza instance=ruta para actualizar el registro existente.
        - Solo guarda los cambios cuando el formulario es válido.
        - Muestra una notificación de éxito después de la actualización.
        - Permite editar rutas activas e inactivas.
        - No crea nuevas rutas ni elimina las existentes.
        - No procesa archivos adjuntos mediante request.FILES.
        - No modifica directamente los clientes ni minibodegas asociados.
        - No utiliza una transacción atómica explícita.
    """  
    ruta = get_object_or_404(Ruta, pk=pk)
    if request.method == 'POST':
        form = RutaForm(request.POST, instance=ruta)
        if form.is_valid():
            form.save()
            messages.success(request, "Ruta actualizada correctamente.")
            return redirect('listar_rutas')
    else:
        form = RutaForm(instance=ruta)
    return render(request, 'VehiculosRutas/rutas/editar_ruta.html', {'form': form})


@login_required
def eliminar_ruta(request, pk):
    """
    Realiza la eliminacion logica de una ruta registrada en el sistema.
    Obtiene la ruta correspondiente al identificador proporcionado
    y modifica su campo estado a False, marcandola como inactiva
    sin eliminar fisicamente su registro de la base de datos.
    U   na vez guardadoel cambio, muestra una notificacion de exito
    y redirige al listado de rutas.
    Una vez guardado el cambio,Muestra una notificacion de exito
    y redirige al listado de rutas.
    Args:
        request (HttpRequest): Solicitud HTTP utilizada para ejecutar
            la desactivación de la ruta.
        pk (int): Identificador de la ruta que se desea desactivar.

    Returns:
        HttpResponseRedirect: Redirige al listado de rutas
            después de guardar correctamente la desactivación.

    Notes:
        - Requiere que el usuario esté autenticado.
        - No tiene restricciones de roles específicas.
        - Utiliza get_object_or_404() para obtener la ruta.
        - Devuelve HTTP 404 si la ruta solicitada no existe.
        - Realiza una eliminación lógica mediante estado=False.
        - Conserva el registro de la ruta en la base de datos.
        - No comprueba si la ruta ya se encuentra desactivada.
        - No verifica si existen clientes o repartidores asignados.
        - No verifica si la ruta tiene una minibodega activa.
        - No modifica directamente los registros asociados a la ruta.
        - Guarda los cambios mediante ruta.save().
        - Muestra una notificación de éxito después de la desactivación.
        - No restringe explícitamente el método HTTP de la solicitud.
        - No utiliza una transacción atómica explícita.
    """
    ruta = get_object_or_404(Ruta, pk=pk)
    ruta.estado = False
    ruta.save()
    messages.success(request, "Ruta desactivada correctamente.")
    return redirect('listar_rutas')


# -------------------------------------------------CLIENTES#


from django.urls import reverse

@login_required
def agregar_cliente(request):
    """
    Permite registrar un nuevo vliente junto con su configuracion 
    de dias y ordenes de visita.
    Inicializa una instancia de cliente y utiliza ClienteForm para 
    capturar sus datos generales, mientras que ClienteDiasVisitaFormSet
    permite configurar los dias, frecuencias y ordenes de visita.
    Al recibir una solicitud POST , valida el formulario principal
    y asigna temporalmente la ruta y el estado del cliente antes
    de validar el Formset de dias de visita.
    Si ambos formularios soj validos, guarda el cleinte y su 
    configuracion de vistas dentro de una transaccion atomica,
    ut5ilizando guardar_vistas_reordenads() 
    """
    cliente = Cliente()
    if request.method == 'POST':
        form = ClienteForm(request.POST, request.FILES, instance=cliente)
        dias_formset = ClienteDiasVisitaFormSet(request.POST, instance=cliente)
        cliente_valido = form.is_valid()
        if cliente_valido:
            cliente.ruta = form.cleaned_data.get('ruta')
            cliente.estado = form.cleaned_data.get('estado')
        dias_validos = dias_formset.is_valid()

        if cliente_valido and dias_validos:
            with transaction.atomic():
                cliente = form.save()
                dias_formset.instance = cliente
                guardar_visitas_reordenadas(cliente, dias_formset)

            messages.success(request, "Cliente agregado correctamente.")
            url = reverse('listar_clientes')
            filtros = request.GET.urlencode()
            if filtros:
                url += f'?{filtros}'
            return redirect(url)

        messages.error(request, "No se pudo guardar el cliente. Revisa los datos y órdenes de visita.")
    else:
        form = ClienteForm(instance=cliente)
        dias_formset = ClienteDiasVisitaFormSet(instance=cliente)

    return render(request, 'VehiculosRutas/clientes/agregar_cliente.html', {
        'form': form, 'dias_formset': dias_formset
    })





@login_required
def editar_cliente(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    if request.method == 'POST':
        anteriores = list(
            ClienteDiasVisita.objects.filter(cliente=cliente).values(
                'pk', 'dia_semana', 'orden'
            )
        )
        for anterior in anteriores:
            anterior['dia'] = anterior['dia_semana']
            anterior['ruta_id'] = cliente.ruta_id

        form = ClienteForm(request.POST, request.FILES, instance=cliente)
        dias_formset = ClienteDiasVisitaFormSet(request.POST, instance=cliente)
        cliente_valido = form.is_valid()

        if cliente_valido:
            cliente.ruta = form.cleaned_data.get('ruta')
            cliente.estado = form.cleaned_data.get('estado')
        dias_validos = dias_formset.is_valid()

        if cliente_valido and dias_validos:
            with transaction.atomic():
                form.save()
                guardar_visitas_reordenadas(cliente, dias_formset, anteriores)

            messages.success(request, "Cliente actualizado correctamente.")
            ruta = request.POST.get('filtro_ruta', '')
            dia = request.POST.get('filtro_dia', '')
            mostrar_todos = request.POST.get('filtro_mostrar_todos', '')
            params = {}
            if ruta:
                params['ruta'] = ruta
            if dia:
                params['dia'] = dia
            if mostrar_todos == '1':
                params['mostrar_todos'] = '1'

            url = reverse('listar_clientes')
            if params:
                url += '?' + urlencode(params)
            return redirect(url)

        messages.error(request, "No se pudieron guardar los cambios. Revisa los órdenes de visita.")
    else:
        form = ClienteForm(instance=cliente)
        dias_formset = ClienteDiasVisitaFormSet(instance=cliente)

    return render(request, 'VehiculosRutas/clientes/editar_cliente.html', {
        'form': form, 'dias_formset': dias_formset
    })





@login_required
def eliminar_cliente(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)

    with transaction.atomic():
        ruta_id = cliente.ruta_id
        dias = list(
            ClienteDiasVisita.objects.filter(cliente=cliente)
            .values_list('dia_semana', flat=True)
        )

        cliente.estado = False
        cliente.save()

        if ruta_id:
            for dia in set(dias):
                reorganizar_grupo(ruta_id, dia)

    messages.success(request, "Cliente desactivado correctamente.")
    return redirect('listar_clientes')

@login_required
def editar_dias_visita(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    if request.method == 'POST':
        form = ClienteDiasVisitaForm(request.POST)
        if form.is_valid():
            selected_dias = form.cleaned_data['dias']
            # Eliminar los días actuales asignados a este cliente
            ClienteDiasVisita.objects.filter(cliente=cliente).delete()
            # Crear nuevos registros según la selección
            for dia in selected_dias:
                ClienteDiasVisita.objects.create(cliente=cliente, dia_semana=dia)
            return redirect('listar_clientes')
    else:
        # Obtener los días asignados actualmente
        current_days = list(ClienteDiasVisita.objects.filter(cliente=cliente)
                            .values_list('dia_semana', flat=True))
        form = ClienteDiasVisitaForm(initial={'dias': current_days})
    return render(request, 'VehiculosRutas/clientes/editar_dias_visita.html', {'form': form, 'cliente': cliente})

@login_required
def listar_clientes(request):
    ruta_id = request.GET.get('ruta')
    dia = request.GET.get('dia')
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    clientes = Cliente.objects.all() if mostrar_todos else Cliente.objects.filter(estado=True)

    if ruta_id == "sin_ruta":
        clientes = clientes.filter(ruta__isnull=True)
    elif ruta_id and ruta_id != "todas":
        clientes = clientes.filter(ruta__id=ruta_id)

    if dia == "sin_dia":
        clientes = clientes.filter(clientediasvisita__isnull=True)
    elif dia in dict(ClienteDiasVisita.DIAS):
        clientes = clientes.filter(clientediasvisita__dia_semana=dia)

    clientes = clientes.distinct()

    if dia in dict(ClienteDiasVisita.DIAS):
        clientes = ordenar_clientes_por_dia(clientes, dia)
    else:
        clientes = clientes.order_by('nombre', 'id')

    return render(request, 'VehiculosRutas/clientes/listar_clientes.html', {
        'clientes': clientes,
        'rutas': Ruta.objects.all(),
        'dias': ClienteDiasVisita.DIAS,
        'selected_ruta': ruta_id,
        'selected_dia': dia,
        'mostrar_todos': mostrar_todos,
        'semana_actual': inicio_semana_operativa(timezone.localdate()).isoformat()
    })

def obtener_visitas_ordenadas(ruta_id, dia, excluir_ids=None):
    visitas = ClienteDiasVisita.objects.filter(
        cliente__ruta_id=ruta_id,
        cliente__estado=True,
        dia_semana=dia
    ).order_by('orden', 'pk')
    if excluir_ids:
        visitas = visitas.exclude(pk__in=excluir_ids)
    return list(visitas)

def guardar_ordenes(visitas):
    cambios = []
    for posicion, visita in enumerate(visitas, 1):
        if visita.orden != posicion:
            visita.orden = posicion
            cambios.append(visita)
    if cambios:
        ClienteDiasVisita.objects.bulk_update(cambios, ['orden'])

def insertar_visita(visita, ruta_id, dia, posicion, excluir_ids=None):
    excluidos = set(excluir_ids or [])
    if visita.pk:
        excluidos.add(visita.pk)

    visitas = obtener_visitas_ordenadas(ruta_id, dia, excluidos)
    posicion = max(1, min(int(posicion), len(visitas) + 1))
    visitas.insert(posicion - 1, visita)
    guardar_ordenes(visitas)

def reorganizar_grupo(ruta_id, dia):
    visitas = obtener_visitas_ordenadas(ruta_id, dia)
    guardar_ordenes(visitas)

def guardar_visitas_reordenadas(cliente, dias_formset, anteriores=None):
    anteriores = anteriores or []
    ruta_anterior = anteriores[0]['ruta_id'] if anteriores else None
    ruta_nueva = cliente.ruta_id
    estado_nuevo = cliente.estado

    operaciones = []
    for form in dias_formset.forms:
        datos = form.cleaned_data
        if not datos or datos.get('DELETE'):
            continue
        dia = datos.get('dia_semana')
        orden = datos.get('orden')
        if dia and orden is not None:
            operaciones.append({
                'dia': dia, 'orden': orden,
                'pk': form.instance.pk
            })

    dias_formset.save()

    afectados = {(a['ruta_id'], a['dia']) for a in anteriores if a['ruta_id']}
    afectados.update((ruta_nueva, o['dia']) for o in operaciones if ruta_nueva)

    nuevos_ids = {o['pk'] for o in operaciones if o['pk']}
    anteriores_por_id = {a['pk']: a for a in anteriores}

    for ruta_id, dia in afectados:
        visitas = obtener_visitas_ordenadas(ruta_id, dia)
        visitas = [v for v in visitas if v.cliente_id != cliente.pk]
        guardar_ordenes(visitas)

    if estado_nuevo and ruta_nueva:
        for operacion in operaciones:
            visita = ClienteDiasVisita.objects.filter(
                cliente=cliente, dia_semana=operacion['dia']
            ).first()
            if visita:
                insertar_visita(visita, ruta_nueva, operacion['dia'], operacion['orden'])


import json
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.template.loader import render_to_string

@login_required
def clientes_data(request):
    draw = int(request.GET.get('draw', 1))
    start = int(request.GET.get('start', 0))
    length = int(request.GET.get('length', 10))
    search_value = request.GET.get('search[value]', '').strip()

    ruta_id = request.GET.get('ruta')
    dia = request.GET.get('dia')
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    qs = Cliente.objects.all()
    if not mostrar_todos:
        qs = qs.filter(estado=True)

    if ruta_id == "sin_ruta":
        qs = qs.filter(ruta__isnull=True)
    elif ruta_id and ruta_id != "todas":
        qs = qs.filter(ruta__id=ruta_id)

    if dia == "sin_dia":
        qs = qs.filter(clientediasvisita__isnull=True)
    elif dia in dict(ClienteDiasVisita.DIAS):
        qs = qs.filter(clientediasvisita__dia_semana=dia)

    if search_value:
        qs = qs.filter(
            Q(nombre__icontains=search_value) |
            Q(nombre_negocio__icontains=search_value) |
            Q(direccion__icontains=search_value) |
            Q(telefono__icontains=search_value)
        )

    qs = qs.distinct()
    total_records = qs.count()

    if dia in dict(ClienteDiasVisita.DIAS):
        qs = ordenar_clientes_por_dia(qs, dia)
    else:
        qs = qs.order_by('nombre', 'id')

    if length != -1:
        qs = qs[start:start + length]

    qs = qs.select_related('ruta').prefetch_related('clientediasvisita_set')

    data = []
    for cliente in qs:
        visitas = sorted(cliente.clientediasvisita_set.all(), key=lambda v: v.orden)

        lista_dias = ", ".join(
            f"{v.get_dia_semana_display()} (Orden {v.orden}, {'Semanal' if v.frecuencia_semanas == 1 else 'Quincenal'})"
            for v in visitas
        ) if visitas else "No asignados"

        acciones_html = render_to_string(
            'VehiculosRutas/clientes/_acciones.html',
            {'cliente': cliente}, request=request
        )

        data.append({
            'nombre': cliente.nombre,
            'nombre_negocio': cliente.nombre_negocio,
            'direccion': cliente.direccion,
            'telefono': cliente.telefono,
            'ruta': cliente.ruta.nombre if cliente.ruta else '',
            'dias_visita': lista_dias,
            'estado': '<span class="badge bg-custom-success">Activo</span>' if cliente.estado
                      else '<span class="badge bg-custom-danger">Inactivo</span>',
            'acciones': acciones_html,
        })

    return JsonResponse({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': total_records,
        'data': data
    })


@login_required
def descargar_clientes_pdf(request):
    ruta = request.GET.get('ruta')
    dia = request.GET.get('dia')
    semana_param = request.GET.get('semana')
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    ruta = ruta if ruta not in [None, '', 'None'] else None
    dia = dia if dia not in [None, '', 'None'] else None

    try:
        fecha = date.fromisoformat(semana_param) if semana_param else timezone.localdate()
    except ValueError:
        return HttpResponse('Semana inválida', status=400)

    semana = inicio_semana_operativa(fecha)
    fin_semana = semana + timedelta(days=6)

    clientes = Cliente.objects.all() if mostrar_todos else Cliente.objects.filter(estado=True)
    nombre_ruta = "Todas"

    if ruta == "sin_ruta":
        clientes = clientes.filter(ruta__isnull=True)
        nombre_ruta = "Sin Ruta"
    elif ruta and ruta != "todas":
        try:
            ruta_obj = Ruta.objects.filter(id=int(ruta)).first()
            clientes = clientes.filter(ruta__id=int(ruta))
            if ruta_obj:
                nombre_ruta = ruta_obj.nombre
        except ValueError:
            return HttpResponse('ID de ruta inválido', status=400)

    if dia == "sin_dia":
        clientes = clientes.filter(clientediasvisita__isnull=True)
        nombre_dia = "Sin día"
        clientes = clientes.order_by('nombre')

    elif dia in dict(ClienteDiasVisita.DIAS):
        clientes = clientes.filter(clientediasvisita__dia_semana=dia)
        nombre_dia = dict(ClienteDiasVisita.DIAS)[dia]

        visitas = ClienteDiasVisita.objects.filter(
            cliente__in=clientes, dia_semana=dia
        ).select_related('cliente')

        ids_clientes = [
            visita.cliente_id for visita in visitas
            if corresponde_visita(visita, semana)
        ]

        clientes = ordenar_clientes_por_dia(
            clientes.filter(id__in=ids_clientes).distinct(), dia
        )

    else:
        nombre_dia = "Todos"
        clientes = clientes.distinct().order_by('nombre')

    context = {
        'mostrar_todos': mostrar_todos,
        'clientes': clientes,
        'ruta': nombre_ruta,
        'dia': nombre_dia,
        'semana_inicio': semana,
        'semana_fin': fin_semana,
    }

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="clientes.pdf"'

    template = get_template('VehiculosRutas/clientes/pdf_clientes.html')
    html = template.render(context)
    pisa_status = pisa.CreatePDF(html, dest=response)

    if pisa_status.err:
        return HttpResponse('Ocurrió un error al generar el PDF', status=500)

    return response

def inicio_semana_operativa(fecha):
    return fecha - timedelta(days=(fecha.weekday() - 2) % 7)


def corresponde_visita(visita, semana):
    if visita.frecuencia_semanas == 1:
        return True

    if visita.frecuencia_semanas == 2 and visita.semana_referencia:
        referencia = inicio_semana_operativa(visita.semana_referencia)
        diferencia = (semana - referencia).days // 7
        return diferencia % 2 == 0

    return False


def ordenar_clientes_por_dia(qs, dia):
    orden_visita = ClienteDiasVisita.objects.filter(
        cliente_id=OuterRef('pk'), dia_semana=dia
    ).values('orden')[:1]

    return qs.annotate(
        orden_visita=Coalesce(Subquery(orden_visita, output_field=IntegerField()), 999999)
    ).order_by('orden_visita', 'nombre', 'id')


