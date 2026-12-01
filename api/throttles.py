import re
import time

from django.core.cache import cache
from rest_framework.throttling import AnonRateThrottle, BaseThrottle


class ConsultaEstadoRate(AnonRateThrottle):
    """Máximo de consultas por minuto desde una misma IP (la tasa está en settings)."""

    scope = "estado_vehiculo"


class PatentesDistintasThrottle(BaseThrottle):
    """
    Frena el barrido de patentes: una misma IP puede consultar muchas veces las mismas
    patentes (por ejemplo, un cliente con varios vehículos que refresca la página),
    pero solo un número limitado de patentes DISTINTAS dentro de la ventana de tiempo.
    """

    max_patentes = 15
    ventana_segundos = 600

    def allow_request(self, request, view):
        patente = re.sub(r"[^A-Za-z0-9]", "", request.query_params.get("patente") or "").upper()
        if not patente:
            return True
        ahora = time.time()
        clave = f"estado-patentes-{self.get_ident(request)}"
        usadas = {p: t for p, t in (cache.get(clave) or {}).items() if ahora - t < self.ventana_segundos}
        if patente not in usadas and len(usadas) >= self.max_patentes:
            self._espera = int(self.ventana_segundos - (ahora - min(usadas.values()))) + 1
            return False
        usadas[patente] = ahora
        cache.set(clave, usadas, self.ventana_segundos)
        return True

    def wait(self):
        return getattr(self, "_espera", None)
