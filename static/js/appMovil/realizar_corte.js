document.addEventListener('DOMContentLoaded', function () {
    const form = document.getElementById('formCorte');
    const interruptor = document.getElementById('ordenarPorPrecio');
    const contenedorOrdenPrecio = document.getElementById('contenedorOrdenPrecio');
    const vistaTradicional = document.getElementById('vistaTradicional');
    const vistaMatricial = document.getElementById('vistaMatricial');
    const btnTradicional = document.getElementById('btnVistaTradicional');
    const btnMatricial = document.getElementById('btnVistaMatricial');
    const tbody = document.querySelector('#tablaCorte tbody');
    const tablaMatricial = document.getElementById('tablaCorteMatricial');
    const theadMatricial = tablaMatricial.querySelector('thead');
    const tbodyMatricial = tablaMatricial.querySelector('tbody');
    const filas = Array.from(tbody.querySelectorAll('tr[data-orden]'));
    const totalCorrectos = document.getElementById('totalCorrectos');
    const totalFaltantes = document.getElementById('totalFaltantes');
    const totalSobrantes = document.getElementById('totalSobrantes');

    const ORDEN_PRESENTACIONES = [
        'MINIS',
        'CHICO',
        'MEDIANO',
        'GRANDE',
        '250G',
        '500G',
        '1KG',
        'KIOSKO',
        'GRANDE 150G',
        'GRANDE 140G',
        'PIEZA'
    ];

    let vistaActual = 'tradicional';
    let enviando = false;

    // ==========================================================
    // PROTECCIÓN CONTRA PÉRDIDA DE CAPTURA
    // ==========================================================
    let cambiosSinGuardar = false;

    document.documentElement.classList.add('corte-en-proceso');
    document.body.classList.add('corte-en-proceso');

    function advertirSalida(event) {
        if (!cambiosSinGuardar) return;
        event.preventDefault();
        event.returnValue = '';
    }

    function activarProteccion() {
        cambiosSinGuardar = true;
        window.addEventListener('beforeunload', advertirSalida);
    }

    function desactivarProteccion() {
        cambiosSinGuardar = false;
        window.removeEventListener('beforeunload', advertirSalida);
    }

    // ==========================================================
    // REGISTROS DEL INVENTARIO
    // ==========================================================
    const registros = filas.map(fila => {
        return {
            id: fila.dataset.detalleId,
            productoId: fila.dataset.productoId,
            presentacionId: fila.dataset.presentacionId,
            producto: fila.dataset.producto,
            presentacion: fila.dataset.presentacion,
            precio: Number(fila.dataset.precio),
            stockTeorico: Number(fila.dataset.stock),
            orden: Number(fila.dataset.orden),
            fila: fila,
            input: fila.querySelector('.input-stock-real'),
            celdaOriginal: fila.querySelector('.celda-stock-real'),
            diferenciaOriginal: fila.querySelector('.valor-diferencia'),
            contenedorMatricial: null,
            diferenciaMatricial: null
        };
    });

    // ==========================================================
    // FUNCIONES AUXILIARES
    // ==========================================================
    function crearElemento(etiqueta, clase = '', texto = '') {
        const elemento = document.createElement(etiqueta);
        if (clase) {
            elemento.className = clase;
        }
        if (texto !== '') {
            elemento.textContent = texto;
        }
        return elemento;
    }

    function normalizarPresentacion(nombre) {
        return nombre.trim().toUpperCase().replace(/\s+/g, ' ');
    }

    function obtenerOrdenPresentacion(nombre) {
        const indice = ORDEN_PRESENTACIONES.indexOf(normalizarPresentacion(nombre));
        return indice === -1 ? ORDEN_PRESENTACIONES.length : indice;
    }

    function obtenerStockReal(registro) {
        if (registro.input.value.trim() === '' || !registro.input.validity.valid) {
            return null;
        }
        const cantidad = Number(registro.input.value);
        return Number.isFinite(cantidad) ? cantidad : null;
    }

    function formatearDiferencia(diferencia) {
        if (diferencia === 0) {
            return '—';
        }
        return diferencia > 0 ? `+${diferencia}` : String(diferencia);
    }

    // ==========================================================
    // DIFERENCIAS DE INVENTARIO
    // ==========================================================
    function actualizarDiferencia(registro) {
        const stockReal = obtenerStockReal(registro);
        const elementos = [
            registro.fila,
            registro.contenedorMatricial
        ].filter(Boolean);

        elementos.forEach(elemento => {
            elemento.classList.remove(
                'stock-correcto',
                'stock-faltante',
                'stock-sobrante'
            );
        });

        let texto = '—';

        if (stockReal !== null) {
            const diferencia = stockReal - registro.stockTeorico;
            texto = formatearDiferencia(diferencia);

            const clase = diferencia < 0
                ? 'stock-faltante'
                : diferencia > 0
                    ? 'stock-sobrante'
                    : 'stock-correcto';

            elementos.forEach(elemento => {
                elemento.classList.add(clase);
            });
        }

        registro.diferenciaOriginal.textContent = texto;

        if (registro.diferenciaMatricial) {
            registro.diferenciaMatricial.textContent = texto;
        }
    }

    function actualizarResumen() {
        let correctos = 0;
        let faltantes = 0;
        let sobrantes = 0;

        registros.forEach(registro => {
            const stockReal = obtenerStockReal(registro);
            if (stockReal === null) {
                return;
            }

            const diferencia = stockReal - registro.stockTeorico;

            if (diferencia < 0) {
                faltantes++;
            } else if (diferencia > 0) {
                sobrantes++;
            } else {
                correctos++;
            }
        });

        totalCorrectos.textContent = correctos;
        totalFaltantes.textContent = faltantes;
        totalSobrantes.textContent = sobrantes;
    }

    // ==========================================================
    // CONSTRUIR VISTA MATRICIAL
    // ==========================================================
    function construirVistaMatricial() {
        const productos = new Map();
        const presentaciones = new Map();

        registros.forEach(registro => {
            if (!productos.has(registro.productoId)) {
                productos.set(registro.productoId, {
                    nombre: registro.producto,
                    variaciones: new Map()
                });
            }

            if (!presentaciones.has(registro.presentacionId)) {
                presentaciones.set(registro.presentacionId, {
                    id: registro.presentacionId,
                    nombre: registro.presentacion
                });
            }

            const producto = productos.get(registro.productoId);

            if (!producto.variaciones.has(registro.presentacionId)) {
                producto.variaciones.set(registro.presentacionId, []);
            }

            producto.variaciones.get(registro.presentacionId).push(registro);
        });

        const presentacionesOrdenadas = Array.from(presentaciones.values()).sort((a, b) => {
            const ordenA = obtenerOrdenPresentacion(a.nombre);
            const ordenB = obtenerOrdenPresentacion(b.nombre);

            if (ordenA !== ordenB) {
                return ordenA - ordenB;
            }

            return a.nombre.localeCompare(b.nombre, 'es');
        });

        theadMatricial.replaceChildren();
        tbodyMatricial.replaceChildren();

        const encabezado = crearElemento('tr');
        const encabezadoProducto = crearElemento('th', 'producto-matricial', 'Producto');

        encabezadoProducto.scope = 'col';
        encabezado.appendChild(encabezadoProducto);

        presentacionesOrdenadas.forEach(presentacion => {
            const th = crearElemento('th', 'presentacion-matricial', presentacion.nombre);
            th.scope = 'col';
            encabezado.appendChild(th);
        });

        theadMatricial.appendChild(encabezado);

        if (registros.length === 0) {
            const fila = crearElemento('tr');
            const celda = crearElemento('td', 'text-center', 'Esta Mini Bodega no tiene productos registrados.');

            celda.colSpan = presentacionesOrdenadas.length + 1;
            fila.appendChild(celda);
            tbodyMatricial.appendChild(fila);
            return;
        }

        productos.forEach(producto => {
            const fila = crearElemento('tr');
            const nombreProducto = crearElemento('th', 'producto-matricial', producto.nombre);

            nombreProducto.scope = 'row';
            fila.appendChild(nombreProducto);

            presentacionesOrdenadas.forEach(presentacion => {
                const celda = crearElemento('td', 'celda-matricial');
                const variaciones = producto.variaciones.get(presentacion.id);

                if (!variaciones) {
                    celda.classList.add('celda-no-disponible');
                    celda.textContent = '—';
                    fila.appendChild(celda);
                    return;
                }

                variaciones.forEach(registro => {
                    const bloque = crearElemento('div', 'bloque-stock-matricial');
                    const cantidades = crearElemento('div', 'cantidades-matriciales');
                    const teorico = crearElemento('span', 'stock-teorico-matricial', String(registro.stockTeorico));
                    const contenedorInput = crearElemento('div', 'stock-real-matricial');
                    const diferencia = crearElemento('span', 'diferencia-matricial', '—');

                    teorico.title = 'Stock teórico';

                    cantidades.appendChild(teorico);
                    cantidades.appendChild(contenedorInput);
                    bloque.appendChild(cantidades);
                    bloque.appendChild(diferencia);
                    celda.appendChild(bloque);

                    registro.contenedorMatricial = bloque;
                    registro.destinoMatricial = contenedorInput;
                    registro.diferenciaMatricial = diferencia;
                });

                fila.appendChild(celda);
            });

            tbodyMatricial.appendChild(fila);
        });
    }

    // ==========================================================
    // CAMBIAR ENTRE VISTAS
    // ==========================================================
    function cambiarVista(vista) {
        vistaActual = vista;
        const esMatricial = vista === 'matricial';

        vistaTradicional.classList.toggle('d-none', esMatricial);
        vistaMatricial.classList.toggle('d-none', !esMatricial);
        contenedorOrdenPrecio.classList.toggle('d-none', esMatricial);

        btnTradicional.classList.toggle('btn-primary', !esMatricial);
        btnTradicional.classList.toggle('btn-outline-primary', esMatricial);
        btnMatricial.classList.toggle('btn-primary', esMatricial);
        btnMatricial.classList.toggle('btn-outline-primary', !esMatricial);

        btnTradicional.setAttribute('aria-pressed', String(!esMatricial));
        btnMatricial.setAttribute('aria-pressed', String(esMatricial));

        // Mover los mismos inputs entre ambas tablas.
        registros.forEach(registro => {
            const destino = esMatricial
                ? registro.destinoMatricial
                : registro.celdaOriginal;

            destino.appendChild(registro.input);
            actualizarDiferencia(registro);
        });

        actualizarResumen();
    }

    btnTradicional.addEventListener('click', function () {
        cambiarVista('tradicional');
    });

    btnMatricial.addEventListener('click', function () {
        cambiarVista('matricial');
    });

    // ==========================================================
    // ORDENAR POR PRECIO
    // ==========================================================
    interruptor.addEventListener('change', function () {
        const ordenarPorPrecio = this.checked;

        filas.sort((a, b) => {
            const ordenA = Number(a.dataset.orden);
            const ordenB = Number(b.dataset.orden);

            if (ordenarPorPrecio) {
                const precioA = Number(a.dataset.precio);
                const precioB = Number(b.dataset.precio);

                if (precioA !== precioB) {
                    return precioA - precioB;
                }
            }

            return ordenA - ordenB;
        });

        filas.forEach(fila => tbody.appendChild(fila));
    });

    // ==========================================================
    // EVENTOS DE CAPTURA
    // ==========================================================
    registros.forEach(registro => {
        registro.input.addEventListener('input', function () {
            activarProteccion();
            actualizarDiferencia(registro);
            actualizarResumen();
        });

        // Evitar modificaciones accidentales con la rueda del ratón.
        registro.input.addEventListener('wheel', function () {
            if (document.activeElement === this) {
                this.blur();
            }
        });
    });

    // ==========================================================
    // CONFIRMAR CORTE
    // ==========================================================
    form.addEventListener('submit', function (e) {
        e.preventDefault();

        if (enviando || !form.reportValidity()) {
            return;
        }

        enviando = true;

        Swal.fire({
            title: '¿Confirmar corte de inventario?',
            text: 'Se registrará el inventario capturado para esta Mini Bodega.',
            icon: 'warning',
            showCancelButton: true,
            confirmButtonText: 'Sí, realizar corte',
            cancelButtonText: 'Cancelar',
            confirmButtonColor: '#0d6efd',
            cancelButtonColor: '#6c757d',
            customClass: {
                popup: 'swal-corte-inventario'
            }
        }).then(result => {
            if (result.isConfirmed) {
                if (form.reportValidity()) {
                    desactivarProteccion();
                    form.submit();
                } else {
                    enviando = false;
                }
            } else {
                enviando = false;
            }
        });
    });

    // ==========================================================
    // INICIALIZACIÓN
    // ==========================================================
    construirVistaMatricial();

    // Matricial en computadoras y tradicional en celulares.
    const esPantallaGrande = window.matchMedia('(min-width: 992px)').matches;
    cambiarVista(esPantallaGrande ? 'matricial' : 'tradicional');
});