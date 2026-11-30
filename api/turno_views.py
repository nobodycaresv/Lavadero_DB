from datetime import datetime

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.utils import timezone
from django.utils.html import escape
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


def _render_tarjeta_validacion_email(
    *,
    titulo_pagina: str,
    encabezado: str,
    mensaje_principal: str,
    detalle_secundario: str = "",
    filas_resumen: list[tuple[str, str]] | None = None,
    es_error: bool = False,
) -> str:
    """Genera una pantalla HTML oscura centrada coherente con el correo de validación."""
    color_acento = "#ef4444" if es_error else "#22c55e"
    color_badge_bg = "rgba(239, 68, 68, 0.14)" if es_error else "rgba(34, 197, 94, 0.14)"
    color_badge_borde = "rgba(239, 68, 68, 0.35)" if es_error else "rgba(34, 197, 94, 0.35)"
    etiqueta_estado = "VALIDACIÓN NO COMPLETADA" if es_error else "CORREO VALIDADO"

    filas_html = ""
    if filas_resumen:
        items = []
        for idx, (etiqueta, valor) in enumerate(filas_resumen):
            borde = "" if idx == len(filas_resumen) - 1 else "border-bottom:1px solid rgba(255,255,255,0.06);"
            items.append(
                f"""
                <tr>
                  <td style="padding:10px 14px;{borde}font-size:12px;color:#9ca3af;letter-spacing:0.6px;">{escape(etiqueta)}</td>
                  <td style="padding:10px 14px;{borde}font-size:13px;font-weight:600;color:#ffffff;text-align:right;">{escape(valor)}</td>
                </tr>
                """
            )
        filas_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#1b1b22;border:1px solid rgba(255,255,255,0.1);border-radius:8px;margin:18px 0;">
          {"".join(items)}
        </table>
        """

    secundario_html = ""
    if detalle_secundario:
        secundario_html = f"""
        <p style="margin:12px 0 0 0;font-size:13px;line-height:1.5;color:#9ca3af;">
          {detalle_secundario}
        </p>
        """

    return f"""\
<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{escape(titulo_pagina)}</title>
</head>
<body style="margin:0;padding:24px;min-height:100vh;box-sizing:border-box;background-color:#0b0b0e;font-family:'Segoe UI',Arial,sans-serif;color:#f3f4f6;display:flex;align-items:center;justify-content:center;">
  <div style="width:100%;max-width:480px;background-color:#141418;border:1px solid rgba(255,255,255,0.14);border-radius:12px;overflow:hidden;">
    <div style="padding:22px 24px 14px 24px;text-align:center;border-bottom:1px solid rgba(255,255,255,0.08);">
      <div style="font-size:18px;font-weight:800;letter-spacing:1px;color:#ffffff;">ROSARIO</div>
      <div style="font-size:11px;font-weight:700;letter-spacing:2px;color:#ef4444;margin-top:2px;">ESTÉTICA VEHICULAR</div>
    </div>

    <div style="padding:22px 24px;">
      <div style="text-align:center;margin-bottom:14px;">
        <span style="display:inline-block;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:700;letter-spacing:1px;color:{color_acento};background-color:{color_badge_bg};border:1px solid {color_badge_borde};">
          {escape(etiqueta_estado)}
        </span>
      </div>

      <h2 style="margin:0 0 10px 0;font-size:20px;font-weight:700;text-align:center;color:#ffffff;">
        {escape(encabezado)}
      </h2>

      <p style="margin:0;font-size:14px;line-height:1.55;color:#d1d5db;text-align:center;">
        {escape(mensaje_principal)}
      </p>

      {filas_html}
      {secundario_html}
    </div>

    <div style="padding:14px 24px;background-color:#101014;border-top:1px solid rgba(255,255,255,0.08);font-size:12px;color:#9ca3af;text-align:center;">
      Rosario Estética Vehicular
    </div>
  </div>
</body>
</html>
"""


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
            html_error = _render_tarjeta_validacion_email(
                titulo_pagina="Validación expirada o inválida",
                encabezado="No se pudo validar el correo",
                mensaje_principal=texto_error,
                detalle_secundario="Si necesitás reservar un horario, volvé a la página principal y solicitá un nuevo turno.",
                es_error=True,
            )
            return HttpResponse(html_error, status=status.HTTP_400_BAD_REQUEST)

        servicio_nombre = turno.servicio.nombre_servicio if turno.servicio else "Servicio"
        html_ok = _render_tarjeta_validacion_email(
            titulo_pagina="Correo validado",
            encabezado="¡Correo validado correctamente!",
            mensaje_principal="Tu dirección de correo quedó verificada para esta solicitud de turno.",
            detalle_secundario=(
                "Volvé a la página o enviá el mensaje por WhatsApp con "
                "<strong style='color:#ffffff;'>CONFIRMAR</strong> para finalizar."
            ),
            filas_resumen=[
                ("TURNO", f"#{turno.id_turno}"),
                ("FECHA", turno.fecha.strftime("%d/%m/%Y")),
                ("HORARIO", f"{turno.hora.strftime('%H:%M')} hs"),
                ("SERVICIO", servicio_nombre),
            ],
            es_error=False,
        )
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