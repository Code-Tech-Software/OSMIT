from django.urls import path, include
from rest_framework.routers import DefaultRouter
from appMovil import views
from .views import *

router = DefaultRouter()
router.register(r'roles', RolViewSet)
router.register(r'usuarios', UsuarioViewSet)
router.register(r'categorias', CategoriaProductoViewSet)
router.register(r'presentaciones', PresentacionProductoTerminadoViewSet)
router.register(r'productos', ProductoTerminadoViewSet)
router.register(r'variaciones', ProductoVariacionViewSet)
router.register(r'vehiculos', VehiculoViewSet)
router.register(r'rutas', RutaViewSet)
router.register(r'clientes', ClienteViewSet)
router.register(r'cliente-dias', ClienteDiasVisitaViewSet)

router.register(r'mini-bodegas', MiniBodegaViewSet)
router.register(r'mini-bodega-detalles', MiniBodegaDetalleViewSet)
router.register(r'abonos', AbonoViewSet)

router.register(r'ventas', VentaViewSet)
router.register(r'venta-detalles', VentaDetalleViewSet)

router.register(r'pedidos-reabastecimiento', PedidoReabastecimientoViewSet)
router.register(r'pedido-reabastecimiento-detalles', PedidoReabastecimientoDetalleViewSet)

urlpatterns = [
    path('', include(router.urls)),

    path('admin/verificar-pin/', views.verificar_pin_admin, name='verificar_pin_admin'),

    path('mini-bodega/cerrar/', cerrar_mini_bodega),
    path('reabastecimiento/crear/', crear_reabastecimiento),
    #path('reabastecimiento/sincronizar/', sincronizar_reabastecimiento),

    # =========================
    # PEDIDOS DE REABASTECIMIENTO
    # =========================

    # Listado y detalle
    path('pedidos/', views.lista_pedidos, name='lista_pedidos_reparto'),
    path('pedidos/<int:pedido_id>/', views.detalle_pedido, name='detalle_pedido_reparto'),

    # Modificar productos y cantidades
    path('pedidos/<int:pedido_id>/editar/', views.editar_pedido_reabastecimiento, name='editar_pedido_reabastecimiento'),
    path('pedidos/<int:pedido_id>/agregar/', views.agregar_producto_pedido, name='agregar_producto_pedido'),
    path('pedidos/<int:pedido_id>/eliminar/<int:detalle_id>/', views.eliminar_producto_pedido, name='eliminar_producto_pedido'),

    # Rechazar o procesar pedido
    path('pedidos/<int:pedido_id>/rechazar/', views.rechazar_pedido_reabastecimiento, name='rechazar_pedido_reabastecimiento'),
    path('pedidos/<int:pedido_id>/procesar/', views.procesar_reabastecimiento, name='procesar_reabastecimiento'),

    path('minibodegas/', views.minibodega_list, name='minibodega_lista'),
    path('minibodegas/cerrar/<int:pk>/',views.cerrar_minibodega,name='cerrar_minibodega'),

    # Ruta para el detalle (Llama a la función minibodega_detail pasando el pk)
    path('minibodegas/<int:pk>/', views.minibodega_detail, name='minibodega_detalle'),

    path('minibodegas/agregar/', views.agregar_minibodega, name='agregar_minibodega'),

    path('administracion/minibodegas/',admin_minibodega_list,name='admin_minibodega_list'),
    path('administracion/minibodegas/<int:pk>/',admin_minibodega_edit,name='admin_minibodega_edit'),

    path('sync/ventas/', sync_ventas),
    path('sync/abonos/', sync_abonos),
    path('sync/devoluciones/', sync_devoluciones),
    path('sync/cancelaciones/', sync_cancelaciones),
    path('sync/cancelaciones-devoluciones/',sync_cancelaciones_devoluciones),
    path('sync/rotaciones/', sync_rotaciones),
    path('sync/cancelaciones-rotaciones/', sync_cancelaciones_rotaciones),


    path('resumen-operaciones/', ResumenOperacionesView.as_view(), name='resumen_operaciones'),
    path('ventas2/<int:pk>/', DetalleVentaView.as_view(), name='detalle_venta'),
    path('devoluciones/<int:pk>/', DetalleDevolucionView.as_view(), name='detalle_devolucion'),
    path('rotaciones/<int:pk>/', DetalleRotacionView.as_view(), name='detalle_rotacion'),
    
    path('minibodega/<int:pk>/abrir/', views.abrir_minibodega_manual, name='abrir_minibodega_manual'),
    path('minibodega/detalle/<int:detalle_pk>/regresar/', views.regresar_producto_bodega,
         name='regresar_producto_bodega'),

    

    path('dispositivos/registrar/', views.registrar_dispositivo, name='registrar_dispositivo'),
    path('dispositivos/', views.lista_dispositivos, name='lista_dispositivos'),
    path('dispositivos/<int:dispositivo_id>/activar/', views.activar_dispositivo, name='activar_dispositivo'),
    path('dispositivos/<int:dispositivo_id>/desactivar/', views.desactivar_dispositivo, name='desactivar_dispositivo'),
    path('dispositivos/<int:dispositivo_id>/eliminar/', views.eliminar_dispositivo, name='eliminar_dispositivo'),
    path('dispositivos/<int:dispositivo_id>/editar/', views.editar_dispositivo, name='editar_dispositivo'),
    path('dispositivos/activar/',views.activar_dispositivo_api,name="activar_dispositivo_api"),

    path( 'minibodega/cortes/realizar/<int:pk>/', views.realizar_corte_minibodega, name='realizar_corte_minibodega' ),
    path( 'minibodega/cortes/', views.lista_cortes_minibodega, name='lista_cortes_minibodega' ),
    path( 'minibodega/cortes/detalle/<int:corte_id>/', views.detalle_corte_minibodegas, name='detalle_corte_minibodega' ),
    path( 'minibodega/cortes/ajustar/<int:corte_id>/',views.ajustar_inventario_minibodega,name='ajustar_inventario_minibodega'),
    path("corte-minibodega/<int:corte_id>/pdf/", views.pdf_corte_minibodega, name="pdf_corte_minibodega"),

    #Actualizacionesde la aplicacion de andorid
    path('actualizaciones/consultar/', views.consultar_actualizaciones, name='consultar_actualizaciones'),
    path('actualizaciones/descargar/', views.descargar_actualizacion, name='descargar_actualizacion'),

# ---------------------------------------------------------------------------------------- CARGAR CSV
    path('cargar-clientes/', views.cargar_clientes_csv, name='cargar_clientes_csv'),
    path('cargar-productos/', views.cargar_productos_csv, name='cargar_productos'),

    #dashboard
    path('dashboard/repartidor/api/',views.dashboard_repartidor_api,name='dashboard_repartidor_api'),
]
