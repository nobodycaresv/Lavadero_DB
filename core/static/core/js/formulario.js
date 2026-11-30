// formulario.js
// Gestión y validación de reserva de turnos del lado del cliente

(function () {
    const URL_TURNOS = "/api/turnos";
    const URL_SERVICIOS = "/api/servicios";
    const DURACION_VALIDACION_SEGUNDOS = 5 * 60; // 5 minutos
    const INTERVALO_CONSULTA_GMAIL_MS = 3000; // Cada 3 segundos

    const EXPR_NOMBRE = /^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+(?: [A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+)*$/;
    const EXPR_MARCA = /^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+(?: [A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+)*$/;
    const EXPR_MODELO = /^[A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]+(?: [A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]+)*$/;
    const EXPR_PATENTE = /^[A-Z0-9]{6,8}$/;
    const EXPR_TELEFONO = /^\+?[0-9]{6,15}$/;
    const EXPR_EMAIL = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

    let fechaMinimaISO = "";
    let fechaMaximaISO = "";
    let ultimaFechaConsultada = "";
    let formularioTocado = false;
    let esperandoConfirmacionGmail = false;
    let confirmandoValidacionGmail = false;
    let intervaloContador = null;
    let intervaloConsultaGmail = null;
    let segundosRestantes = DURACION_VALIDACION_SEGUNDOS;
    let solicitudActualCache = null;

    const $ = id => document.getElementById(id);

    function obtenerCsrfToken() {
        const matchCookie = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        if (matchCookie) {
            return decodeURIComponent(matchCookie[1]);
        }
        const inputToken = document.querySelector('input[name="csrfmiddlewaretoken"]');
        return inputToken ? inputToken.value : "";
    }

    async function llamarApi(url, metodo = "GET", datos = null) {
        const metodoUpper = metodo.toUpperCase();
        const csrfToken = obtenerCsrfToken();

        if (typeof window.api === "function" && metodoUpper === "GET") {
            return window.api(url, metodoUpper, datos);
        }

        const cabeceras = {
            "Content-Type": "application/json"
        };
        if (metodoUpper !== "GET" && csrfToken) {
            cabeceras["X-CSRFToken"] = csrfToken;
        }

        const opciones = {
            method: metodoUpper,
            headers: cabeceras,
            credentials: "same-origin"
        };
        if (datos !== null) {
            opciones.body = JSON.stringify(datos);
        }

        const respuesta = await fetch(url, opciones);
        if (!respuesta.ok) {
            const errJson = await respuesta.json().catch(() => ({}));
            const detalle =
                errJson.detail ||
                errJson.error ||
                (errJson.detalle && (typeof errJson.detalle === "string"
                    ? errJson.detalle
                    : Object.values(errJson.detalle).flat().join(" "))) ||
                Object.values(errJson).flat().join(" ") ||
                `Error ${respuesta.status}`;
            throw new Error(detalle);
        }
        if (respuesta.status === 204) return null;
        return respuesta.json();
    }

    function notificar(mensaje) {
        if (typeof window.avisar === "function") {
            window.avisar(mensaje);
        }
    }

    function marcarError(campoId, errorId, mensaje) {
        const campo = $(campoId);
        const cajaError = $(errorId);
        if (campo) campo.classList.add("invalido");
        if (cajaError) cajaError.textContent = mensaje;
    }

    function limpiarError(campoId, errorId) {
        const campo = $(campoId);
        const cajaError = $(errorId);
        if (campo) campo.classList.remove("invalido");
        if (cajaError) cajaError.textContent = "";
    }

    function formatearContador(totalSegundos) {
        const seguro = Math.max(0, totalSegundos);
        const mins = String(Math.floor(seguro / 60)).padStart(2, "0");
        const segs = String(seguro % 60).padStart(2, "0");
        return `${mins}:${segs}`;
    }

    function detenerContadorGmail() {
        if (intervaloContador) {
            clearInterval(intervaloContador);
            intervaloContador = null;
        }
    }

    function detenerConsultaGmail() {
        if (intervaloConsultaGmail) {
            clearInterval(intervaloConsultaGmail);
            intervaloConsultaGmail = null;
        }
    }

    function ocultarEstadosGmail() {
        detenerContadorGmail();
        detenerConsultaGmail();
        esperandoConfirmacionGmail = false;
        confirmandoValidacionGmail = false;
        $("estado-espera-gmail")?.classList.add("oculto");
        $("estado-expirado-gmail")?.classList.add("oculto");
        if ($("btn-enviar")) {
            $("btn-enviar").textContent = "Solicitar turno";
        }
    }

    function mostrarPantallaWhatsApp(datosSolicitud) {
        ocultarEstadosGmail();
        const mensajeFinal = limpiarSinEspecificar(
            datosSolicitud.mensaje ||
            armarMensajeWhatsApp(datosSolicitud)
        );
        const numeroDestino = (datosSolicitud.numeroDestinoLavadero || datosSolicitud.telefono || "")
            .replace(/[^0-9]/g, "");
        const urlWhatsApp = datosSolicitud.whatsappUrl ||
            (numeroDestino
                ? `https://wa.me/${numeroDestino}?text=${encodeURIComponent(mensajeFinal)}`
                : "#");

        if ($("detalle-whatsapp")) $("detalle-whatsapp").textContent = mensajeFinal;
        if ($("btn-abrir-whatsapp")) $("btn-abrir-whatsapp").href = urlWhatsApp;
        $("form-contacto")?.classList.add("oculto");
        $("mensaje-exito")?.classList.remove("oculto");
    }

    async function verificarEstadoGmail() {
        if (!esperandoConfirmacionGmail || confirmandoValidacionGmail) return;
        const turnoId = solicitudActualCache?.turnoId;
        if (!turnoId) return;

        try {
            const estado = await llamarApi(`${URL_TURNOS}/${turnoId}/estado-validacion`);
            if (estado?.email_validado) {
                confirmandoValidacionGmail = true;
                detenerContadorGmail();
                detenerConsultaGmail();

                let datosFinales = { ...solicitudActualCache };
                try {
                    const confirmacion = await llamarApi(
                        `${URL_TURNOS}/${turnoId}/confirmar-validacion`,
                        "POST",
                        { aceptado: true }
                    );
                    const wa = confirmacion?.validacion_whatsapp;
                    if (wa) {
                        datosFinales = {
                            ...datosFinales,
                            mensaje: wa.mensaje
                                ? limpiarSinEspecificar(wa.mensaje)
                                : datosFinales.mensaje,
                            whatsappUrl: wa.whatsapp_url || datosFinales.whatsappUrl,
                            numeroDestinoLavadero: wa.numero_lavadero || datosFinales.numeroDestinoLavadero
                        };
                    }
                } catch (errConfirm) {
                    console.warn("No se pudo confirmar validación automática, se muestra resumen local:", errConfirm);
                }

                solicitudActualCache = datosFinales;
                mostrarPantallaWhatsApp(datosFinales);
                notificar("Correo validado. Ya podés enviar tu turno por WhatsApp");
            }
        } catch (err) {
            // Reintenta en el próximo intervalo si aún no validó
        }
    }

    let expirandoPorTiempoGmail = false;

    async function alVencerTiempoGmail() {
        if (expirandoPorTiempoGmail) return;
        expirandoPorTiempoGmail = true;

        detenerContadorGmail();
        detenerConsultaGmail();
        esperandoConfirmacionGmail = false;
        confirmandoValidacionGmail = false;

        const turnoId = solicitudActualCache?.turnoId;
        const fechaISO = solicitudActualCache?.fechaISO || obtenerHoyLocalISO();

        if (turnoId) {
            try {
                await llamarApi(`${URL_TURNOS}/${turnoId}/cancelar`, "PATCH", {
                    motivo: "expiracion_validacion_gmail"
                });
            } catch (err) {
                console.warn("No se pudo cancelar automáticamente el turno expirado:", err);
            }
        }

        if ($("btn-enviar")) {
            $("btn-enviar").textContent = "Solicitar turno";
            $("btn-enviar").disabled = true;
        }
        $("estado-espera-gmail")?.classList.add("oculto");
        $("estado-expirado-gmail")?.classList.remove("oculto");

        ultimaFechaConsultada = "";
        await consultarDisponibilidad(fechaISO, false);
        notificar("El tiempo de 5 minutos expiró: el turno se canceló y el horario volvió a estar disponible.");
    }

    function iniciarEsperaGmail(datosSolicitud) {
        solicitudActualCache = datosSolicitud;
        esperandoConfirmacionGmail = true;
        confirmandoValidacionGmail = false;
        expirandoPorTiempoGmail = false;
        segundosRestantes = DURACION_VALIDACION_SEGUNDOS;

        $("estado-expirado-gmail")?.classList.add("oculto");
        $("estado-espera-gmail")?.classList.remove("oculto");
        if ($("btn-enviar")) {
            $("btn-enviar").textContent = "Esperando confirmación de Gmail";
            $("btn-enviar").disabled = true;
        }
        if ($("contador-gmail")) {
            $("contador-gmail").textContent = formatearContador(segundosRestantes);
        }

        detenerContadorGmail();
        detenerConsultaGmail();

        intervaloContador = setInterval(() => {
            segundosRestantes -= 1;
            if ($("contador-gmail")) {
                $("contador-gmail").textContent = formatearContador(segundosRestantes);
            }
            if (segundosRestantes <= 0) {
                alVencerTiempoGmail();
            }
        }, 1000);

        verificarEstadoGmail();
        intervaloConsultaGmail = setInterval(verificarEstadoGmail, INTERVALO_CONSULTA_GMAIL_MS);
    }

    function obtenerHoyLocalISO() {
        const ahora = new Date();
        const y = ahora.getFullYear();
        const m = String(ahora.getMonth() + 1).padStart(2, "0");
        const d = String(ahora.getDate()).padStart(2, "0");
        return `${y}-${m}-${d}`;
    }

    function isoAPartes(iso) {
        if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
        const [anio, mes, dia] = iso.split("-");
        return { dia, mes, anio };
    }

    function validarYConvertirFecha(diaStr, mesStr, anioStr) {
        if (!diaStr || !mesStr || !anioStr) {
            return { error: "Completá día (DD), mes (MM) y año (AAAA)." };
        }
        if (!/^\d{1,2}$/.test(diaStr) || !/^\d{1,2}$/.test(mesStr) || !/^\d{4}$/.test(anioStr)) {
            return { error: "Usá 2 dígitos para día, 2 para mes y 4 para año." };
        }

        const dia = parseInt(diaStr, 10);
        const mes = parseInt(mesStr, 10);
        const anio = parseInt(anioStr, 10);

        if (mes < 1 || mes > 12) {
            return { error: "El mes debe estar entre 01 y 12." };
        }
        if (dia < 1 || dia > 31) {
            return { error: "El día debe estar entre 01 y 31." };
        }

        const fechaCheck = new Date(Date.UTC(anio, mes - 1, dia));
        if (
            fechaCheck.getUTCFullYear() !== anio ||
            fechaCheck.getUTCMonth() !== mes - 1 ||
            fechaCheck.getUTCDate() !== dia
        ) {
            return { error: `La fecha ${String(dia).padStart(2, "0")}/${String(mes).padStart(2, "0")}/${anio} no existe en el calendario.` };
        }

        const iso = `${anio}-${String(mes).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
        const textoFecha = `${String(dia).padStart(2, "0")}/${String(mes).padStart(2, "0")}/${anio}`;

        if (fechaMinimaISO && iso < fechaMinimaISO) {
            const pMin = isoAPartes(fechaMinimaISO);
            return { error: `No podés elegir una fecha anterior a hoy (${pMin.dia}/${pMin.mes}/${pMin.anio}).` };
        }
        if (fechaMaximaISO && iso > fechaMaximaISO) {
            const pMax = isoAPartes(fechaMaximaISO);
            return { error: `Solo se toman turnos hasta el ${pMax.dia}/${pMax.mes}/${pMax.anio}.` };
        }

        return { iso, textoFecha };
    }

    function validarCampoTextoObligatorio({
        valor,
        campoId,
        errorId,
        etiqueta,
        minLen,
        maxLen,
        regex,
        mensajeVacio,
        mensajeFormato,
        mostrarMensajes,
        listaErrores
    }) {
        if (!valor) {
            listaErrores.push(`${etiqueta}: ${mensajeVacio}`);
            if (mostrarMensajes) marcarError(campoId, errorId, mensajeVacio);
            return;
        }
        if (valor.length < minLen || valor.length > maxLen || !regex.test(valor)) {
            listaErrores.push(`${etiqueta}: ${mensajeFormato}`);
            if (mostrarMensajes) marcarError(campoId, errorId, mensajeFormato);
            return;
        }
        limpiarError(campoId, errorId);
    }

    function validarFormulario(mostrarMensajes = true) {
        const listaErrores = [];

        const nombre = ($("nombre")?.value || "").trim().replace(/\s+/g, " ");
        const apellido = ($("apellido")?.value || "").trim().replace(/\s+/g, " ");
        const email = ($("email")?.value || "").trim().toLowerCase();
        const telefono = ($("telefono")?.value || "").trim();
        const patente = ($("patente")?.value || "").trim().toUpperCase();
        const marca = ($("marca")?.value || "").trim().replace(/\s+/g, " ");
        const modelo = ($("modelo")?.value || "").trim().replace(/\s+/g, " ");
        const servicioId = $("servicio")?.value || "";
        const hora = $("hora-turno")?.value || "";
        const acepto = Boolean($("acepto")?.checked);

        validarCampoTextoObligatorio({
            valor: nombre,
            campoId: "nombre",
            errorId: "error-nombre",
            etiqueta: "Nombre",
            minLen: 2,
            maxLen: 40,
            regex: EXPR_NOMBRE,
            mensajeVacio: "es obligatorio.",
            mensajeFormato: "solo letras y espacios simples (2 a 40 caracteres).",
            mostrarMensajes,
            listaErrores
        });

        validarCampoTextoObligatorio({
            valor: apellido,
            campoId: "apellido",
            errorId: "error-apellido",
            etiqueta: "Apellido",
            minLen: 2,
            maxLen: 40,
            regex: EXPR_NOMBRE,
            mensajeVacio: "es obligatorio.",
            mensajeFormato: "solo letras y espacios simples (2 a 40 caracteres).",
            mostrarMensajes,
            listaErrores
        });

        if (!email) {
            listaErrores.push("Correo electrónico: es obligatorio.");
            if (mostrarMensajes) marcarError("email", "error-email", "Ingresá tu correo electrónico.");
        } else if (email.startsWith("@") || email.startsWith(".") || !EXPR_EMAIL.test(email)) {
            listaErrores.push("Correo electrónico: formato inválido.");
            if (mostrarMensajes) marcarError("email", "error-email", "Ingresá un correo válido (ej: nombre@dominio.com).");
        } else {
            limpiarError("email", "error-email");
        }

        if (!telefono) {
            listaErrores.push("Teléfono / WhatsApp: es obligatorio.");
            if (mostrarMensajes) marcarError("telefono", "error-telefono", "Ingresá tu número de teléfono o WhatsApp.");
        } else if (!EXPR_TELEFONO.test(telefono)) {
            listaErrores.push("Teléfono / WhatsApp: debe tener entre 6 y 15 dígitos.");
            if (mostrarMensajes) marcarError("telefono", "error-telefono", "Ingresá entre 6 y 15 números sin espacios (opcional + al inicio).");
        } else {
            limpiarError("telefono", "error-telefono");
        }

        if (!patente) {
            listaErrores.push("Patente: es obligatoria.");
            if (mostrarMensajes) marcarError("patente", "error-patente", "Ingresá la patente del vehículo.");
        } else if (!EXPR_PATENTE.test(patente)) {
            listaErrores.push("Patente: debe tener 6 a 8 letras/números sin espacios.");
            if (mostrarMensajes) marcarError("patente", "error-patente", "Ingresá entre 6 y 8 caracteres alfanuméricos sin espacios (ej: AB123CD).");
        } else {
            limpiarError("patente", "error-patente");
        }

        validarCampoTextoObligatorio({
            valor: marca,
            campoId: "marca",
            errorId: "error-marca",
            etiqueta: "Marca",
            minLen: 2,
            maxLen: 40,
            regex: EXPR_MARCA,
            mensajeVacio: "es obligatoria.",
            mensajeFormato: "solo letras y espacios simples, sin números (2 a 40 caracteres).",
            mostrarMensajes,
            listaErrores
        });

        validarCampoTextoObligatorio({
            valor: modelo,
            campoId: "modelo",
            errorId: "error-modelo",
            etiqueta: "Modelo",
            minLen: 1,
            maxLen: 40,
            regex: EXPR_MODELO,
            mensajeVacio: "es obligatorio.",
            mensajeFormato: "letras, números y espacios simples (1 a 40 caracteres).",
            mostrarMensajes,
            listaErrores
        });

        if (!servicioId) {
            listaErrores.push("Servicio: elegí una opción del listado.");
            if (mostrarMensajes) marcarError("servicio", "error-servicio", "Seleccioná el servicio que querés realizar.");
        } else {
            limpiarError("servicio", "error-servicio");
        }

        const diaVal = ($("fecha-dia")?.value || "").trim();
        const mesVal = ($("fecha-mes")?.value || "").trim();
        const anioVal = ($("fecha-anio")?.value || "").trim();
        const resFecha = validarYConvertirFecha(diaVal, mesVal, anioVal);

        if (resFecha.error) {
            listaErrores.push(`Fecha: ${resFecha.error}`);
            if (mostrarMensajes) {
                $("fecha-dia")?.classList.add("invalido");
                $("fecha-mes")?.classList.add("invalido");
                $("fecha-anio")?.classList.add("invalido");
                if ($("error-fecha")) $("error-fecha").textContent = resFecha.error;
            }
        } else {
            $("fecha-dia")?.classList.remove("invalido");
            $("fecha-mes")?.classList.remove("invalido");
            $("fecha-anio")?.classList.remove("invalido");
            if ($("error-fecha")) $("error-fecha").textContent = "";
        }

        const opcionHora = $("hora-turno")?.selectedOptions?.[0];
        if (!hora) {
            listaErrores.push("Horario: seleccioná un bloque disponible.");
            if (mostrarMensajes) marcarError("hora-turno", "error-hora", "Elegí un bloque horario disponible.");
        } else if (opcionHora && opcionHora.disabled) {
            listaErrores.push("Horario: el bloque elegido ya está ocupado.");
            if (mostrarMensajes) marcarError("hora-turno", "error-hora", "Ese horario ya está ocupado, elegí otro bloque.");
        } else {
            limpiarError("hora-turno", "error-hora");
        }

        if (!acepto) {
            listaErrores.push("Confirmación por WhatsApp: marcá la casilla para continuar.");
            if (mostrarMensajes && $("error-acepto")) {
                $("error-acepto").textContent = "Marcá la casilla para enviar la confirmación por WhatsApp.";
            }
        } else if ($("error-acepto")) {
            $("error-acepto").textContent = "";
        }

        const esValido = listaErrores.length === 0;
        if ($("btn-enviar")) {
            $("btn-enviar").disabled = esperandoConfirmacionGmail || !esValido;
        }

        const cajaErrores = $("resumen-errores");
        if (cajaErrores) {
            if (mostrarMensajes && !esValido && formularioTocado) {
                cajaErrores.classList.remove("oculto");
                cajaErrores.innerHTML =
                    "<strong>Revisá los siguientes puntos para habilitar el botón:</strong><ul>" +
                    listaErrores.map(err => `<li>${err}</li>`).join("") +
                    "</ul>";
            } else {
                cajaErrores.classList.add("oculto");
                cajaErrores.innerHTML = "";
            }
        }

        return {
            esValido,
            nombre,
            apellido,
            email,
            telefono,
            patente,
            marca,
            modelo,
            servicioId,
            resFecha,
            hora
        };
    }

    function formatearRangoBloque(horaStr) {
        const hh = parseInt((horaStr || "09:00").slice(0, 2), 10);
        const inicio = `${String(hh).padStart(2, "0")}:00`;
        const fin = `${String((hh + 2) % 24).padStart(2, "0")}:00`;
        return `${inicio} a ${fin}`;
    }

    function limpiarSinEspecificar(texto) {
        return (texto || "")
            .replace(/\s*sin especificar\s*/gi, " ")
            .replace(/ {2,}/g, " ")
            .trim();
    }

    function armarMensajeWhatsApp({ nombre, apellido, telefono, email, marca, modelo, patente, servicioNombre, fechaTexto, hora }) {
        const nombreCompleto = `${limpiarSinEspecificar(nombre)} ${limpiarSinEspecificar(apellido)}`.trim();
        return [
            `Hola ${limpiarSinEspecificar(nombre)}! Recibimos tu solicitud de turno en el lavadero:`,
            `- Cliente: ${nombreCompleto}`,
            `- Teléfono: ${limpiarSinEspecificar(telefono)}`,
            `- Correo: ${limpiarSinEspecificar(email)}`,
            `- Patente: ${limpiarSinEspecificar(patente)}`,
            `- Marca: ${limpiarSinEspecificar(marca)}`,
            `- Modelo: ${limpiarSinEspecificar(modelo)}`,
            `- Servicio: ${limpiarSinEspecificar(servicioNombre)}`,
            `- Fecha: ${fechaTexto}`,
            `- Horario (bloque de 2 hs): ${formatearRangoBloque(hora)}`,
            `- Estado actual: Pendiente`,
            `Respondé CONFIRMAR para validar tu turno.`
        ].join("\n");
    }

    function bloquesBaseFallback() {
        const horas = ["09:00", "11:00", "13:00", "15:00", "17:00"];
        return horas.map(inicio => {
            const hh = parseInt(inicio.slice(0, 2), 10);
            const fin = `${String(hh + 2).padStart(2, "0")}:00`;
            return {
                inicio,
                fin,
                etiqueta: `${inicio} a ${fin}`,
                disponible: true,
                ocupado: false
            };
        });
    }

    async function cargarServiciosSiFaltan() {
        const selectServicio = $("servicio");
        if (!selectServicio || selectServicio.options.length > 1) return;
        try {
            const lista = await llamarApi(URL_SERVICIOS);
            const activos = (Array.isArray(lista) ? lista : (lista?.results || [])).filter(s => s.activo !== false);
            selectServicio.innerHTML =
                '<option value="">-- Elegí una opción --</option>' +
                activos.map(s => {
                    const id = s.id_servicio ?? s.id;
                    const nom = s.nombre_servicio ?? s.nombre;
                    return `<option value="${id}" data-nombre="${nom}">${nom} (${s.duracion} min - $${s.precio})</option>`;
                }).join("");
        } catch (err) {
            marcarError("servicio", "error-servicio", "No se pudieron cargar los servicios.");
        }
    }

    function completarFechaHoySiEstaVacia() {
        const hoyISO = fechaMinimaISO || obtenerHoyLocalISO();
        const partes = isoAPartes(hoyISO);
        if (!partes) return hoyISO;

        if ($("fecha-dia") && !$("fecha-dia").value.trim()) {
            $("fecha-dia").value = partes.dia;
        }
        if ($("fecha-mes") && !$("fecha-mes").value.trim()) {
            $("fecha-mes").value = partes.mes;
        }
        if ($("fecha-anio") && !$("fecha-anio").value.trim()) {
            $("fecha-anio").value = partes.anio;
        }
        return hoyISO;
    }

    async function consultarDisponibilidad(fechaISO = "", inicializarConHoy = false) {
        const hoyISO = obtenerHoyLocalISO();
        if (inicializarConHoy) {
            completarFechaHoySiEstaVacia();
        }
        const query = fechaISO ? `?fecha=${encodeURIComponent(fechaISO)}` : "";
        try {
            const data = await llamarApi(`${URL_TURNOS}/disponibilidad${query}`);

            fechaMinimaISO = data?.hoy || fechaMinimaISO || hoyISO;
            fechaMaximaISO = data?.fecha_maxima || fechaMaximaISO;

            const pMin = isoAPartes(fechaMinimaISO);
            const pMax = isoAPartes(fechaMaximaISO);
            if (pMin && pMax && $("ayuda-rango-fecha")) {
                $("ayuda-rango-fecha").textContent =
                    `Desde hoy (${pMin.dia}/${pMin.mes}/${pMin.anio}) hasta ${pMax.dia}/${pMax.mes}/${pMax.anio}.`;
            }

            if (inicializarConHoy && pMin) {
                if ($("fecha-dia")) $("fecha-dia").value = pMin.dia;
                if ($("fecha-mes")) $("fecha-mes").value = pMin.mes;
                if ($("fecha-anio")) $("fecha-anio").value = pMin.anio;
                ultimaFechaConsultada = fechaMinimaISO;
                if (data?.fecha && data.fecha !== fechaMinimaISO) {
                    return consultarDisponibilidad(fechaMinimaISO, false);
                }
            }

            const bloques = (Array.isArray(data?.bloques) && data.bloques.length)
                ? data.bloques
                : bloquesBaseFallback();

            const selectHora = $("hora-turno");
            if (selectHora) {
                const horaSeleccionadaAntes = selectHora.value;
                selectHora.innerHTML =
                    '<option value="">Elegí un bloque de horario:</option>' +
                    bloques.map(b => {
                        const valorHora = `${b.inicio}:00`;
                        const estaOcupado = Boolean(b.ocupado) || (b.disponible === false);
                        const texto = estaOcupado ? `${b.etiqueta} (OCUPADO)` : b.etiqueta;
                        return `<option value="${valorHora}" ${estaOcupado ? "disabled" : ""}>${texto}</option>`;
                    }).join("");

                if (horaSeleccionadaAntes) {
                    const sigueDisponible = Array.from(selectHora.options).some(
                        opt => opt.value === horaSeleccionadaAntes && !opt.disabled
                    );
                    selectHora.value = sigueDisponible ? horaSeleccionadaAntes : "";
                }
            }
        } catch (err) {
            console.warn("No se pudo consultar /api/turnos/disponibilidad:", err);
            if (inicializarConHoy) {
                completarFechaHoySiEstaVacia();
            }
            const bloques = bloquesBaseFallback();
            if ($("hora-turno")) {
                $("hora-turno").innerHTML =
                    '<option value="">Elegí un bloque de horario:</option>' +
                    bloques.map(b => `<option value="${b.inicio}:00">${b.etiqueta}</option>`).join("");
            }
        }
    }

    function alCambiarFecha() {
        const res = validarYConvertirFecha(
            ($("fecha-dia")?.value || "").trim(),
            ($("fecha-mes")?.value || "").trim(),
            ($("fecha-anio")?.value || "").trim()
        );
        if (res.iso && res.iso !== ultimaFechaConsultada) {
            ultimaFechaConsultada = res.iso;
            consultarDisponibilidad(res.iso, false).then(() => validarFormulario(formularioTocado));
            return;
        }
        validarFormulario(formularioTocado);
    }

    function conectarPreseleccionDesdeTarjetas() {
        document.querySelectorAll(".producto-card .btn-agregar").forEach(boton => {
            boton.addEventListener("click", () => {
                const tarjeta = boton.closest(".producto-card");
                const nombreTarjeta = tarjeta?.querySelector(".producto-nombre")?.textContent.trim().toLowerCase();
                if (nombreTarjeta && $("servicio")) {
                    const opciones = Array.from($("servicio").options);
                    const encontrada = opciones.find(o => (o.dataset.nombre || o.textContent).toLowerCase().includes(nombreTarjeta));
                    if (encontrada) {
                        $("servicio").value = encontrada.value;
                        formularioTocado = true;
                        validarFormulario(true);
                    }
                }
                $("contacto")?.scrollIntoView({ behavior: "smooth" });
            });
        });
    }

    function alEditarCampoMientrasEspera() {
        if (esperandoConfirmacionGmail) {
            ocultarEstadosGmail();
        }
        formularioTocado = true;
        validarFormulario(true);
    }

    $("nombre")?.addEventListener("input", function () {
        this.value = this.value
            .replace(/^\s+/, "")
            .replace(/\s{2,}/g, " ")
            .replace(/[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]/g, "");
        alEditarCampoMientrasEspera();
    });

    $("apellido")?.addEventListener("input", function () {
        this.value = this.value
            .replace(/^\s+/, "")
            .replace(/\s{2,}/g, " ")
            .replace(/[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]/g, "");
        alEditarCampoMientrasEspera();
    });

    $("email")?.addEventListener("input", function () {
        this.value = this.value.replace(/\s+/g, "");
        alEditarCampoMientrasEspera();
    });

    $("telefono")?.addEventListener("input", function () {
        let val = this.value.replace(/\s+/g, "");
        val = val.startsWith("+")
            ? "+" + val.slice(1).replace(/[^0-9]/g, "")
            : val.replace(/[^0-9]/g, "");
        this.value = val;
        alEditarCampoMientrasEspera();
    });

    $("patente")?.addEventListener("input", function () {
        this.value = this.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase();
        alEditarCampoMientrasEspera();
    });

    $("marca")?.addEventListener("input", function () {
        this.value = this.value
            .replace(/^\s+/, "")
            .replace(/\s{2,}/g, " ")
            .replace(/[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]/g, "");
        alEditarCampoMientrasEspera();
    });

    $("modelo")?.addEventListener("input", function () {
        this.value = this.value
            .replace(/^\s+/, "")
            .replace(/\s{2,}/g, " ")
            .replace(/[^A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ ]/g, "");
        alEditarCampoMientrasEspera();
    });

    $("servicio")?.addEventListener("change", alEditarCampoMientrasEspera);
    $("hora-turno")?.addEventListener("change", alEditarCampoMientrasEspera);
    $("acepto")?.addEventListener("change", alEditarCampoMientrasEspera);

    ["fecha-dia", "fecha-mes", "fecha-anio"].forEach((id, indice, campos) => {
        const el = $(id);
        if (!el) return;
        el.addEventListener("input", function () {
            if (esperandoConfirmacionGmail) {
                ocultarEstadosGmail();
            }
            formularioTocado = true;
            this.value = this.value.replace(/[^0-9]/g, "");
            const largoMax = parseInt(this.getAttribute("maxlength"), 10);
            if (largoMax && this.value.length >= largoMax && indice < campos.length - 1) {
                $(campos[indice + 1])?.focus();
                $(campos[indice + 1])?.select();
            }
            alCambiarFecha();
        });
        el.addEventListener("blur", alCambiarFecha);
    });

    async function enviarSolicitudTurno(esReenvio = false) {
        formularioTocado = true;
        const estado = validarFormulario(true);
        if (!estado.esValido || !estado.resFecha.iso) return;

        const optServicio = $("servicio")?.selectedOptions?.[0];
        const servicioNombre = optServicio ? (optServicio.dataset.nombre || optServicio.textContent) : "";

        const payload = {
            nombre: estado.nombre,
            apellido: estado.apellido,
            email: estado.email,
            telefono: estado.telefono,
            patente: estado.patente,
            marca: estado.marca,
            modelo: estado.modelo,
            servicio_id: parseInt(estado.servicioId, 10),
            fecha: estado.resFecha.iso,
            hora: estado.hora
        };

        if ($("btn-enviar")) $("btn-enviar").disabled = true;
        if ($("btn-reenviar-gmail")) $("btn-reenviar-gmail").disabled = true;

        try {
            const respuesta = await llamarApi(URL_TURNOS, "POST", payload);

            const turnoId =
                respuesta?.turno?.id_turno ??
                respuesta?.turno?.id ??
                respuesta?.id_turno ??
                respuesta?.id ??
                null;

            const datosResumen = {
                turnoId,
                fechaISO: estado.resFecha.iso,
                nombre: estado.nombre,
                apellido: estado.apellido,
                telefono: estado.telefono,
                email: estado.email,
                marca: estado.marca,
                modelo: estado.modelo,
                patente: estado.patente,
                servicioNombre,
                fechaTexto: estado.resFecha.textoFecha,
                hora: estado.hora,
                mensaje: respuesta?.validacion_whatsapp?.mensaje
                    ? limpiarSinEspecificar(respuesta.validacion_whatsapp.mensaje)
                    : "",
                whatsappUrl: respuesta?.validacion_whatsapp?.whatsapp_url || "",
                numeroDestinoLavadero: respuesta?.validacion_whatsapp?.numero_lavadero || ""
            };

            iniciarEsperaGmail(datosResumen);
            notificar(esReenvio
                ? "Correo de validación reenviado a Gmail (5 minutos)"
                : "Enviamos un correo a Gmail para validar tu turno");

            ultimaFechaConsultada = "";
            await consultarDisponibilidad(estado.resFecha.iso, false);
        } catch (err) {
            const cajaErrores = $("resumen-errores");
            if (cajaErrores) {
                cajaErrores.classList.remove("oculto");
                cajaErrores.innerHTML = `<strong>No se pudo registrar el turno:</strong> ${err.message || "verificá los datos o la disponibilidad."}`;
            }
            if ($("btn-enviar")) $("btn-enviar").disabled = false;
        } finally {
            if ($("btn-reenviar-gmail")) {
                $("btn-reenviar-gmail").disabled = false;
            }
        }
    }

    $("form-contacto")?.addEventListener("submit", async function (evento) {
        evento.preventDefault();
        await enviarSolicitudTurno(false);
    });

    $("btn-reenviar-gmail")?.addEventListener("click", async () => {
        if (!solicitudActualCache) return;
        await enviarSolicitudTurno(true);
    });

    $("btn-reintentar-turno")?.addEventListener("click", async () => {
        ocultarEstadosGmail();
        if ($("hora-turno")) $("hora-turno").value = "";
        formularioTocado = false;
        await consultarDisponibilidad(fechaMinimaISO || obtenerHoyLocalISO(), true);
        validarFormulario(false);
    });

    $("btn-nuevo-turno")?.addEventListener("click", async () => {
        ocultarEstadosGmail();
        solicitudActualCache = null;
        $("mensaje-exito")?.classList.add("oculto");
        $("form-contacto")?.classList.remove("oculto");
        if ($("hora-turno")) $("hora-turno").value = "";
        if ($("acepto")) $("acepto").checked = false;
        formularioTocado = false;
        await consultarDisponibilidad(fechaMinimaISO || obtenerHoyLocalISO(), true);
        validarFormulario(false);
    });

    async function inicializarFormularioTurnos() {
        conectarPreseleccionDesdeTarjetas();
        const hoyInicial = completarFechaHoySiEstaVacia();
        await cargarServiciosSiFaltan();
        await consultarDisponibilidad(hoyInicial, true);
        validarFormulario(false);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", inicializarFormularioTurnos);
    } else {
        inicializarFormularioTurnos();
    }
})();