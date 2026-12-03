from django.db.models.deletion import ProtectedError
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from catalogos.models import Estado
from operaciones.models import DetalleServicio, FichaTecnica, OrdenTrabajo, Turno

from .operaciones_serializers import (
    DetalleServicioSerializer,
    FichaTecnicaSerializer,
    OrdenTrabajoSerializer,
)


class FichaTecnicaViewSet(viewsets.ModelViewSet):
    queryset = FichaTecnica.objects.select_related(
        "turno", "turno__vehiculo", "empleado"
    ).order_by("-id_ficha")
    serializer_class = FichaTecnicaSerializer

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": "No se puede eliminar la ficha porque ya tiene una orden de trabajo asociada."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=False, methods=["get"])
    def turnos(self, request):
        """Lista los turnos para el selector de fichas sin depender todavía del endpoint de Turnos."""
        # los turnos cancelados no se ofrecen: no se puede abrir una ficha sobre un turno cancelado
        turnos = (
            Turno.objects.select_related("cliente", "vehiculo", "servicio", "estado")
            .exclude(estado__nombre__iexact="cancelado")
            .order_by("-fecha", "-hora")
        )
        data = [
            {
                "id_turno": t.id_turno,
                "label": f"{t} - {t.cliente} ({t.fecha} {str(t.hora)[:5]})",
                "tiene_ficha": hasattr(t, "ficha_tecnica"),
            }
            for t in turnos
        ]
        return Response(data)


class OrdenTrabajoViewSet(viewsets.ModelViewSet):
    queryset = (
        OrdenTrabajo.objects.select_related(
            "ficha_tecnica",
            "ficha_tecnica__turno",
            "ficha_tecnica__turno__vehiculo",
            "estado",
        )
        .prefetch_related("detalles_servicio")
        .order_by("-id_orden")
    )
    serializer_class = OrdenTrabajoSerializer

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"detail": "Las órdenes no se eliminan: usá la anulación con motivo."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    @action(detail=True, methods=["post"], url_path="anular")
    def anular(self, request, pk=None):
        orden = self.get_object()
        if orden.anulada:
            return Response({"detail": "Esta orden ya se encuentra anulada."}, status=status.HTTP_400_BAD_REQUEST)
        motivo = (request.data.get("motivo_anulacion") or "").strip()
        if len(motivo) < 5:
            return Response(
                {"detail": "Ingresá un motivo de anulación de al menos 5 caracteres."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        factura = orden.facturas.filter(anulada=False).first()
        if factura:
            return Response(
                {"detail": f"La orden tiene la factura {factura.numero_factura} vigente. Anulá primero la factura."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        orden.anulada = True
        orden.motivo_anulacion = motivo[:255]
        orden.fecha_anulacion = timezone.now()
        orden.save(update_fields=["anulada", "motivo_anulacion", "fecha_anulacion"])
        return Response(self.get_serializer(orden).data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"])
    def estados(self, request):
        """Lista los estados de tipo 'orden' para el selector de órdenes."""
        estados = Estado.objects.filter(tipo="orden").order_by("id_estado")
        return Response([{"id_estado": e.id_estado, "nombre": e.nombre} for e in estados])


class DetalleServicioViewSet(viewsets.ModelViewSet):
    serializer_class = DetalleServicioSerializer

    def get_queryset(self):
        qs = DetalleServicio.objects.select_related("orden", "servicio", "empleado").order_by("id_detalle")
        orden_id = self.request.query_params.get("orden")
        if orden_id:
            qs = qs.filter(orden_id=orden_id)
        return qs

    def destroy(self, request, *args, **kwargs):
        if self.get_object().orden.anulada:
            return Response(
                {"detail": "La orden está anulada: no se pueden quitar servicios."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": "No se puede quitar el detalle porque tiene consumos de insumos registrados."},
                status=status.HTTP_400_BAD_REQUEST,
            )