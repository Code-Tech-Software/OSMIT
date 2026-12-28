document.addEventListener('DOMContentLoaded', function () {
    const contenedor = document.getElementById('registrarSalidaGranel');
    if (!contenedor) return;

    const form = document.getElementById('salidaGranelForm');
    const submitBtn = document.getElementById('submitBtn');
    const confirmSubmit = document.getElementById('confirmSubmit');
    const resumenSalida = document.getElementById('resumenSalida');
    const destinoEl = document.getElementById('id_destino');
    const confirmModal = new bootstrap.Modal(document.getElementById('confirmModal'));
    const notyf = new Notyf({
        duration: 2500,
        position: { x: 'right', y: 'bottom' },
        dismissible: true
    });

    let enviando = false;

    // =========================================================
    // DATATABLES
    // =========================================================
    const dt = $('#productosTable').DataTable({
        pageLength: 50,
        responsive: false,
        autoWidth: false,
        ordering: true,
        columnDefs: [
            { targets: 0 },
            { targets: 1 },
            { targets: 2, orderable: false, searchable: false }
        ],
        language: {
            decimal: "",
            emptyTable: "No hay productos disponibles",
            info: "Mostrando _START_ a _END_ de _TOTAL_ productos",
            infoEmpty: "Mostrando 0 a 0 de 0 productos",
            infoFiltered: "(filtrado de _MAX_ productos en total)",
            lengthMenu: "Mostrar _MENU_ productos",
            loadingRecords: "Cargando...",
            processing: "Procesando...",
            search: "Buscar:",
            zeroRecords: "No se encontraron productos coincidentes",
            paginate: {
                first: '<i class="bi bi-rewind-fill"></i>',
                last: '<i class="bi bi-fast-forward-fill"></i>',
                next: '<i class="bi bi-caret-right-fill"></i>',
                previous: '<i class="bi bi-caret-left-fill"></i>'
            }
        }
    });
    window.productosDT = dt;

    // =========================================================
    // FUNCIONES AUXILIARES
    // =========================================================
    function escaparHTML(valor) {
        const div = document.createElement('div');
        div.textContent = String(valor);
        return div.innerHTML;
    }

    function obtenerInputs() {
        return dt.$('input[name^="cantidad_"]', {
            page: 'all',
            search: 'none'
        });
    }

    // =========================================================
    // VALIDAR DESTINO
    // =========================================================
    function validarDestino() {
        const valido = destinoEl.value.trim() !== '';
        destinoEl.classList.toggle('is-invalid', !valido);

        if (!valido) {
            notyf.error('Debes seleccionar un destino antes de registrar la salida.');
            destinoEl.focus();
            return false;
        }

        return true;
    }

    destinoEl.addEventListener('change', function () {
        if (this.value.trim() !== '') {
            this.classList.remove('is-invalid');
        }
    });

    // =========================================================
    // VALIDAR CANTIDADES
    // =========================================================
    function validarCantidad(input) {
        const cantidad = input.valueAsNumber;
        const valido = !input.validity.badInput &&
            (input.value === '' || (Number.isFinite(cantidad) && cantidad >= 0));

        input.classList.toggle('is-invalid', !valido);
        return valido;
    }

    $('#productosTable').on('input', '.cantidad-salida', function () {
        validarCantidad(this);
    });

    // =========================================================
    // INTERCEPTAR ENVÍO Y MOSTRAR RESUMEN
    // =========================================================
    form.addEventListener('submit', function (e) {
        e.preventDefault();
        if (enviando) return;
        if (!validarDestino()) return;
        if (!form.reportValidity()) return;

        const rows = [];
        let error = false;

        obtenerInputs().each(function () {
            const tr = this.closest('tr');
            const nombre = tr.querySelector('.nombre-producto')?.textContent.trim() || '';
            const stock = tr.querySelector('.stock-producto')?.textContent.trim().replace(/\s+/g, ' ') || '';
            const unidad = tr.querySelector('.unidad-cantidad')?.textContent.trim() || '';

            if (!validarCantidad(this)) {
                if (!error) {
                    notyf.error(`Revisa la cantidad de ${nombre}.`);
                }
                error = true;
                return;
            }

            const cantidad = this.valueAsNumber;
            if (!Number.isFinite(cantidad) || cantidad <= 0) return;

            rows.push(`
                <tr>
                    <td>${escaparHTML(nombre)}</td>
                    <td>${escaparHTML(stock)}</td>
                    <td class="resumen-cantidad">${escaparHTML(this.value)} ${escaparHTML(unidad)}</td>
                </tr>
            `);
        });

        if (error) return;
        if (rows.length === 0) {
            notyf.error('Debes ingresar al menos una cantidad mayor a 0.');
            return;
        }

        const destinoTxt = destinoEl.selectedOptions[0].text;
        const nota = document.getElementById('id_nota')?.value.trim() || '(Sin nota)';

        resumenSalida.innerHTML = `
            <div class="resumen-nota">
                <p><strong>Destino:</strong> ${escaparHTML(destinoTxt)}</p>
                <p><strong>Nota:</strong> ${escaparHTML(nota)}</p>
                <p><strong>Productos seleccionados:</strong> ${rows.length}</p>
            </div>
            <div class="table-responsive">
                <table class="table table-bordered table-sm">
                    <thead>
                        <tr>
                            <th>Producto</th>
                            <th>Stock Disponible</th>
                            <th>Cantidad a retirar</th>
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
    confirmSubmit.addEventListener('click', function () {
        if (enviando) return;
        if (!validarDestino()) {
            confirmModal.hide();
            return;
        }
        if (!form.reportValidity()) return;

        let cantidadesValidas = true;
        obtenerInputs().each(function () {
            if (!validarCantidad(this)) {
                cantidadesValidas = false;
            }
        });

        if (!cantidadesValidas) {
            notyf.error('Existen cantidades incorrectas. Revisa los productos.');
            return;
        }

        enviando = true;
        confirmSubmit.disabled = true;
        submitBtn.disabled = true;

        confirmSubmit.innerHTML = `
            <span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>
            Registrando Salida...
        `;
        submitBtn.innerHTML = `
            <span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>
            Registrando...
        `;

        // Incluir cantidades capturadas en páginas ocultas o filtradas.
        obtenerInputs().each(function () {
            if (!form.contains(this) && !this.disabled && this.value !== '') {
                const hidden = document.createElement('input');
                hidden.type = 'hidden';
                hidden.name = this.name;
                hidden.value = this.value;
                form.appendChild(hidden);
            }
        });

        form.submit();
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
    // EVITAR MODIFICACIONES CON LA RUEDA DEL RATÓN
    // =========================================================
    document.getElementById('productosTable').addEventListener('wheel', function (e) {
        if (e.target.classList.contains('cantidad-salida') &&
            document.activeElement === e.target) {
            e.target.blur();
        }
    }, { passive: true });
});