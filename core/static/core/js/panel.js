// Funciones compartidas por todas las pantallas del panel.

function getCsrfToken() {
    return document.querySelector('[name=csrfmiddlewaretoken]').value;
}

// Aviso emergente arriba a la derecha. tipo: 'ok' (por defecto) o 'error'.
function avisar(texto, tipo = 'ok') {
    let caja = document.getElementById('avisos');
    if (!caja) {
        caja = document.createElement('div');
        caja.id = 'avisos';
        document.body.appendChild(caja);
    }
    const aviso = document.createElement('div');
    aviso.className = 'aviso-toast' + (tipo === 'error' ? ' error' : '');
    aviso.textContent = texto;
    caja.appendChild(aviso);
    setTimeout(() => {
        aviso.classList.add('salir');
        setTimeout(() => aviso.remove(), 300);
    }, 3500);
}

// Llama a la API. Devuelve el JSON, true (sin contenido) o null si hubo error.
// Uso: const lista = await api('/api/empleados');
//      await api('/api/empleados', 'POST', { nombre: 'Ana' });
// Convierte la respuesta de error de la API en un texto legible
async function mensajeError(res) {
    const texto = await res.text();
    try {
        const d = JSON.parse(texto);
        if (d.detail) return d.detail;
        const partes = [];
        const juntar = (clave, v) => {
            if (Array.isArray(v)) partes.push((clave && clave !== 'detalle' && clave !== 'non_field_errors' ? clave.replace(/_/g, ' ') + ': ' : '') + v.join(' '));
            else if (typeof v === 'object' && v) Object.entries(v).forEach(([k, x]) => juntar(k, x));
            else partes.push(String(v));
        };
        Object.entries(d).forEach(([k, v]) => juntar(k, v));
        return partes.join(' · ') || 'Datos inválidos.';
    } catch (e) {
        return res.status >= 500 ? 'Error interno del servidor.' : texto.slice(0, 200);
    }
}

async function api(url, metodo = 'GET', datos = null) {
    try {
        const res = await fetch(url, {
            method: metodo,
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: datos ? JSON.stringify(datos) : null
        });
        if (!res.ok) {
            avisar(await mensajeError(res), 'error');
            return null;
        }
        return res.status === 204 ? true : await res.json();
    } catch (e) {
        avisar('Error al comunicarse con la API.', 'error');
        return null;
    }
}

// Números que cuentan hasta su valor: <strong data-contar="12">0</strong>
document.querySelectorAll('[data-contar]').forEach(el => {
    const meta = parseFloat(el.dataset.contar) || 0;
    const prefijo = el.dataset.prefijo || '';
    const inicio = performance.now();
    function paso(ahora) {
        const t = Math.min((ahora - inicio) / 900, 1);
        const valor = meta * (1 - Math.pow(1 - t, 3));
        el.textContent = prefijo + Math.round(valor).toLocaleString('es-AR');
        if (t < 1) requestAnimationFrame(paso);
    }
    requestAnimationFrame(paso);
});

// Marca en el menú el link de la página actual.
document.querySelectorAll('aside a').forEach(a => {
    if (a.pathname === location.pathname) a.classList.add('activo');
});

