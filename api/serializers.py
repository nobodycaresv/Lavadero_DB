from decimal import Decimal

from django.db.models import Sum
from rest_framework import serializers

from catalogos.models import Empleado, Estado, MedioPago, Servicio
from finanzas.models import Pago

from .validadores import validar_fecha_hora_actual


class EstadoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Estado
        fields = ["id_estado", "tipo", "nombre"]
        read_only_fields = ["id_estado"]

    def validate(self, attrs):
        tipo = attrs.get("tipo", getattr(self.instance, "tipo", None))
        nombre = (attrs.get("nombre", getattr(self.instance, "nombre", "")) or "").strip()
        repetidos = Estado.objects.filter(tipo=tipo, nombre__iexact=nombre)
        if self.instance is not None:
            repetidos = repetidos.exclude(pk=self.instance.pk)
        if repetidos.exists():
            raise serializers.ValidationError({"nombre": "Ya existe un estado con ese nombre para ese tipo."})
        return attrs


class MedioPagoSerializer(serializers.ModelSerializer):
    class Meta:
        model = MedioPago
        fields = ["id_medio_pago", "nombre"]
        read_only_fields = ["id_medio_pago"]

    def validate_nombre(self, value):
        repetidos = MedioPago.objects.filter(nombre__iexact=value.strip())
        if self.instance is not None:
            repetidos = repetidos.exclude(pk=self.instance.pk)
        if repetidos.exists():
            raise serializers.ValidationError("Ya existe un medio de pago con ese nombre.")
        return value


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
            "anulado",
            "motivo_anulacion",
            "fecha_anulacion",
        ]
        read_only_fields = ["id_pago", "anulado", "motivo_anulacion", "fecha_anulacion"]
        extra_kwargs = {
            "monto": {"min_value": 0},
        }

    def validate_fecha_hora(self, value):
        previo = self.instance.fecha_hora if self.instance else None
        return validar_fecha_hora_actual(value, previo)

    def validate_estado(self, value):
        if value.tipo != "pago":
            raise serializers.ValidationError("El estado seleccionado debe corresponder al tipo 'pago'.")
        return value

    def validate_monto(self, value):
        if value <= 0:
            raise serializers.ValidationError("El monto debe ser mayor a cero.")
        return value

    def validate(self, attrs):
        factura = attrs.get("factura") or (self.instance.factura if self.instance else None)
        monto = attrs.get("monto", self.instance.monto if self.instance else None)
        if self.instance and self.instance.anulado:
            raise serializers.ValidationError("No se puede modificar un pago anulado.")
        if factura and factura.anulada:
            raise serializers.ValidationError(
                {"factura": "No se pueden registrar pagos sobre una factura anulada."}
            )
        if factura and monto is not None:
            otros = factura.pagos.filter(anulado=False).exclude(pk=self.instance.pk if self.instance else None)
            pagado = otros.aggregate(t=Sum("monto"))["t"] or Decimal("0")
            saldo = factura.total - pagado
            if monto > saldo:
                raise serializers.ValidationError(
                    {"monto": f"El pago supera el saldo de la factura (saldo pendiente: ${saldo})."}
                )
        return attrs


class ServicioSerializer(serializers.ModelSerializer):
    class Meta:
        model = Servicio
        fields = ["id_servicio", "nombre_servicio", "duracion", "precio", "activo"]
        read_only_fields = ["id_servicio"]
        extra_kwargs = {
            "duracion": {"min_value": 1},
            "precio": {"min_value": 0},
        }

    def validate_nombre_servicio(self, value):
        repetidos = Servicio.objects.filter(nombre_servicio__iexact=value.strip())
        if self.instance is not None:
            repetidos = repetidos.exclude(pk=self.instance.pk)
        if repetidos.exists():
            raise serializers.ValidationError("Ya existe un servicio con ese nombre.")
        return value


class EmpleadoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Empleado
        fields = ["id_empleado", "nombre", "apellido", "rol", "activo"]
        read_only_fields = ["id_empleado"]
