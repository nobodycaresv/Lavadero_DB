import re
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers

from .validadores import validar_fecha_hora_actual
from insumos.models import Compra, DetalleCompra, Insumo, MovimientoStock, Proveedor


class ProveedorSerializer(serializers.ModelSerializer):
    compras_count = serializers.IntegerField(source="compras.count", read_only=True)

    class Meta:
        model = Proveedor
        fields = ["id_proveedor", "nombre", "cuit", "telefono", "email", "activo", "compras_count"]
        read_only_fields = ["id_proveedor", "compras_count"]
        extra_kwargs = {
            "cuit": {"required": False, "allow_blank": True, "allow_null": True},
        }

    def validate_nombre(self, value):
        nombre = " ".join(value.strip().split())
        if not nombre:
            raise serializers.ValidationError("El nombre del proveedor es obligatorio.")
        if nombre.isdigit() or not re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", nombre):
            raise serializers.ValidationError("El nombre no puede ser solo números ni carecer de letras.")
        if not re.fullmatch(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9 .,&'/-]+", nombre):
            raise serializers.ValidationError("El nombre contiene caracteres no permitidos.")
        return nombre

    def validate_cuit(self, value):
        limpio = re.sub(r"\D", "", (value or "").strip())
        if not limpio:
            return None
        if len(limpio) != 11:
            raise serializers.ValidationError("El CUIT debe tener exactamente 11 números (ej. 20123456789).")
        cuit = f"{limpio[:2]}-{limpio[2:10]}-{limpio[10]}"
        otros = Proveedor.objects.exclude(pk=self.instance.pk) if self.instance is not None else Proveedor.objects.all()
        igual = otros.filter(cuit=cuit).first()
        if igual:
            pista = "" if igual.activo else " Está inactivo: activalo desde la lista."
            raise serializers.ValidationError("Ya existe un proveedor con ese CUIT." + pista)
        return cuit

    def validate_telefono(self, value):
        telefono = (value or "").strip()
        if not telefono:
            raise serializers.ValidationError("El teléfono es obligatorio.")
        if not re.fullmatch(r"[0-9+\-\s()]+", telefono):
            raise serializers.ValidationError("El teléfono solo puede contener números y símbolos válidos (+, -, espacios).")
        digitos = re.sub(r"\D", "", telefono)
        if len(digitos) < 7 or len(digitos) > 15:
            raise serializers.ValidationError("El teléfono debe tener entre 7 y 15 dígitos.")
        return telefono

    def validate_email(self, value):
        email = (value or "").strip().lower()
        if not email or email.startswith("@"):
            raise serializers.ValidationError("Ingresá un correo electrónico válido (no puede empezar con @).")
        if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", email):
            raise serializers.ValidationError("Ingresá un correo electrónico válido (ej. ventas@proveedor.com).")
        return email


class InsumoSerializer(serializers.ModelSerializer):
    stock_bajo = serializers.SerializerMethodField()

    class Meta:
        model = Insumo
        fields = [
            "id_insumo", "nombre", "unidad_medida", "stock_actual",
            "stock_minimo", "costo_unitario", "activo", "stock_bajo",
        ]
        read_only_fields = ["id_insumo"]
        extra_kwargs = {
            "stock_actual": {"min_value": 0},
            "stock_minimo": {"min_value": 0},
            "costo_unitario": {"min_value": 0},
        }

    def get_stock_bajo(self, insumo):
        return insumo.stock_actual <= insumo.stock_minimo

    def validate_nombre(self, value):
        value = re.sub(r"\s+", " ", value).strip()
        if not re.search(r"[^\W_]", value):
            raise serializers.ValidationError("El nombre debe tener letras o números.")
        otros = Insumo.objects.all()
        if self.instance is not None:
            otros = otros.exclude(pk=self.instance.pk)
        igual = next((i for i in otros if re.sub(r"\s+", " ", i.nombre).strip().casefold() == value.casefold()), None)
        if igual:
            pista = "" if igual.activo else " Está inactivo: activalo desde la lista."
            raise serializers.ValidationError("Ya existe un insumo con ese nombre." + pista)
        return value

    @transaction.atomic
    def create(self, validated_data):
        insumo = super().create(validated_data)
        if insumo.stock_actual > 0:
            MovimientoStock.objects.create(
                insumo=insumo, tipo_movimiento="entrada", cantidad=insumo.stock_actual,
                fecha=timezone.now(), motivo="Stock inicial",
            )
        return insumo

    def update(self, instance, validated_data):
        # El stock solo cambia con compras o consumos, nunca editándolo a mano.
        validated_data.pop("stock_actual", None)
        return super().update(instance, validated_data)


class MovimientoStockSerializer(serializers.ModelSerializer):
    insumo_nombre = serializers.CharField(source="insumo.nombre", read_only=True)
    unidad_medida = serializers.CharField(source="insumo.unidad_medida", read_only=True)

    class Meta:
        model = MovimientoStock
        fields = [
            "id_movimiento", "insumo", "insumo_nombre", "unidad_medida",
            "tipo_movimiento", "cantidad", "fecha", "motivo",
        ]


class ConsumoSerializer(serializers.Serializer):
    """Datos de entrada para registrar un consumo (salida de stock)."""

    cantidad = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    motivo = serializers.CharField(max_length=50, required=False, allow_blank=True, default="Consumo")

    def registrar(self, insumo):
        cantidad = self.validated_data["cantidad"]
        motivo = self.validated_data["motivo"] or "Consumo"
        with transaction.atomic():
            # bloquea la fila para que dos consumos a la vez no dejen stock negativo
            insumo = Insumo.objects.select_for_update().get(pk=insumo.pk)
            if not insumo.activo:
                raise serializers.ValidationError({"insumo": "El insumo está desactivado."})
            if cantidad > insumo.stock_actual:
                raise serializers.ValidationError(
                    {"cantidad": f"Stock insuficiente: hay {insumo.stock_actual} {insumo.unidad_medida}."}
                )
            Insumo.objects.filter(pk=insumo.pk).update(stock_actual=F("stock_actual") - cantidad)
            return MovimientoStock.objects.create(
                insumo=insumo, tipo_movimiento="salida", cantidad=cantidad,
                fecha=timezone.now(), motivo=motivo,
            )


class DetalleCompraSerializer(serializers.ModelSerializer):
    insumo_nombre = serializers.CharField(source="insumo.nombre", read_only=True)

    class Meta:
        model = DetalleCompra
        fields = ["id_detalle_compra", "insumo", "insumo_nombre", "cantidad", "precio_unitario"]
        read_only_fields = ["id_detalle_compra"]
        extra_kwargs = {
            "cantidad": {"min_value": Decimal("0.01")},
            "precio_unitario": {"min_value": Decimal("0.01")},
        }

    def validate_insumo(self, insumo):
        compra = getattr(self.root, "instance", None)
        ya_estaba = compra is not None and compra.detalles.filter(insumo=insumo).exists()
        if not insumo.activo and not ya_estaba:
            raise serializers.ValidationError("El insumo está desactivado.")
        return insumo


def ajustar_stock(cambios, motivo):
    """Aplica {id_insumo: diferencia} al stock y deja un movimiento por cada insumo.
    Si algún insumo quedaría con stock negativo, no cambia nada."""
    ids = sorted(cambios)
    insumos = {i.pk: i for i in Insumo.objects.select_for_update().filter(pk__in=ids)}
    for pk in ids:
        insumo = insumos[pk]
        if insumo.stock_actual + cambios[pk] < 0:
            raise serializers.ValidationError({
                "detalle": f"No se puede modificar la compra: parte de {insumo.nombre} ya se consumió "
                           f"(stock actual: {insumo.stock_actual} {insumo.unidad_medida})."
            })
    ahora = timezone.now()
    for pk in ids:
        diferencia = cambios[pk]
        if diferencia == 0:
            continue
        Insumo.objects.filter(pk=pk).update(stock_actual=F("stock_actual") + diferencia)
        MovimientoStock.objects.create(
            insumo=insumos[pk], tipo_movimiento="entrada" if diferencia > 0 else "salida",
            cantidad=abs(diferencia), fecha=ahora, motivo=motivo,
        )


@transaction.atomic
def anular_compra(compra):
    """Baja lógica: la compra queda anulada (no se borra) y se le resta al stock lo que había sumado."""
    compra = Compra.objects.select_for_update().get(pk=compra.pk)
    if compra.anulada:
        raise serializers.ValidationError({"detalle": "La compra ya está anulada."})
    cambios = defaultdict(Decimal)
    for d in compra.detalles.all():
        cambios[d.insumo_id] -= d.cantidad
    ajustar_stock(cambios, f"Anulación compra #{compra.pk}")
    compra.anulada = True
    compra.save(update_fields=["anulada"])


class CompraSerializer(serializers.ModelSerializer):
    proveedor_nombre = serializers.CharField(source="proveedor.nombre", read_only=True)
    detalles = DetalleCompraSerializer(many=True)
    fecha = serializers.DateTimeField(required=False)

    class Meta:
        model = Compra
        fields = ["id_compra", "proveedor", "proveedor_nombre", "fecha", "total", "anulada", "detalles"]
        read_only_fields = ["id_compra", "total", "anulada"]

    def validate_proveedor(self, proveedor):
        es_el_de_la_compra = self.instance is not None and self.instance.proveedor_id == proveedor.pk
        if not proveedor.activo and not es_el_de_la_compra:
            raise serializers.ValidationError("El proveedor está inactivo: activalo desde Proveedores.")
        return proveedor

    def validate_fecha(self, value):
        previo = self.instance.fecha if self.instance else None
        return validar_fecha_hora_actual(value, previo)

    def validate_detalles(self, detalles):
        if not detalles:
            raise serializers.ValidationError("La compra necesita al menos un insumo.")
        vistos = set()
        for detalle in detalles:
            insumo = detalle["insumo"]
            if insumo.pk in vistos:
                raise serializers.ValidationError(
                    f"El insumo {insumo.nombre} está repetido en la compra. Juntá las cantidades en una sola línea."
                )
            vistos.add(insumo.pk)
        return detalles

    @transaction.atomic
    def create(self, validated_data):
        detalles = validated_data.pop("detalles")
        fecha = validated_data.pop("fecha", None) or timezone.now()
        total = sum((d["cantidad"] * d["precio_unitario"] for d in detalles), Decimal("0"))
        compra = Compra.objects.create(fecha=fecha, total=total, **validated_data)
        for d in detalles:
            DetalleCompra.objects.create(compra=compra, **d)
            # la compra suma stock y deja el movimiento registrado
            Insumo.objects.filter(pk=d["insumo"].pk).update(stock_actual=F("stock_actual") + d["cantidad"])
            MovimientoStock.objects.create(
                insumo=d["insumo"], tipo_movimiento="entrada", cantidad=d["cantidad"],
                fecha=fecha, motivo=f"Compra #{compra.id_compra}",
            )
        return compra

    @transaction.atomic
    def update(self, instance, validated_data):
        if instance.anulada:
            raise serializers.ValidationError({"detalle": "La compra está anulada y no se puede modificar."})
        validated_data.pop("fecha", None)
        detalles = validated_data.pop("detalles", None)
        for campo, valor in validated_data.items():
            setattr(instance, campo, valor)
        if detalles is not None:
            cambios = defaultdict(Decimal)
            for d in instance.detalles.all():
                cambios[d.insumo_id] -= d.cantidad
            for d in detalles:
                cambios[d["insumo"].pk] += d["cantidad"]
            ajustar_stock(cambios, f"Ajuste compra #{instance.pk}")
            instance.detalles.all().delete()
            for d in detalles:
                DetalleCompra.objects.create(compra=instance, **d)
            instance.total = sum((d["cantidad"] * d["precio_unitario"] for d in detalles), Decimal("0"))
        instance.save()
        return instance


class ProveedorOpcionSerializer(serializers.ModelSerializer):
    """Solo lo necesario para el selector de la pantalla de compras."""

    class Meta:
        model = Proveedor
        fields = ["id_proveedor", "nombre"]