document.addEventListener('DOMContentLoaded', function () {
    const interruptor = document.getElementById('ordenarPorPrecio');
    const tbody = document.querySelector('#tablaCorte tbody');
    const filas = Array.from(tbody.querySelectorAll('tr[data-orden]'));

    // Alternar entre el orden original y el orden por precio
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

    // Confirmación del corte de inventario
    document.getElementById('formCorte').addEventListener('submit', function (e) {
        e.preventDefault();
        const form = this;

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
        }).then((result) => {
            if (result.isConfirmed) form.submit();
        });
    });
});