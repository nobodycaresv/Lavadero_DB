import re
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import Throttled
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from operaciones.models import Turno

from .throttles import ConsultaEstadoRate, PatentesDistintasThrottle

RE_PATENTE_CONSULTA = re.compile(r"^[A-Z0-9]{4,10}$")


def _formatear_vehiculo(turno: Turno) -> tuple[str, str]:
    if turno.vehiculo:
        patente = (turno.vehiculo.patente or "").strip().upper()
        marca = " ".join((turno.vehiculo.marca or "").strip().split())
        modelo = " ".join((turno.vehiculo.modelo or "").strip().split())
    else:
        patente = (turno.solicitante_patente or "").strip().upper()
        marca = " ".join((turno.solicitante_marca or "").strip().split())
        modelo = " ".join((turno.solicitante_modelo or "").strip().split())

    base = marca if modelo.lower() in ("", "sin especificar", "none") else f"{marca} {modelo}".strip()
    return patente, (base or "Vehículo")


def _datos_turno(turno: Turno) -> dict:
    """Etapa actual de un turno, sin exponer datos personales."""
    patente_fmt, vehiculo_desc = _formatear_vehiculo(turno)
    estado_turno = (turno.estado.nombre or "").strip()
    estado_turno_lower = estado_turno.lower()

    ficha = getattr(turno, "ficha_tecnica", None)
    orden = getattr(ficha, "orden_trabajo", None) if ficha else None
    if orden is not None and orden.anulada:
        orden = None  # una orden anulada no cuenta para el seguimiento

    # Determinar etapa actual (1 a 4) y detalle visible sin exponer datos personales
    paso_actual = 1
    etapa_titulo = "Turno registrado"
    etapa_descripcion = "Tu solicitud fue cargada y está pendiente de validación."
    estado_badge = estado_turno or "Pendiente"
    hora_fin_str = None

    if estado_turno_lower == "cancelado" and not ficha:
        paso_actual = 1
        etapa_titulo = "Turno cancelado"
        etapa_descripcion = "El turno asociado a esta patente figura cancelado."
        estado_badge = "Cancelado"
    elif orden:
        detalles = list(orden.detalles_servicio.all())
        todos_finalizados = bool(detalles) and all(d.hora_fin is not None for d in detalles)
        estado_orden_lower = (orden.estado.nombre or "").strip().lower()
        if todos_finalizados or any(k in estado_orden_lower for k in ("finaliz", "terminad", "listo", "complet")):
            paso_actual = 4
            etapa_titulo = "Listo para retirar"
            etapa_descripcion = "El servicio de la orden de trabajo ya está completado."
            estado_badge = orden.estado.nombre or "Listo"
            horas_fin = [d.hora_fin for d in detalles if d.hora_fin is not None]
            if horas_fin:
                hora_fin_str = max(horas_fin).strftime("%H:%M")
        else:
            paso_actual = 3
            etapa_titulo = "En proceso / Detailing"
            etapa_descripcion = f"Orden de trabajo #{orden.id_orden} en curso ({orden.estado.nombre})."
            estado_badge = orden.estado.nombre or "En proceso"
    elif ficha:
        paso_actual = 2
        if ficha.confirmada:
            etapa_titulo = "Recepción confirmada"
            etapa_descripcion = "La ficha técnica de ingreso está confirmada y lista para iniciar la orden."
            estado_badge = "Ficha confirmada"
        else:
            etapa_titulo = "Recepción / Ficha técnica"
            etapa_descripcion = "El vehículo fue recepcionado y su ficha técnica está en revisión."
            estado_badge = "Ficha pendiente"
    elif "confirm" in estado_turno_lower:
        paso_actual = 1
        etapa_titulo = "Turno confirmado"
        etapa_descripcion = "Tu turno está confirmado para la fecha y bloque horario asignados."
        estado_badge = estado_turno

    pasos = [
        {
            "paso": 1,
            "titulo": "Turno",
            "subtitulo": "Confirmado" if "confirm" in estado_turno_lower else ("Cancelado" if estado_turno_lower == "cancelado" else "Pendiente"),
            "completado": paso_actual >= 1 and estado_turno_lower != "cancelado",
            "activo": paso_actual == 1,
        },
        {
            "paso": 2,
            "titulo": "Ficha técnica",
            "subtitulo": "Confirmada" if (ficha and ficha.confirmada) else ("En carga" if ficha else "Pendiente"),
            "completado": paso_actual > 2 or (paso_actual == 2 and bool(ficha and ficha.confirmada)),
            "activo": paso_actual == 2,
        },
        {
            "paso": 3,
            "titulo": "Orden de trabajo",
            "subtitulo": estado_badge if paso_actual == 3 else ("En curso" if paso_actual > 3 else "En espera"),
            "completado": paso_actual > 3,
            "activo": paso_actual == 3,
        },
        {
            "paso": 4,
            "titulo": "Listo",
            "subtitulo": f"Fin {hora_fin_str}" if hora_fin_str else ("Completado" if paso_actual == 4 else "Pendiente"),
            "completado": paso_actual == 4,
            "activo": paso_actual == 4,
        },
    ]

    return {
        "encontrado": True,
        "patente": patente_fmt,
        "vehiculo": vehiculo_desc,
        "servicio": turno.servicio.nombre_servicio if turno.servicio else "",
        "fecha": turno.fecha.isoformat(),
        "hora": turno.hora.strftime("%H:%M") if turno.hora else "",
        "paso_actual": paso_actual,
        "etapa_titulo": etapa_titulo,
        "etapa_descripcion": etapa_descripcion,
        "estado_badge": estado_badge,
        "tiene_ficha": bool(ficha),
        "ficha_confirmada": bool(ficha and ficha.confirmada),
        "tiene_orden": bool(orden),
        "orden_id": orden.id_orden if orden else None,
        "cancelado": estado_turno_lower == "cancelado",
        "pasos": pasos,
    }


