from django.urls import path

from ProductoTerminado import views
from ProductoTerminado.views import confirmar_salida_minibodega, indicadores_de_produccion

urlpatterns = [
    path('agregar-producto/', views.agregar_producto, name='agregar_productoPT'),
    path('registrar-entrada/', views.registrar_entrada, name='registrar_entradaPT'),

    path('registrar-salida/', views.registrar_salida, name='registrar_salidaPT'),
    path('salidas/stock-actual/', views.obtener_stock_productos_pt, name='obtener_stock_productos_pt'),

    path('registrar-entrada-especial/', views.registrar_entrada_especial, name='registrar_entrada_especialPT'),

    path('registrar-salida-especial/', views.registrar_salida_especial, name='registrar_salida_especialPT'),

    path('productos/', views.listar_productos, name='listar_productosPT'),
    path('productos/editar/<int:pk>/', views.editar_producto, name='editar_productoPT'),
    path('productos/eliminar/<int:pk>/', views.eliminar_producto, name='eliminar_productoPT'),

    path("entradas/detalle/<int:detalle_id>/corregir/",views.corregir_detalle_entrada,name="corregir_detalle_entrada"),
    path("entrada/<int:entrada_id>/agregar-producto/", views.agregar_producto_entrada, name="agregar_producto_entrada"),
    path("salidas/detalle/<int:detalle_id>/corregir/",views.corregir_detalle_salida,name="corregir_detalle_salida"),
    path("salida/<int:salida_id>/agregar-producto/", views.agregar_producto_salida, name="agregar_producto_salida"),

    # Ruras para presentacion de producto terminado
    path('listaPresentacionPT/', views.lista_presentaciones, name='lista_presentaciones'),
    path('crearPresentacionPT/', views.crear_presentacion, name='crear_presentacion'),
    path('editarPresentacionPT/<int:pk>/', views.editar_presentacion, name='editar_presentacion'),
    path('eliminarPresentacionPT/<int:pk>/', views.eliminar_presentacion, name='eliminar_presentacion'),

    path('historial-entradas/', views.historial_entradas, name='historial_entradasPT'),
    path('entrada/<int:entrada_id>/detalle', views.detalle_entrada, name='detalle_entrada'),

    path('historial-salidas/', views.historial_salidas, name='historial_salidasPT'),
    path('salida/<int:salida_id>/detalle', views.detalle_salida, name='detalle_salida'),
    path('salida/<int:salida_id>/confirmar/',confirmar_salida_minibodega,name='confirmar_salida_minibodega'),

    path('cortes/realizar/', views.realizar_corte_pt, name='realizar_corte_pt' ),
    path('cortes/',views.lista_cortes_pt,name='lista_cortes_pt'),
    path('cortes/ajustar/<int:corte_id>/',views.ajustar_inventario_pt,name='ajustar_inventario_pt'),
    path('cortes/detalle/<int:corte_id>/',views.detalle_corte_pt,name='detalle_corte_pt'),

    path('reportes/salidas-semanales-pt/',views.reporte_salidas_semanales_pt,name='reporte_salidas_semanales_pt'),
    path('reportes/salidas-semanales-pt/pagina/',views.reporte_salidas_semanales_pt_html,name='reporte_salidas_semanales_pt_html'),
    path('reportes/salidas-semanales-pt/<int:producto_variacion_id>/detalle/',views.detalle_salida_semanal_pt, name='detalle_salida_semanal_pt'),
    path('reportes/salidas-semanales-pt/<int:producto_variacion_id>/resumen-destinos/',views.resumen_destinos_salida_semanal_pt,name='resumen_destinos_salida_semanal_pt'),
    path('reportes/salidas-semanales-pt/semanas/',views.semanas_disponibles_salidas_pt,name='semanas_disponibles_salidas_pt'),

    path('producto-terminado/reporte-diario/',views.reporte_diario_pt_html,name='reporte_diario_pt_html'),
    path('producto-terminado/reporte-diario/datos/',views.reporte_diario_pt_datos,name='reporte_diario_pt_datos'),
    #reportes de salidas por ruta, y sacar pdf de salidas por ruta
    path("reportes/semanal-rutas/", views.reporte_semanal_rutas_html, name="reporte_semanal_rutas_html"),
    path("reportes/semanal-rutas/pdf/", views.reporte_semanal_rutas_pdf, name="reporte_semanal_rutas_pdf"),

    path("reportes/pedidos-habituales/pdf/",views.reporte_pedidos_habituales_pdf,name="reporte_pedidos_habituales_pdf"),

    # DASBOAR

    path('api/stock_productos/', views.stock_productos),

    path('productos-terminados/', views.lista_productos_terminados, name='lista_productos_terminados'),

    # DASBOAR
    path('api/entradas-salidas/PT/', views.entradas_salidas_por_dia_terminado, name='entradas_salidasPT'),
    path('api/top-productos-salidas/PT/', views.top_productos_mas_utilizados_terminado, name='top_productos_salidasPT'),

    path('api/indicadoresProduccion/', indicadores_de_produccion, name='api_indicadoresProduccion'),

    path('api/indicadoresPT/', views.api_indicadores_pt, name='api_indicadores_pt'),

]
