(function () {
    const CSS = `
        .filtros-barra {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            align-items: center;
            margin-bottom: 14px;
        }
        .filtros-barra input,
        .filtros-barra select {
            min-width: 0;
            margin: 0;
        }
        .filtros-barra input[type="search"] { flex: 2 1 240px; }
        .filtros-barra input[type="date"],
        .filtros-barra select { flex: 1 1 180px; }
        .filtros-barra button { flex: 0 0 auto; }
        .btn-limpiar-filtro {
            padding: 8px 12px;
            border-radius: 6px;
            border: 1px solid rgba(255, 255, 255, 0.18);
            background: rgba(255, 255, 255, 0.06);
            color: inherit;
            cursor: pointer;
        }
        .btn-limpiar-filtro:hover {
            background: rgba(255, 255, 255, 0.12);
        }
        .btn-limpiar-filtro::before,
        .btn-limpiar-filtro::after {
            display: none !important;
            content: none !important;
        }
        .btn-limpiar-filtro,
        .btn-limpiar-filtro:hover,
        .btn-limpiar-filtro:focus,
        .btn-limpiar-filtro:active {
            box-shadow: none !important;
            filter: none !important;
        }
        tr[hidden] { display: none !important; }
        .fila-sin-resultados td {
            text-align: center;
            opacity: 0.75;
            padding: 16px 8px;
        }
    `;

    const normalizar = texto => String(texto ?? '')
        .toLowerCase()
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/\s+/g, ' ')
        .trim();

    // Acepta 2026-11-27 o 27/11/2026 (con o sin hora) y devuelve 2026-11-27
    function fechaISO(texto) {
        let m = String(texto).match(/(\d{4})-(\d{2})-(\d{2})/);
        if (m) return `${m[1]}-${m[2]}-${m[3]}`;
        m = String(texto).match(/(\d{1,2})\/(\d{1,2})\/(\d{2,4})/);
        if (!m) return '';
        const anio = m[3].length === 2 ? '20' + m[3] : m[3];
        return `${anio}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`;
    }

    function agregarEstilos() {
        if (document.getElementById('filtros-estilos')) return;
        const estilo = document.createElement('style');
        estilo.id = 'filtros-estilos';
        estilo.textContent = CSS;
        document.head.appendChild(estilo);
    }

    /*
      filtrarTabla('id-del-tbody', {
          placeholder: 'Buscar por ...',
          fecha: 1,                                   // columna con la fecha (opcional)
          selectores: [
              { activo: true },                       // Activos / Inactivos (según la clase row-inactive)
              { columna: 2, etiqueta: 'Todos los roles' },   // opciones tomadas de los valores de esa columna
              { columna: 5, etiqueta: 'Todas', opciones: [['Confirmadas', 'si'], ['Pendientes', 'pendiente']] }
          ]
      });
    */
    window.filtrarTabla = function (idTbody, config = {}) {
        agregarEstilos();

        const tbody = document.getElementById(idTbody);
        const tabla = tbody.closest('table');
        const selectores = config.selectores || [];

        const buscador = document.createElement('input');
        buscador.type = 'search';
        buscador.placeholder = config.placeholder || 'Buscar...';
        buscador.setAttribute('aria-label', 'Buscar');

        let fecha = null;
        if (config.fecha !== undefined) {
            fecha = document.createElement('input');
            fecha.type = 'date';
            fecha.setAttribute('aria-label', 'Filtrar por fecha');
        }

        const controles = selectores.map(s => {
            const select = document.createElement('select');
            select.setAttribute('aria-label', s.etiqueta || 'Filtrar');
            if (s.activo) {
                select.innerHTML = '<option value="">Activos e inactivos</option>' +
                    '<option value="activo">Solo activos</option>' +
                    '<option value="inactivo">Solo inactivos</option>';
            } else if (s.opciones) {
                select.innerHTML = `<option value="">${s.etiqueta || 'Todos'}</option>` +
                    s.opciones.map(([texto, valor]) => `<option value="${valor}">${texto}</option>`).join('');
            }
            return { config: s, select };
        });

        const limpiar = document.createElement('button');
        limpiar.type = 'button';
        limpiar.className = 'btn-limpiar-filtro';
        limpiar.textContent = 'Limpiar';

        const barra = document.createElement('div');
        barra.className = 'filtros-barra';
        barra.appendChild(buscador);
        if (fecha) { barra.appendChild(fecha); if (window.activarSelectorFecha) window.activarSelectorFecha(fecha); }
        controles.forEach(c => barra.appendChild(c.select));
        barra.appendChild(limpiar);
        tabla.parentNode.insertBefore(barra, tabla);

        const filasDeDatos = () => [...tbody.rows].filter(f =>
            !f.classList.contains('fila-sin-resultados') && !(f.cells.length === 1 && f.cells[0].colSpan > 1));

        const textoCelda = (fila, columna) => normalizar(fila.cells[columna]?.textContent);

        function actualizarOpcionesDinamicas(filas) {
            controles.forEach(({ config: s, select }) => {
                if (s.activo || s.opciones) return;
                const valores = [...new Set(filas.map(f => (f.cells[s.columna]?.textContent || '').replace(/\s+/g, ' ').trim()).filter(Boolean))].sort();
                const actual = select.value;
                const firma = valores.join('|');
                if (select.dataset.firma === firma) return;
                select.dataset.firma = firma;
                select.innerHTML = `<option value="">${s.etiqueta || 'Todos'}</option>` +
                    valores.map(v => `<option value="${normalizar(v)}">${v.replace(/</g, '&lt;')}</option>`).join('');
                select.value = [...select.options].some(o => o.value === actual) ? actual : '';
            });
        }

        function coincide(fila) {
            const texto = [...fila.cells].filter(c => !c.classList.contains('actions')).map(c => c.textContent).join(' ');
            if (buscador.value && !normalizar(texto).includes(normalizar(buscador.value))) return false;
            if (fecha && fecha.value && fechaISO(fila.cells[config.fecha]?.textContent || '') !== fecha.value) return false;
            return controles.every(({ config: s, select }) => {
                if (!select.value) return true;
                if (s.activo) return (select.value === 'inactivo') === fila.classList.contains('row-inactive');
                const celda = textoCelda(fila, s.columna);
                return s.opciones ? celda.startsWith(select.value) : celda === select.value;
            });
        }

        const observador = new MutationObserver(aplicar);

        function aplicar() {
            observador.disconnect();
            const filas = filasDeDatos();
            actualizarOpcionesDinamicas(filas);

            let visibles = 0;
            filas.forEach(f => {
                const mostrar = coincide(f);
                f.hidden = !mostrar;
                if (mostrar) visibles++;
            });

            tbody.querySelectorAll('.fila-sin-resultados').forEach(f => f.remove());
            if (filas.length && !visibles) {
                const vacia = tbody.insertRow();
                vacia.className = 'fila-sin-resultados';
                const celda = vacia.insertCell();
                celda.colSpan = tabla.tHead ? tabla.tHead.rows[0].cells.length : 1;
                celda.textContent = 'No hay registros que coincidan con el filtro.';
            }
            observador.observe(tbody, { childList: true });
        }

        buscador.addEventListener('input', aplicar);
        if (fecha) fecha.addEventListener('change', aplicar);
        controles.forEach(c => c.select.addEventListener('change', aplicar));
        limpiar.addEventListener('click', () => {
            buscador.value = '';
            if (fecha) fecha.value = '';
            controles.forEach(c => { c.select.value = ''; });
            aplicar();
        });

        aplicar();
    };
})();