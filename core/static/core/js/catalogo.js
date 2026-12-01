// =========================================================================
// CONFIGURACIÓN DE IMÁGENES POR SERVICIO
// Guardá las fotos en: core/static/core/img/servicios/
// Escribí acá el nombre exacto de cada archivo (con .jpg, .png o .webp)
// =========================================================================
const CARPETA_IMAGENES = "/static/core/img/servicios/";
const IMAGEN_POR_DEFECTO = "/static/core/img/servicios/servicio-prueba.jpg";

const IMAGENES_SERVICIOS = {
    "SERVICIO PRUEBA": "servicio-prueba.jpg",
    "TRATAMIENTOS A LA PINTURA": "tratamientos-pintura.jpg",
    "PULIDO ABRILLANTADO": "pulido-abrillantado.jpg",
    "PULIDO DE OPTICAS": "pulido-opticas.jpg",
    "DETALLADO DE INTERIOR": "detallado-interior.jpg",
    "LAVADO PREMIUM": "lavado-premium.jpg",
    "LIMPIEZA DE MOTOR": "limpieza-motor.jpg",
    "LIMPIEZA DE INTERIOR": "limpieza-interior.jpg",
};
// =========================================================================

const API_SERVICIOS_URL = "/api/servicios";

function normalizarClave(texto) {
    return (texto || "")
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .trim()
        .toUpperCase();
}

const MAPA_NORMALIZADO = Object.fromEntries(
    Object.entries(IMAGENES_SERVICIOS).map(([nombre, archivo]) => [
        normalizarClave(nombre),
        archivo,
    ])
);

function obtenerImagenServicio(nombreServicio) {
    const archivo = MAPA_NORMALIZADO[normalizarClave(nombreServicio)];
    return archivo ? CARPETA_IMAGENES + archivo : IMAGEN_POR_DEFECTO;
}

function formatearPrecio(numero) {
    return "$" + Number(numero).toLocaleString("es-AR");
}

function crearCard(servicio, delay) {
    const card = document.createElement("article");
    card.classList.add("producto-card", "card-entrada");
    card.style.animationDelay = delay + "ms";

    const imgSrc = obtenerImagenServicio(servicio.nombre_servicio);

    card.innerHTML = `
        <div class="producto-imagen">
            <img
                src="${imgSrc}"
                alt="${servicio.nombre_servicio}"
                onerror="this.onerror=null; this.src='${IMAGEN_POR_DEFECTO}';"
            />
        </div>
        <div class="producto-info">
            <p class="producto-categoria">Duración estimada: ${servicio.duracion} min</p>
            <h3 class="producto-nombre">${servicio.nombre_servicio}</h3>
            <p class="producto-descripcion">Servicio profesional de estética y cuidado vehicular ejecutado con productos de alta gama.</p>
            <p class="producto-precio">${formatearPrecio(servicio.precio)}</p>
            <button class="btn-agregar" type="button">Reservar turno</button>
        </div>
    `;

    const btnConsultar = card.querySelector(".btn-agregar");
    btnConsultar.addEventListener("click", function () {
        const seccionTurnos = document.getElementById("contacto");
        if (seccionTurnos) {
            seccionTurnos.scrollIntoView({ behavior: "smooth" });
        }
        const selectServicio = document.getElementById("servicio");
        if (selectServicio) {
            selectServicio.value = String(servicio.id_servicio);
            selectServicio.dispatchEvent(new Event("change"));
        }
    });

    return card;
}

async function cargarCatalogoDesdeAPI() {
    const grilla = document.getElementById("grilla-productos");
    grilla.innerHTML = '<p style="color: #C8C8C8;">Cargando servicios disponibles...</p>';

    try {
        const res = await fetch(API_SERVICIOS_URL);
        if (!res.ok) throw new Error("Error HTTP " + res.status);
        const servicios = await res.json();
        const activos = servicios
            .filter(s => s.activo)
            .sort((a, b) => b.id_servicio - a.id_servicio);

        grilla.innerHTML = "";
        if (activos.length === 0) {
            grilla.innerHTML = '<p style="color: #C8C8C8;">No hay servicios activos cargados en este momento.</p>';
            return;
        }

        activos.forEach((servicio, i) => {
            const card = crearCard(servicio, i * 80);
            grilla.appendChild(card);
        });
    } catch (error) {
        console.error("Error al cargar servicios desde la API:", error);
        grilla.innerHTML = '<p style="color: #ff4d47;">No se pudieron cargar los servicios desde el servidor.</p>';
    }
}

cargarCatalogoDesdeAPI();