"""Anulación de pagos y órdenes, baja lógica de empleados y consulta pública por patente."""
import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from catalogos.models import Empleado, Estado, MedioPago, Servicio
from clientes.models import Cliente, Vehiculo
from finanzas.models import Factura, Pago
from operaciones.models import DetalleServicio, FichaTecnica, OrdenTrabajo, Turno


class Datos(TestCase):
    """Un cliente con un vehículo, un turno de hoy, su ficha, orden y factura."""

    def setUp(self):
        cache.clear()
        user = get_user_model().objects.create_user("staff", password="x", is_staff=True)
        self.api = APIClient()
        self.api.force_authenticate(user)
        self.cli = Cliente.objects.create(nombre="Ana", apellido="Paz", telefono="3875000000", email="ana@example.com")
        self.veh = Vehiculo.objects.create(cliente=self.cli, patente="AB123CD", marca="Fiat", modelo="Uno")
        self.serv = Servicio.objects.create(nombre_servicio="Lavado", duracion=60, precio=Decimal("20000"))
        self.emp = Empleado.objects.create(nombre="Juan", apellido="Gomez", rol="lavador")
        self.e_turno = Estado.objects.create(tipo="turno", nombre="confirmado")
        self.e_orden = Estado.objects.create(tipo="orden", nombre="en curso")
        self.e_pago = Estado.objects.create(tipo="pago", nombre="pagado")
        self.medio = MedioPago.objects.create(nombre="Efectivo")
        self.turno, self.ficha, self.orden = self.crear_turno_con_orden(datetime.time(9, 0))
        self.factura = Factura.objects.create(
            cliente=self.cli, orden=self.orden, numero_factura="FC-0001",
            fecha_emision=timezone.localdate(), total=Decimal("20000"))

    def crear_turno(self, hora, vehiculo=None):
        return Turno.objects.create(
            cliente=self.cli, vehiculo=vehiculo or self.veh, servicio=self.serv, estado=self.e_turno,
            fecha=timezone.localdate(), hora=hora)

    def crear_turno_con_orden(self, hora, vehiculo=None):
        turno = self.crear_turno(hora, vehiculo)
        ficha = FichaTecnica.objects.create(
            turno=turno, empleado=self.emp, fecha_hora_ingreso=timezone.now(),
            estado_pintura="ok", estado_vidrios="ok", estado_opticas="ok", confirmada=True)
        orden = OrdenTrabajo.objects.create(ficha_tecnica=ficha, estado=self.e_orden, hora_inicio=datetime.time(9, 0))
        return turno, ficha, orden

    def pagar(self, monto):
        return self.api.post("/api/pagos", {
            "factura": self.factura.pk, "medio_pago": self.medio.pk, "estado": self.e_pago.pk,
            "monto": monto, "fecha_hora": timezone.now().isoformat(), "concepto": "t"}, format="json")


