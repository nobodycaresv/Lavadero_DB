from decimal import Decimal
from email.mime.image import MIMEImage
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db.models import Sum
from django.utils import timezone
from django.utils.html import escape
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from clientes.models import Cliente, Convenio, Empresa
from finanzas.models import Factura
from operaciones.models import OrdenTrabajo

from .serializers_empresas_facturas import (
    ConvenioSerializer,
    EmpresaSerializer,
    FacturaSerializer,
)


class EmpresaViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Empresa.objects.all().order_by("-id_empresa")
    serializer_class = EmpresaSerializer


class ConvenioViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Convenio.objects.select_related("empresa").all().order_by("-id_convenio")
    serializer_class = ConvenioSerializer


class FacturaViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = (
        Factura.objects.select_related("cliente", "convenio__empresa", "orden")
        .all()
        .order_by("-id_factura")
    )
    serializer_class = FacturaSerializer

    @action(detail=True, methods=["post"], url_path="anular")
    def anular(self, request, pk=None):
        factura = self.get_object()
        if factura.anulada:
            return Response(
                {"detail": "Esta factura ya se encuentra anulada."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        motivo = (request.data.get("motivo_anulacion") or "").strip()
        if len(motivo) < 5:
            return Response(
                {"detail": "Ingresá un motivo de anulación de al menos 5 caracteres para el respaldo lógico."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pagos_vigentes = factura.pagos.filter(anulado=False)
        if pagos_vigentes.exists():
            return Response(
                {"detail": "No se puede anular una factura que tiene pagos vigentes registrados."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        factura.anulada = True
        factura.motivo_anulacion = motivo[:255]
        factura.fecha_anulacion = timezone.now()
        factura.save(update_fields=["anulada", "motivo_anulacion", "fecha_anulacion"])
        return Response(self.get_serializer(factura).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="enviar-email")
    def enviar_email(self, request, pk=None):
        factura = self.get_object()
        if factura.anulada:
            return Response(
                {"detail": "No se puede enviar por correo una factura anulada."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        destino = (
            factura.convenio.empresa.email
            if factura.convenio and factura.convenio.empresa
            else factura.cliente.email
        )
        if not destino:
            return Response(
                {"detail": "Ni la empresa del convenio ni el cliente tienen un email registrado."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not settings.EMAIL_HOST_USER or not settings.EMAIL_HOST_PASSWORD:
            return Response(
                {
                    "detail": "Falta configurar EMAIL_HOST_USER y EMAIL_HOST_PASSWORD en el archivo .env para enviar correos reales."
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        asunto = f"Factura {factura.numero_factura} - Rosario Estética Vehicular"
        cuerpo = (
            f"Estimado/a {factura.cliente.nombre} {factura.cliente.apellido},\n\n"
            f"Adjuntamos el detalle de su comprobante:\n"
            f"- Número de factura: {factura.numero_factura}\n"
            f"- Fecha de emisión: {factura.fecha_emision}\n"
            f"- Orden de trabajo: #{factura.orden_id}\n"
            f"- Modalidad: {factura.convenio.empresa.razon_social + ' (' + factura.convenio.tipo_facturacion + ')' if factura.convenio else 'Particular'}\n"
            f"- Total: ${factura.total}\n\n"
            f"Muchas gracias por confiar en Rosario Estética Vehicular."
        )
        remitente = settings.DEFAULT_FROM_EMAIL

        logo_path = settings.BASE_DIR / "core" / "static" / "core" / "img" / "logo.jpg"
        modalidad = (
            f"{factura.convenio.empresa.razon_social} ({factura.convenio.tipo_facturacion})"
            if factura.convenio else "Particular"
        )
        if logo_path.exists():
            logo_html = '<img src="cid:logo" width="220" alt="Rosario Estética Vehicular" style="display:block;margin:0 auto;">'
        else:
            logo_html = '<h1 style="margin:0;color:#ffffff;font-family:Arial,sans-serif;">ROSARIO</h1>'

        def fila(etiqueta, valor):
            return (
                f'<tr><td align="center" style="padding:10px 0;border-bottom:1px solid #2a2a2a;">'
                f'<div style="font-size:11px;letter-spacing:2px;color:#c0201b;text-transform:uppercase;">{etiqueta}</div>'
                f'<div style="font-size:16px;color:#ffffff;margin-top:4px;">{escape(str(valor))}</div>'
                f'</td></tr>'
            )

        html = f"""
        <table width="100%" cellpadding="0" cellspacing="0" style="background-color:#000000;">
          <tr><td align="center" style="padding:30px 10px;">
            <table width="480" cellpadding="0" cellspacing="0" style="background-color:#000000;border:1px solid #2a2a2a;font-family:Arial,sans-serif;">
              <tr><td align="center" style="padding:30px 20px 10px;">{logo_html}</td></tr>
              <tr><td align="center" style="padding:10px 20px;color:#ffffff;font-size:15px;">
                Estimado/a {escape(factura.cliente.nombre)} {escape(factura.cliente.apellido)},<br>
                adjuntamos el detalle de su comprobante.
              </td></tr>
              <tr><td style="padding:10px 30px;"><table width="100%" cellpadding="0" cellspacing="0">
                {fila("N° de factura", factura.numero_factura)}
                {fila("Fecha de emisión", factura.fecha_emision)}
                {fila("Orden de trabajo", f"#{factura.orden_id}")}
                {fila("Modalidad", modalidad)}
                {fila("Total", f"${factura.total}")}
              </table></td></tr>
              <tr><td align="center" style="padding:20px;color:#888888;font-size:13px;">
                Muchas gracias por confiar en Rosario Estética Vehicular.
              </td></tr>
            </table>
          </td></tr>
        </table>
        """

        try:
            mensaje = EmailMultiAlternatives(asunto, cuerpo, remitente, [destino])
            mensaje.attach_alternative(html, "text/html")
            mensaje.mixed_subtype = "related"
            if logo_path.exists():
                with open(logo_path, "rb") as archivo:
                    imagen = MIMEImage(archivo.read())
                imagen.add_header("Content-ID", "<logo>")
                imagen.add_header("Content-Disposition", "inline", filename="logo.jpg")
                mensaje.attach(imagen)
            mensaje.send(fail_silently=False)
        except Exception as exc:
            return Response(
                {"detail": f"No se pudo enviar el correo: {exc}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        factura.enviada_por_email = True
        factura.save(update_fields=["enviada_por_email"])
        return Response(self.get_serializer(factura).data, status=status.HTTP_200_OK)


class ClienteOpcionesViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = Cliente.objects.filter(activo=True).order_by("apellido", "nombre")

    def list(self, request, *args, **kwargs):
        data = [
            {
                "id_cliente": c.id_cliente,
                "nombre_completo": f"{c.nombre} {c.apellido}",
                "email": c.email or "",
            }
            for c in self.get_queryset()
        ]
        return Response(data)


class OrdenOpcionesViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = (
        OrdenTrabajo.objects.select_related(
            "ficha_tecnica__turno__cliente",
            "ficha_tecnica__turno__vehiculo",
            "ficha_tecnica__turno__servicio",
            "estado",
        )
        .filter(anulada=False)
        .order_by("-id_orden")
    )

    def list(self, request, *args, **kwargs):
        data = []
        for o in self.get_queryset():
            turno = o.ficha_tecnica.turno
            total_detalles = o.detalles_servicio.aggregate(suma=Sum("precio"))["suma"]
            total_sugerido = total_detalles if total_detalles is not None else turno.servicio.precio
            data.append(
                {
                    "id_orden": o.id_orden,
                    "cliente_id": turno.cliente_id,
                    "cliente_nombre": f"{turno.cliente.nombre} {turno.cliente.apellido}",
                    "patente": turno.vehiculo.patente,
                    "servicio": turno.servicio.nombre_servicio,
                    "estado": str(o.estado),
                    "total_sugerido": float(total_sugerido or Decimal("0.00")),
                    "ya_facturada": o.facturas.filter(anulada=False).exists(),
                }
            )
        return Response(data)
