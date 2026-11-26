(function () {
  "use strict";

  const body = document.body;
  if (!body) return;

  const ICONOS = {
    success:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="m5 12.5 4.2 4.2L19 7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    error:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 8v5m0 3.5v.5M12 3.5 2.8 20h18.4L12 3.5Z" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    info:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8v.5" stroke-linecap="round"/></svg>',
    warning:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 8v5m0 3.5v.5M12 3.5 2.8 20h18.4L12 3.5Z" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };

  const COLORES = {
    success: "bg-emerald-50 text-emerald-600",
    error: "bg-rose-50 text-rose-600",
    info: "bg-blue-50 text-blue-600",
    warning: "bg-amber-50 text-amber-600",
  };

  // -------------------------------------------------------------------------
  // Notificaciones
  // -------------------------------------------------------------------------
  function mostrarToast(mensaje, tipo, opciones) {
    const contenedor = document.getElementById("toasts");
    if (!contenedor || !mensaje) return;
    const clase = COLORES[tipo] ? tipo : "info";
    const config = opciones || {};

    const tarjeta = document.createElement("div");
    tarjeta.className =
      "toast-entrando pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-xl border border-slate-200/80 bg-white p-3.5 shadow-[0_20px_45px_-22px_rgba(15,23,42,0.55)]";
    tarjeta.setAttribute("role", "status");

    if (config.clave) {
      document
        .querySelectorAll('[data-toast-clave="' + config.clave + '"]')
        .forEach(quitarToast);
      tarjeta.dataset.toastClave = config.clave;
    }

    const icono = document.createElement("span");
    icono.className =
      "mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full " +
      COLORES[clase];
    icono.innerHTML = ICONOS[clase];

    const texto = document.createElement("p");
    texto.className = "flex-1 pt-0.5 text-[13px] leading-snug text-slate-700";
    texto.textContent = mensaje;

    const cerrar = document.createElement("button");
    cerrar.type = "button";
    cerrar.className =
      "rounded-md p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600";
    cerrar.setAttribute("aria-label", "Cerrar notificación");
    cerrar.innerHTML =
      '<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6L6 18" stroke-linecap="round"/></svg>';
    cerrar.addEventListener("click", () => quitarToast(tarjeta));

    tarjeta.append(icono, texto);

    if (config.accion?.etiqueta) {
      const accion = document.createElement("button");
      accion.type = "button";
      accion.className =
        "shrink-0 rounded-lg px-2 py-1 text-[12px] font-semibold text-blue-600 transition hover:bg-blue-50";
      accion.textContent = config.accion.etiqueta;
      accion.addEventListener("click", () => {
        quitarToast(tarjeta);
        config.accion.alHacer?.();
      });
      tarjeta.append(accion);
    }

    tarjeta.append(cerrar);
    contenedor.appendChild(tarjeta);

    let temporizador = setTimeout(
      () => quitarToast(tarjeta),
      config.duracion || 4200
    );
    tarjeta.addEventListener("mouseenter", () => clearTimeout(temporizador));
    tarjeta.addEventListener("mouseleave", () => {
      temporizador = setTimeout(() => quitarToast(tarjeta), 2600);
    });
  }

  function quitarToast(tarjeta) {
    if (!tarjeta.isConnected) return;
    tarjeta.classList.add("toast-saliendo");
    setTimeout(() => tarjeta.remove(), 200);
  }

  body.addEventListener("toast", (evento) => {
    mostrarToast(evento.detail?.mensaje || "", evento.detail?.tipo || "success");
  });

  // -------------------------------------------------------------------------
  // Barra lateral móvil
  // -------------------------------------------------------------------------
  function abrirSidebar() {
    document.getElementById("sidebar")?.classList.remove("-translate-x-full");
    document.getElementById("sidebar-fondo")?.classList.remove("hidden");
  }

  function cerrarSidebar() {
    document.getElementById("sidebar")?.classList.add("-translate-x-full");
    document.getElementById("sidebar-fondo")?.classList.add("hidden");
  }

  // -------------------------------------------------------------------------
  // Modales
  // -------------------------------------------------------------------------
  function cerrarModal() {
    const modal = document.getElementById("modal");
    if (modal) modal.innerHTML = "";
  }

  function esCampoDeTexto(elemento) {
    if (!elemento) return false;
    const etiqueta = elemento.tagName;
    return (
      etiqueta === "INPUT" ||
      etiqueta === "TEXTAREA" ||
      etiqueta === "SELECT" ||
      elemento.isContentEditable
    );
  }

  // -------------------------------------------------------------------------
  // Refresco del listado y sincronización de stock
  // -------------------------------------------------------------------------
  function parametrosFiltros() {
    const formulario = document.getElementById("filtros");
    const parametros = new URLSearchParams();
    if (!formulario) return parametros;
    new FormData(formulario).forEach((valor, clave) => {
      if (String(valor).trim() !== "") parametros.append(clave, valor);
    });
    return parametros;
  }

  function urlDelListado(parametros) {
    const base = body.dataset.listadoUrl;
    const consulta = parametros.toString();
    return consulta ? base + "?" + consulta : base;
  }

  function refrescarListado(mantenerPagina) {
    if (typeof window.htmx === "undefined") return;
    const parametros = parametrosFiltros();
    if (mantenerPagina) {
      const paginaActual = new URLSearchParams(window.location.search).get("page");
      if (paginaActual) parametros.set("page", paginaActual);
    }
    const url = urlDelListado(parametros);
    window.htmx.ajax("GET", url, { target: "#listado", swap: "innerHTML" });
    window.history.replaceState(null, "", url);
  }

  // -------------------------------------------------------------------------
  // Preferencia de Magic guardada en el navegador
  // -------------------------------------------------------------------------
  const CLAVE_MAGIC = "fabrica-stock.magic";

  function leerMagicGuardado() {
    try {
      const valor = window.localStorage.getItem(CLAVE_MAGIC);
      return valor === "0" || valor === "1" ? valor : null;
    } catch {
      return null;
    }
  }

  function guardarMagic(valor) {
    try {
      window.localStorage.setItem(CLAVE_MAGIC, valor);
    } catch {
      // Navegador sin almacenamiento: Magic sigue funcionando por URL.
    }
  }

  function aplicarMagicGuardado() {
    const entrada = document.getElementById("filtro-magic");
    if (!entrada) return false;

    const enUrl = new URLSearchParams(window.location.search).get("magic");
    if (enUrl === "0" || enUrl === "1") {
      entrada.value = enUrl;
      guardarMagic(enUrl);
      return false;
    }

    const guardado = leerMagicGuardado();
    if (guardado === null || guardado === entrada.value) return false;

    entrada.value = guardado;
    if (!document.getElementById("listado")) return false;
    refrescarListado(true);
    return true;
  }

  function limpiarUrl() {
    if (!document.getElementById("listado")) return;
    const parametros = parametrosFiltros();
    const paginaActual = new URLSearchParams(window.location.search).get("page");
    if (paginaActual) parametros.set("page", paginaActual);
    const url = urlDelListado(parametros);
    if (window.location.pathname + window.location.search !== url) {
      window.history.replaceState(null, "", url);
    }
  }

  function etiquetaEstado(estado) {
    if (estado === "agotado") return "Agotado";
    return "Disponible";
  }

  function pintarEstado(elemento, estado, etiqueta) {
    const estilos = {
      agotado: {
        clase: "bg-rose-600 text-white",
        punto: "bg-white/80",
      },
      disponible: {
        clase: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 ring-inset",
        punto: "bg-emerald-500",
      },
    };
    const estilo = estilos[estado] || estilos.disponible;
    elemento.className =
      "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold " +
      estilo.clase;
    elemento.innerHTML =
      '<span class="size-1.5 rounded-full ' +
      estilo.punto +
      '"></span>' +
      (etiqueta || etiquetaEstado(estado));
  }

  function estadoCumpleFiltro(estado) {
    const filtro = document.getElementById("filtro-estado")?.value || "";
    return !filtro || filtro === estado;
  }

  function resaltarProducto(id) {
    document.querySelectorAll('[data-fila-producto="' + id + '"]').forEach((fila) => {
      if (fila._timerResaltado) {
        clearTimeout(fila._timerResaltado);
        fila._timerResaltado = null;
      }
      fila.style.transition = "background-color 120ms ease";
      fila.style.backgroundColor = "#d1fae5";
      fila._timerResaltado = setTimeout(() => {
        fila.style.transition = "background-color 600ms ease";
        fila.style.backgroundColor = "";
        fila._timerResaltado = setTimeout(() => {
          fila.style.transition = "";
          fila._timerResaltado = null;
        }, 650);
      }, 900);
    });
  }

  function sincronizarStock(datos) {
    if (!datos || !datos.id) return;
    const { id, stock, estado } = datos;

    document.querySelectorAll('[data-disponible="' + id + '"]').forEach((span) => {
      span.textContent = stock;
      const parrafo = span.closest("p");
      if (!parrafo) return;
      parrafo.classList.toggle("text-rose-600", estado !== "disponible");
      parrafo.classList.toggle("text-slate-900", estado === "disponible");
    });

    document.querySelectorAll('[data-unidad="' + id + '"]').forEach((unidad) => {
      unidad.textContent = Number(stock) === 1 ? "ud" : "uds";
    });

    document.querySelectorAll('[data-estado-label="' + id + '"]').forEach((etiqueta) => {
      etiqueta.textContent = datos.estadoEtiqueta || etiquetaEstado(estado);
      etiqueta.classList.toggle("text-rose-500", estado === "agotado");
      etiqueta.classList.toggle("text-slate-400", estado === "disponible");
    });

    document.querySelectorAll('[data-estado="' + id + '"]').forEach((badge) => {
      pintarEstado(badge, estado, datos.estadoEtiqueta);
    });

    resaltarProducto(id);

    // Con Magic activo el orden se congela durante la captura: solo se
    // refresca si la fila deja de pertenecer al filtro de estado activo o si,
    // tras deshacer, debe volver a aparecer en el listado filtrado.
    const filtro = document.getElementById("filtro-estado")?.value || "";
    const sigueVisible = !!document.querySelector(
      '[data-fila-producto="' + id + '"]'
    );
    if (filtro && (!estadoCumpleFiltro(estado) || !sigueVisible)) {
      refrescarListado(true);
    }
  }

  // -------------------------------------------------------------------------
  // Suma de stock en la tabla: confirmación en dos pasos
  // -------------------------------------------------------------------------
  const CANTIDAD_MINIMA = 1;
  const CANTIDAD_MAXIMA = 100000;

  function validarCantidad(entrada) {
    const limpio = (entrada.value || "")
      .replace(/\D+/g, "")
      .replace(/^0+(?=\d)/, "");
    if (!limpio) return { ok: false, mensaje: "Escribe cuántas unidades sumar." };
    const valor = Number(limpio);
    if (valor < CANTIDAD_MINIMA) {
      return { ok: false, mensaje: "La cantidad mínima es 1." };
    }
    if (valor > CANTIDAD_MAXIMA) {
      return { ok: false, mensaje: "El máximo por suma es 100.000." };
    }
    return { ok: true, valor };
  }

  function limpiarErrorSuma(form) {
    const entrada = form?.querySelector("[data-cantidad-sumar]");
    if (!entrada) return;
    entrada.removeAttribute("aria-invalid");
    entrada.style.borderColor = "";
    entrada.style.boxShadow = "";
  }

  function marcarErrorSuma(form, mensaje) {
    const entrada = form?.querySelector("[data-cantidad-sumar]");
    if (!entrada) return;
    mostrarToast(mensaje, "error");
    entrada.setAttribute("aria-invalid", "true");
    entrada.style.borderColor = "#fb7185";
    entrada.style.boxShadow = "0 0 0 4px #ffe4e6";
    entrada.classList.remove("sacudir");
    void entrada.offsetWidth;
    entrada.classList.add("sacudir");
    entrada.focus();
  }

  function cancelarSuma(form) {
    if (!form) return;
    delete form.dataset.confirmando;
    const cantidad = form.querySelector("[data-grupo-cantidad]");
    const grupo = form.querySelector("[data-grupo-confirmacion]");
    grupo?.classList.add("hidden");
    grupo?.classList.remove("flex");
    cantidad?.classList.remove("hidden");
    cantidad?.classList.add("flex");
  }

  function cancelarTodasLasSumas() {
    document
      .querySelectorAll("form[data-sumar-stock][data-confirmando]")
      .forEach(cancelarSuma);
  }

  function pedirConfirmacionSuma(form) {
    if (!form) return;
    const entrada = form.querySelector("[data-cantidad-sumar]");
    const resultado = validarCantidad(entrada);
    if (!resultado.ok) {
      marcarErrorSuma(form, resultado.mensaje);
      return;
    }

    cancelarTodasLasSumas();
    limpiarErrorSuma(form);
    entrada.value = String(resultado.valor);

    const etiqueta = form.querySelector("[data-cantidad-confirmar]");
    if (etiqueta) etiqueta.textContent = resultado.valor;
    form.dataset.confirmando = "1";

    const cantidad = form.querySelector("[data-grupo-cantidad]");
    const grupo = form.querySelector("[data-grupo-confirmacion]");
    cantidad?.classList.add("hidden");
    cantidad?.classList.remove("flex");
    grupo?.classList.remove("hidden");
    grupo?.classList.add("flex");
    grupo?.querySelector("[data-confirmar-suma]")?.focus({ preventScroll: true });
  }

  // Cualquier cantidad, incluida 1 unidad, se confirma en la fila.
  function prepararSuma(form) {
    if (!form) return;
    if (form.classList.contains("htmx-request")) return;
    const entrada = form.querySelector("[data-cantidad-sumar]");
    const resultado = validarCantidad(entrada);
    if (!resultado.ok) {
      marcarErrorSuma(form, resultado.mensaje);
      return;
    }

    cancelarTodasLasSumas();
    limpiarErrorSuma(form);
    entrada.value = String(resultado.valor);

    pedirConfirmacionSuma(form);
  }

  // -------------------------------------------------------------------------
  // Navegación por teclado en los resultados del buscador
  // -------------------------------------------------------------------------
  let indiceResultado = -1;

  function filasResultado() {
    return Array.from(document.querySelectorAll("#listado [data-resultado]"));
  }

  function marcarResultado(indice) {
    const filas = filasResultado();
    filas.forEach((fila, posicion) => {
      if (posicion === indice) {
        fila.style.backgroundColor = "#dbeafe";
        fila.style.boxShadow = "inset 0 0 0 2px #60a5fa";
      } else {
        fila.style.backgroundColor = "";
        fila.style.boxShadow = "";
      }
    });

    indiceResultado = indice >= 0 && indice < filas.length ? indice : -1;
    if (indiceResultado >= 0) {
      filas[indiceResultado].scrollIntoView({ block: "nearest" });
    }
  }

  function sumarResultado(fila) {
    const formulario = fila?.querySelector("form[data-sumar-stock]");
    if (!formulario) return;
    const entrada = formulario.querySelector("[data-cantidad-sumar]");
    const resultado = validarCantidad(entrada);
    if (resultado.ok && resultado.valor === 1) {
      formulario.dataset.sumaTeclado = "1";
    }
    prepararSuma(formulario);
  }

  // -------------------------------------------------------------------------
  // Deshacer una suma desde el aviso
  // -------------------------------------------------------------------------
  function tokenCsrf() {
    try {
      return JSON.parse(body.getAttribute("hx-headers") || "{}")["X-CSRFToken"] || "";
    } catch {
      return "";
    }
  }

  function deshacerSuma(datos) {
    if (!window.htmx || !datos?.deshacerUrl || !datos?.cambio) return;
    window.htmx.ajax("POST", datos.deshacerUrl, {
      source: body,
      swap: "none",
      values: { cambio: datos.cambio },
      headers: { "X-CSRFToken": tokenCsrf() },
    });
  }

  body.addEventListener("stockSumado", (evento) => {
    const datos = evento.detail || {};
    if (!datos.id || !datos.cantidad) return;

    const unidades = Number(datos.cantidad) === 1 ? "1 ud." : datos.cantidad + " uds.";
    const verbo = Number(datos.cantidad) === 1 ? "Se añadió" : "Se añadieron";
    mostrarToast(
      verbo + " " + unidades + " a «" + datos.nombre + "» (total " + datos.stock + ").",
      "success",
      {
        duracion: 8000,
        clave: "suma-" + datos.id,
        accion: datos.cambio
          ? { etiqueta: "Deshacer", alHacer: () => deshacerSuma(datos) }
          : null,
      }
    );
  });

  // -------------------------------------------------------------------------
  // Eventos globales
  // -------------------------------------------------------------------------
  body.addEventListener("click", (evento) => {
    if (!evento.target.closest("form[data-sumar-stock]")) cancelarTodasLasSumas();

    const cantidad = evento.target.closest("[data-cantidad-sumar]");
    if (cantidad) seleccionarCantidad(cantidad);

    if (evento.target.closest("[data-abrir-sidebar]")) {
      abrirSidebar();
      return;
    }
    if (evento.target.closest("[data-cerrar-sidebar]")) {
      cerrarSidebar();
      return;
    }
    if (evento.target.closest("[data-cerrar-modal]")) {
      cerrarModal();
      return;
    }

    const pedir = evento.target.closest("[data-pedir-confirmacion]");
    if (pedir) {
      evento.preventDefault();
      prepararSuma(pedir.closest("form[data-sumar-stock]"));
      return;
    }

    const cancelar = evento.target.closest("[data-cancelar-suma]");
    if (cancelar) {
      const formulario = cancelar.closest("form[data-sumar-stock]");
      cancelarSuma(formulario);
      formulario
        ?.querySelector("[data-cantidad-sumar]")
        ?.focus({ preventScroll: true });
      return;
    }

    const alerta = evento.target.closest(".alerta");
    if (alerta && evento.target.closest("[data-cerrar-alerta]")) {
      alerta.remove();
      return;
    }

    const irTabla = evento.target.closest("[data-ir-tabla]");
    if (irTabla) {
      document
        .getElementById("tabla-productos")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }

  });

  function seleccionarCantidad(entrada) {
    if (!entrada) return;
    entrada.select();
    requestAnimationFrame(() => {
      if (document.activeElement === entrada) entrada.select();
    });
  }

  body.addEventListener("focusin", (evento) => {
    const entrada = evento.target.closest?.("[data-cantidad-sumar]");
    if (entrada) seleccionarCantidad(entrada);
  });

  body.addEventListener("input", (evento) => {
    const entrada = evento.target.closest?.("[data-cantidad-sumar]");
    if (!entrada) return;
    const limpio = entrada.value.replace(/\D+/g, "").slice(0, 9);
    if (entrada.value !== limpio) entrada.value = limpio;
    limpiarErrorSuma(entrada.closest("form[data-sumar-stock]"));
  });

  body.addEventListener("keydown", (evento) => {
    if (
      evento.key === "Enter" &&
      evento.target.matches?.("[data-cantidad-sumar]")
    ) {
      evento.preventDefault();
      prepararSuma(evento.target.closest("form[data-sumar-stock]"));
      return;
    }

    const enBuscador = evento.target.matches?.("#buscador");
    const navegarResultados =
      enBuscador &&
      (evento.key === "ArrowDown" ||
        evento.key === "ArrowUp" ||
        evento.key === "Enter");

    if (navegarResultados) {
      const filas = filasResultado();
      if (!filas.length) return;

      evento.preventDefault();

      if (evento.key === "ArrowDown" || evento.key === "ArrowUp") {
        const paso = evento.key === "ArrowDown" ? 1 : -1;
        let siguiente = indiceResultado + paso;
        if (indiceResultado < 0) siguiente = paso > 0 ? 0 : filas.length - 1;
        marcarResultado(Math.max(0, Math.min(filas.length - 1, siguiente)));
        return;
      }

      if (indiceResultado < 0) {
        // Sin selección: una única coincidencia abre su confirmación; si hay
        // varias, Enter elige la primera para confirmar con otro Enter.
        if (filas.length === 1) sumarResultado(filas[0]);
        else marcarResultado(0);
        return;
      }

      sumarResultado(filas[indiceResultado]);
      return;
    }

    if (evento.key === "Escape") {
      if (indiceResultado >= 0) marcarResultado(-1);
      const formulario = evento.target.closest?.("form[data-sumar-stock]");
      if (formulario?.dataset.confirmando) {
        evento.preventDefault();
        cancelarSuma(formulario);
        formulario
          .querySelector("[data-cantidad-sumar]")
          ?.focus({ preventScroll: true });
        return;
      }
      cerrarModal();
      cerrarSidebar();
    }

    if (
      evento.key === "/" &&
      !esCampoDeTexto(evento.target) &&
      !evento.ctrlKey &&
      !evento.metaKey &&
      !evento.altKey
    ) {
      const buscador = document.getElementById("buscador");
      if (buscador) {
        evento.preventDefault();
        buscador.focus();
        buscador.select();
      }
    }

  });

  body.addEventListener("change", (evento) => {
    if (evento.target.id !== "archivo-stock") return;
    const etiqueta = document.querySelector("[data-nombre-archivo]");
    if (!etiqueta) return;
    const archivo = evento.target.files?.[0];
    etiqueta.textContent = archivo ? archivo.name : "Haz clic para elegir el archivo";
  });

  body.addEventListener("htmx:configRequest", (evento) => {
    const formulario = evento.detail.elt.closest?.("form");
    const entrada = formulario?.querySelector('input[name="cantidad"]');
    if (!entrada) return;

    if (formulario.matches("[data-sumar-stock]")) {
      const resultado = validarCantidad(entrada);
      if (!resultado.ok) {
        evento.preventDefault();
        marcarErrorSuma(formulario, resultado.mensaje);
        return;
      }
      entrada.value = String(resultado.valor);
      evento.detail.parameters.cantidad = String(resultado.valor);
      return;
    }

    const minimo = Number(entrada.min) || 1;
    const maximo = Number(entrada.max) || 100000;
    const actual = parseInt(entrada.value, 10) || minimo;
    const valor = Math.min(maximo, Math.max(minimo, actual));
    entrada.value = valor;
    evento.detail.parameters.cantidad = String(valor);
  });

  body.addEventListener("htmx:afterRequest", (evento) => {
    const formulario = evento.target.closest?.("form[data-sumar-stock]");
    if (!formulario) return;

    const desdeBuscador = formulario.dataset.sumaTeclado === "1";
    delete formulario.dataset.sumaTeclado;
    if (!evento.detail.successful) return;

    const enResultados = !!formulario.closest("[data-resultado]");
    const volverAlBuscador = desdeBuscador || enResultados;

    cancelarSuma(formulario);
    formulario.reset();
    limpiarErrorSuma(formulario);
    requestAnimationFrame(() => {
      if (volverAlBuscador) {
        document.getElementById("buscador")?.focus({ preventScroll: true });
        return;
      }
      if (!formulario.isConnected) return;
      formulario
        .querySelector("[data-cantidad-sumar]")
        ?.focus({ preventScroll: true });
    });
  });

  body.addEventListener("stockCambiado", (evento) => sincronizarStock(evento.detail));

  ["productoGuardado", "refrescarListado"].forEach((nombre) => {
    body.addEventListener(nombre, () => refrescarListado());
  });

  body.addEventListener("htmx:responseError", (evento) => {
    const estado = evento.detail.xhr?.status;
    if (estado === 401) {
      // El middleware responde con HX-Redirect a la pantalla de acceso.
      mostrarToast("Tu sesión expiró. Vuelve a iniciar sesión.", "error");
      return;
    }
    if (estado === 400) {
      mostrarToast("Revisa el valor ingresado antes de guardar.", "error");
    } else if (estado === 403) {
      mostrarToast("La sesión expiró. Recarga la página e inténtalo de nuevo.", "error");
    } else if (estado === 409) {
      // El servidor ya envió el motivo exacto con HX-Trigger.
      return;
    } else {
      mostrarToast("No se pudo completar la acción. Inténtalo de nuevo.", "error");
    }
  });

  body.addEventListener("htmx:sendError", () => {
    mostrarToast("Sin conexión con el servidor.", "error");
  });

  document.addEventListener("htmx:afterSwap", (evento) => {
    const modal = document.getElementById("modal");
    if (modal && modal.contains(evento.target)) {
      const primerCampo = modal.querySelector(
        'input:not([type="hidden"]):not([type="file"]), select, textarea'
      );
      primerCampo?.focus({ preventScroll: true });
    }

    const destino = evento.target;
    if (destino?.id === "listado") {
      marcarResultado(-1);
    } else if (destino?.closest?.("#listado") && indiceResultado >= 0) {
      const filas = filasResultado();
      marcarResultado(Math.min(indiceResultado, filas.length - 1));
    }
  });

  body.addEventListener("htmx:afterSettle", (evento) => {
    const destino = evento.target;
    if (destino && (destino.id === "listado" || destino.closest?.("#listado"))) {
      limpiarUrl();
    }
    // Cierra la barra lateral al navegar en pantallas pequeñas.
    if (window.innerWidth < 1024) cerrarSidebar();
  });

  // -------------------------------------------------------------------------
  // Remisiones: carga del Excel
  // -------------------------------------------------------------------------
  const zonaRemision = document.querySelector("[data-zona-remision]");
  const dropzoneRemision = document.querySelector("[data-dropzone]");
  const entradaRemision = document.querySelector("[data-archivo-remision]");
  const botonRemision = document.querySelector("[data-enviar-remision]");
  const nombreRemision = document.querySelector("[data-nombre-remision]");
  const tituloRemision = document.querySelector("[data-titulo-remision]");
  const estadoRemision = document.querySelector("[data-estado-remision]");

  const ESTADO_REMISION_INICIAL = "Ningún archivo seleccionado.";

  function errorArchivo(archivo) {
    if (!archivo) return ESTADO_REMISION_INICIAL;
    if (!/\.(xls|xlsx)$/i.test(archivo.name)) {
      return "El archivo debe ser .xls o .xlsx.";
    }
    if (archivo.size > 10 * 1024 * 1024) {
      return "El archivo supera el límite de 10 MB.";
    }
    return "";
  }

  function estadoZonaRemision(valor) {
    if (!dropzoneRemision) return;
    if (valor) {
      dropzoneRemision.dataset.estado = valor;
    } else {
      delete dropzoneRemision.dataset.estado;
    }
  }

  function marcarEstadoRemision(mensaje, tono) {
    if (!estadoRemision) return;
    estadoRemision.textContent = mensaje;
    estadoRemision.classList.remove(
      "text-slate-400",
      "text-emerald-700",
      "text-rose-600"
    );
    if (tono === "error") {
      estadoRemision.classList.add("text-rose-600");
    } else if (tono === "ok") {
      estadoRemision.classList.add("text-emerald-700");
    } else {
      estadoRemision.classList.add("text-slate-400");
    }
  }

  function limpiarArchivoRemision() {
    if (nombreRemision) {
      nombreRemision.textContent = "";
      nombreRemision.classList.add("hidden");
      nombreRemision.classList.remove("inline-flex");
    }
    if (tituloRemision) {
      tituloRemision.textContent = "Arrastra el Excel o haz clic para elegirlo";
    }
    estadoZonaRemision("");
  }

  function pintarArchivoRemision(archivo) {
    if (!entradaRemision) return;
    if (!archivo) {
      limpiarArchivoRemision();
      marcarEstadoRemision(ESTADO_REMISION_INICIAL, "neutral");
      return;
    }

    const error = errorArchivo(archivo);
    if (error) {
      entradaRemision.value = "";
      limpiarArchivoRemision();
      marcarEstadoRemision(error, "error");
      mostrarToast(error, "error");
      return;
    }

    if (nombreRemision) {
      nombreRemision.textContent =
        archivo.name + " · " + Math.max(1, Math.round(archivo.size / 1024)) + " KB";
      nombreRemision.classList.remove("hidden");
      nombreRemision.classList.add("inline-flex");
    }
    if (tituloRemision) tituloRemision.textContent = "Archivo listo para previsualizar";
    marcarEstadoRemision(
      "Archivo listo. El stock solo cambia al aplicar la remisión.",
      "ok"
    );
    estadoZonaRemision("listo");
  }

  entradaRemision?.addEventListener("change", () => {
    pintarArchivoRemision(entradaRemision.files?.[0]);
  });

  if (zonaRemision && entradaRemision) {
    ["dragenter", "dragover"].forEach((nombre) => {
      zonaRemision.addEventListener(nombre, (evento) => {
        evento.preventDefault();
        estadoZonaRemision("arrastrando");
      });
    });
    zonaRemision.addEventListener("dragleave", (evento) => {
      evento.preventDefault();
      if (!zonaRemision.contains(evento.relatedTarget)) {
        estadoZonaRemision(entradaRemision.files?.length ? "listo" : "");
      }
    });
    zonaRemision.addEventListener("drop", (evento) => {
      evento.preventDefault();
      const archivo = evento.dataTransfer?.files?.[0];
      if (!archivo) {
        estadoZonaRemision(entradaRemision.files?.length ? "listo" : "");
        return;
      }
      try {
        const transferencia = new DataTransfer();
        transferencia.items.add(archivo);
        entradaRemision.files = transferencia.files;
      } catch {
        estadoZonaRemision("");
        mostrarToast(
          "No se pudo tomar el archivo arrastrado. Haz clic y elígelo.",
          "error"
        );
        return;
      }
      pintarArchivoRemision(archivo);
    });
  }

  document.querySelector("[data-form-remision]")?.addEventListener("submit", (evento) => {
    if (!entradaRemision) return;
    if (!entradaRemision.files?.length) {
      evento.preventDefault();
      marcarEstadoRemision(
        "Selecciona un archivo .xls o .xlsx antes de continuar.",
        "error"
      );
      mostrarToast("Selecciona un archivo .xls o .xlsx.", "error");
      return;
    }
    marcarEstadoRemision("Leyendo el archivo…", "neutral");
    if (botonRemision) {
      botonRemision.textContent = "Leyendo…";
      botonRemision.classList.add("pointer-events-none", "opacity-70");
      botonRemision.setAttribute("aria-disabled", "true");
    }
  });

  body.addEventListener("submit", (evento) => {
    const entrada = evento.target.querySelector?.('input[name="magic"]');
    if (entrada) guardarMagic(entrada.value);
  });

  body.addEventListener("submit", (evento) => {
    const formulario = evento.target.closest?.("[data-confirmar-remision]");
    if (!formulario) return;
    if (!window.confirm(formulario.dataset.confirmarRemision)) {
      evento.preventDefault();
      return;
    }
    if (formulario.dataset.enviando === "1") {
      evento.preventDefault();
      return;
    }
    formulario.dataset.enviando = "1";
    formulario
      .querySelector("button[type='submit']")
      ?.classList.add("pointer-events-none", "opacity-70");
  });

  body.addEventListener("submit", (evento) => {
    const formulario = evento.target.closest?.("[data-confirmar]");
    if (!formulario) return;
    if (!window.confirm(formulario.dataset.confirmar)) {
      evento.preventDefault();
    }
  });

  // Triple verificación al guardar cambios en el formulario de producto (htmx).
  const PASOS_TRIPLE = [
    "Guardar cambios (1/3): ¿confirmas los cambios de stock?",
    "Guardar cambios (2/3): revisa que el stock sea el correcto.",
    "Guardar cambios (3/3): última confirmación, se guardará ahora.",
  ];

  body.addEventListener("htmx:confirm", (evento) => {
    const formulario = evento.detail?.elt?.closest?.("[data-confirmar-triple]");
    if (!formulario) return;
    for (const paso of PASOS_TRIPLE) {
      if (!window.confirm(paso)) {
        evento.preventDefault();
        return;
      }
    }
  });

  window.addEventListener("DOMContentLoaded", () => {
    if (!aplicarMagicGuardado()) limpiarUrl();
  });
})();
