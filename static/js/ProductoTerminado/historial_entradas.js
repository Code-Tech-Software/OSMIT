
$(document).ready(function () {
    const tabla = document.getElementById('entradasTable');
    if (!tabla) return;

    $('#entradasTable').DataTable({
        pageLength: 25,
        responsive: false,
        order: [[1, 'desc']],
        language: {
            emptyTable: 'No hay entradas registradas',
            zeroRecords: 'No se encontraron entradas',
            info: 'Mostrando _START_ a _END_ de _TOTAL_ entradas',
            infoEmpty: 'Mostrando 0 a 0 de 0 entradas',
            lengthMenu: 'Mostrar _MENU_ entradas',
            search: 'Buscar:',
            paginate: {
                first: 'Primero',
                last: 'Último',
                next: 'Siguiente',
                previous: 'Anterior'
            }
        }
    });

    // Buscador expandible de productos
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
});