def _prioridad(datos: dict) -> tuple:
    """Orden para elegir cuál turno mostrar primero cuando el vehículo tiene varios."""
    if datos["cancelado"]:
        grupo = 3
    elif datos["paso_actual"] >= 4:
        grupo = 2
    elif datos["tiene_ficha"]:
        grupo = 0  # ya está en el taller
    else:
        grupo = 1  # turno próximo
    return (grupo, datos["fecha"], datos["hora"])


class EstadoVehiculoAPIView(APIView):
    """
    Consulta pública de solo lectura del estado de un vehículo según su patente.
    Si el vehículo tiene varios turnos recientes (por ejemplo, dos el mismo día),
    devuelve el más relevante arriba y el resto en "turnos".
    """

    permission_classes = [AllowAny]
    throttle_classes = [ConsultaEstadoRate, PatentesDistintasThrottle]
    MAX_TURNOS = 5

    def throttled(self, request, wait):
        raise Throttled(
            wait,
            detail="Hiciste demasiadas consultas. Esperá un momento y volvé a intentar.",
        )

    def get(self, request):
        patente_raw = (request.query_params.get("patente") or "").strip().upper()
        patente_limpia = "".join(ch for ch in patente_raw if ch.isalnum())

        if not patente_limpia or not RE_PATENTE_CONSULTA.match(patente_limpia):
            return Response(
                {"detail": "Ingresá una patente válida (entre 4 y 10 caracteres alfanuméricos)."},
                status=400,
            )

        base = (
            Turno.objects.select_related(
                "vehiculo",
                "servicio",
                "estado",
                "ficha_tecnica",
                "ficha_tecnica__orden_trabajo",
                "ficha_tecnica__orden_trabajo__estado",
            )
            .prefetch_related("ficha_tecnica__orden_trabajo__detalles_servicio")
            .filter(
                Q(vehiculo__patente__iexact=patente_limpia)
                | Q(solicitante_patente__iexact=patente_limpia)
            )
        )

        # Turnos de ayer en adelante (para ver también el que se retira hoy).
        desde = timezone.localdate() - timedelta(days=1)
        turnos = list(base.filter(fecha__gte=desde).order_by("fecha", "hora", "id_turno")[: self.MAX_TURNOS])
        if not turnos:
            ultimo = base.order_by("-fecha", "-hora", "-id_turno").first()
            turnos = [ultimo] if ultimo else []

        if not turnos:
            return Response(
                {
                    "encontrado": False,
                    "patente": patente_limpia,
                    "detail": f"No se encontró ningún turno o registro para la patente {patente_limpia}.",
                },
                status=404,
            )

        lista = [_datos_turno(t) for t in turnos]
        principal = min(lista, key=_prioridad)
        respuesta = dict(principal)
        respuesta["turnos"] = [
            {**d, "principal": d is principal} for d in lista
        ]
        respuesta["cantidad_turnos"] = len(lista)
        return Response(respuesta, status=200)
