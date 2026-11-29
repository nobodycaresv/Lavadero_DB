from datetime import datetime

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from catalogos.models import Estado
from operaciones.models import Turno
from operaciones.services import (
    DURACION_BLOQUE_HORAS,
    HORARIOS_DISPONIBLES,
    cambiar_estado_turno,
    confirmar_turno_desde_validacion,
    construir_mensaje_whatsapp,
    crear_turno,
    es_bloque_pasado,
    sumar_un_mes_calendario,
    validar_token_email_turno,
)

from .turno_serializers import (
    CambiarEstadoTurnoSerializer,
    ConfirmarValidacionTurnoSerializer,
    CrearTurnoSerializer,
    TurnoSerializer,
)


class TurnoViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    queryset = (
        Turno.objects.select_related("cliente", "vehiculo", "servicio", "estado")
        .all()
        .order_by("-fecha", "hora", "-id_turno")
    )
    serializer_class = TurnoSerializer

    def get_permissions(self):
        # IMPORTANTE: 'create', 'disponibilidad', 'validar_email', 'estado_validacion'
        # y 'confirmar_validacion' son accesibles desde el flujo público de reserva.
        # Listar, consultar detalle y cambiar/cancelar estado quedan restringidos al personal.
        if self.action in (
            "create",
            "disponibilidad",
            "validar_email",
            "estado_validacion",
            "confirmar_validacion",
        ):
            return [AllowAny()]
        return super().get_permissions()

    def create(self, request, *args, **kwargs):
        serializer = CrearTurnoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            resultado = crear_turno(**serializer.validated_data)
        except DjangoValidationError as exc:
            detalle = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            return Response({"detalle": detalle}, status=status.HTTP_400_BAD_REQUEST)

        turno = resultado["turno"]
        # IMPORTANTE: El turno nace en 'pendiente' y Cliente/Vehiculo aún no se crean en BD.
        return Response(
            {
                "turno": TurnoSerializer(turno).data,
                "validacion_whatsapp": resultado["validacion_whatsapp"],
                "mensaje": "Turno registrado en estado 'pendiente'. Validá el correo de Gmail y enviá la confirmación por WhatsApp.",
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"], url_path="validar-email")
    def validar_email(self, request, pk=None):
        """Valida el token enviado a Gmail dentro de la ventana de 5 minutos."""
        token = request.query_params.get("token", "")
        try:
            turno = validar_token_email_turno(turno_id=int(pk), token=token)
        except DjangoValidationError as exc:
            detalle = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            texto_error = detalle if isinstance(detalle, str) else " ".join(
                str(v) for v in (detalle.values() if isinstance(detalle, dict) else detalle)
            )
            html_error = f"""
            <!DOCTYPE html>
            <html lang="es">
            <head><meta charset="UTF-8"><title>Validación expirada o inválida</title></head>
            <body style="font-family: Arial, sans-serif; background:#0d0d0d; color:#fff; padding:2rem;">
                <h2 style="color:#BD201B;">No se pudo validar el correo</h2>
                <p>{texto_error}</p>
            </body>
            </html>
            """
            return HttpResponse(html_error, status=status.HTTP_400_BAD_REQUEST)

        html_ok = f"""
        <!DOCTYPE html>
        <html lang="es">
        <head><meta charset="UTF-8"><title>Correo validado</title></head>
        <body style="font-family: Arial, sans-serif; background:#0d0d0d; color:#fff; padding:2rem;">
            <h2 style="color:#BD201B;">¡Correo validado correctamente!</h2>
            <p>Tu solicitud de turno #{turno.id_turno} para el <strong>{turno.fecha.strftime('%d/%m/%Y')}</strong> a las <strong>{turno.hora.strftime('%H:%M')}</strong> quedó validada por correo.</p>
            <p>Volvé a la página o enviá el mensaje por WhatsApp con <strong>CONFIRMAR</strong> para finalizar.</p>
        </body>
        </html>
        """
        return HttpResponse(html_ok, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"], url_path="estado-validacion")
    def estado_validacion(self, request, pk=None):
        """Consulta si el correo del turno ya fue validado por el usuario."""
        turno = self.get_object()
        estado_nombre = turno.estado.nombre.lower() if turno.estado and turno.estado.nombre else ""
        return Response(
            {
                "id_turno": turno.id_turno,
                "email_validado": bool(getattr(turno, "email_validado", False)),
                "estado": estado_nombre,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="confirmar-validacion")
    def confirmar_validacion(self, request, pk=None):
        """Confirma o cancela el turno tras la validación; al confirmar persiste Cliente y Vehiculo."""
        serializer = ConfirmarValidacionTurnoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            turno = confirmar_turno_desde_validacion(
                turno_id=int(pk),
                aceptado_por_usuario=serializer.validated_data["aceptado"],
            )
        except DjangoValidationError as exc:
            detalle = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            return Response({"detalle": detalle}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "turno": TurnoSerializer(turno).data,
                "validacion_whatsapp": construir_mensaje_whatsapp(turno),
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["patch"], url_path="estado")
    def actualizar_estado(self, request, pk=None):
        """Cambia estado del turno; si pasa a 'confirmado', crea/actualiza Cliente y Vehiculo."""
        serializer = CambiarEstadoTurnoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            turno = cambiar_estado_turno(
                turno_id=int(pk),
                nuevo_estado_nombre=serializer.validated_data["estado"],
            )
        except DjangoValidationError as exc:
            detalle = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            return Response({"detalle": detalle}, status=status.HTTP_400_BAD_REQUEST)

        return Response(TurnoSerializer(turno).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["patch"], url_path="cancelar")
    def cancelar(self, request, pk=None):
        """Cancela el turno sin borrado físico; no registra Cliente ni Vehiculo si aún no existían."""
        try:
            turno = cambiar_estado_turno(turno_id=int(pk), nuevo_estado_nombre="cancelado")
        except DjangoValidationError as exc:
            detalle = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            return Response({"detalle": detalle}, status=status.HTTP_400_BAD_REQUEST)

        return Response(TurnoSerializer(turno).data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"], url_path="disponibilidad")
    def disponibilidad(self, request):
        """Devuelve bloques de 2 horas (09:00 a 19:00) y disponibilidad para una fecha."""
        fecha_str = request.query_params.get("fecha")
        hoy = timezone.localdate()
        fecha_maxima = sumar_un_mes_calendario(hoy)

        if not fecha_str:
            return Response(
                {
                    "hoy": hoy.isoformat(),
                    "fecha_maxima": fecha_maxima.isoformat(),
                    "bloques": [],
                },
                status=status.HTTP_200_OK,
            )

        try:
            fecha_consultada = datetime.strptime(fecha_str, "%Y-%m-%d").date()
        except ValueError:
            return Response(
                {"detalle": "Formato de fecha inválido. Usá YYYY-MM-DD."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        estado_cancelado = Estado.objects.filter(tipo="turno", nombre__iexact="cancelado").first()
        ocupados_qs = Turno.objects.filter(fecha=fecha_consultada)
        if estado_cancelado:
            ocupados_qs = ocupados_qs.exclude(estado=estado_cancelado)
        horas_ocupadas = {t.hora.strftime("%H:%M") for t in ocupados_qs}

        fuera_de_rango = fecha_consultada < hoy or fecha_consultada > fecha_maxima
        bloques = []
        for hora_inicio in HORARIOS_DISPONIBLES:
            hora_fin = hora_inicio.replace(hour=(hora_inicio.hour + DURACION_BLOQUE_HORAS) % 24)
            inicio_str = hora_inicio.strftime("%H:%M")
            fin_str = hora_fin.strftime("%H:%M")
            ocupado = inicio_str in horas_ocupadas
            bloque_pasado = es_bloque_pasado(fecha_consultada, hora_inicio)
            bloques.append(
                {
                    "inicio": inicio_str,
                    "fin": fin_str,
                    "etiqueta": f"{inicio_str} - {fin_str}",
                    "ocupado": ocupado,
                    "pasado": bloque_pasado,
                    "disponible": (not ocupado) and (not fuera_de_rango) and (not bloque_pasado),
                }
            )

        return Response(
            {
                "fecha": fecha_consultada.isoformat(),
                "hoy": hoy.isoformat(),
                "fecha_maxima": fecha_maxima.isoformat(),
                "fuera_de_rango": fuera_de_rango,
                "bloques": bloques,
            },
            status=status.HTTP_200_OK,
        )