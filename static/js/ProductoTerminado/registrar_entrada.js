$(document).ready(function () {
    const contenedor = document.getElementById('registrarEntradaPT');
    if (!contenedor) return;

    const form = document.getElementById('entradaForm');
    const submitBtn = document.getElementById('submitBtn');
    const confirmSubmit = document.getElementById('confirmSubmit');
    const resumenEntrada = document.getElementById('resumenEntrada');
    const tablaProductos = document.getElementById('productosTable');
    const ordenPersonalizado = document.getElementById('ordenPersonalizado');
    const confirmModal = bootstrap.Modal.getOrCreateInstance(document.getElementById('confirmModal'));
    const notyf = new Notyf({ duration: 2500, position: { x: 'right', y: 'bottom' }, dismissible: true });

    // =========================================================
    // CONFIGURACIÓN DE DATATABLES
    // =========================================================
    window.productosDT = $('#productosTable').DataTable({
        pageLength: 50,
        responsive: true,
        fixedHeader: { header: true, headerOffset: 70 },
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

    // =========================================================
    // SINCRONIZAR ENCABEZADO FLOTANTE
    // =========================================================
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

    // =========================================================
    // EVITAR CAMBIOS ACCIDENTALES CON LA RUEDA DEL MOUSE
    // =========================================================
    tablaProductos.addEventListener('wheel', function (e) {
        if (e.target.matches('input.cantidad-input')) {
            e.target.blur();
        }
    }, { passive: true });

    // =========================================================
    // SELECCIONAR CONTENIDO AL ENTRAR EN UNA CELDA
    // =========================================================
    tablaProductos.addEventListener('focusin', function (e) {
        if (e.target.matches('input.cantidad-input')) {
            e.target.select();
        }
    });

    // =========================================================
    // NAVEGACIÓN POR TECLADO TIPO EXCEL
    // =========================================================
    tablaProductos.addEventListener('keydown', function (e) {
        const inputActual = e.target;

        if (!inputActual.matches('input.cantidad-input')) return;

        const teclasPermitidas = [
            'ArrowUp', 'ArrowDown',
            'ArrowLeft', 'ArrowRight',
            'Enter', 'Delete'
        ];

        if (!teclasPermitidas.includes(e.key)) return;

        e.preventDefault();

        // Limpiar la cantidad de la celda actual
        if (e.key === 'Delete') {
            inputActual.value = '';
            inputActual.dispatchEvent(new Event('input', { bubbles: true }));
            return;
        }

        const celdaActual = inputActual.closest('td');
        const filaActual = inputActual.closest('tr');
        const tbody = filaActual?.closest('tbody');

        if (!celdaActual || !filaActual || !tbody) return;

        const filas = Array.from(tbody.rows);
        const indiceFila = filas.indexOf(filaActual);
        const indiceColumna = celdaActual.cellIndex;

        let desplazamientoFila = 0;
        let desplazamientoColumna = 0;

        switch (e.key) {
            case 'ArrowUp':
                desplazamientoFila = -1;
                break;

            case 'ArrowDown':
                desplazamientoFila = 1;
                break;

            case 'ArrowLeft':
                desplazamientoColumna = -1;
                break;

            case 'ArrowRight':
                desplazamientoColumna = 1;
                break;

            case 'Enter':
                desplazamientoFila = e.shiftKey ? -1 : 1;
                break;
        }

        let nuevaFila = indiceFila + desplazamientoFila;
        let nuevaColumna = indiceColumna + desplazamientoColumna;

        // Buscar la siguiente celda disponible
        while (
            nuevaFila >= 0 &&
            nuevaFila < filas.length &&
            nuevaColumna >= 1 &&
            nuevaColumna < filas[nuevaFila].cells.length
        ) {
            const celdaDestino = filas[nuevaFila].cells[nuevaColumna];
            const inputDestino = celdaDestino?.querySelector('input.cantidad-input');

            if (
                inputDestino &&
                !inputDestino.disabled &&
                !inputDestino.readOnly &&
                inputDestino.getClientRects().length > 0
            ) {
                inputDestino.focus();
                inputDestino.select();
                return;
            }

            // Saltar celdas sin variación disponible
            nuevaFila += desplazamientoFila;
            nuevaColumna += desplazamientoColumna;
        }
    });

    // =========================================================
    // EVITAR CANTIDADES NEGATIVAS
    // =========================================================
    $(tablaProductos).on('input', 'input.cantidad-input', function () {
        if (this.value !== '' && Number(this.value) < 0) {
            this.value = 0;
        }
    });

    // =========================================================
    // EVITAR ENVÍO ACCIDENTAL CON ENTER
    // =========================================================
    form.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && e.target.tagName.toLowerCase() !== 'textarea') {
            e.preventDefault();
        }
    });

    // =========================================================
    // CAMBIAR ORDEN CONSERVANDO LOS DATOS CAPTURADOS
    // =========================================================
    const claveRespaldoEntrada = 'registrar_entrada_pt_cambio_orden';

    if (ordenPersonalizado) {
        ordenPersonalizado.addEventListener('change', function () {
            const cantidades = {};

            // Guardar cantidades de todas las páginas
            window.productosDT.$('input.cantidad-input').each(function () {
                if (this.value !== '') {
                    cantidades[this.name] = this.value;
                }
            });

            // Guardar información del formulario
            const respaldo = {
                nota: document.getElementById('nota')?.value || '',
                cantidades: cantidades
            };

            try {
                sessionStorage.setItem(
                    claveRespaldoEntrada,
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
    // RECUPERAR DATOS DESPUÉS DEL CAMBIO DE ORDEN
    // =========================================================
    function recuperarDatosEntrada() {
        try {
            const respaldoGuardado = sessionStorage.getItem(claveRespaldoEntrada);

            if (!respaldoGuardado) return;

            const respaldo = JSON.parse(respaldoGuardado);

            // Recuperar nota
            const notaInput = document.getElementById('nota');

            if (notaInput) {
                notaInput.value = respaldo.nota || '';
            }

            // Recuperar cantidades de todas las páginas
            window.productosDT.$('input.cantidad-input').each(function () {
                if (Object.prototype.hasOwnProperty.call(
                    respaldo.cantidades, this.name
                )) {
                    this.value = respaldo.cantidades[this.name];
                }
            });

            // Eliminar respaldo temporal
            sessionStorage.removeItem(claveRespaldoEntrada);

        } catch (error) {
            console.error('No se pudieron recuperar los datos:', error);
            notyf.error('No se pudieron recuperar los datos capturados.');
        }
    }

    recuperarDatosEntrada();

    // =========================================================
    // PREPARAR MODAL DE CONFIRMACIÓN
    // =========================================================
    form.addEventListener('submit', function (e) {
        e.preventDefault();

        const inputs = window.productosDT.$('input[name^="cantidad_"]');
        const rows = [];

        inputs.each(function () {
            const valor = parseFloat(this.value);

            if (isNaN(valor) || valor <= 0) return;

            rows.push(`
                <tr>
                    <td class="text-start">${this.dataset.prod}</td>
                    <td class="text-start">${this.dataset.pres}</td>
                    <td class="text-center">${this.dataset.stock}</td>
                    <td class="text-center fw-bold">${valor}</td>
                </tr>
            `);
        });

        if (!rows.length) {
            notyf.error('Debes ingresar al menos una cantidad mayor a 0.');
            return;
        }

        const nota = document.getElementById('nota')?.value || '(Sin nota)';

        resumenEntrada.innerHTML = `
            <div class="mb-3 p-3 bg-light rounded resumen-nota">
                <p class="mb-0"><strong>Nota:</strong> ${nota}</p>
            </div>
            <div class="table-responsive">
                <table class="table table-bordered table-sm">
                    <thead class="table-light text-center">
                        <tr>
                            <th class="text-start">Producto</th>
                            <th class="text-start">Presentación</th>
                            <th>Stock Actual</th>
                            <th>Cantidad Ingreso</th>
                        </tr>
                    </thead>
                    <tbody>${rows.join('')}</tbody>
                </table>
            </div>
        `;

        confirmModal.show();
    });

    // =========================================================
    // CONFIRMAR ENTRADA Y ENVIAR TODOS LOS PRODUCTOS
    // =========================================================
    confirmSubmit.addEventListener('click', function () {
        confirmSubmit.disabled = true;
        confirmSubmit.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span> Registrando...';

        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span> Registrando...';

        window.productosDT.$('input[name^="cantidad_"]').each(function () {
            const valor = parseFloat(this.value);

            if (isNaN(valor) || valor <= 0) {
                this.removeAttribute('name');
                return;
            }

            if (!document.contains(this)) {
                const hidden = document.createElement('input');

                hidden.type = 'hidden';
                hidden.name = this.name;
                hidden.value = this.value;

                form.appendChild(hidden);
            }
        });

        form.submit();
    });
});