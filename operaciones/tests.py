from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from catalogos.models import Empleado, Estado, Servicio
from clientes.models import Cliente, Empresa, Convenio, Vehiculo
from finanzas.models import Factura
from insumos.models import Insumo
from operaciones.models import DetalleServicio, FichaTecnica, OrdenTrabajo, Turno
from operaciones.services import crear_turno
from api.operaciones_serializers import DetalleServicioSerializer, OrdenTrabajoSerializer
from api.serializers_empresas_facturas import FacturaSerializer
from api.serializers_insumos import CompraSerializer, ConsumoSerializer


class ValidacionesSistemaTest(TestCase):
    def setUp(self):
        self.estado_pend = Estado.objects.create(tipo="turno", nombre="pendiente")
        self.estado_conf = Estado.objects.create(tipo="turno", nombre="confirmado")
        self.estado_canc = Estado.objects.create(tipo="turno", nombre="cancelado")
        self.estado_orden = Estado.objects.create(tipo="orden", nombre="en_proceso")
        self.servicio = Servicio.objects.create(
            nombre_servicio="Lavado Detallado",
            duracion=90,
            precio=Decimal("25000.00"),
            activo=True,
        )
        self.empleado = Empleado.objects.create(
            nombre="Juan",
            apellido="Perez",
            rol="lavador",
            activo=True,
        )
        self.cliente = Cliente.objects.create(
            nombre="Ana",
            apellido="Lopez",
            telefono="3875001122",
            email="ana@example.com",
            activo=True,
        )
        self.vehiculo = Vehiculo.objects.create(
            cliente=self.cliente,
            patente="AB123CD",
            marca="Toyota",
            modelo="Corolla",
            activo=True,
        )

    def test_rechaza_turno_en_fecha_pasada(self):
        ayer = timezone.localdate() - timedelta(days=1)
        with self.assertRaises(ValidationError):
            crear_turno(
                nombre="Ana",
                apellido="Lopez",
                telefono="3875001122",
                email="ana@example.com",
                patente="AB123CD",
                marca="Toyota",
                modelo="Corolla",
                servicio_id=self.servicio.id_servicio,
                fecha=ayer,
                hora=time(9, 0),
            )

    def test_crea_turno_valido_en_fecha_futura(self):
        manana = timezone.localdate() + timedelta(days=1)
        res = crear_turno(
            nombre="Ana",
            apellido="Lopez",
            telefono="3875001122",
            email="ana@example.com",
            patente="AB123CD",
            marca="Toyota",
            modelo="Corolla",
            servicio_id=self.servicio.id_servicio,
            fecha=manana,
            hora=time(11, 0),
        )
        self.assertEqual(res["turno"].estado.nombre, "pendiente")

    def test_consumo_insumo_valida_stock_suficiente(self):
        insumo = Insumo.objects.create(
            nombre="Shampoo Neutro",
            unidad_medida="litros",
            stock_actual=Decimal("2.00"),
            stock_minimo=Decimal("1.00"),
            costo_unitario=Decimal("5000.00"),
            activo=True,
        )
        ser = ConsumoSerializer(data={"cantidad": Decimal("5.00"), "motivo": "Lavado"})
        self.assertTrue(ser.is_valid())
        from rest_framework import serializers as drf_serializers
        with self.assertRaises(drf_serializers.ValidationError):
            ser.registrar(insumo)

    def test_compra_rechaza_precio_unitario_cero(self):
        insumo = Insumo.objects.create(
            nombre="Cera Liquida",
            unidad_medida="litros",
            stock_actual=Decimal("3.00"),
            stock_minimo=Decimal("1.00"),
            costo_unitario=Decimal("4000.00"),
            activo=True,
        )
        from insumos.models import Proveedor
        prov = Proveedor.objects.create(nombre="Proveedor Sur", telefono="3874000000", email="prov@example.com")
        ser = CompraSerializer(
            data={
                "proveedor": prov.id_proveedor,
                "detalles": [{"insumo": insumo.id_insumo, "cantidad": "1.00", "precio_unitario": "0.00"}],
            }
        )
        self.assertFalse(ser.is_valid())
        self.assertIn("detalles", ser.errors)
