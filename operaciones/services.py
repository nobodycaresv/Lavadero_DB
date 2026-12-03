import calendar
from datetime import date, time, timedelta
import logging
import re
from urllib.parse import quote
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from catalogos.models import Estado, Servicio
from clientes.models import Cliente, Vehiculo
from operaciones.models import Turno

logger = logging.getLogger(__name__)

# Bloques de 2 horas dentro de la franja 09:00 a 19:00
HORARIOS_DISPONIBLES = [
    time(9, 0),
    time(11, 0),
    time(13, 0),
    time(15, 0),
    time(17, 0),
]

DURACION_BLOQUE_HORAS = 2
MINUTOS_VALIDACION_GMAIL = 5

RE_NOMBRE_APELLIDO = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+(?: [A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+)*$")
RE_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
RE_TELEFONO = re.compile(r"^\+?[0-9]{6,15}$")
RE_PATENTE = re.compile(r"^[A-Z0-9]{6,8}$")
RE_MARCA = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+(?: [A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+)*$")
RE_MODELO = re.compile(r"^[A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]+(?: [A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]+)*$")


def colapsar_espacios(valor: str) -> str:
    """Quita espacios a los extremos y reduce espacios múltiples internos a uno solo."""
    return " ".join((valor or "").strip().split())


def validar_y_normalizar_marca(marca: str) -> str:
    """Valida y normaliza la marca del vehículo (solo letras y espacios simples)."""
    marca_limpia = colapsar_espacios(marca)
    if (
        not marca_limpia
        or len(marca_limpia) < 2
        or len(marca_limpia) > 40
        or not RE_MARCA.match(marca_limpia)
    ):
        raise ValidationError(
            {"marca": "La marca debe tener entre 2 y 40 letras y espacios simples (sin números)."}
        )
    return marca_limpia


def validar_y_normalizar_modelo(modelo: str) -> str:
    """Valida y normaliza el modelo del vehículo (letras, números y espacios simples)."""
    modelo_limpio = colapsar_espacios(modelo)
    if (
        not modelo_limpio
        or len(modelo_limpio) < 1
        or len(modelo_limpio) > 40
        or not RE_MODELO.match(modelo_limpio)
    ):
        raise ValidationError(
            {"modelo": "El modelo debe tener entre 1 y 40 caracteres alfanuméricos y espacios simples."}
        )
    return modelo_limpio


def _validar_conflicto_patente_existente(patente: str, marca: str, modelo: str) -> None:
    """
    Impide registrar o confirmar datos distintos para una patente ya existente en Vehiculo.
    """
    vehiculo_existente = Vehiculo.objects.filter(patente__iexact=patente).first()
    if not vehiculo_existente:
        return

    marca_actual = colapsar_espacios(vehiculo_existente.marca).lower()
    modelo_actual = colapsar_espacios(vehiculo_existente.modelo).lower()
    marca_nueva = colapsar_espacios(marca).lower()
    modelo_nuevo = colapsar_espacios(modelo).lower()

    if marca_actual != marca_nueva or modelo_actual != modelo_nuevo:
        raise ValidationError(
            f"La patente {patente} ya existe registrada con otros datos "
            f"({vehiculo_existente.marca} {vehiculo_existente.modelo}). "
            f"No se pueden asignar dos vehículos diferentes a la misma patente."
        )


def sumar_un_mes_calendario(fecha_base: date) -> date:
    """Devuelve la misma fecha un mes calendario adelante (ajustando fin de mes si hace falta)."""
    anio = fecha_base.year + (fecha_base.month // 12)
    mes = (fecha_base.month % 12) + 1
    ultimo_dia_mes = calendar.monthrange(anio, mes)[1]
    dia = min(fecha_base.day, ultimo_dia_mes)
    return date(anio, mes, dia)


def obtener_estado_turno(nombre_estado: str) -> Estado:
    """Busca un estado de tipo 'turno' (ej: 'pendiente', 'confirmado', 'cancelado')."""
    estado = Estado.objects.filter(
        tipo="turno",
        nombre__iexact=nombre_estado.strip(),
    ).first()
    if not estado:
        raise ValidationError(
            f"No existe un estado de tipo 'turno' llamado '{nombre_estado}' en el catálogo."
        )
    return estado


def validar_datos_contacto(nombre: str, apellido: str, telefono: str, email: str) -> dict:
    """Valida los 4 campos obligatorios sin espacios sobrantes ni formatos inválidos."""
    nombre_limpio = colapsar_espacios(nombre)
    apellido_limpio = colapsar_espacios(apellido)
    telefono_limpio = "".join((telefono or "").strip().split())
    email_limpio = "".join((email or "").strip().split()).lower()

    errores = {}

    if (
        not nombre_limpio
        or len(nombre_limpio) < 2
        or len(nombre_limpio) > 40
        or not RE_NOMBRE_APELLIDO.match(nombre_limpio)
    ):
        errores["nombre"] = "El nombre debe tener entre 2 y 40 letras (sin números ni espacios dobles)."

    if (
        not apellido_limpio
        or len(apellido_limpio) < 2
        or len(apellido_limpio) > 40
        or not RE_NOMBRE_APELLIDO.match(apellido_limpio)
    ):
        errores["apellido"] = "El apellido debe tener entre 2 y 40 letras (sin números ni espacios dobles)."

    if not telefono_limpio or not RE_TELEFONO.match(telefono_limpio):
        errores["telefono"] = "El teléfono solo puede contener números (6 a 15 dígitos), sin letras ni espacios."

    if (
        not email_limpio
        or len(email_limpio) > 100
        or email_limpio.startswith("@")
        or email_limpio.startswith(".")
        or not RE_EMAIL.match(email_limpio)
    ):
        errores["email"] = "Ingresá un correo válido (no puede empezar con @ ni tener espacios)."

    if errores:
        raise ValidationError(errores)

    return {
        "nombre": nombre_limpio,
        "apellido": apellido_limpio,
        "telefono": telefono_limpio,
        "email": email_limpio,
    }


def es_bloque_pasado(fecha: date, hora: time) -> bool:
    """Devuelve True si la fecha/hora ya pasó respecto al momento local actual."""
    hoy = timezone.localdate()
    if fecha < hoy:
        return True
    if fecha > hoy:
        return False
    ahora_local = timezone.localtime().time()
    hora_normalizada = time(hora.hour, hora.minute)
    return hora_normalizada < time(ahora_local.hour, ahora_local.minute)


def validar_fecha_y_bloque(fecha: date, hora: time) -> None:
    """Valida ventana de 1 mes desde hoy, horarios pasados del día y bloques de 2 horas entre 09:00 y 19:00."""
    hoy = timezone.localdate()
    fecha_maxima = sumar_un_mes_calendario(hoy)

    if fecha < hoy:
        raise ValidationError("No se pueden reservar turnos en fechas pasadas.")

    if fecha > fecha_maxima:
        raise ValidationError(
            f"No se pueden reservar turnos con más de 1 mes de anticipación (máximo: {fecha_maxima.isoformat()})."
        )

    hora_normalizada = time(hora.hour, hora.minute)
    if hora_normalizada not in HORARIOS_DISPONIBLES:
        bloques_texto = ", ".join(h.strftime("%H:%M") for h in HORARIOS_DISPONIBLES)
        raise ValidationError(
            f"Horario inválido. Los turnos son en bloques de 2 horas de 09:00 a 19:00 (inicios permitidos: {bloques_texto})."
        )

    if fecha == hoy and es_bloque_pasado(fecha, hora_normalizada):
        raise ValidationError("No se puede reservar un bloque horario que ya pasó el día de hoy.")


def _obtener_datos_turno(turno: Turno) -> dict:
    nombre = turno.cliente.nombre if turno.cliente else turno.solicitante_nombre
    apellido = turno.cliente.apellido if turno.cliente else turno.solicitante_apellido
    telefono = turno.cliente.telefono if turno.cliente else turno.solicitante_telefono
    email = turno.cliente.email if turno.cliente else turno.solicitante_email
    patente = turno.vehiculo.patente if turno.vehiculo else turno.solicitante_patente

    if turno.vehiculo:
        marca = colapsar_espacios(turno.vehiculo.marca)
        modelo = colapsar_espacios(turno.vehiculo.modelo)
    else:
        marca = colapsar_espacios(turno.solicitante_marca)
        modelo = colapsar_espacios(turno.solicitante_modelo)

    vehiculo_texto = f"{marca} {modelo}".strip()

    return {
        "nombre": nombre,
        "apellido": apellido,
        "telefono": telefono,
        "email": email,
        "patente": patente,
        "marca": marca,
        "modelo": modelo,
        "vehiculo_texto": vehiculo_texto,
    }


def _obtener_numero_lavadero() -> str:
    """Devuelve el número de WhatsApp del lavadero configurado en settings (solo dígitos)."""
    # IMPORTANTE: Configurar WHATSAPP_LAVADERO_NUMERO en settings.py / .env con el número del lavadero.
    raw = getattr(settings, "WHATSAPP_LAVADERO_NUMERO", "") or ""
    return "".join(ch for ch in str(raw) if ch.isdigit())


def construir_mensaje_whatsapp(turno: Turno) -> dict:
    """Arma el resumen con los datos del turno para enviar al WhatsApp del lavadero."""
    hora_inicio = turno.hora
    hora_fin = time(
        (hora_inicio.hour + DURACION_BLOQUE_HORAS) % 24,
        hora_inicio.minute,
    )
    datos = _obtener_datos_turno(turno)

    mensaje = (
        f"Buenas, te envío los datos de mi turno ya validado por correo:\n"
        f"- Cliente: {datos['nombre']} {datos['apellido']}\n"
        f"- Teléfono: {datos['telefono']}\n"
        f"- Correo: {datos['email']}\n"
        f"- Patente: {datos['patente']}\n"
        f"- Marca: {datos['marca']}\n"
        f"- Modelo: {datos['modelo']}\n"
        f"- Servicio: {turno.servicio.nombre_servicio}\n"
        f"- Fecha: {turno.fecha.strftime('%d/%m/%Y')}\n"
        f"- Horario (bloque de 2 hs): {hora_inicio.strftime('%H:%M')} a {hora_fin.strftime('%H:%M')}\n"
        f"- Estado actual: {turno.estado.nombre}"
    )
    numero_lavadero = _obtener_numero_lavadero()
    wa_url = f"https://wa.me/{numero_lavadero}?text={quote(mensaje)}" if numero_lavadero else ""

    return {
        "turno_id": turno.id_turno,
        "telefono": turno.solicitante_telefono or (turno.cliente.telefono if turno.cliente else ""),
        "numero_lavadero": numero_lavadero,
        "mensaje": mensaje,
        "whatsapp_url": wa_url,
        "estado": turno.estado.nombre,
    }


def _enviar_correo_validacion_gmail(turno: Turno) -> None:
    """Envía el correo de validación con vigencia de 5 minutos al correo del solicitante."""
    destinatario = turno.solicitante_email or (turno.cliente.email if turno.cliente else "")
    if not destinatario:
        return

    # IMPORTANTE: SITE_BASE_URL debe apuntar a la URL pública/local del backend para que abra el enlace de Gmail.
    base_url = getattr(settings, "SITE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    enlace_validacion = f"{base_url}/api/turnos/{turno.id_turno}/validar-email?token={turno.token_validacion_email}"

    nombre_seguro = escape(turno.solicitante_nombre or "Cliente")
    fecha_str = escape(turno.fecha.strftime("%d/%m/%Y"))
    hora_str = escape(turno.hora.strftime("%H:%M"))
    servicio_str = escape(turno.servicio.nombre_servicio)
    minutos_str = escape(str(MINUTOS_VALIDACION_GMAIL))
    enlace_seguro = escape(enlace_validacion)

    asunto = "Rosario Estética Vehicular — Validá tu solicitud de turno (5 min)"
    cuerpo_texto = (
        f"Hola {turno.solicitante_nombre},\n\n"
        f"Recibimos tu solicitud de turno para el {turno.fecha.strftime('%d/%m/%Y')} "
        f"a las {turno.hora.strftime('%H:%M')} ({turno.servicio.nombre_servicio}).\n\n"
        f"Tenés {MINUTOS_VALIDACION_GMAIL} minutos para validar tu correo ingresando a este enlace:\n"
        f"{enlace_validacion}\n\n"
        f"Si no solicitaste este turno, ignorá este mensaje."
    )

    cuerpo_html = f"""\
<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <title>Validación de turno</title>
</head>
<body style="margin:0;padding:24px;background-color:#0b0b0e;font-family:Segoe UI,Arial,sans-serif;color:#f3f4f6;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:480px;background-color:#141418;border:1px solid rgba(255,255,255,0.14);border-radius:12px;overflow:hidden;">
          <tr>
            <td style="padding:22px 24px 12px 24px;text-align:center;border-bottom:1px solid rgba(255,255,255,0.08);">
              <div style="font-size:18px;font-weight:800;letter-spacing:1px;color:#ffffff;">ROSARIO</div>
              <div style="font-size:11px;font-weight:700;letter-spacing:2px;color:#ef4444;margin-top:2px;">ESTÉTICA VEHICULAR</div>
            </td>
          </tr>
          <tr>
            <td style="padding:22px 24px;">
              <p style="margin:0 0 10px 0;font-size:15px;color:#f9fafb;">Hola <strong>{nombre_seguro}</strong>,</p>
              <p style="margin:0 0 18px 0;font-size:14px;line-height:1.5;color:#d1d5db;">
                Recibimos tu solicitud de turno. Tenés <strong style="color:#ffffff;">{minutos_str} minutos</strong> para validar tu correo y reservar el horario:
              </p>

              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:#1b1b22;border:1px solid rgba(255,255,255,0.1);border-radius:8px;margin-bottom:20px;">
                <tr>
                  <td style="padding:10px 14px;border-bottom:1px solid rgba(255,255,255,0.06);font-size:12px;color:#9ca3af;">FECHA</td>
                  <td style="padding:10px 14px;border-bottom:1px solid rgba(255,255,255,0.06);font-size:13px;font-weight:600;color:#ffffff;text-align:right;">{fecha_str}</td>
                </tr>
                <tr>
                  <td style="padding:10px 14px;border-bottom:1px solid rgba(255,255,255,0.06);font-size:12px;color:#9ca3af;">HORARIO</td>
                  <td style="padding:10px 14px;border-bottom:1px solid rgba(255,255,255,0.06);font-size:13px;font-weight:600;color:#ffffff;text-align:right;">{hora_str} hs</td>
                </tr>
                <tr>
                  <td style="padding:10px 14px;font-size:12px;color:#9ca3af;">SERVICIO</td>
                  <td style="padding:10px 14px;font-size:13px;font-weight:600;color:#ef4444;text-align:right;">{servicio_str}</td>
                </tr>
              </table>

              <div style="text-align:center;margin:20px 0;">
                <a href="{enlace_seguro}" style="display:inline-block;padding:12px 24px;background-color:#dc2626;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;border-radius:8px;">
                  Validar mi correo
                </a>
              </div>

              <p style="margin:14px 0 0 0;font-size:12px;line-height:1.45;color:#9ca3af;word-break:break-all;">
                Si el botón no abre, copiá y pegá este enlace en tu navegador:<br>
                <a href="{enlace_seguro}" style="color:#93c5fd;text-decoration:underline;">{enlace_seguro}</a>
              </p>
            </td>
          </tr>
          <tr>
            <td style="padding:14px 24px;background-color:#101014;border-top:1px solid rgba(255,255,255,0.08);font-size:12px;color:#9ca3af;text-align:center;">
              Si no solicitaste este turno, podés ignorar este mensaje.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", None) or getattr(
        settings, "EMAIL_HOST_USER", "no-reply@rosarioestetica.com"
    )

    try:
        mensaje = EmailMultiAlternatives(
            subject=asunto,
            body=cuerpo_texto,
            from_email=from_email,
            to=[destinatario],
        )
        mensaje.attach_alternative(cuerpo_html, "text/html")
        mensaje.send(fail_silently=False)
    except Exception as exc:
        logger.warning("No se pudo enviar correo de validación para Turno #%s: %s", turno.id_turno, exc)


@transaction.atomic
def _persistir_cliente_y_vehiculo_al_confirmar(turno: Turno) -> None:
    """
    Crea o enlaza Cliente y Vehiculo recién cuando el turno pasa a 'confirmado'.
    Si ya existe un vehículo con esa patente y sus datos difieren, rechaza la operación.
    """
    datos = _obtener_datos_turno(turno)
    patente_limpia = "".join((datos["patente"] or "").strip().upper().split())
    marca_limpia = validar_y_normalizar_marca(datos["marca"])
    modelo_limpio = validar_y_normalizar_modelo(datos["modelo"])

    _validar_conflicto_patente_existente(patente_limpia, marca_limpia, modelo_limpio)

    # IMPORTANTE: of=("self",) evita FOR UPDATE sobre LEFT OUTER JOIN en PostgreSQL.
    vehiculo = (
        Vehiculo.objects.select_for_update(of=("self",))
        .select_related("cliente")
        .filter(patente__iexact=patente_limpia)
        .first()
    )

    if vehiculo:
        cliente = vehiculo.cliente
        cliente.nombre = datos["nombre"] or cliente.nombre
        cliente.apellido = datos["apellido"] or cliente.apellido
        cliente.telefono = datos["telefono"] or cliente.telefono
        cliente.email = datos["email"] or cliente.email
        campos_cliente = ["nombre", "apellido", "telefono", "email"]
        if hasattr(cliente, "activo") and not cliente.activo:
            cliente.activo = True
            campos_cliente.append("activo")
        cliente.save(update_fields=campos_cliente)

        if hasattr(vehiculo, "activo") and not vehiculo.activo:
            vehiculo.activo = True
            vehiculo.save(update_fields=["activo"])
    else:
        cliente = Cliente.objects.filter(email__iexact=datos["email"]).first() if datos["email"] else None
        if cliente:
            cliente.nombre = datos["nombre"] or cliente.nombre
            cliente.apellido = datos["apellido"] or cliente.apellido
            cliente.telefono = datos["telefono"] or cliente.telefono
            campos_cliente = ["nombre", "apellido", "telefono"]
            if hasattr(cliente, "activo") and not cliente.activo:
                cliente.activo = True
                campos_cliente.append("activo")
            cliente.save(update_fields=campos_cliente)
        else:
            cliente_kwargs = {
                "nombre": datos["nombre"],
                "apellido": datos["apellido"],
                "telefono": datos["telefono"],
                "email": datos["email"],
            }
            if any(f.name == "activo" for f in Cliente._meta.fields):
                cliente_kwargs["activo"] = True
            cliente = Cliente.objects.create(**cliente_kwargs)

        vehiculo_kwargs = {
            "cliente": cliente,
            "patente": patente_limpia,
            "marca": marca_limpia,
            "modelo": modelo_limpio,
        }
        if any(f.name == "activo" for f in Vehiculo._meta.fields):
            vehiculo_kwargs["activo"] = True
        vehiculo = Vehiculo.objects.create(**vehiculo_kwargs)

    turno.cliente = cliente
    turno.vehiculo = vehiculo


@transaction.atomic
def crear_turno(
    *,
    nombre: str,
    apellido: str,
    telefono: str,
    email: str,
    patente: str,
    marca: str,
    modelo: str,
    servicio_id: int,
    fecha: date,
    hora: time,
) -> dict:
    """
    Crea un turno en estado 'pendiente' sin registrar ni modificar Cliente o Vehiculo
    todavía, validando que no haya conflicto con una patente ya cargada.
    """
    datos_contacto = validar_datos_contacto(nombre, apellido, telefono, email)
    validar_fecha_y_bloque(fecha, hora)

    patente_limpia = "".join((patente or "").strip().upper().split())
    if not RE_PATENTE.match(patente_limpia):
        raise ValidationError(
            {"patente": "La patente debe tener entre 6 y 8 caracteres alfanuméricos sin espacios."}
        )

    marca_limpia = validar_y_normalizar_marca(marca)
    modelo_limpio = validar_y_normalizar_modelo(modelo)
    _validar_conflicto_patente_existente(patente_limpia, marca_limpia, modelo_limpio)

    hora_bloque = time(hora.hour, hora.minute)

    try:
        servicio = Servicio.objects.get(pk=servicio_id, activo=True)
    except Servicio.DoesNotExist:
        raise ValidationError("El servicio seleccionado no existe o está inactivo.")

    estado_pendiente = obtener_estado_turno("pendiente")
    estado_cancelado = Estado.objects.filter(tipo="turno", nombre__iexact="cancelado").first()

    # IMPORTANTE: Bloqueamos solo Turno con of=("self",) para evitar errores con ForeignKeys nullable.
    turnos_dia = Turno.objects.select_for_update(of=("self",)).filter(fecha=fecha, hora=hora_bloque)
    if estado_cancelado:
        turnos_dia = turnos_dia.exclude(estado=estado_cancelado)

    if turnos_dia.exists():
        hora_fin = time(hora_bloque.hour + DURACION_BLOQUE_HORAS, hora_bloque.minute)
        raise ValidationError(
            f"El bloque de {hora_bloque.strftime('%H:%M')} a {hora_fin.strftime('%H:%M')} "
            f"del {fecha.strftime('%d/%m/%Y')} ya se encuentra reservado."
        )

    ahora = timezone.now()
    # IMPORTANTE: cliente y vehiculo quedan en None hasta confirmar; datos van en solicitante_*.
    turno = Turno.objects.create(
        cliente=None,
        vehiculo=None,
        servicio=servicio,
        estado=estado_pendiente,
        fecha=fecha,
        hora=hora_bloque,
        solicitante_nombre=datos_contacto["nombre"],
        solicitante_apellido=datos_contacto["apellido"],
        solicitante_telefono=datos_contacto["telefono"],
        solicitante_email=datos_contacto["email"],
        solicitante_patente=patente_limpia,
        solicitante_marca=marca_limpia,
        solicitante_modelo=modelo_limpio,
        email_validado=False,
        token_validacion_email=uuid.uuid4().hex,
        token_expira_en=ahora + timedelta(minutes=MINUTOS_VALIDACION_GMAIL),
    )

    _enviar_correo_validacion_gmail(turno)
    validacion_wh = construir_mensaje_whatsapp(turno)
    return {
        "turno": turno,
        "validacion_whatsapp": validacion_wh,
    }


@transaction.atomic
def validar_token_email_turno(turno_id: int, token: str) -> Turno:
    """Valida el token enviado a Gmail dentro de los 5 minutos."""
    try:
        turno = (
            Turno.objects.select_for_update(of=("self",))
            .select_related("estado", "servicio")
            .get(pk=turno_id)
        )
    except Turno.DoesNotExist:
        raise ValidationError("El turno indicado no existe.")

    if turno.estado.nombre.lower() == "cancelado":
        raise ValidationError("Este turno fue cancelado o su tiempo de validación expiró.")

    if not token or turno.token_validacion_email != token:
        raise ValidationError("El enlace de validación no es válido.")

    if turno.token_expira_en and timezone.now() > turno.token_expira_en:
        turno.estado = obtener_estado_turno("cancelado")
        turno.token_validacion_email = None
        turno.save(update_fields=["estado", "token_validacion_email"])
        raise ValidationError("El enlace de validación expiró (superó los 5 minutos).")

    turno.email_validado = True
    turno.token_validacion_email = None
    turno.save(update_fields=["email_validado", "token_validacion_email"])
    return turno


@transaction.atomic
def confirmar_turno_desde_validacion(turno_id: int, aceptado_por_usuario: bool = True) -> Turno:
    """
    Cambia el turno a 'confirmado' (y persiste Cliente/Vehiculo) si aceptó,
    o lo pasa a 'cancelado' si rechazó.
    """
    try:
        turno = (
            Turno.objects.select_for_update(of=("self",))
            .select_related("estado", "cliente", "vehiculo")
            .get(pk=turno_id)
        )
    except Turno.DoesNotExist:
        raise ValidationError("El turno indicado no existe.")

    if turno.estado.nombre.lower() == "cancelado":
        raise ValidationError("No se puede confirmar un turno que ya está cancelado.")

    if not aceptado_por_usuario:
        turno.estado = obtener_estado_turno("cancelado")
        turno.save(update_fields=["estado"])
        return turno

    # IMPORTANTE: Cliente y Vehiculo se crean/enlazan recién al confirmar, no en pendiente.
    _persistir_cliente_y_vehiculo_al_confirmar(turno)
    turno.estado = obtener_estado_turno("confirmado")
    turno.save(update_fields=["cliente", "vehiculo", "estado"])
    return turno


@transaction.atomic
def cambiar_estado_turno(turno_id: int, nuevo_estado_nombre: str) -> Turno:
    """
    Permite cambiar entre pendiente, confirmado y cancelado.
    Cuando pasa a 'confirmado', crea/enlaza Cliente y Vehiculo y los enlaza al Turno.
    """
    try:
        turno = (
            Turno.objects.select_for_update(of=("self",))
            .select_related("estado", "cliente", "vehiculo")
            .get(pk=turno_id)
        )
    except Turno.DoesNotExist:
        raise ValidationError("El turno indicado no existe.")

    estado_destino = obtener_estado_turno(nuevo_estado_nombre)
    estado_destino_nombre = estado_destino.nombre.lower()

    if estado_destino_nombre in ("pendiente", "confirmado"):
        estado_cancelado = Estado.objects.filter(tipo="turno", nombre__iexact="cancelado").first()
        choque = Turno.objects.filter(fecha=turno.fecha, hora=turno.hora).exclude(pk=turno.pk)
        if estado_cancelado:
            choque = choque.exclude(estado=estado_cancelado)
        if choque.exists():
            raise ValidationError("Ya existe otro turno activo en esa fecha y bloque horario.")

    if estado_destino_nombre == "cancelado":
        ficha = getattr(turno, "ficha_tecnica", None)
        orden = getattr(ficha, "orden_trabajo", None) if ficha else None
        if orden is not None and not orden.anulada:
            raise ValidationError("No se puede cancelar el turno: ya tiene una orden de trabajo vigente. Anulá primero la orden.")

    campos_a_guardar = ["estado"]
    if estado_destino_nombre == "confirmado":
        # IMPORTANTE: Al pasar a confirmado se persisten Cliente y Vehiculo y se vinculan al Turno.
        _persistir_cliente_y_vehiculo_al_confirmar(turno)
        campos_a_guardar.extend(["cliente", "vehiculo"])

    turno.estado = estado_destino
    turno.save(update_fields=campos_a_guardar)
    return turno