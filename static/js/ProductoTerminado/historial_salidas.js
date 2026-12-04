$(document).ready(function () {
    const contenedor = document.getElementById('historialSalidasPT');

    if (!contenedor || !document.getElementById('salidasTable')) return;

    // =========================================================
    // DATATABLES
    // =========================================================
    $('#salidasTable').DataTable({
        pageLength: 25,
        responsive: false,
        order: [[1, 'desc']],
        language: {
            emptyTable: 'No hay salidas registradas',
            zeroRecords: 'No se encontraron salidas',
            info: 'Mostrando _START_ a _END_ de _TOTAL_ salidas',
            infoEmpty: 'Mostrando 0 a 0 de 0 salidas',
            lengthMenu: 'Mostrar _MENU_ salidas',
            search: 'Buscar:',
            paginate: {
                first: 'Primero',
                last: 'Último',
                next: 'Siguiente',
                previous: 'Anterior'
            }
        }
    });

    // =========================================================
    // BUSCADOR EXPANDIBLE DE PRODUCTOS
    // =========================================================
    const buscador = document.getElementById('buscadorProducto');
    const boton = document.getElementById('toggleBuscador');
    const input = document.getElementById('producto');

    if (buscador && boton && input) {
        const actualizar = () => {
            const abierto = buscador.classList.contains('activo');
            boton.setAttribute('aria-expanded', String(abierto));
            input.tabIndex = abierto ? 0 : -1;
        };

        actualizar();

        boton.addEventListener('click', function () {
            const abierto = buscador.classList.toggle('activo');
            actualizar();

            if (abierto) input.focus();
            else input.blur();
        });

        input.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') {
                buscador.classList.remove('activo');
                actualizar();
                boton.focus();
            }
        });
    }

    // =========================================================
    // FILTRO DE TODAS LAS SALIDAS PENDIENTES
    // =========================================================
    const verPendientes = document.getElementById('ver_pendientes');
    const fechaDesde = document.getElementById('desde');
    const fechaHasta = document.getElementById('hasta');
    const estadoAplicacion = document.getElementById('estado_aplicacion');

    if (verPendientes && fechaDesde && fechaHasta && estadoAplicacion) {
        let estadoAnterior = verPendientes.checked
            ? ''
            : estadoAplicacion.value;

        const actualizarFiltrosPendientes = () => {
            const activo = verPendientes.checked;

            fechaDesde.disabled = activo;
            fechaHasta.disabled = activo;
            estadoAplicacion.disabled = activo;

            if (activo) {
                estadoAplicacion.value = 'pendiente';
            } else {
                estadoAplicacion.value = estadoAnterior;
            }
        };

        estadoAplicacion.addEventListener('change', function () {
            if (!verPendientes.checked) {
                estadoAnterior = estadoAplicacion.value;
            }
        });

        verPendientes.addEventListener('change', actualizarFiltrosPendientes);

        actualizarFiltrosPendientes();
    }

    // =========================================================
    // CONFIGURACIÓN DE CONFIRMACIÓN
    // =========================================================
    const gifConfirmacion = contenedor.dataset.gifConfirmacion || '';

    let confirmacionEnProceso = false;

    // Evita interpretar como HTML los datos de la salida.
    const escaparHTML = (valor) => {
        const elemento = document.createElement('div');
        elemento.textContent = String(valor ?? '');
        return elemento.innerHTML;
    };

    // =========================================================
    // SWEETALERT PARA SALIDAS DEL DÍA
    // =========================================================
    const confirmarSalidaDelDia = (salidaId, ruta, fecha) => {
        return Swal.fire({
            title: '¿Estás seguro de aplicar esta salida?',
            html: `
                <div class="swal-datos-salida">
                    <strong>Salida #${escaparHTML(salidaId)}</strong><br>
                    <strong>Ruta:</strong> ${escaparHTML(ruta)}<br>
                    <strong>Fecha:</strong> ${escaparHTML(fecha)}
                </div>

                <p>
                    Los productos de esta salida serán agregados
                    al inventario de la minibodega.
                </p>

                <p class="swal-aviso-salida">
                    Asegúrate de contar con autorización y de que
                    hayan finalizado los cortes o el cierre de
                    inventario, cuando corresponda.
                </p>
            `,
            imageUrl: gifConfirmacion || undefined,
            imageAlt: 'Operario entrega mercancía con aprobación',
            showCancelButton: true,
            confirmButtonText: 'Sí, aplicar salida',
            cancelButtonText: 'Cancelar',
            confirmButtonColor: '#198754',
            cancelButtonColor: '#6c757d',
            reverseButtons: true,
            focusCancel: true,
            allowOutsideClick: false,
            allowEscapeKey: true,
            customClass: {
                popup: 'swal-confirmar-salida',
                image: 'gif-confirmar-salida'
            }
        });
    };

    // =========================================================
    // SWEETALERT PARA SALIDAS ATRASADAS (SIN GIF)
    // =========================================================
    const confirmarSalidaAtrasada = (salidaId, ruta, fecha) => {
        return Swal.fire({
            icon: 'warning',
            title: '¡Salida pendiente de un día anterior!',
            html: `
                <div class="swal-datos-salida">
                    <strong>Salida #${escaparHTML(salidaId)}</strong><br>
                    <strong>Ruta:</strong> ${escaparHTML(ruta)}<br>
                    <strong>Fecha de registro:</strong> ${escaparHTML(fecha)}
                </div>

                <p>
                    Esta salida corresponde a un día anterior.
                    Al confirmarla, se modificará el inventario
                    actual de la minibodega.
                </p>

                <p class="swal-aviso-atrasada">
                    Verifica que estos productos no hayan sido
                    contabilizados previamente en el inventario.
                </p>

                <strong>¿Estás seguro de continuar?</strong>
            `,
            showCancelButton: true,
            confirmButtonText: 'Sí, aplicar salida atrasada',
            cancelButtonText: 'Cancelar',
            confirmButtonColor: '#dc3545',
            cancelButtonColor: '#6c757d',
            reverseButtons: true,
            focusCancel: true,
            allowOutsideClick: false,
            allowEscapeKey: true,
            customClass: {
                popup: 'swal-confirmar-salida'
            }
        });
    };

    // =========================================================
    // CONFIRMACIÓN DE SALIDAS PENDIENTES
    // =========================================================
    contenedor.addEventListener('submit', async function (event) {
        const formulario = event.target;

        if (!formulario.matches('.form-confirmar-salida')) return;

        event.preventDefault();

        if (confirmacionEnProceso) return;

        if (typeof Swal === 'undefined') {
            console.error('SweetAlert2 no se encuentra disponible.');
            return;
        }

        const botonConfirmar = formulario.querySelector('.btn-confirmar-salida');

        const salidaId = formulario.dataset.salidaId;
        const ruta = formulario.dataset.ruta;
        const fecha = formulario.dataset.fecha;
        const atrasada = formulario.dataset.atrasada === '1';

        confirmacionEnProceso = true;

        if (botonConfirmar) {
            botonConfirmar.disabled = true;
        }

        let enviando = false;

        try {
            const resultado = atrasada
                ? await confirmarSalidaAtrasada(salidaId, ruta, fecha)
                : await confirmarSalidaDelDia(salidaId, ruta, fecha);

            if (resultado.isConfirmed) {
                if (botonConfirmar) {
                    botonConfirmar.innerHTML = `
                        <span class="spinner-border spinner-border-sm me-1"
                              aria-hidden="true"></span>
                        Aplicando...
                    `;
                }

                HTMLFormElement.prototype.submit.call(formulario);
                enviando = true;
            }

        } catch (error) {
            console.error('Error al confirmar la salida:', error);

            Swal.fire({
                icon: 'error',
                title: 'No se pudo confirmar la salida',
                text: 'Ocurrió un error al intentar realizar la confirmación.',
                confirmButtonText: 'Aceptar'
            });

        } finally {
            if (!enviando) {
                confirmacionEnProceso = false;

                if (botonConfirmar) {
                    botonConfirmar.disabled = false;
                    botonConfirmar.innerHTML = `
                        <i class="bi bi-check-lg me-1"></i>
                        Confirmar
                    `;
                }
            }
        }
    });

    // =========================================================
    // HABILITAR BOTONES DE CONFIRMACIÓN
    // =========================================================
    const habilitarBotonesConfirmacion = () => {
        if (typeof Swal === 'undefined') return;

        contenedor.querySelectorAll('.btn-confirmar-salida')
            .forEach(boton => {
                boton.disabled = confirmacionEnProceso;
            });
    };

    // Habilita los botones de la página actual.
    habilitarBotonesConfirmacion();

    // Habilita los botones al cambiar de página o filtrar DataTables.
    $('#salidasTable').on('draw.dt', function () {
        habilitarBotonesConfirmacion();
    });
});