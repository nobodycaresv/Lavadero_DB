from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from catalogos.models import Estado, MedioPago, Servicio


class CatalogosSinDuplicadosTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        self.c.force_authenticate(get_user_model().objects.create_user("st", password="x", is_staff=True))
        self.s = Servicio.objects.create(nombre_servicio="Lavado", duracion=60, precio=10)
        self.m = MedioPago.objects.create(nombre="Efectivo")
        self.e = Estado.objects.create(tipo="pago", nombre="pagado")

    def test_duplicados_rechazados(self):
        r = self.c.post("/api/servicios", {"nombre_servicio": "LAVADO", "duracion": 30, "precio": 5}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.post("/api/medios-pago", {"nombre": "efectivo"}, format="json").status_code, 400)
        self.assertEqual(self.c.post("/api/estados", {"tipo": "pago", "nombre": "PAGADO"}, format="json").status_code, 400)

    def test_mismo_nombre_en_otro_tipo_y_edicion_propia_ok(self):
        self.assertEqual(self.c.post("/api/estados", {"tipo": "orden", "nombre": "pagado"}, format="json").status_code, 201)
        r = self.c.patch(f"/api/servicios/{self.s.pk}", {"precio": 20}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.c.patch(f"/api/medios-pago/{self.m.pk}", {"nombre": "Efectivo"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