// Cartel modal personalizado con la paleta del panel (reemplaza confirm() nativo)
function confirmarAccion(titulo, mensaje, textoAceptar = 'Confirmar', tipo = 'eliminar') {
    const esActivar = tipo === 'activar';
    const esInfo = tipo === 'info';

    const escapar = txt => String(txt ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');

    const claseCaja = esActivar ? 'activar' : (esInfo ? 'info' : '');
    const claseBtn = esActivar ? 'btn-activate' : (esInfo ? 'btn-info-modal' : 'btn-delete');

    return new Promise(resolver => {
        const fondo = document.createElement('div');
        fondo.className = 'confirmar-fondo';
        fondo.innerHTML = `
            <div class="confirmar-caja ${claseCaja}" role="dialog" aria-modal="true" aria-labelledby="confirmar-titulo">
                <h3 id="confirmar-titulo">${escapar(titulo)}</h3>
                <p>${escapar(mensaje)}</p>
                <div class="confirmar-botones">
                    <button type="button" class="btn-edit" data-respuesta="no">Cancelar</button>
                    <button type="button" class="${claseBtn}" data-respuesta="si">${escapar(textoAceptar)}</button>
                </div>
            </div>`;

        const cerrar = respuesta => {
            document.removeEventListener('keydown', alPresionarTecla);
            fondo.remove();
            resolver(respuesta);
        };
        const alPresionarTecla = evento => {
            if (evento.key === 'Escape') cerrar(false);
        };

        fondo.addEventListener('click', evento => {
            if (evento.target === fondo) return cerrar(false);
            if (evento.target.dataset.respuesta) cerrar(evento.target.dataset.respuesta === 'si');
        });
        document.addEventListener('keydown', alPresionarTecla);
        document.body.appendChild(fondo);
        const btnSi = fondo.querySelector('[data-respuesta="si"]');
        if (btnSi) btnSi.focus();
    });
}

// Límites de fecha en los campos: data-limite="desde-hoy" | "hoy-ahora" | "solo-hoy"
document.querySelectorAll('[data-limite]').forEach(el => {
    const d = new Date(), p = n => String(n).padStart(2, '0');
    const hoy = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
    const ahora = `${hoy}T${p(d.getHours())}:${p(d.getMinutes())}`;
    const conHora = el.type === 'datetime-local', modo = el.dataset.limite;
    if (modo === 'desde-hoy') el.min = conHora ? hoy + 'T00:00' : hoy;
    if (modo === 'hoy-ahora') { el.min = hoy + 'T00:00'; el.max = ahora; }
    if (modo === 'solo-hoy') { el.min = hoy; el.max = hoy; }
});

// Selectores de fecha y hora con el estilo del sistema (Flatpickr, 24 h, en español).
// Mantienen el mismo formato del valor (AAAA-MM-DD, HH:MM, AAAA-MM-DDTHH:MM): el resto del código no cambia.
// Si Flatpickr no carga (sin internet) quedan los campos nativos del navegador.
if (window.flatpickr) {
    if (flatpickr.l10ns && flatpickr.l10ns.es) flatpickr.localize(flatpickr.l10ns.es);
    window.activarSelectorFecha = el => {
        if (el._fp) return;
        const tipo = el.type, min = el.min, max = el.max, obligatorio = el.required;
        const cfg = {
            time_24hr: true, minuteIncrement: 5, disableMobile: true, allowInput: false,
            locale: { firstDayOfWeek: 1 },
            enableTime: tipo !== 'date', noCalendar: tipo === 'time',
            dateFormat: tipo === 'time' ? 'H:i' : tipo === 'date' ? 'Y-m-d' : 'Y-m-d\\TH:i',
            altInput: true, altFormat: tipo === 'time' ? 'H:i \\h\\s' : tipo === 'date' ? 'D j M Y' : 'D j M Y · H:i \\h\\s',
            altInputClass: el.className + ' fp-visible',
            onReady: (_, __, fp) => {
                const pie = document.createElement('div');
                pie.className = 'fp-pie';
                const btn = (t, f) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = t; b.onclick = f; pie.appendChild(b); };
                btn(tipo === 'time' ? 'Ahora' : 'Hoy', () => { fp.setDate(new Date(), true); fp.close(); });
                if (!obligatorio) btn('Limpiar', () => { fp.clear(); fp.close(); });
                fp.calendarContainer.appendChild(pie);
            },
        };
        if (tipo === 'time') { if (min) cfg.minTime = min; if (max) cfg.maxTime = max; }
        else { if (min) cfg.minDate = min; if (max) cfg.maxDate = max; }
        const fp = flatpickr(el, cfg);
        el._fp = fp;
        if (fp.altInput) { fp.altInput.required = obligatorio; fp.altInput.placeholder = tipo === 'time' ? 'Elegir hora' : 'Elegir fecha'; }
        // El resto del código asigna .min / .max / .value: se los pasamos al selector.
        const limite = (clave) => ({
            set(v) { fp.set(tipo === 'time' ? (clave === 'min' ? 'minTime' : 'maxTime') : (clave === 'min' ? 'minDate' : 'maxDate'), v || undefined); },
            get() { return ''; }, configurable: true,
        });
        // removeAttribute('min'/'max') también quita el límite del selector (ej. al editar una ficha de una fecha pasada).
        const quitar = el.removeAttribute.bind(el);
        el.removeAttribute = nombre => { if (nombre === 'min' || nombre === 'max') el[nombre] = ''; return quitar(nombre); };
        Object.defineProperty(el, 'min', limite('min'));
        Object.defineProperty(el, 'max', limite('max'));
        let enSync = false;
        const valorNativo = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
        Object.defineProperty(el, 'value', {
            get() { return valorNativo.get.call(el); },
            set(v) { valorNativo.set.call(el, v); if (enSync) return; enSync = true; try { fp.setDate(v || null, false); } finally { enSync = false; } },
            configurable: true,
        });
    };
    document.querySelectorAll('input[type="date"], input[type="time"], input[type="datetime-local"]').forEach(window.activarSelectorFecha);
}

