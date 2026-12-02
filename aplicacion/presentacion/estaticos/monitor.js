(function () {
  const btnRefrescar = document.getElementById("btn-refrescar-monitor");
  const contenedorNodos = document.getElementById("grid-nodos");
  const spanActualizado = document.getElementById("monitor-actualizado");

  if (!btnRefrescar || !contenedorNodos) return;

  function escaparHtml(texto) {
    return String(texto || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderizarConteos(conteos) {
    const entradas = Object.entries(conteos || {});
    if (!entradas.length) {
      return "<p style='color:#64748b;font-size:0.85rem;'>Sin datos disponibles por el momento.</p>";
    }
    return (
      "<ul style='margin:0.5rem 0 0;padding-left:1.1rem;font-size:0.86rem;'>" +
      entradas.map(([k, v]) => `<li><code>${escaparHtml(k)}</code>: <strong>${escaparHtml(v)}</strong></li>`).join("") +
      "</ul>"
    );
  }

  async function actualizarEstado() {
    btnRefrescar.disabled = true;
    btnRefrescar.textContent = "Consultando nodos...";
    try {
      const resp = await fetch("/monitor/api/estado");
      if (!resp.ok) return;
      const data = await resp.json();
      if (spanActualizado) spanActualizado.textContent = data.actualizado;

      contenedorNodos.innerHTML = data.nodos
        .map((n) => {
          const badge = n.online
            ? '<span class="badge badge-ok">ONLINE</span>'
            : '<span class="badge badge-err">OFFLINE</span>';
          const claseExtra = n.online ? "" : "nodo-offline";
          const detalleHtml = n.error_detalle
            ? `<details class="detalle-tecnico"><summary>Ver detalle técnico</summary><code>${escaparHtml(n.error_detalle)}</code></details>`
            : "";
          const errHtml = n.error
            ? `<div class="aviso-nodo-offline"><strong>Desconectado:</strong> ${escaparHtml(n.error)}${detalleHtml}</div>`
            : "";
          return `
            <div class="tarjeta nodo-card ${claseExtra}">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <h3 style="margin:0;">${escaparHtml(n.nombre)}</h3>
                ${badge}
              </div>
              <p style="margin:0.35rem 0;font-size:0.85rem;color:#64748b;">
                ${escaparHtml(n.motor)}<br>${escaparHtml(n.cobertura)}
              </p>
              <p style="margin:0.4rem 0;">
                <strong>Latencia:</strong> ${escaparHtml(n.latencia_ms)} ms
              </p>
              ${errHtml}
              ${renderizarConteos(n.conteos)}
            </div>
          `;
        })
        .join("");
    } finally {
      btnRefrescar.disabled = false;
      btnRefrescar.textContent = "Actualizar estado ahora";
    }
  }

  btnRefrescar.addEventListener("click", actualizarEstado);
})();
