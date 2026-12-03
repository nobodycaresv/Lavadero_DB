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


class EstadoVehiculoPublicoTests(TestCase):
    def setUp(self):
        self.cli = Cliente.objects.create(nombre="Lucas", apellido="Diaz", telefono="3875009988", email="lucas@example.com")
        self.veh = Vehiculo.objects.create(cliente=self.cli, patente="AA111BB", marca="Toyota", modelo="Yaris")
        self.serv = Servicio.objects.create(nombre_servicio="Detailing", duracion=120, precio=30000)
        self.emp = Empleado.objects.create(nombre="Luis", apellido="Rios", rol="lavador")
        self.e_turno = Estado.objects.create(tipo="turno", nombre="confirmado")
        self.e_orden = Estado.objects.create(tipo="orden", nombre="en_proceso")
        self.turno = Turno.objects.create(
            cliente=self.cli,
            vehiculo=self.veh,
            servicio=self.serv,
            estado=self.e_turno,
            fecha=timezone.localdate(),
            hora=datetime.time(9, 0),
        )

    def test_vista_estado_publica_responde_200(self):
        resp = self.client.get("/estado/")
        self.assertEqual(resp.status_code, 200)

    def test_api_estado_vehiculo_sin_login(self):
        resp = APIClient().get("/api/estado-vehiculo?patente=AA111BB")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data["encontrado"])
        self.assertEqual(resp.data["paso_actual"], 1)

    def test_api_estado_vehiculo_avanza_con_ficha_y_orden(self):
        ficha = FichaTecnica.objects.create(
            turno=self.turno,
            empleado=self.emp,
            fecha_hora_ingreso=timezone.now(),
            estado_pintura="Bueno",
            estado_vidrios="Bueno",
            estado_opticas="Bueno",
            confirmada=True,
        )
        resp_ficha = APIClient().get("/api/estado-vehiculo?patente=AA111BB")
        self.assertEqual(resp_ficha.data["paso_actual"], 2)

        OrdenTrabajo.objects.create(
            ficha_tecnica=ficha,
            estado=self.e_orden,
            hora_inicio=datetime.time(9, 30),
        )
        resp_orden = APIClient().get("/api/estado-vehiculo?patente=AA111BB")
        self.assertEqual(resp_orden.data["paso_actual"], 3)

    def test_api_estado_vehiculo_patente_inexistente(self):
        resp = APIClient().get("/api/estado-vehiculo?patente=ZZ999ZZ")
        self.assertEqual(resp.status_code, 404)

    def test_patch_estado_orden_actualiza_consulta_publica(self):
        ficha = FichaTecnica.objects.create(
            turno=self.turno,
            empleado=self.emp,
            fecha_hora_ingreso=timezone.localtime().replace(hour=0, minute=1),
            estado_pintura="Bueno",
            estado_vidrios="Bueno",
            estado_opticas="Bueno",
            confirmada=True,
        )
        e_listo = Estado.objects.create(tipo="orden", nombre="finalizado")
        orden = OrdenTrabajo.objects.create(
            ficha_tecnica=ficha,
            estado=self.e_orden,
            hora_inicio=datetime.time(9, 30),
        )
        staff_user = get_user_model().objects.create_user("staff_orden", password="x", is_staff=True)
        staff_client = APIClient()
        staff_client.force_authenticate(staff_user)

        r_patch = staff_client.patch(f"/api/ordenes/{orden.id_orden}", {"estado": e_listo.id_estado}, format="json")
        self.assertEqual(r_patch.status_code, 200)

        resp_listo = APIClient().get("/api/estado-vehiculo?patente=AA111BB")
        self.assertEqual(resp_listo.status_code, 200)
        self.assertEqual(resp_listo.data["paso_actual"], 4)

    def test_patch_hora_fin_detalle_avanza_a_listo(self):
        from operaciones.models import DetalleServicio

        ficha = FichaTecnica.objects.create(
            turno=self.turno,
            empleado=self.emp,
            fecha_hora_ingreso=timezone.now(),
            estado_pintura="Bueno",
            estado_vidrios="Bueno",
            estado_opticas="Bueno",
            confirmada=True,
        )
        orden = OrdenTrabajo.objects.create(
            ficha_tecnica=ficha,
            estado=self.e_orden,
            hora_inicio=datetime.time(9, 0),
        )
        detalle = DetalleServicio.objects.create(
            orden=orden,
            servicio=self.serv,
            empleado=self.emp,
            precio=self.serv.precio,
            hora_fin=None,
        )
        resp_antes = APIClient().get("/api/estado-vehiculo?patente=AA111BB")
        self.assertEqual(resp_antes.data["paso_actual"], 3)

        staff_user = get_user_model().objects.create_user("staff_hf", password="x", is_staff=True)
        staff_client = APIClient()
        staff_client.force_authenticate(staff_user)

        r_patch = staff_client.patch(
            f"/api/detalles-servicio/{detalle.id_detalle}",
            {"hora_fin": "11:15"},
            format="json",
        )
        self.assertEqual(r_patch.status_code, 200)

        resp_despues = APIClient().get("/api/estado-vehiculo?patente=AA111BB")
        self.assertEqual(resp_despues.status_code, 200)
        self.assertEqual(resp_despues.data["paso_actual"], 4)

    def test_orden_expone_datos_sugeridos_del_turno_y_ficha(self):
        from api.operaciones_serializers import OrdenTrabajoSerializer

        ficha = FichaTecnica.objects.create(
            turno=self.turno,
            empleado=self.emp,
            fecha_hora_ingreso=timezone.now(),
            estado_pintura="Bueno",
            estado_vidrios="Bueno",
            estado_opticas="Bueno",
            confirmada=True,
        )
        orden = OrdenTrabajo.objects.create(
            ficha_tecnica=ficha,
            estado=self.e_orden,
            hora_inicio=datetime.time(9, 30),
        )
        data = OrdenTrabajoSerializer(orden).data
        self.assertEqual(data["turno_servicio_id"], self.serv.id_servicio)
        self.assertEqual(data["turno_servicio_nombre"], self.serv.nombre_servicio)
        self.assertEqual(float(data["turno_servicio_precio"]), float(self.serv.precio))
        self.assertEqual(data["ficha_empleado_id"], self.emp.id_empleado)


class FacturaAnulacionTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.cli = Cliente.objects.create(nombre="Mario", apellido="Gomez", telefono="3875123456", email="mario@example.com")
        self.veh = Vehiculo.objects.create(cliente=self.cli, patente="AC999DE", marca="Ford", modelo="Fiesta")
        self.serv = Servicio.objects.create(nombre_servicio="Pulido", duracion=90, precio=Decimal("20000"))
        self.emp = Empleado.objects.create(nombre="Carlos", apellido="Ruiz", rol="lavador")
        self.e_turno = Estado.objects.create(tipo="turno", nombre="confirmado")
        self.e_orden = Estado.objects.create(tipo="orden", nombre="finalizado")
        self.e_pago = Estado.objects.create(tipo="pago", nombre="pagado")
        self.medio = MedioPago.objects.create(nombre="Efectivo")
        turno = Turno.objects.create(
            cliente=self.cli,
            vehiculo=self.veh,
            servicio=self.serv,
            estado=self.e_turno,
            fecha=timezone.localdate(),
            hora=datetime.time(10, 0),
        )
        ficha = FichaTecnica.objects.create(
            turno=turno,
            empleado=self.emp,
            fecha_hora_ingreso=timezone.now(),
            estado_pintura="Bueno",
            estado_vidrios="Bueno",
            estado_opticas="Bueno",
            confirmada=True,
        )
        self.orden = OrdenTrabajo.objects.create(
            ficha_tecnica=ficha,
            estado=self.e_orden,
            hora_inicio=datetime.time(10, 30),
        )
        self.factura = Factura.objects.create(
            cliente=self.cli,
            orden=self.orden,
            numero_factura="FC-0001-00000010",
            fecha_emision=timezone.localdate(),
            total=Decimal("20000"),
        )

    def test_anular_factura_requiere_motivo_y_conserva_respaldo(self):
        r_bad = self.api.post(f"/api/facturas/{self.factura.pk}/anular", {"motivo_anulacion": "abc"}, format="json")
        self.assertEqual(r_bad.status_code, 400)

        r_ok = self.api.post(
            f"/api/facturas/{self.factura.pk}/anular",
            {"motivo_anulacion": "Error en los datos de facturación"},
            format="json",
        )
        self.assertEqual(r_ok.status_code, 200)
        self.factura.refresh_from_db()
        self.assertTrue(self.factura.anulada)
        self.assertEqual(self.factura.motivo_anulacion, "Error en los datos de facturación")
        self.assertIsNotNone(self.factura.fecha_anulacion)

        # La orden queda liberada para emitir una nueva factura
        r_nueva = self.api.post(
            "/api/facturas",
            {
                "cliente": self.cli.pk,
                "orden": self.orden.pk,
                "numero_factura": "FC-0001-00000011",
                "fecha_emision": timezone.localdate().isoformat(),
                "total": "20000.00",
            },
            format="json",
        )
        self.assertEqual(r_nueva.status_code, 201)

    def test_no_permite_anular_factura_con_pagos_vigentes_ni_pagar_anulada(self):
        from finanzas.models import Pago

        Pago.objects.create(
            factura=self.factura,
            medio_pago=self.medio,
            estado=self.e_pago,
            monto=Decimal("5000"),
            fecha_hora=timezone.now(),
        )
        r_con_pago = self.api.post(
            f"/api/facturas/{self.factura.pk}/anular",
            {"motivo_anulacion": "Intento con pago activo"},
            format="json",
        )
        self.assertEqual(r_con_pago.status_code, 400)
