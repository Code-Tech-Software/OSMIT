from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, authenticate, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth import update_session_auth_hash
from .forms import RegistroForm, LoginForm, EditarPerfilForm, TurnoUsuarioForm, RolForm, TurnoForm, \
    CustomPasswordChangeForm, TurnoUsuarioFormEditar
from .models import Usuario, TurnoUsuario, Rol, Turno
from django.contrib import messages
from .decorators import solo_administrador,requiere_roles
from django.contrib.auth import get_user_model
import logging
from django.db import transaction

logger = logging.getLogger("osmit.seguridad")

@login_required
@requiere_roles("Recursos Humanos")
def registro(request):
    if request.method == 'POST':
        form = RegistroForm(request.POST, request.FILES)
        if form.is_valid():
            usuario = form.save()
            transaction.on_commit(lambda: logger.info(
                "Acción=CREAR_USUARIO | Usuario=%s | ID=%s | Usuario_creado=%s | ID_creado=%s",
                request.user.get_username(), request.user.pk, usuario.get_username(), usuario.pk
            ))
            messages.success(request, "Usuario agregado correctamente.")
            return redirect('gestionar_usuarios')
        else:
            logger.warning(
                "Acción=CREAR_USUARIO_RECHAZADO | Usuario=%s | ID=%s | Campos_invalidos=%s",
                request.user.get_username(), request.user.pk, list(form.errors.keys())
            )
            # Agrega errores personalizados con Notyf
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{form.fields[field].label if field in form.fields else field}: {error}")
    else:
        form = RegistroForm()

    return render(request, 'Usuario/registro.html', {'form': form})

def iniciar_sesion(request):
    if request.method == 'POST':
        form = LoginForm(data=request.POST)
        if form.is_valid():
            usuario = form.get_user()
            login(request, usuario)
            logger.info("Acción=LOGIN_EXITOSO | Usuario=%s | ID=%s", usuario.get_username(), usuario.pk)
            return redirect('dashboard')
        else:
            username = request.POST.get('username', '').strip()
            Usuario = get_user_model()

            if not username:
                mensaje = 'Debes ingresar tu nombre de usuario.'
                motivo = "USUARIO_NO_INGRESADO"
            elif not Usuario.objects.filter(username__iexact=username).exists():
                mensaje = 'El nombre de usuario no existe.'
                motivo = "USUARIO_INEXISTENTE"
            elif not Usuario.objects.filter(username__iexact=username, is_active=True).exists():
                mensaje = 'Tu cuenta está desactivada. Contacta al administrador.'
                motivo = "CUENTA_DESACTIVADA"
            else:
                mensaje = 'La contraseña es incorrecta o no se pudo autenticar la cuenta.'
                motivo = "AUTENTICACION_FALLIDA"

            logger.warning("Acción=LOGIN_FALLIDO | Usuario_intentado=%r | Motivo=%s", username[:150] or "(vacío)", motivo)
            form.errors.pop('__all__', None)
            messages.error(request, mensaje)
    else:
        form = LoginForm()

    return render(request, 'Usuario/login.html', {'form': form})

@login_required
def dashboard(request):
    logger.info("Acción=ACCEDER_DASHBOARD | Usuario=%s | ID=%s", request.user.get_username(), request.user.pk)
    return render(request, 'Usuario/dashboard.html')

@login_required
def cerrar_sesion(request):
    usuario_id = request.user.pk
    nombre_usuario = request.user.get_username()
    logout(request)
    logger.info("Acción=LOGOUT | Usuario=%s | ID=%s", nombre_usuario, usuario_id)
    return redirect('login')
@login_required
def ver_perfil(request):
    return render(request, 'Usuario/perfil.html')
@login_required
def editar_perfil(request):
    if request.method == 'POST':
        form = EditarPerfilForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            campos_modificados = list(form.changed_data)
            form.save()
            transaction.on_commit(lambda: logger.info(
                "Acción=EDITAR_PERFIL | Usuario=%s | ID=%s | Campos_modificados=%s",
                request.user.get_username(), request.user.pk, campos_modificados
            ))
            messages.success(request, "Perfil actualizado exitosamente.")
            return redirect('ver_perfil')
        else:
            logger.warning("Acción=EDITAR_PERFIL_RECHAZADO | Usuario=%s | ID=%s | Campos_invalidos=%s",
                           request.user.get_username(), request.user.pk, list(form.errors.keys()))
    else:
        form = EditarPerfilForm(instance=request.user)
    return render(request, 'Usuario/editar_perfil.html', {'form': form})


