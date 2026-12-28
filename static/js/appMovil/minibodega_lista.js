document.addEventListener('DOMContentLoaded', function () {

    // ==========================================================
    // ELEMENTOS DEL LISTADO
    // ==========================================================

    const contenedor = document.getElementById('listadoMinibodegas');
    const tabla = document.getElementById('bodegasTable');
    const toggleEstado = document.getElementById('toggleEstado');
    const contenedorTarjetas = document.getElementById('tarjetasMinibodegas');
    const plantillaTarjeta = document.getElementById('plantillaTarjetaMinibodega');

    if (!contenedor || !tabla || !contenedorTarjetas || !plantillaTarjeta) {
        return;
    }

    const csrfToken = contenedor.dataset.csrfToken;

    const pantallaMovil = window.matchMedia('(max-width: 1199.98px)');


    // ==========================================================
    // SWITCH - MOSTRAR TODAS LAS MINI BODEGAS
    // ==========================================================

    if (toggleEstado) {

        toggleEstado.addEventListener('change', function () {

            const url = new URL(window.location.href);

            if (this.checked) {
                url.searchParams.set('mostrar_todos', '1');
            } else {
                url.searchParams.delete('mostrar_todos');
            }

            window.location.href = url.toString();

        });

    }


    // ==========================================================
    // INICIALIZACIÓN DE DATATABLES
    // ==========================================================

    const dataTable = $('#bodegasTable').DataTable({

        columnDefs: [
            { width: "5%", targets: 0 },
            { width: "20%", targets: 1 },
            { width: "10%", targets: 2 },
            { width: "20%", targets: 3 },
            { width: "15%", targets: 4 },
            {
                width: "10%",
                targets: 5,
                className: "text-center"
            },
            {
                width: "15%",
                targets: 6,
                className: "text-center",
                orderable: false,
                searchable: false
            }
        ],

        language: {
            decimal: "",
            emptyTable: "No hay datos disponibles",
            info: "Mostrando _START_ a _END_ de _TOTAL_ mini bodegas",
            infoEmpty: "Mostrando 0 a 0 de 0 mini bodegas",
            infoFiltered: "(filtrado de _MAX_ mini bodegas totales)",
            lengthMenu: "Mostrar _MENU_ mini bodegas",
            loadingRecords: "Cargando...",
            processing: "Procesando...",
            search: "Buscar:",
            zeroRecords: "No se encontraron mini bodegas",

            paginate: {
                first: '<i class="bi bi-rewind-fill"></i>',
                last: '<i class="bi bi-fast-forward-fill"></i>',
                next: '<i class="bi bi-caret-right-fill"></i>',
                previous: '<i class="bi bi-caret-left-fill"></i>'
            }
        },

        responsive: false,
        autoWidth: false

    });


    // ==========================================================
    // UBICACIÓN DEL CONTENEDOR DE TARJETAS
    // ==========================================================

    const contenedorDataTable = dataTable.table().container();

    const celdaTabla = contenedorDataTable.querySelector(
        '.dt-layout-table .dt-layout-cell'
    );

    if (celdaTabla) {

        celdaTabla.appendChild(contenedorTarjetas);

    } else {

        tabla.insertAdjacentElement('afterend', contenedorTarjetas);

    }


    // ==========================================================
    // FUNCIONES AUXILIARES
    // ==========================================================

    function obtenerTexto(fila, selector) {

        const elemento = fila.querySelector(selector);

        if (!elemento) {
            return '—';
        }

        return elemento.textContent.trim() || '—';

    }


    // ==========================================================
    // GENERAR TARJETA DE MINI BODEGA
    // ==========================================================

    function crearTarjeta(fila) {

        const tarjeta = plantillaTarjeta.content.cloneNode(true);

        const id = obtenerTexto(fila, '.celda-id');
        const ruta = obtenerTexto(fila, '.celda-ruta');
        const fecha = obtenerTexto(fila, '.celda-fecha');
        const usuario = obtenerTexto(fila, '.celda-usuario');
        const vehiculo = obtenerTexto(fila, '.celda-vehiculo');


        // ======================================================
        // IDENTIFICACIÓN
        // ======================================================

        tarjeta.querySelector('.tarjeta-ruta').textContent = ruta;

        tarjeta.querySelector('.tarjeta-id').textContent = `ID: ${id}`;


        // ======================================================
        // INFORMACIÓN
        // ======================================================

        tarjeta.querySelector('.tarjeta-usuario').textContent = usuario;

        tarjeta.querySelector('.tarjeta-vehiculo').textContent = vehiculo;

        tarjeta.querySelector('.tarjeta-fecha').textContent = fecha;


        // ======================================================
        // ESTADO
        // ======================================================

        const estadoOriginal = fila.querySelector('.celda-estado .badge');

        const destinoEstado = tarjeta.querySelector('.tarjeta-estado');

        if (estadoOriginal) {

            destinoEstado.appendChild(
                estadoOriginal.cloneNode(true)
            );

        }


        // ======================================================
        // ACCIONES
        // ======================================================

        const accionesOriginales = fila.querySelector(
            '.celda-acciones .acciones-minibodega'
        );

        const destinoAcciones = tarjeta.querySelector(
            '.tarjeta-acciones'
        );

        if (accionesOriginales && accionesOriginales.children.length > 0) {

            destinoAcciones.appendChild(
                accionesOriginales.cloneNode(true)
            );

        }

        return tarjeta;

    }


    // ==========================================================
    // MENSAJE SIN REGISTROS
    // ==========================================================

    function mostrarSinRegistros() {

        const mensaje = document.createElement('div');

        mensaje.className = 'tarjetas-sin-registros';

        const icono = document.createElement('i');

        icono.className = 'bi bi-inboxes';

        const texto = document.createElement('span');

        texto.textContent = 'No se encontraron mini bodegas';

        mensaje.appendChild(icono);
        mensaje.appendChild(texto);

        contenedorTarjetas.appendChild(mensaje);

    }


    // ==========================================================
    // ACTUALIZAR TARJETAS
    // ==========================================================

    function actualizarTarjetas() {

        contenedorTarjetas.replaceChildren();

        const filas = dataTable.rows({

            page: 'current',
            search: 'applied',
            order: 'applied'

        }).nodes().toArray();

        if (filas.length === 0) {

            mostrarSinRegistros();

            return;

        }

        const fragmento = document.createDocumentFragment();

        filas.forEach(function (fila) {

            fragmento.appendChild(
                crearTarjeta(fila)
            );

        });

        contenedorTarjetas.appendChild(fragmento);

    }


    // ==========================================================
    // CAMBIAR ENTRE TABLA Y TARJETAS
    // ==========================================================

    function actualizarVista() {

        const usarTarjetas = pantallaMovil.matches;

        contenedor.classList.toggle(
            'modo-tarjetas',
            usarTarjetas
        );

        contenedorTarjetas.hidden = !usarTarjetas;

        if (usarTarjetas) {

            actualizarTarjetas();

        } else {

            contenedorTarjetas.replaceChildren();

            dataTable.columns.adjust();

        }

    }


    // ==========================================================
    // EVENTOS DE DATATABLES
    // ==========================================================

    dataTable.on('draw', function () {

        if (pantallaMovil.matches) {

            actualizarTarjetas();

        }

    });


    // ==========================================================
    // CAMBIOS DE TAMAÑO Y ORIENTACIÓN
    // ==========================================================

    pantallaMovil.addEventListener('change', function () {

        actualizarVista();

    });


    // ==========================================================
    // CERRAR MINI BODEGA
    // ==========================================================

    let procesandoCierre = false;

    contenedor.addEventListener('click', async function (event) {

        const boton = event.target.closest('.btn-cerrar');

        if (!boton || boton.disabled || procesandoCierre) {

            return;

        }

        const url = boton.dataset.url;

        if (!url) {

            return;

        }

        procesandoCierre = true;

        boton.disabled = true;

        try {

            const resultado = await Swal.fire({

                title: '¿Cerrar Mini Bodega?',
                text: 'La Mini Bodega quedará cerrada hasta que sea abierta nuevamente.',
                icon: 'warning',
                showCancelButton: true,
                confirmButtonColor: 'var(--danger-color)',
                cancelButtonColor: 'var(--secondary-color)',
                confirmButtonText: 'Sí, cerrar',
                cancelButtonText: 'Cancelar'

            });

            if (!resultado.isConfirmed) {

                return;

            }


            // ==================================================
            // ENVIAR SOLICITUD
            // ==================================================

            const response = await fetch(url, {

                method: 'POST',

                headers: {
                    'X-CSRFToken': csrfToken,
                    'X-Requested-With': 'XMLHttpRequest'
                }

            });

            const data = await response.json();


            // ==================================================
            // CIERRE CORRECTO
            // ==================================================

            if (response.ok && data.success) {

                await Swal.fire({

                    title: 'Cerrada',
                    text: data.message,
                    icon: 'success',
                    confirmButtonText: 'Aceptar'

                });

                window.location.reload();

            } else {

                await Swal.fire({

                    title: 'No se pudo cerrar',
                    text: data.message || 'No fue posible cerrar la Mini Bodega.',
                    icon: 'error',
                    confirmButtonText: 'Aceptar'

                });

            }

        } catch (error) {

            console.error(error);

            await Swal.fire({

                title: 'Error',
                text: 'Ocurrió un error al cerrar la Mini Bodega.',
                icon: 'error',
                confirmButtonText: 'Aceptar'

            });

        } finally {

            procesandoCierre = false;

            boton.disabled = false;

        }

    });


    // ==========================================================
    // INICIALIZACIÓN DE LA VISTA
    // ==========================================================

    actualizarVista();

});