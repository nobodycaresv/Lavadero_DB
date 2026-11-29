from rest_framework import serializers

from catalogos.models import Empleado, Estado, MedioPago, Servicio
from finanzas.models import Pago

from .validadores import validar_fecha_hora_actual


class EstadoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Estado
        fields = ["id_estado", "tipo", "nombre"]
        read_only_fields = ["id_estado"]


class MedioPagoSerializer(serializers.ModelSerializer):
    class Meta:
        model = MedioPago
        fields = ["id_medio_pago", "nombre"]
        read_only_fields = ["id_medio_pago"]


class PagoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Pago
        fields = [
            "id_pago",
            "factura",
            "medio_pago",
            "estado",
            "monto",
            "fecha_hora",
            "concepto",
            "pago_adelanto",
        ]
        read_only_fields = ["id_pago"]
        extra_kwargs = {
            "monto": {"min_value": 0},
        }

    def validate_fecha_hora(self, value):
        previo = self.instance.fecha_hora if self.instance else None
        return validar_fecha_hora_actual(value, previo)


class ServicioSerializer(serializers.ModelSerializer):
    class Meta:
        model = Servicio
        fields = ["id_servicio", "nombre_servicio", "duracion", "precio", "activo"]
        read_only_fields = ["id_servicio"]
        extra_kwargs = {
            "duracion": {"min_value": 1},
            "precio": {"min_value": 0},
        }


class EmpleadoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Empleado
        fields = ["id_empleado", "nombre", "apellido", "rol", "activo"]
        read_only_fields = ["id_empleado"]