@login_required
def cambiar_contrasena(request):
    if request.method == 'POST':
        form = CustomPasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            transaction.on_commit(lambda: logger.info(
                "Acción=CAMBIAR_CONTRASENA | Usuario=%s | ID=%s", user.get_username(), user.pk
            ))
            messages.success(request, "Contraseña actualizada.")
            return redirect('ver_perfil')
        else:
            logger.warning("Acción=CAMBIAR_CONTRASENA_RECHAZADO | Usuario=%s | ID=%s | Campos_invalidos=%s",
                           request.user.get_username(), request.user.pk, list(form.errors.keys()))

            for field in form.errors:
                for error in form.errors[field]:
                    if "muy corta" in error or "too short" in error:
                        messages.error(request, "Usa al menos 3 caracteres.")
                    elif field == 'old_password':
                        messages.error(request, "La contraseña actual ingresada es incorrecta.")
                    elif "no coinciden" in error or "do not match" in error:
                        messages.error(request, "Las contraseñas nuevas no coinciden.")
                    else:
                        messages.error(request, f"{form.fields[field].label}: {error}")
    else:
        form = CustomPasswordChangeForm(user=request.user)
    return render(request, 'Usuario/cambiar_contrasena.html', {'form': form})

@login_required
@requiere_roles("Recursos Humanos")
def listar_roles(request):
    mostrar_todos = request.GET.get('mostrar_todos') == '1'

    if mostrar_todos:
        roles = Rol.objects.all()
    else:
        roles = Rol.objects.filter(estado=True)

    return render(request, 'Usuario/roles/listar_roles.html', {
        'roles': roles,
        'mostrar_todos': mostrar_todos
    })

@login_required
@requiere_roles("Recursos Humanos")
def agregar_rol(request):
    if request.method == 'POST':
        form = RolForm(request.POST)
        if form.is_valid():
            rol = form.save()
            transaction.on_commit(lambda: logger.info(
                "Acción=CREAR_ROL | Usuario=%s | ID=%s | Rol=%r | Rol_ID=%s | Estado=%s",
                request.user.get_username(), request.user.pk, rol.nombre, rol.pk, rol.estado
            ))
            messages.success(request, "Rol agregado.")
            return redirect('listar_roles')
        else:
            logger.warning("Acción=CREAR_ROL_RECHAZADO | Usuario=%s | ID=%s | Campos_invalidos=%s",
                           request.user.get_username(), request.user.pk, list(form.errors.keys()))
    else:
        form = RolForm()
    return render(request, 'Usuario/roles/agregar_rol.html', {'form': form})

@login_required
@requiere_roles("Recursos Humanos")
def editar_rol(request, rol_id):
    rol = get_object_or_404(Rol, id=rol_id)
    if request.method == 'POST':
        nombre_anterior = rol.nombre
        estado_anterior = rol.estado
        form = RolForm(request.POST, instance=rol)
        if form.is_valid():
            campos_modificados = list(form.changed_data)
            rol = form.save()
            transaction.on_commit(lambda: logger.info(
                "Acción=EDITAR_ROL | Usuario=%s | ID=%s | Rol_ID=%s | Nombre_anterior=%r | Nombre_nuevo=%r | Estado_anterior=%s | Estado_nuevo=%s | Campos_modificados=%s",
                request.user.get_username(), request.user.pk, rol.pk, nombre_anterior, rol.nombre, estado_anterior, rol.estado, campos_modificados
            ))
            messages.success(request, "Rol actualizado.")
            return redirect('listar_roles')
        else:
            logger.warning("Acción=EDITAR_ROL_RECHAZADO | Usuario=%s | ID=%s | Rol_ID=%s | Campos_invalidos=%s",
                           request.user.get_username(), request.user.pk, rol_id, list(form.errors.keys()))
    else:
        form = RolForm(instance=rol)
    return render(request, 'Usuario/roles/editar_rol.html', {'form': form})

@login_required
@requiere_roles("Recursos Humanos")
def eliminar_rol(request, rol_id):
    rol = get_object_or_404(Rol, id=rol_id)

    # Verificar si el rol tiene usuarios asignados
    if Usuario.objects.filter(rol=rol).exists():
        logger.warning("Acción=DESACTIVAR_ROL_RECHAZADO | Usuario=%s | ID=%s | Rol=%r | Rol_ID=%s | Motivo=USUARIOS_ASIGNADOS",
                       request.user.get_username(), request.user.pk, rol.nombre, rol.pk)
        messages.error(request, "No se puede desactivar el rol porque tiene usuarios asignados.")
    else:
        estado_anterior = rol.estado
        rol.estado = False  # Eliminación lógica
        rol.save()
        transaction.on_commit(lambda: logger.info(
            "Acción=DESACTIVAR_ROL | Usuario=%s | ID=%s | Rol=%r | Rol_ID=%s | Estado_anterior=%s | Estado_nuevo=%s",
            request.user.get_username(), request.user.pk, rol.nombre, rol.pk, estado_anterior, rol.estado
        ))
        messages.success(request, "Rol desactivado correctamente.")

    return redirect('listar_roles')

