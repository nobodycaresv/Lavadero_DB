import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from catalogos.models import Empleado, Estado, MedioPago, Servicio
from clientes.models import Cliente, Vehiculo
from finanzas.models import Factura
from insumos.models import Insumo
from operaciones.models import FichaTecnica, OrdenTrabajo, Turno


class BaseTest(TestCase):
    """Datos mínimos y un usuario del personal (staff) logueado."""

    def setUp(self):
        user = get_user_model().objects.create_user("staff", password="x", is_staff=True)
        self.api = APIClient()
        self.api.force_authenticate(user)


class PermisosTests(TestCase):
    def test_api_privada_sin_login(self):
        self.assertEqual(APIClient().get("/api/turnos").status_code, 403)

    def test_servicios_publicos_solo_lectura(self):
        c = APIClient()
        self.assertEqual(c.get("/api/servicios").status_code, 200)
        self.assertEqual(c.post("/api/servicios", {}, format="json").status_code, 403)

    def test_panel_pide_login(self):
        self.assertEqual(self.client.get("/panel/turnos/").status_code, 302)


class InsumosTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.insumo = Insumo.objects.create(
            nombre="Banda negra", unidad_medida="l",
            stock_actual=Decimal("10"), stock_minimo=Decimal("2"), costo_unitario=0)

    def test_consumo_descuenta_stock(self):
        r = self.api.post(f"/api/insumos/{self.insumo.pk}/consumir", {"cantidad": "3"}, format="json")
        self.assertIn(r.status_code, (200, 201))
        self.insumo.refresh_from_db()
        self.assertEqual(self.insumo.stock_actual, Decimal("7"))
        self.assertEqual(self.insumo.movimientos.filter(tipo_movimiento="salida").count(), 1)

    def test_consumo_no_deja_stock_negativo(self):
        r = self.api.post(f"/api/insumos/{self.insumo.pk}/consumir", {"cantidad": "99"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.insumo.refresh_from_db()
        self.assertEqual(self.insumo.stock_actual, Decimal("10"))


class PagosTests(BaseTest):
    def setUp(self):
        super().setUp()
        cli = Cliente.objects.create(nombre="Ana", apellido="Perez", telefono="3875551234")
        veh = Vehiculo.objects.create(cliente=cli, patente="AB123CD", marca="Fiat", modelo="Uno")
        serv = Servicio.objects.create(nombre_servicio="Lavado", duracion=60, precio=1000)
        emp = Empleado.objects.create(nombre="Juan", apellido="Gomez", rol="lavador")
        e_turno = Estado.objects.create(tipo="turno", nombre="pendiente")
        e_orden = Estado.objects.create(tipo="orden", nombre="en curso")
        self.e_pago = Estado.objects.create(tipo="pago", nombre="pagado")
        self.medio = MedioPago.objects.create(nombre="Efectivo")
        turno = Turno.objects.create(cliente=cli, vehiculo=veh, servicio=serv, estado=e_turno,
                                     fecha=timezone.localdate(), hora=datetime.time(9, 0))
        ficha = FichaTecnica.objects.create(
            turno=turno, empleado=emp, fecha_hora_ingreso=timezone.now(),
            estado_pintura="ok", estado_vidrios="ok", estado_opticas="ok", confirmada=True)
        orden = OrdenTrabajo.objects.create(ficha_tecnica=ficha, estado=e_orden, hora_inicio=datetime.time(9, 0))
        self.factura = Factura.objects.create(
            cliente=cli, orden=orden, numero_factura="F-1",
            fecha_emision=timezone.localdate(), total=Decimal("1000"))

    def pagar(self, monto, estado=None):
        return self.api.post("/api/pagos", {
            "factura": self.factura.pk, "medio_pago": self.medio.pk,
            "estado": (estado or self.e_pago).pk, "monto": monto,
            "fecha_hora": timezone.now().isoformat(), "concepto": "test"}, format="json")

    def test_pago_valido(self):
        self.assertEqual(self.pagar("400").status_code, 201)

    def test_pago_mayor_a_la_factura(self):
        self.assertEqual(self.pagar("1500").status_code, 400)

    def test_pagos_acumulados_no_superan_total(self):
        self.assertEqual(self.pagar("700").status_code, 201)
        self.assertEqual(self.pagar("400").status_code, 400)

    def test_pago_con_estado_de_otro_tipo(self):
        otro = Estado.objects.create(tipo="turno", nombre="confirmado")
        self.assertEqual(self.pagar("100", otro).status_code, 400)

    def test_pago_monto_negativo(self):
        self.assertEqual(self.pagar("-5").status_code, 400)
