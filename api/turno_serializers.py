from rest_framework import serializers

from operaciones.models import Turno


class TurnoSerializer(serializers.ModelSerializer):
    cliente_nombre = serializers.SerializerMethodField()
    cliente_apellido = serializers.SerializerMethodField()
    cliente_telefono = serializers.SerializerMethodField()
    cliente_email = serializers.SerializerMethodField()
    vehiculo_patente = serializers.SerializerMethodField()
    vehiculo_descripcion = serializers.SerializerMethodField()
    servicio_nombre = serializers.CharField(source="servicio.nombre_servicio", read_only=True)
    estado_nombre = serializers.CharField(source="estado.nombre", read_only=True)

    class Meta:
        model = Turno
        fields = [
            "id_turno",
            "cliente",
            "cliente_nombre",
            "cliente_apellido",
            "cliente_telefono",
            "cliente_email",
            "vehiculo",
            "vehiculo_patente",
            "vehiculo_descripcion",
            "servicio",
            "servicio_nombre",
            "estado",
            "estado_nombre",
            "fecha",
            "hora",
            "email_validado",
        ]
        read_only_fields = ["id_turno"]

    def get_cliente_nombre(self, obj: Turno) -> str:
        return obj.cliente.nombre if obj.cliente else obj.solicitante_nombre

    def get_cliente_apellido(self, obj: Turno) -> str:
        return obj.cliente.apellido if obj.cliente else obj.solicitante_apellido

    def get_cliente_telefono(self, obj: Turno) -> str:
        return obj.cliente.telefono if obj.cliente else obj.solicitante_telefono

    def get_cliente_email(self, obj: Turno) -> str:
        return obj.cliente.email if obj.cliente else obj.solicitante_email

    def get_vehiculo_patente(self, obj: Turno) -> str:
        return obj.vehiculo.patente if obj.vehiculo else obj.solicitante_patente

    def get_vehiculo_descripcion(self, obj: Turno) -> str:
        if obj.vehiculo:
            marca = " ".join((obj.vehiculo.marca or "").strip().split())
            modelo = " ".join((obj.vehiculo.modelo or "").strip().split())
            patente = obj.vehiculo.patente
        else:
            marca = " ".join((obj.solicitante_marca or "").strip().split())
            modelo = " ".join((obj.solicitante_modelo or "").strip().split())
            patente = obj.solicitante_patente

        base = marca if modelo.lower() in ("", "sin especificar", "none") else f"{marca} {modelo}".strip()
        if base and patente:
            return f"{base} ({patente})".strip()
        return (base or patente).strip()


class CrearTurnoSerializer(serializers.Serializer):
    nombre = serializers.CharField(max_length=40)
    apellido = serializers.CharField(max_length=40)
    telefono = serializers.CharField(max_length=20)
    email = serializers.EmailField(max_length=100)
    patente = serializers.CharField(max_length=12)
    marca = serializers.CharField(max_length=40)
    modelo = serializers.CharField(max_length=40)
    servicio_id = serializers.IntegerField(min_value=1)
    fecha = serializers.DateField()
    hora = serializers.TimeField()


class ConfirmarValidacionTurnoSerializer(serializers.Serializer):
    aceptado = serializers.BooleanField(default=True)


class CambiarEstadoTurnoSerializer(serializers.Serializer):
    estado = serializers.CharField(max_length=40)