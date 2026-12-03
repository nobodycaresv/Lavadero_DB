from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from insumos.models import Compra, Insumo, MovimientoStock, Proveedor


class ComprasProveedoresTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()
        self.c.force_authenticate(get_user_model().objects.create_user("st", password="x", is_staff=True))
        self.prov = Proveedor.objects.create(nombre="Prov", cuit="20-12345678-9", telefono="3874000000", email="p@x.com")
        self.ins = Insumo.objects.create(nombre="Shampoo", unidad_medida="L", stock_actual=Decimal("10"),
                                         stock_minimo=Decimal("2"), costo_unitario=Decimal("5"))

    def _compra(self, cantidad="5", precio="10"):
        r = self.c.post("/api/compras", {"proveedor": self.prov.pk, "detalles": [
            {"insumo": self.ins.pk, "cantidad": cantidad, "precio_unitario": precio}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.data["id_compra"]

    def _stock(self):
        self.ins.refresh_from_db()
        return self.ins.stock_actual

    def test_crear_suma_stock_y_deja_movimiento(self):
        self._compra("5")
        self.assertEqual(self._stock(), Decimal("15"))
        self.assertEqual(MovimientoStock.objects.filter(tipo_movimiento="entrada").count(), 1)

    def test_editar_ajusta_stock(self):
        id_c = self._compra("5")
        r = self.c.put(f"/api/compras/{id_c}", {"proveedor": self.prov.pk, "detalles": [
            {"insumo": self.ins.pk, "cantidad": "8", "precio_unitario": "10"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._stock(), Decimal("18"))
        self.assertEqual(Compra.objects.get(pk=id_c).total, Decimal("80"))

    def test_editar_no_deja_stock_negativo(self):
        id_c = self._compra("5")
        Insumo.objects.filter(pk=self.ins.pk).update(stock_actual=Decimal("1"))  # ya se consumió
        r = self.c.put(f"/api/compras/{id_c}", {"proveedor": self.prov.pk, "detalles": [
            {"insumo": self.ins.pk, "cantidad": "1", "precio_unitario": "10"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._stock(), Decimal("1"))

    def test_anular_devuelve_stock_y_no_borra(self):
        id_c = self._compra("5")
        self.assertEqual(self.c.delete(f"/api/compras/{id_c}").status_code, 204)
        self.assertTrue(Compra.objects.get(pk=id_c).anulada)
        self.assertEqual(self._stock(), Decimal("10"))
        self.assertEqual(self.c.delete(f"/api/compras/{id_c}").status_code, 400)   # ya anulada
        r = self.c.put(f"/api/compras/{id_c}", {"proveedor": self.prov.pk, "detalles": [
            {"insumo": self.ins.pk, "cantidad": "1", "precio_unitario": "10"}]}, format="json")
        self.assertEqual(r.status_code, 400)                                        # anulada no se edita

    def test_validaciones_de_compra_siguen(self):
        malo = lambda det: self.c.post("/api/compras", {"proveedor": self.prov.pk, "detalles": det}, format="json").status_code
        self.assertEqual(malo([]), 400)
        self.assertEqual(malo([{"insumo": self.ins.pk, "cantidad": "0", "precio_unitario": "10"}]), 400)
        self.assertEqual(malo([{"insumo": self.ins.pk, "cantidad": "1", "precio_unitario": "0"}]), 400)
        dup = {"insumo": self.ins.pk, "cantidad": "1", "precio_unitario": "1"}
        self.assertEqual(malo([dup, dup]), 400)
        self.assertEqual(self._stock(), Decimal("10"))

    def test_proveedor_baja_logica(self):
        self.assertEqual(self.c.delete(f"/api/proveedores/{self.prov.pk}").status_code, 204)
        self.prov.refresh_from_db()
        self.assertFalse(self.prov.activo)
        r = self.c.post("/api/compras", {"proveedor": self.prov.pk, "detalles": [
            {"insumo": self.ins.pk, "cantidad": "1", "precio_unitario": "1"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        ops = self.c.get("/api/compras/opciones").data["proveedores"]
        self.assertEqual(len(ops), 0)

    def test_cuit_duplicado_rechazado(self):
        r = self.c.post("/api/proveedores", {"nombre": "Otro", "cuit": "20123456789",
                                             "telefono": "3874111111", "email": "o@x.com"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/proveedores", {"nombre": "Otro", "cuit": "20123", "telefono": "3874111111",
                                             "email": "o@x.com"}, format="json")
        self.assertEqual(r.status_code, 400)
