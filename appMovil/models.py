from django.db import models

from ProductoTerminado.models import Ruta, Vehiculo, ProductoVariacion, Cliente
from Usuario.models import Usuario
import uuid



class MiniBodega(models.Model):
    ruta = models.ForeignKey(Ruta, on_delete=models.CASCADE)
    fecha = models.DateField()
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    vehiculo = models.ForeignKey(Vehiculo, on_delete=models.CASCADE)

    estado = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"MiniBodega - {self.ruta.nombre} - {self.fecha}"

class MiniBodegaDetalle(models.Model):
    mini_bodega = models.ForeignKey(MiniBodega, on_delete=models.CASCADE)
    producto_variacion = models.ForeignKey(ProductoVariacion, on_delete=models.CASCADE)

    cantidad_inicial = models.DecimalField(max_digits=10, decimal_places=2)
    cantidad_actual = models.DecimalField(max_digits=10, decimal_places=2)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Detalle - {self.mini_bodega} - {self.producto_variacion}"



class Venta(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)#, unique=True ponerlo despues
    TIPO_VENTA_CHOICES = [
        ('CONTADO', 'Contado'),
        ('CREDITO', 'Crédito'),
    ]

    ESTADO_PAGO_CHOICES = [
        ('PAGADO', 'Pagado'),
        ('PENDIENTE', 'Pendiente'),
        ('PARCIAL', 'Pago Parcial'),
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.SET_NULL, null=True, blank=True)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, null=True)#null de momento
    fecha = models.DateTimeField()
    total = models.DecimalField(max_digits=10, decimal_places=2)

    # Nuevos campos para crédito:
    tipo_venta = models.CharField(max_length=10, choices=TIPO_VENTA_CHOICES, default='CONTADO')
    estado_pago = models.CharField(max_length=10, choices=ESTADO_PAGO_CHOICES, default='PAGADO')
    saldo_pendiente = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    fecha_vencimiento = models.DateField(null=True, blank=True)  # Cuándo debe pagar esta nota
    credito_por_transferencia = models.BooleanField(default=False)


    sincronizado = models.BooleanField(default=False)

    def __str__(self):
        cliente_nombre = self.cliente.nombre if self.cliente else "Cliente general"
        return f"Venta - {cliente_nombre} - {self.fecha}"


class Abono(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)#, unique=True ponerlo despues
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name='abonos')
    venta_uuid = models.UUIDField(null=True, blank=True)# Despues quitar null=True, blank=True
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, help_text="Quién cobró el abono")
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    fecha = models.DateTimeField()

    def __str__(self):
        return f"Abono de ${self.monto} a Venta {self.venta.id} por {self.usuario}"



class VentaDetalle(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)#, unique=True ponerlo despues
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE)
    venta_uuid = models.UUIDField(null=True, blank=True)# Despues quitar null=True, blank=True
    producto_variacion = models.ForeignKey(ProductoVariacion, on_delete=models.CASCADE)
    nombre_producto = models.CharField(max_length=255, null=True, blank=True,default="Producto")  #de momento null y blank y default para que me deje migrar esta cosa
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario

    def __str__(self):
        return f"Detalle - {self.venta} - {self.producto_variacion}"


class PedidoReabastecimiento(models.Model):
    RESULTADOS = [
        ('PENDIENTE', 'Pendiente'),
        ('PROCESADO', 'Procesado'),
        ('RECHAZADO', 'Rechazado'),
    ]
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)
    ruta = models.ForeignKey(Ruta, on_delete=models.CASCADE)
    fecha = models.DateField(auto_now_add=True)
    estado = models.BooleanField(default=True)
    resultado = models.CharField(max_length=15, choices=RESULTADOS, default='PENDIENTE')
    motivo_rechazo = models.TextField(null=True, blank=True)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, null=True)
    usuario_cierre = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True,related_name='pedidos_reabastecimiento_cerrados')
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Pedido - {self.ruta.nombre} - {self.fecha}"


class PedidoReabastecimientoDetalle(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)#, unique=True ponerlo despues
    pedido = models.ForeignKey(PedidoReabastecimiento, on_delete=models.CASCADE)
    pedido_uuid = models.UUIDField(null=True, blank=True)# Despues quitar null=True, blank=True
    producto_variacion = models.ForeignKey(ProductoVariacion, on_delete=models.CASCADE)

    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Detalle - {self.pedido} - {self.producto_variacion}"