# LISTAR TURNOS
@login_required
@requiere_roles("Recursos Humanos")
def listar_turnos(request):
    mostrar_todos = request.GET.get('mostrar_todos') == '1'
    if mostrar_todos:
        turnos = Turno.objects.all()
    else:
        turnos = Turno.objects.filter(estado=True)

    return render(request, 'Usuario/turnos/listar_turnos.html', {'turnos': turnos, 'mostrar_todos': mostrar_todos})

# CREAR TURNOS
@login_required
@requiere_roles("Recursos Humanos")
def crear_turno(request):
    if request.method == 'POST':
        form = TurnoForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Turno creado correctamente.")
            return redirect('listar_turnos')
    else:
        form = TurnoForm()
    return render(request, 'Usuario/turnos/crear_turno.html', {'form': form})

# EDITAR TURNOS
@login_required
@requiere_roles("Recursos Humanos")
def editar_turno(request, turno_id):
    turno = get_object_or_404(Turno, id=turno_id)
    if request.method == 'POST':
        form = TurnoForm(request.POST, instance=turno)
        if form.is_valid():
            form.save()
            messages.success(request, "Turno actualizado.")
            return redirect('listar_turnos')
    else:
        form = TurnoForm(instance=turno)
    return render(request, 'Usuario/turnos/editar_turno.html', {'form': form})


# ELIMINAR (LÓGICO) TURNOS
@login_required
@requiere_roles("Recursos Humanos")
def eliminar_turno(request, turno_id):
    turno = get_object_or_404(Turno, id=turno_id)
    turno.estado = False
    turno.save()
    messages.success(request, "Turno desactivado correctamente.")
    return redirect('listar_turnos')

# TURNOS A USUARIOS
@login_required
@requiere_roles("Recursos Humanos","Producción")
def asignar_turno(request):
    if request.method == 'POST':
        form = TurnoUsuarioForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Turno asignado correctamente.")
            return redirect('turnos_asignados')
    else:
        form = TurnoUsuarioForm()
    return render(request, 'Usuario/turnos/asignar_turno.html', {'form': form})


@login_required
@requiere_roles("Recursos Humanos","Producción")
def turnos_asignados(request):
    turnos_usuario = TurnoUsuario.objects.all()
    return render(request, 'Usuario/turnos/turnos_asignados.html', {'turnos_usuario': turnos_usuario})

@login_required
@requiere_roles("Recursos Humanos")
def eliminar_turno_usuario(request, pk):
    turno_usuario = get_object_or_404(TurnoUsuario, pk=pk)
    turno_usuario.delete()
    messages.success(request, "Turno eliminado correctamente.")
    return redirect('turnos_asignados')


@login_required
@requiere_roles("Recursos Humanos")
def editar_turno_usuario(request, pk):
    turno_usuario = get_object_or_404(TurnoUsuario, pk=pk)
    if request.method == 'POST':
        form = TurnoUsuarioFormEditar(request.POST, instance=turno_usuario)
        if form.is_valid():
            form.save()
            messages.success(request, "Turno actualizado correctamente.")
            return redirect('turnos_asignados')
    else:
        form = TurnoUsuarioFormEditar(instance=turno_usuario)
    return render(request, 'Usuario/turnos/editar_turno_usuario.html', {'form': form})


# gestion de  USUARIOS

@login_required
@requiere_roles("Recursos Humanos")
def gestionar_usuarios(request):
    if request.method == 'POST':
        usuario_id = request.POST.get('usuario_id')
        nuevo_rol_id = request.POST.get('rol_id')
        usuario = get_object_or_404(Usuario, id=usuario_id)

        # Prevenir que el usuario actual se desactive a sí mismo
        if 'toggle_estado' in request.POST:
            if usuario == request.user:
                # Mensaje de error si intentan desactivarse a sí mismos
                messages.error(request, "No puedes desactivarte a ti mismo mientras estás logueado.")
            else:
                usuario.is_active = not usuario.is_active
                usuario.save()
                messages.success(request, "Usuario Activado correctamente.")

        # Cambiar rol si se seleccionó uno
        if nuevo_rol_id:
            nuevo_rol = get_object_or_404(Rol, id=nuevo_rol_id)
            usuario.rol = nuevo_rol
            usuario.save()
            messages.success(request, "Rol actualizado.")

        return redirect('gestionar_usuarios')

    usuarios = Usuario.objects.all()
    roles = Rol.activos()
    return render(request, 'Usuario/gestionar_usuarios.html', {'usuarios': usuarios, 'roles': roles})
