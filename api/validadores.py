from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers


def validar_fecha_hora_actual(value, valor_previo=None, margen_minutos=10):
    """Fecha y hora de un hecho que ya ocurrió (pago, compra): de hoy, hasta ahora."""
    if valor_previo is not None and value == valor_previo:
        return value  # al editar, si no se tocó la fecha, se respeta
    if timezone.is_naive(value):
        value = timezone.make_aware(value)
    ahora = timezone.now()
    inicio_hoy = timezone.localtime(ahora).replace(hour=0, minute=0, second=0, microsecond=0)
    if value < inicio_hoy:
        raise serializers.ValidationError("La fecha no puede ser anterior a hoy.")
    if value > ahora + timedelta(minutes=margen_minutos):
        raise serializers.ValidationError("La fecha y hora no pueden ser futuras.")
    return value