class PedidoReabastecimientoHistorial(models.Model):
    ACCIONES = [
        ('AGREGAR', 'Producto agregado'),
        ('MODIFICAR', 'Producto modificado'),
        ('ELIMINAR', 'Producto eliminado'),
        ('RECHAZAR', 'Pedido rechazado'),
    ]

    pedido = models.ForeignKey(
        PedidoReabastecimiento, on_delete=models.CASCADE,
        related_name='historial'
    )
    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True)
    accion = models.CharField(max_length=15, choices=ACCIONES)
    producto_anterior = models.ForeignKey(
        ProductoVariacion, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+'
    )
    producto_nuevo = models.ForeignKey(
        ProductoVariacion, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+'
    )
    cantidad_anterior = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    cantidad_nueva = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    observacion = models.TextField(null=True, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Pedido #{self.pedido_id} - {self.get_accion_display()}"
    

class Devolucion(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)
    tipo = models.CharField(max_length=50)
    cliente = models.ForeignKey(Cliente, on_delete=models.SET_NULL, null=True, blank=True)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    mini_bodega = models.ForeignKey(MiniBodega, on_delete=models.CASCADE)
    fecha = models.DateTimeField()
    descripcion = models.TextField()
    sincronizado = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    diferencia_dinero = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tipo_diferencia = models.CharField(max_length=30, default="SIN_DIFERENCIA")
    forma_liquidacion = models.CharField(max_length=30, default="EFECTIVO")


class DevolucionDetalle(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)#, unique=True ponerlo despues
    devolucion = models.ForeignKey(Devolucion, on_delete=models.CASCADE)
    devolucion_uuid = models.UUIDField(null=True, blank=True)# Despues quitar null=True, blank=True
    producto_variacion = models.ForeignKey(ProductoVariacion, on_delete=models.CASCADE)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cambio_por_dinero = models.BooleanField(default=False)

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario


class MiniBodegaDetalleMerma(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False) #, unique=True ponerlo despues
    mini_bodega = models.ForeignKey(MiniBodega, on_delete=models.CASCADE)
    producto_variacion = models.ForeignKey(ProductoVariacion, on_delete=models.CASCADE)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    devolucion = models.ForeignKey('Devolucion', on_delete=models.CASCADE, null=True, blank=True)
    devolucion_uuid = models.UUIDField(null=True, blank=True)# Despues quitar null=True, blank=True



class Dispositivo(models.Model):
    codigo = models.CharField(max_length=50, unique=True)
    credencial_hash = models.CharField(max_length=255)
    repartidor = models.ForeignKey(
        Usuario,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dispositivos"
    )
    activo = models.BooleanField(default=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    ultima_conexion = models.DateTimeField(
        null=True,
        blank=True
    )

    def __str__(self):
        return self.codigo


class CorteInventarioMiniBodega(models.Model):
    fecha=models.DateTimeField(auto_now_add=True)
    mini_bodega=models.ForeignKey(MiniBodega, on_delete=models.CASCADE)
    usuario=models.ForeignKey(Usuario,on_delete=models.CASCADE)
    observaciones=models.TextField(blank=True,null=True)
    estado=models.CharField(max_length=20,
                            choices=[
                                ('pendiente','Pendiente'),
                                ('correcto','Correcto'),
                                ('ajustado','Ajustado')
                            ],
                            default='correcto'
                            )

    def __str__(self):
        return (f"Corte MiniBodega {self.id} - "
            f"MiniBodega: {self.mini_bodega.id} - "
            f"Estado: {self.estado}")

class DetalleCorteInventarioMiniBodega(models.Model):
    corte_inventario=models.ForeignKey(CorteInventarioMiniBodega,on_delete=models.CASCADE)
    mini_bodega_detalle=models.ForeignKey( MiniBodegaDetalle,on_delete=models.CASCADE)
    stock_teorico=models.DecimalField(max_digits=10,decimal_places=2)
    stock_real=models.DecimalField(max_digits=10,decimal_places=2)
    diferencia=models.DecimalField(max_digits=10,decimal_places=2)
    ajuste_necesario=models.BooleanField(default=False)

    def __str__(self):
        return (
            f"Detalle Corte {self.id} - "
            f"{self.mini_bodega_detalle.producto_variacion}"
        )



class CancelacionVenta(models.Model):
    uuid = models.UUIDField(unique=True)
    venta_uuid = models.UUIDField()
    usuario = models.ForeignKey(Usuario,on_delete=models.PROTECT)
    mini_bodega = models.ForeignKey(MiniBodega,on_delete=models.PROTECT)
    fecha = models.DateTimeField()
    total = models.DecimalField(max_digits=10, decimal_places=2)
    motivo = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Cancelación {self.uuid}"


class CancelacionVentaDetalle(models.Model):
    uuid = models.UUIDField(unique=True)
    cancelacion = models.ForeignKey(CancelacionVenta,on_delete=models.CASCADE,related_name='detalles')
    cancelacion_uuid = models.UUIDField()
    producto_variacion = models.ForeignKey(ProductoVariacion,on_delete=models.PROTECT)
    nombre_producto = models.CharField(max_length=255)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.nombre_producto} - {self.cantidad}"


class DevolucionSustitucion(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, editable=False)
    devolucion = models.ForeignKey(Devolucion,on_delete=models.CASCADE)
    devolucion_detalle = models.ForeignKey(DevolucionDetalle,on_delete=models.CASCADE)
    producto_sustituto = models.ForeignKey(ProductoVariacion,on_delete=models.CASCADE)
    cantidad = models.DecimalField(max_digits=10,decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=10,decimal_places=2,default=0)
    sincronizado = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario



class CancelacionDevolucion(models.Model):
    uuid = models.UUIDField(unique=True)
    devolucion_uuid = models.UUIDField()
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT)
    mini_bodega = models.ForeignKey(MiniBodega, on_delete=models.PROTECT)
    fecha = models.DateTimeField()
    total = models.DecimalField(max_digits=10, decimal_places=2)
    motivo = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    diferencia_dinero = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tipo_diferencia = models.CharField(max_length=30, default="SIN_DIFERENCIA")
    forma_liquidacion = models.CharField(max_length=30, default="EFECTIVO")

    def __str__(self):
        return f"Cancelación devolución {self.uuid}"


