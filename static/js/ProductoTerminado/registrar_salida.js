$(document).ready(function () {
    const contenedor = document.getElementById('registrarSalidaPT');
    if (!contenedor) return;

    const form = document.getElementById('salidaForm');
    const submitBtn = document.getElementById('submitBtn');
    const confirmSubmit = document.getElementById('confirmSubmit');
    const resumenSalida = document.getElementById('resumenSalida');
    const destinoSelect = document.getElementById('id_destino');
    const rutaSelect = document.getElementById('id_ruta');
    const contenedorRuta = document.getElementById('contenedorRuta');
    const contenedorModoAplicacion = document.getElementById('contenedorModoAplicacion');
    const opcionesModoAplicacion = form.querySelectorAll('input[name="modo_aplicacion"]');
    const ordenPersonalizado = document.getElementById('ordenPersonalizado');
    const tablaProductos = document.getElementById('productosTable');
    const confirmModalElement = document.getElementById('confirmModal');
    const confirmModal = bootstrap.Modal.getOrCreateInstance(confirmModalElement);
    const notyf = new Notyf({ duration: 3000, position: { x: 'right', y: 'bottom' }, dismissible: true });

    // =========================================================
    // CONFIGURACIÓN DE REVISIÓN OBLIGATORIA
    // =========================================================

    const requiereRevisionObligatoria =
        contenedor.dataset.revisionObligatoria === 'true';

    const TIEMPO_REVISION = 15; // Tiempo en segundos para la revisión obligatoria

    const textoTemporizador =
        document.getElementById('textoTemporizador');

    const iconoTemporizador =
        document.getElementById('iconoTemporizador');

    const progresoRevision =
        document.getElementById('progresoRevision');

    const textoScrollRevision =
        document.getElementById('textoScrollRevision');

    const iconoScrollRevision =
        document.getElementById('iconoScrollRevision');

    let intervaloRevision = null;
    let tiempoCompletado = false;
    let scrollCompletado = false;
    let revisionActiva = false;

    window.productosDT = $('#productosTable').DataTable({
        pageLength: 50,
        responsive: true,
        fixedHeader: { header: true, headerOffset: 70 },
        ordering: true,
        order: [],
        language: {
            decimal: '',
            emptyTable: 'No hay productos disponibles',
            info: 'Mostrando _START_ a _END_ de _TOTAL_ productos',
            infoEmpty: 'Mostrando 0 a 0 de 0 productos',
            infoFiltered: '(filtrado de _MAX_ productos en total)',
            lengthMenu: 'Mostrar _MENU_ productos',
            loadingRecords: 'Cargando...',
            processing: 'Procesando...',
            search: 'Buscar:',
            zeroRecords: 'No se encontraron productos coincidentes',
            paginate: {
                first: '<i class="bi bi-rewind-fill"></i>',
                last: '<i class="bi bi-fast-forward-fill"></i>',
                next: '<i class="bi bi-caret-right-fill"></i>',
                previous: '<i class="bi bi-caret-left-fill"></i>'
            }
        }
    });

    // Sincronizar encabezado flotante en tablets y celulares
    const scrollTablaPT = tablaProductos.closest('.table-responsive');
    if (scrollTablaPT) {
        const sincronizarHeaderPT = () => {
            if (window.innerWidth > 1199) return;

            const headerFlotante = document.querySelector('table.fixedHeader-floating');
            if (!headerFlotante) return;

            const tablaRect = tablaProductos.getBoundingClientRect();
            const headerRect = headerFlotante.getBoundingClientRect();
            const diferencia = headerRect.left - tablaRect.left;

            headerFlotante.style.width = `${tablaRect.width}px`;
            headerFlotante.style.transform = 'none';
            headerFlotante.style.marginLeft = '0';
            headerFlotante.style.left = `${headerFlotante.offsetLeft - diferencia}px`;
        };

        scrollTablaPT.addEventListener('scroll', sincronizarHeaderPT, { passive: true });
        window.addEventListener('resize', sincronizarHeaderPT);
        window.addEventListener('scroll', sincronizarHeaderPT, { passive: true });
    }

    // Evitar cambios accidentales en cantidades por scroll
    tablaProductos.addEventListener('wheel', function (e) {
        if (e.target.matches('input.cantidad-input')) e.target.blur();
    }, { passive: true });

    // Seleccionar automáticamente la cantidad al entrar en una celda
    tablaProductos.addEventListener('focusin', function (e) {
        if (e.target.matches('input.cantidad-input')) {
            e.target.select();
        }
    });

    // Navegación mediante teclado estilo Excel
    tablaProductos.addEventListener('keydown', function (e) {
        const input = e.target;
        if (!input.matches('input.cantidad-input')) return;

        const teclas = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter'];
        if (!teclas.includes(e.key)) return;

        e.preventDefault();

        const celda = input.closest('td');
        const fila = celda.closest('tr');
        const filas = Array.from(tablaProductos.tBodies[0].rows);

        let indiceFila = filas.indexOf(fila);
        let indiceColumna = celda.cellIndex;
        let direccionFila = 0;
        let direccionColumna = 0;

        switch (e.key) {
            case 'ArrowUp':
                direccionFila = -1;
                break;
            case 'ArrowDown':
                direccionFila = 1;
                break;
            case 'ArrowLeft':
                direccionColumna = -1;
                break;
            case 'ArrowRight':
                direccionColumna = 1;
                break;
            case 'Enter':
                direccionFila = e.shiftKey ? -1 : 1;
                break;
        }

        // Buscar la siguiente celda disponible
        while (true) {
            indiceFila += direccionFila;
            indiceColumna += direccionColumna;

            if (indiceFila < 0 || indiceFila >= filas.length) break;

            const filaDestino = filas[indiceFila];

            if (indiceColumna < 1 || indiceColumna >= filaDestino.cells.length) break;

            const celdaDestino = filaDestino.cells[indiceColumna];
            const inputDestino = celdaDestino.querySelector(
                'input.cantidad-input:not(:disabled):not([readonly])'
            );

            if (inputDestino && inputDestino.getClientRects().length > 0) {
                inputDestino.focus();
                inputDestino.select();
                break;
            }
        }
    });

    // Limpiar la cantidad mediante la tecla Supr
    tablaProductos.addEventListener('keydown', function (e) {
        if (!e.target.matches('input.cantidad-input')) return;

        if (e.key === 'Delete') {
            e.preventDefault();
            e.target.value = '';
            e.target.dispatchEvent(new Event('input', { bubbles: true }));
        }
    });

    // =========================================================
    // CAMBIO DE ORDEN CONSERVANDO LOS DATOS CAPTURADOS
    // =========================================================
    const claveRespaldoSalida = 'registrar_salida_pt_cambio_orden';

    if (ordenPersonalizado) {
        ordenPersonalizado.addEventListener('change', function () {
            const cantidades = {};

            // Guardar cantidades de todas las páginas de DataTables
            window.productosDT.$('input.cantidad-input').each(function () {
                if (this.value !== '') {
                    cantidades[this.name] = this.value;
                }
            });

            // Guardar los datos actuales del formulario
            const respaldo = {
                ruta: rutaSelect?.value || '',
                destino: destinoSelect?.value || '',
                modoAplicacion: obtenerModoAplicacion(),
                nota: form.querySelector('[name="nota"]')?.value || '',
                cantidades: cantidades
            };

            try {
                sessionStorage.setItem(
                    claveRespaldoSalida,
                    JSON.stringify(respaldo)
                );
            } catch (error) {
                console.error('No se pudieron respaldar los datos:', error);
                notyf.error('No se pudo conservar la información capturada.');
                this.checked = !this.checked;
                return;
            }

            // Cambiar el orden mediante Django
            const url = new URL(window.location.href);

            url.searchParams.set(
                'orden',
                this.checked ? 'personalizado' : 'alfabetico'
            );

            window.location.href = url.toString();
        });
    }

    // =========================================================
    // MODO DE APLICACIÓN DE LA SALIDA
    // =========================================================

    // Obtener el modo de aplicación seleccionado
    function obtenerModoAplicacion() {
        return form.querySelector('input[name="modo_aplicacion"]:checked')?.value || '';
    }

    // Controlar el botón de registro
    function actualizarBotonRegistrar() {
        const esRuta = destinoSelect?.value === 'opcion1';
        const modoAplicacion = obtenerModoAplicacion();

        submitBtn.disabled = esRuta && !modoAplicacion;
    }

    // Mostrar u ocultar la selección de ruta y modo de aplicación
    function toggleRutaRequisito() {
        if (!destinoSelect || !rutaSelect || !contenedorRuta) return;

        const esRuta = destinoSelect.value === 'opcion1';

        if (esRuta) {
            contenedorRuta.style.display = 'block';
            rutaSelect.setAttribute('required', 'required');

            if (contenedorModoAplicacion) {
                contenedorModoAplicacion.style.display = 'block';
            }

            opcionesModoAplicacion.forEach(input => {
                input.disabled = false;
                input.required = true;
            });

        } else {
            contenedorRuta.style.display = 'none';
            rutaSelect.removeAttribute('required');
            rutaSelect.value = '';

            if (contenedorModoAplicacion) {
                contenedorModoAplicacion.style.display = 'none';
            }

            opcionesModoAplicacion.forEach(input => {
                input.checked = false;
                input.required = false;
                input.disabled = true;
            });
        }

        actualizarBotonRegistrar();
    }

    destinoSelect?.addEventListener('change', toggleRutaRequisito);

    opcionesModoAplicacion.forEach(input => {
        input.addEventListener('change', actualizarBotonRegistrar);
    });

    toggleRutaRequisito();

    // =========================================================
    // RECUPERAR DATOS DESPUÉS DEL CAMBIO DE ORDEN
    // =========================================================
    function recuperarDatosSalida() {
        try {
            const respaldoGuardado = sessionStorage.getItem(claveRespaldoSalida);

            if (!respaldoGuardado) return;

            const respaldo = JSON.parse(respaldoGuardado);

            // Recuperar destino
            if (destinoSelect) {
                destinoSelect.value = respaldo.destino;
            }

            // Actualizar visibilidad y requisitos del formulario
            toggleRutaRequisito();

            // Recuperar ruta
            if (rutaSelect && destinoSelect?.value === 'opcion1') {
                rutaSelect.value = respaldo.ruta;
            }

            // Recuperar modo de aplicación
            opcionesModoAplicacion.forEach(input => {
                input.checked = !input.disabled &&
                    input.value === respaldo.modoAplicacion;
            });

            // Recuperar nota
            const notaInput = form.querySelector('[name="nota"]');

            if (notaInput) {
                notaInput.value = respaldo.nota || '';
            }

            // Recuperar cantidades de todas las páginas
            window.productosDT.$('input.cantidad-input').each(function () {
                if (Object.prototype.hasOwnProperty.call(
                    respaldo.cantidades, this.name
                )) {
                    this.value = respaldo.cantidades[this.name];

                    const cantidad = parseFloat(this.value);
                    const stock = parseFloat(this.dataset.stock);

                    this.classList.toggle(
                        'is-invalid',
                        !isNaN(cantidad) && cantidad > stock
                    );
                }
            });

            // Actualizar botón de registro
            actualizarBotonRegistrar();

            // Eliminar respaldo temporal
            sessionStorage.removeItem(claveRespaldoSalida);

        } catch (error) {
            console.error('No se pudieron recuperar los datos:', error);
            notyf.error('No se pudieron recuperar los datos capturados.');
        }
    }

    recuperarDatosSalida();

    // =========================================================
    // ACTUALIZACIÓN AUTOMÁTICA DEL STOCK
    // =========================================================

    // Actualización automática del stock cada 10 segundos
    let actualizandoStockPT = false;

    async function actualizarStockPT() {
        if (actualizandoStockPT) return;
        actualizandoStockPT = true;

        try {
            const respuesta = await fetch(contenedor.dataset.urlStock, {
                method: 'GET',
                cache: 'no-store',
                headers: { 'X-Requested-With': 'XMLHttpRequest' }
            });

            if (!respuesta.ok) throw new Error('No se pudo consultar el stock.');

            const datos = await respuesta.json();
            const stocks = datos.stocks || {};

            window.productosDT.$('input.cantidad-input').each(function () {
                const input = this;
                const variacionId = input.name.replace('cantidad_', '');
                const info = stocks[variacionId];

                if (!info) return;

                const nuevoStock = info.stock;
                const stockMin = info.stock_min;
                const stockAnterior = parseFloat(input.dataset.stock);

                if (stockAnterior === nuevoStock) return;

                input.dataset.stock = nuevoStock;
                input.max = nuevoStock;

                const stockValor = input.closest('td')?.querySelector('.stock-valor');

                if (stockValor) {
                    stockValor.textContent = nuevoStock;
                    stockValor.classList.remove('text-danger', 'text-warning', 'text-muted', 'fw-bold');

                    if (nuevoStock <= 0) {
                        stockValor.classList.add('text-danger', 'fw-bold');
                    } else if (nuevoStock <= stockMin) {
                        stockValor.classList.add('text-warning', 'fw-bold');
                    } else {
                        stockValor.classList.add('text-muted');
                    }
                }

                const cantidad = parseFloat(input.value);
                input.classList.toggle('is-invalid', !isNaN(cantidad) && cantidad > nuevoStock);
            });

        } catch (error) {
            console.warn('No se pudo actualizar el stock:', error);
        } finally {
            actualizandoStockPT = false;
        }
    }

    actualizarStockPT();
    setInterval(actualizarStockPT, 10000);

    // Evitar cantidades negativas y envío accidental con Enter
    form.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && e.target.tagName.toLowerCase() !== 'textarea') e.preventDefault();
    });

    $(tablaProductos).on('input', 'input.cantidad-input', function () {
        if (this.value !== '' && Number(this.value) < 0) this.value = 0;
    });

    // =========================================================
    // TEMPORIZADOR Y REVISIÓN OBLIGATORIA DEL RESUMEN
    // =========================================================

    // Detener el temporizador de revisión
    function detenerTemporizadorRevision() {
        if (intervaloRevision !== null) {
            clearInterval(intervaloRevision);
            intervaloRevision = null;
        }
    }

    // Comprobar si se cumplieron las condiciones de revisión
    function revisionSalidaCompletada() {
        return !requiereRevisionObligatoria ||
            (
                revisionActiva &&
                tiempoCompletado &&
                scrollCompletado
            );
    }

    // Actualizar el estado del botón de confirmación
    function actualizarBotonConfirmacion() {
        confirmSubmit.disabled = !revisionSalidaCompletada();
    }

    // Verificar si el usuario llegó al final del resumen
    function verificarScrollRevision() {
        if (!requiereRevisionObligatoria || !revisionActiva) {
            return;
        }

        const tolerancia = 3;

        const tieneScroll =
            resumenSalida.scrollHeight >
            resumenSalida.clientHeight + tolerancia;

        const llegoAlFinal =
            resumenSalida.scrollTop + resumenSalida.clientHeight >=
            resumenSalida.scrollHeight - tolerancia;

        // Si todos los productos están visibles,
        // no es necesario realizar desplazamiento.
        if (!tieneScroll || llegoAlFinal) {
            scrollCompletado = true;
        }

        if (scrollCompletado) {

            textoScrollRevision.textContent = tieneScroll
                ? 'Llegaste al final del resumen.'
                : 'Todos los productos están visibles.';

            iconoScrollRevision.className =
                'bi bi-check-circle-fill text-success';

        } else {

            textoScrollRevision.textContent =
                'Desplázate hasta el final del resumen.';

            iconoScrollRevision.className =
                'bi bi-arrow-down-circle';
        }

        actualizarBotonConfirmacion();
    }

    // Iniciar el proceso de revisión obligatoria
    function iniciarRevisionSalida() {
        detenerTemporizadorRevision();

        // Los administradores conservan el comportamiento habitual.
        if (!requiereRevisionObligatoria) {
            confirmSubmit.disabled = false;
            return;
        }

        revisionActiva = true;
        tiempoCompletado = false;
        scrollCompletado = false;

        // Reiniciar la posición del resumen
        resumenSalida.scrollTop = 0;

        // Bloquear el botón de confirmación
        confirmSubmit.disabled = true;

        // Reiniciar el texto y el icono del temporizador
        textoTemporizador.textContent =
            `Tiempo de espera: ${TIEMPO_REVISION} segundos`;

        iconoTemporizador.className = 'bi bi-clock';

        // Reiniciar la barra de progreso
        progresoRevision.style.width = '0%';
        progresoRevision.classList.remove('bg-success');
        progresoRevision.classList.add('bg-warning');

        // Comprobar si el resumen necesita desplazamiento
        verificarScrollRevision();

        const inicioRevision = performance.now();
        const duracionRevision = TIEMPO_REVISION * 1000;

        intervaloRevision = setInterval(function () {

            const transcurrido = Math.min(
                performance.now() - inicioRevision,
                duracionRevision
            );

            const segundosRestantes = Math.ceil(
                (duracionRevision - transcurrido) / 1000
            );

            const porcentaje =
                (transcurrido / duracionRevision) * 100;

            // Actualizar la barra de progreso
            progresoRevision.style.width = `${porcentaje}%`;

            if (segundosRestantes > 0) {

                textoTemporizador.textContent =
                    `Tiempo de espera: ${segundosRestantes} segundos`;

            } else {

                tiempoCompletado = true;

                textoTemporizador.textContent =
                    'Tiempo de revisión completado.';

                iconoTemporizador.className =
                    'bi bi-check-circle-fill text-success';

                progresoRevision.style.width = '100%';
                progresoRevision.classList.remove('bg-warning');
                progresoRevision.classList.add('bg-success');

                detenerTemporizadorRevision();
            }

            actualizarBotonConfirmacion();

        }, 100);
    }

    // Detectar el desplazamiento dentro del resumen
    resumenSalida.addEventListener(
        'scroll',
        verificarScrollRevision,
        { passive: true }
    );

    // Comprobar nuevamente si cambia el tamaño de la pantalla
    window.addEventListener(
        'resize',
        verificarScrollRevision
    );

    // Bloquear el botón antes de mostrar el modal
    confirmModalElement.addEventListener(
        'show.bs.modal',
        function () {

            if (!requiereRevisionObligatoria) return;

            detenerTemporizadorRevision();

            revisionActiva = false;
            tiempoCompletado = false;
            scrollCompletado = false;

            confirmSubmit.disabled = true;
        }
    );

    // Iniciar el temporizador cuando el modal sea visible
    confirmModalElement.addEventListener(
        'shown.bs.modal',
        iniciarRevisionSalida
    );

    // Detener y reiniciar la revisión al cerrar el modal
    confirmModalElement.addEventListener(
        'hide.bs.modal',
        function () {

            detenerTemporizadorRevision();

            revisionActiva = false;
            tiempoCompletado = false;
            scrollCompletado = false;
        }
    );

    // =========================================================
    // VALIDAR PRODUCTOS Y PREPARAR EL MODAL
    // =========================================================

    form.addEventListener('submit', function (e) {
        e.preventDefault();

        if (destinoSelect?.value === 'opcion1' && (!rutaSelect || rutaSelect.value === '')) {
            notyf.error('Debes seleccionar una Ruta específica.');
            return;
        }

        if (destinoSelect?.value === 'opcion1' && !obtenerModoAplicacion()) {
            notyf.error('Debes seleccionar un modo de aplicación.');
            return;
        }

        const inputs = window.productosDT.$('input[name^="cantidad_"]');
        const rows = [];
        let errorStock = false;

        inputs.each(function () {
            const val = parseFloat(this.value);
            const maxStock = parseFloat(this.dataset.stock);

            if (isNaN(val) || val <= 0) return;

            if (val > maxStock) {
                errorStock = true;
                this.classList.add('is-invalid');
                return;
            }

            this.classList.remove('is-invalid');

            const nombre = this.dataset.prod;
            const presentacion = this.dataset.pres;
            const stock = this.dataset.stock;

            rows.push(`
                <tr>
                    <td class="text-start">${nombre}</td>
                    <td class="text-start">${presentacion}</td>
                    <td class="text-center">${stock}</td>
                    <td class="text-center fw-bold text-danger">-${val}</td>
                </tr>
            `);
        });

        if (errorStock) {
            notyf.error('Estás intentando sacar más productos del stock disponible.');
            return;
        }

        if (!rows.length) {
            notyf.error('Debes ingresar al menos una cantidad mayor a 0.');
            return;
        }

        const ruta = rutaSelect?.value ? rutaSelect.selectedOptions[0]?.text : 'N/A';
        const destino = destinoSelect?.selectedOptions[0]?.text || destinoSelect?.value;
        const nota = form.querySelector('[name="nota"]')?.value || '(Sin nota)';
        const modoAplicacion = obtenerModoAplicacion();

        // Información del modo de aplicación seleccionado
        const textoModoAplicacion = modoAplicacion === 'inmediata'
            ? 'Aplicar inmediatamente'
            : 'Dejar pendiente de aplicar';

        const resumenModoAplicacion = destinoSelect?.value === 'opcion1'
            ? `
                <div class="mt-2">
                    <strong>Modo de aplicación:</strong>
                    <span class="${modoAplicacion === 'inmediata' ? 'text-success' : 'text-warning'} fw-semibold">
                        ${textoModoAplicacion}
                    </span>
                    <div class="small mt-1">
                        ${modoAplicacion === 'inmediata'
                ? 'Se actualizará el inventario de Producto Terminado y de la minibodega.'
                : 'Se actualizará Producto Terminado. La minibodega quedará pendiente de confirmación.'}
                    </div>
                </div>
            `
            : '';

        resumenSalida.innerHTML = `
            <div class="mb-3 p-3 bg-light rounded border border-danger-subtle resumen-datos">
                <div class="row">
                    <div class="col-md-6">
                        <p class="mb-1"><strong>Destino:</strong> ${destino}</p>
                    </div>
                    <div class="col-md-6" style="display:${destinoSelect.value === 'opcion1' ? 'block' : 'none'}">
                        <p class="mb-1"><strong>Ruta:</strong> ${ruta}</p>
                    </div>
                </div>

                ${resumenModoAplicacion}

                <p class="mb-0 mt-2"><strong>Nota:</strong> ${nota}</p>
            </div>

            <div class="table-responsive">
                <table class="table table-bordered table-sm">
                    <thead class="table-light text-center">
                        <tr>
                            <th class="text-start">Producto</th>
                            <th class="text-start">Presentación</th>
                            <th>Stock Actual</th>
                            <th>Cantidad a Salir</th>
                        </tr>
                    </thead>
                    <tbody>${rows.join('')}</tbody>
                </table>
            </div>
        `;

        confirmModal.show();
    });

    // =========================================================
    // CONFIRMAR Y REGISTRAR SALIDA
    // =========================================================

    let registrandoSalida = false;
    let comprobandoAdvertencia = false;

    confirmSubmit.addEventListener('click', async function () {
        if (registrandoSalida || comprobandoAdvertencia) return;

        // Validar que se completó la revisión obligatoria
        if (!revisionSalidaCompletada()) {
            notyf.error(
                'Debes completar la revisión antes de registrar la salida.'
            );
            return;
        }

        // Validar nuevamente el modo de aplicación
        if (destinoSelect?.value === 'opcion1' && !obtenerModoAplicacion()) {
            confirmModal.hide();
            notyf.error('Debes seleccionar un modo de aplicación.');
            return;
        }

        // Advertencia de autorización únicamente para salidas inmediatas a Ruta
        if (destinoSelect?.value === 'opcion1' && obtenerModoAplicacion() === 'inmediata') {
            comprobandoAdvertencia = true;
            confirmModal.hide();

            // Esperar a que Bootstrap termine de cerrar el modal
            await new Promise(resolve => {
                if (!confirmModalElement.classList.contains('show')) return resolve();
                confirmModalElement.addEventListener('hidden.bs.modal', resolve, { once: true });
            });

            let resultado;

            try {
                resultado = await Swal.fire({
                    title: '¿Ya te dieron autorización? 🤨',
                    html: `
                        <p>¿Estás segura de que ya puedes realizar la salida de esta ruta?</p>
                        <p class="fw-semibold">¡Recuerda que primero deben terminar los cortes o cerrar el inventario!</p>
                        <img src="${contenedor.dataset.gifAdvertencia}" alt="Advertencia"
                             class="img-fluid rounded mt-2" style="max-height:220px;">
                    `,
                    showCancelButton: true,
                    confirmButtonText: 'Sí, ya me autorizaron',
                    cancelButtonText: 'Mejor espero',
                    confirmButtonColor: '#dc3545',
                    reverseButtons: true
                });

            } catch (error) {
                console.error('Error al mostrar la advertencia:', error);
                comprobandoAdvertencia = false;
                confirmModal.show();
                return;
            }

            comprobandoAdvertencia = false;

            if (!resultado.isConfirmed) return;
        }

        registrandoSalida = true;

        const dt = window.productosDT;

        confirmSubmit.disabled = true;
        confirmSubmit.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span> Registrando...';

        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span> Registrando...';

        dt.$('input[name^="cantidad_"]').each(function () {
            const valor = this.value;

            if (valor === '' || isNaN(parseFloat(valor)) || parseFloat(valor) <= 0) {
                this.removeAttribute('name');

            } else if (!document.contains(this)) {
                const hidden = document.createElement('input');
                hidden.type = 'hidden';
                hidden.name = this.name;
                hidden.value = valor;
                form.appendChild(hidden);
            }
        });

        form.submit();
    });
});