class PagosAnulacionTests(Datos):
    def test_anular_pago_pide_motivo_y_conserva_respaldo(self):
        pago_id = self.pagar("5000").data["id_pago"]
        url = f"/api/pagos/{pago_id}/anular"
        self.assertEqual(self.api.post(url, {"motivo_anulacion": "abc"}, format="json").status_code, 400)
        r = self.api.post(url, {"motivo_anulacion": "Error de carga"}, format="json")
        self.assertEqual(r.status_code, 200)
        pago = Pago.objects.get(pk=pago_id)
        self.assertTrue(pago.anulado)
        self.assertEqual(pago.motivo_anulacion, "Error de carga")
        self.assertIsNotNone(pago.fecha_anulacion)
        self.assertEqual(self.api.post(url, {"motivo_anulacion": "otra vez"}, format="json").status_code, 400)

    def test_pagos_no_se_borran(self):
        pago_id = self.pagar("5000").data["id_pago"]
        self.assertEqual(self.api.delete(f"/api/pagos/{pago_id}").status_code, 405)
        self.assertTrue(Pago.objects.filter(pk=pago_id).exists())

    def test_pago_anulado_no_cuenta_en_el_saldo_ni_se_edita(self):
        pago_id = self.pagar("15000").data["id_pago"]
        self.assertEqual(self.pagar("10000").status_code, 400)  # saldo 5000
        self.api.post(f"/api/pagos/{pago_id}/anular", {"motivo_anulacion": "Error de carga"}, format="json")
        self.assertEqual(self.pagar("20000").status_code, 201)  # el anulado ya no cuenta
        r = self.api.patch(f"/api/pagos/{pago_id}", {"concepto": "x"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_factura_se_puede_anular_si_su_unico_pago_esta_anulado(self):
        pago_id = self.pagar("5000").data["id_pago"]
        url = f"/api/facturas/{self.factura.pk}/anular"
        self.assertEqual(self.api.post(url, {"motivo_anulacion": "Con pago vigente"}, format="json").status_code, 400)
        self.api.post(f"/api/pagos/{pago_id}/anular", {"motivo_anulacion": "Error de carga"}, format="json")
        self.assertEqual(self.api.post(url, {"motivo_anulacion": "Sin pagos vigentes"}, format="json").status_code, 200)


class OrdenesAnulacionTests(Datos):
    def anular_orden(self, motivo="Orden cargada por error"):
        return self.api.post(f"/api/ordenes/{self.orden.pk}/anular", {"motivo_anulacion": motivo}, format="json")

    def anular_factura(self):
        return self.api.post(f"/api/facturas/{self.factura.pk}/anular", {"motivo_anulacion": "Error de datos"}, format="json")

    def test_no_se_anula_con_factura_vigente_y_el_mensaje_dice_cual(self):
        r = self.anular_orden()
        self.assertEqual(r.status_code, 400)
        self.assertIn("FC-0001", r.data["detail"])

    def test_se_anula_cuando_la_factura_ya_esta_anulada(self):
        self.anular_factura()
        self.assertEqual(self.anular_orden("abc").status_code, 400)  # motivo corto
        self.assertEqual(self.anular_orden().status_code, 200)
        self.orden.refresh_from_db()
        self.assertTrue(self.orden.anulada)
        self.assertEqual(self.orden.motivo_anulacion, "Orden cargada por error")

    def test_orden_anulada_queda_congelada(self):
        self.anular_factura()
        self.anular_orden()
        self.assertEqual(self.api.delete(f"/api/ordenes/{self.orden.pk}").status_code, 405)
        r = self.api.patch(f"/api/ordenes/{self.orden.pk}", {"hora_inicio": "11:00"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.api.post("/api/detalles-servicio", {
            "orden": self.orden.pk, "servicio": self.serv.pk, "empleado": self.emp.pk, "precio": "100"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(OrdenTrabajo.objects.filter(pk=self.orden.pk).exists())

    def test_orden_anulada_no_se_factura_ni_aparece_en_el_selector(self):
        self.anular_factura()
        self.anular_orden()
        r = self.api.post("/api/facturas", {
            "cliente": self.cli.pk, "orden": self.orden.pk, "numero_factura": "FC-0002",
            "fecha_emision": timezone.localdate().isoformat(), "total": "20000.00"}, format="json")
        self.assertEqual(r.status_code, 400)
        ids = [o["id_orden"] for o in self.api.get("/api/facturas-ordenes").data]
        self.assertNotIn(self.orden.pk, ids)

    def test_no_se_quitan_servicios_de_una_orden_anulada(self):
        detalle = DetalleServicio.objects.create(
            orden=self.orden, servicio=self.serv, empleado=self.emp, precio=Decimal("20000"))
        self.anular_factura()
        self.anular_orden()
        self.assertEqual(self.api.delete(f"/api/detalles-servicio/{detalle.pk}").status_code, 400)


class EmpleadosBajaLogicaTests(Datos):
    def test_delete_solo_desactiva(self):
        r = self.api.delete(f"/api/empleados/{self.emp.pk}")
        self.assertEqual(r.status_code, 200)
        self.emp.refresh_from_db()
        self.assertFalse(self.emp.activo)


class SeguimientoPublicoTests(Datos):
    def consultar(self, patente, cliente=None):
        return (cliente or APIClient()).get(f"/api/estado-vehiculo?patente={patente}")

    def test_orden_anulada_se_ignora_y_vuelve_a_ficha(self):
        self.assertEqual(self.consultar("AB123CD").data["paso_actual"], 3)
        self.api.post(f"/api/facturas/{self.factura.pk}/anular", {"motivo_anulacion": "Error de datos"}, format="json")
        self.api.post(f"/api/ordenes/{self.orden.pk}/anular", {"motivo_anulacion": "Orden por error"}, format="json")
        r = self.consultar("AB123CD").data
        self.assertEqual(r["paso_actual"], 2)
        self.assertFalse(r["tiene_orden"])

    def test_dos_turnos_el_mismo_dia_muestra_el_que_esta_en_el_taller(self):
        self.crear_turno(datetime.time(15, 0))  # turno pendiente más tarde
        r = self.consultar("AB123CD").data
        self.assertEqual(r["cantidad_turnos"], 2)
        self.assertEqual(r["hora"], "09:00")       # el que ya tiene orden
        self.assertEqual(r["paso_actual"], 3)
        self.assertEqual([t["hora"] for t in r["turnos"]], ["09:00", "15:00"])
        self.assertEqual([t["principal"] for t in r["turnos"]], [True, False])

    def test_un_turno_cancelado_no_tapa_a_uno_vigente(self):
        cancelado = Estado.objects.create(tipo="turno", nombre="cancelado")
        otro = Vehiculo.objects.create(cliente=self.cli, patente="ZZ999YY", marca="VW", modelo="Gol")
        vigente = self.crear_turno(datetime.time(10, 0), otro)
        self.crear_turno(datetime.time(17, 0), otro)
        Turno.objects.filter(hora=datetime.time(17, 0)).update(estado=cancelado)
        r = self.consultar("ZZ999YY").data
        self.assertEqual(r["hora"], "10:00")
        self.assertEqual(r["turnos"][-1]["cancelado"], True)

    def test_cliente_con_dos_vehiculos_consulta_cada_patente(self):
        otro = Vehiculo.objects.create(cliente=self.cli, patente="ZZ999YY", marca="VW", modelo="Gol")
        self.crear_turno(datetime.time(11, 0), otro)
        a, b = self.consultar("AB123CD").data, self.consultar("ZZ999YY").data
        self.assertEqual(a["patente"], "AB123CD")
        self.assertEqual(b["patente"], "ZZ999YY")
        self.assertEqual(b["cantidad_turnos"], 1)

    def test_limite_por_minuto(self):
        c = APIClient()
        for _ in range(30):
            self.assertEqual(self.consultar("AB123CD", c).status_code, 200)
        self.assertEqual(self.consultar("AB123CD", c).status_code, 429)

    def test_limite_de_patentes_distintas_frena_el_barrido(self):
        c = APIClient()
        for i in range(15):
            self.assertEqual(self.consultar(f"AA{i:03d}BB", c).status_code, 404)
        self.assertEqual(self.consultar("AA999BB", c).status_code, 429)
        # volver a consultar una patente ya usada sigue permitido (cliente que refresca)
        self.assertEqual(self.consultar("AA000BB", c).status_code, 404)


class FichaTurnoCanceladoTests(Datos):
    def test_selector_y_alta_ignoran_turnos_cancelados(self):
        cancelado = Estado.objects.create(tipo="turno", nombre="cancelado")
        veh2 = Vehiculo.objects.create(cliente=self.cli, patente="ZZ111XX", marca="Fiat", modelo="Palio")
        t = self.crear_turno(datetime.time(15, 0), vehiculo=veh2)
        t.estado = cancelado
        t.save()
        ids = [x["id_turno"] for x in self.api.get("/api/fichas/turnos").data]
        self.assertNotIn(t.id_turno, ids)
        self.assertIn(self.turno.id_turno, ids)
        r = self.api.post("/api/fichas", {
            "turno": t.id_turno, "empleado": self.emp.pk, "fecha_hora_ingreso": timezone.now().isoformat(),
            "estado_pintura": "Bueno", "estado_vidrios": "Bueno", "estado_opticas": "Bueno", "confirmada": True,
        }, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("turno", r.data)

    def test_no_se_cancela_turno_con_orden_vigente_y_no_se_crea_orden_en_turno_cancelado(self):
        Estado.objects.get_or_create(tipo="turno", nombre="cancelado")
        r = self.api.patch(f"/api/turnos/{self.turno.id_turno}/cancelar", {}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        # con la orden anulada, sí se puede cancelar
        OrdenTrabajo.objects.filter(pk=self.orden.pk).update(anulada=True)
        Factura.objects.all().delete()
        r = self.api.patch(f"/api/turnos/{self.turno.id_turno}/cancelar", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        # turno cancelado con ficha confirmada y sin orden: no admite orden nueva
        veh2 = Vehiculo.objects.create(cliente=self.cli, patente="QQ222WW", marca="Fiat", modelo="Palio")
        t2 = self.crear_turno(datetime.time(17, 0), vehiculo=veh2)
        f2 = FichaTecnica.objects.create(
            turno=t2, empleado=self.emp, fecha_hora_ingreso=timezone.now(), estado_pintura="B",
            estado_vidrios="B", estado_opticas="B", confirmada=True)
        self.api.patch(f"/api/turnos/{t2.id_turno}/cancelar", {}, format="json")
        r = self.api.post("/api/ordenes", {"ficha_tecnica": f2.pk, "estado": self.e_orden.pk,
                                           "hora_inicio": "23:00"}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