class CancelacionDevolucionDetalle(models.Model):
    uuid = models.UUIDField(unique=True)
    cancelacion = models.ForeignKey(CancelacionDevolucion,on_delete=models.CASCADE,related_name='detalles')
    cancelacion_uuid = models.UUIDField()
    producto_variacion = models.ForeignKey(ProductoVariacion,on_delete=models.PROTECT)
    nombre_producto = models.CharField(max_length=255)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    cambio_por_dinero = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.nombre_producto} - {self.cantidad}"


class CancelacionDevolucionSustitucion(models.Model):
    uuid = models.UUIDField(unique=True)
    cancelacion = models.ForeignKey(CancelacionDevolucion,on_delete=models.CASCADE,related_name='sustituciones')
    cancelacion_uuid = models.UUIDField()
    producto_variacion = models.ForeignKey(ProductoVariacion,on_delete=models.PROTECT)
    nombre_producto = models.CharField(max_length=255)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.nombre_producto} - {self.cantidad}"



class Rotacion(models.Model):
    uuid = models.UUIDField(unique=True)
    cliente = models.ForeignKey('ProductoTerminado.Cliente', on_delete=models.PROTECT, null=True, blank=True)
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT)
    mini_bodega = models.ForeignKey('appMovil.MiniBodega', on_delete=models.PROTECT)
    fecha = models.DateTimeField()
    descripcion = models.TextField(blank=True, default='')
    diferencia_dinero = models.DecimalField(max_digits=12,decimal_places=2,default=0)
    tipo_diferencia = models.CharField(max_length=30,default='SIN_DIFERENCIA')
    forma_liquidacion = models.CharField(max_length=30,default='EFECTIVO')
    created_at = models.DateTimeField()

    def __str__(self):
        return f"Rotación #{self.id} - {self.fecha}"


class RotacionDetalle(models.Model):
    uuid = models.UUIDField(unique=True)
    rotacion = models.ForeignKey(Rotacion, on_delete=models.CASCADE)
    producto_variacion = models.ForeignKey('ProductoTerminado.ProductoVariacion', on_delete=models.PROTECT)
    nombre_producto = models.CharField(max_length=255)
    cantidad = models.DecimalField(max_digits=12, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cambio_por_dinero = models.BooleanField(default=False)

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario

    def __str__(self):
        return f"{self.nombre_producto} - {self.cantidad}"

class RotacionSustitucion(models.Model):
    uuid = models.UUIDField(unique=True)
    rotacion = models.ForeignKey(Rotacion, on_delete=models.CASCADE)
    rotacion_detalle = models.ForeignKey(RotacionDetalle, on_delete=models.CASCADE)
    producto_variacion = models.ForeignKey('ProductoTerminado.ProductoVariacion', on_delete=models.PROTECT)
    nombre_producto = models.CharField(max_length=255)
    cantidad = models.DecimalField(max_digits=12, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField()
    sincronizado = models.BooleanField(default=False)

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario

    def __str__(self):
        return f"{self.nombre_producto} - {self.cantidad}"


class CancelacionRotacion(models.Model):
    uuid = models.UUIDField(unique=True)
    rotacion_uuid = models.UUIDField(db_index=True)
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT)
    mini_bodega = models.ForeignKey('MiniBodega', on_delete=models.PROTECT)
    fecha = models.CharField(max_length=50)
    descripcion = models.TextField(blank=True, default="")
    diferencia_dinero = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tipo_diferencia = models.CharField(max_length=30, default="SIN_DIFERENCIA")
    forma_liquidacion = models.CharField(max_length=30, default="EFECTIVO")
    motivo = models.TextField()
    sincronizado = models.BooleanField(default=False)
    created_at = models.CharField(max_length=50)

    def __str__(self):
        return f"Cancelación de rotación {self.rotacion_uuid}"

class CancelacionRotacionDetalle(models.Model):
    uuid = models.UUIDField(unique=True)
    cancelacion = models.ForeignKey(CancelacionRotacion, on_delete=models.CASCADE, related_name="detalles")
    producto_variacion = models.ForeignKey(ProductoVariacion, on_delete=models.PROTECT)
    nombre_producto = models.CharField(max_length=255)
    cantidad = models.FloatField()
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tipo_movimiento = models.CharField(max_length=20, choices=[("RECIBIDO", "Producto recibido"), ("ENTREGADO", "Producto entregado")])
    cambio_por_dinero = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.nombre_producto} - {self.tipo_movimiento} - {self.cantidad}"