from django.contrib import admin

from ProductoTerminado.models import *


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'nombre',
        'nombre_negocio',
        'ruta',
        'telefono',
        'estado',
    )

    search_fields = (
        '=id',
        'nombre',
        'nombre_negocio',
        'telefono',
    )

    list_filter = (
        'ruta',
        'estado',
    )

    ordering = ('nombre',)
    list_per_page = 50


admin.site.register(PresentacionProductoTerminado)
admin.site.register(ProductoTerminado)
admin.site.register(Vehiculo)
admin.site.register(Ruta)
admin.site.register(ClienteDiasVisita)
admin.site.register(EntradaPTerminado)
admin.site.register(DetalleEntradaPTerminado)
admin.site.register(SalidaPTerminado)
admin.site.register(DetalleSalidaPTerminado)
admin.site.register(InventarioRuta)
admin.site.register(ProductoVariacion)
