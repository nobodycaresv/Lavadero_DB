# Rosario Estética Vehicular — Sistema de gestión

Sistema web para un lavadero vehicular (Rosario de Lerma, Salta): web pública para pedir turnos y panel de gestión para el personal.
Proyecto de Práctica Profesional II — ISDEM, Comisión 2C.

**Tecnologías:** Python 3 · Django 5 · Django REST Framework · PostgreSQL 15 · Docker Compose · HTML/CSS/JS.

## Instalación

Requisitos: Docker (con Docker Compose) y Git.

```bash
git clone https://github.com/nobodycaresv/Lavadero_DB.git
cd Lavadero_DB
cp .env.example .env
docker compose up --build
```

En Windows (PowerShell) usar `copy .env.example .env`.

El contenedor espera a la base, aplica las migraciones y arranca solo. Después, en otra terminal, crear el usuario del personal:

```bash
docker compose exec web python manage.py createsuperuser
```

### Variables del `.env`

| Variable | Uso |
|---|---|
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | Conexión a PostgreSQL |
| `DEBUG`, `SECRET_KEY` | Configuración de Django |
| `SITE_BASE_URL` | URL base para el enlace de validación del correo |
| `WHATSAPP_LAVADERO_NUMERO` | Número del lavadero (solo dígitos, formato internacional) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Correo por Gmail (contraseña de aplicación). Si `EMAIL_HOST_USER` queda vacío, los mails salen por la consola de Docker |

El `.env` no se sube a GitHub.

## Datos iniciales

Antes de usar el sistema, cargar desde el panel:
- **Estados**: tipo `turno` → `pendiente`, `confirmado`, `cancelado`; tipo `orden` → `en curso`, `finalizado`; tipo `pago` → `pagado`.
- **Medios de pago**, **servicios**, **empleados**.

## Uso

| Dirección | Qué es |
|---|---|
| `http://localhost:8000/` | Web pública: catálogo y pedido de turnos con validación por correo y WhatsApp |
| `http://localhost:8000/login/` | Ingreso del personal |
| `http://localhost:8000/panel/` | Panel de gestión |
| `http://localhost:8000/api/` | API REST (privada para el personal; solo la reserva de turnos y la lectura de servicios son públicas) |

## Flujo del negocio

1. **Turno**: lo pide el cliente en la web (valida su correo en 5 minutos) o lo carga el personal en el panel.
2. **Ficha técnica**: estado del vehículo al recibirlo; una vez confirmada no se edita.
3. **Orden de trabajo**: se abre desde una ficha confirmada, con los servicios realizados.
4. **Insumos**: las compras suman stock y los consumos lo descuentan, sin permitir stock negativo.
5. **Factura y pago**: los pagos no pueden superar el saldo de la factura.
6. **Anulaciones**: facturas, órdenes y pagos no se borran; se anulan con un motivo (mínimo 5 caracteres) y quedan como respaldo histórico. Una orden con factura vigente no se puede anular, y un pago anulado deja de sumar en el saldo.
7. **Seguimiento público** (`/estado/`): el cliente consulta por patente (puede escribir varias separadas por coma) y ve la etapa de su vehículo. Se actualiza solo cada 30 segundos. Si un vehículo tiene varios turnos, puede elegir cuál ver. Está limitado a 30 consultas por minuto y 15 patentes distintas cada 10 minutos por conexión.

Nada se borra de la base de datos: las bajas son lógicas (campo `activo`) y se ocultan del listado.

## Tests

```bash
docker compose exec web python manage.py test
```

## Estructura

```
config/      configuración (settings, urls)
core/        web pública, login y panel de gestión (templates y estáticos)
api/         API REST (serializers, vistas y permisos)
catalogos/   servicios, estados, medios de pago, empleados
clientes/    clientes, vehículos, empresas y convenios
operaciones/ turnos, fichas técnicas, órdenes de trabajo
finanzas/    facturas y pagos
insumos/     insumos, proveedores, compras y movimientos de stock
```