// Pide un motivo de anulación con el mismo estilo de cartel. Devuelve el texto o null si cancela.
function pedirMotivo(titulo, mensaje, textoAceptar = 'Anular', minimo = 5) {
    const escapar = txt => String(txt ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    return new Promise(resolver => {
        const fondo = document.createElement('div');
        fondo.className = 'confirmar-fondo';
        fondo.innerHTML = `
            <div class="confirmar-caja" role="dialog" aria-modal="true">
                <h3>${escapar(titulo)}</h3>
                <p>${escapar(mensaje)}</p>
                <input type="text" class="motivo-anulacion" maxlength="255" placeholder="Motivo (mínimo ${minimo} caracteres)" style="width:100%;margin-top:.4rem;">
                <p class="motivo-error" style="color:#fca5a5;font-size:.85rem;min-height:1.1em;margin:.35rem 0 0;"></p>
                <div class="confirmar-botones">
                    <button type="button" class="btn-edit" data-respuesta="no">Cancelar</button>
                    <button type="button" class="btn-delete" data-respuesta="si">${escapar(textoAceptar)}</button>
                </div>
            </div>`;
        const campo = fondo.querySelector('.motivo-anulacion');
        const error = fondo.querySelector('.motivo-error');
        const cerrar = valor => {
            document.removeEventListener('keydown', alPresionarTecla);
            fondo.remove();
            resolver(valor);
        };
        const aceptar = () => {
            const texto = campo.value.trim();
            if (texto.length < minimo) {
                error.textContent = `Ingresá un motivo de al menos ${minimo} caracteres.`;
                return campo.focus();
            }
            cerrar(texto);
        };
        const alPresionarTecla = e => { if (e.key === 'Escape') cerrar(null); };
        campo.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); aceptar(); } });
        fondo.addEventListener('click', e => {
            if (e.target === fondo) return cerrar(null);
            if (e.target.dataset.respuesta === 'no') cerrar(null);
            if (e.target.dataset.respuesta === 'si') aceptar();
        });
        document.addEventListener('keydown', alPresionarTecla);
        document.body.appendChild(fondo);
        campo.focus();
    });
}

// Vuelve a ejecutar una función cada tanto (solo con la pestaña visible y sin carteles abiertos).
function autoRefrescar(funcion, segundos = 45) {
    let ocupado = false;
    const intentar = async () => {
        if (document.hidden || ocupado || document.querySelector('.confirmar-fondo')) return;
        ocupado = true;
        try { await funcion(); } catch (e) { /* se reintenta en el próximo ciclo */ }
        ocupado = false;
    };
    setInterval(intentar, segundos * 1000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) intentar(); });
}
