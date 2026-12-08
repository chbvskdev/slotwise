"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const escapeHTML = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const esc = escapeHTML;
let csrf = null,
  currency = "USD",
  today = "",
  timezone = "",
  current = "overview",
  calendarStart = "",
  toastTimer,
  renderVersion = 0;
const statusName = {
  confirmed: "Confirmed",
  completed: "Completed",
  cancelled: "Cancelled",
  no_show: "No-show",
};
const money = (v) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 2 }).format(
    v / 100,
  );
const dateLabel = (v) =>
  new Date(v.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
  });
const dateLong = (v) =>
  new Date(v.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
    year: "numeric",
  });
const localISO = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const shift = (v, n) => {
  const d = new Date(v + "T12:00:00");
  d.setDate(d.getDate() + n);
  return localISO(d);
};
const timeLabel = (v) => v.slice(11, 16);
const statusBadge = (v) => `<span class="status ${esc(v)}">${esc(statusName[v] || v)}</span>`;
async function api(path, method = "GET", data) {
  const options = { method, headers: { Accept: "application/json" } };
  if (data !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  if (csrf && method !== "GET") options.headers["X-CSRF-Token"] = csrf;
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || "Request failed.");
    error.status = response.status;
    throw error;
  }
  return result;
}
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 4500);
}
function heading(title, subtitle, right = "") {
  return `<div class="page-heading"><div><h1>${esc(title)}</h1><p>${esc(subtitle)}</p></div>${right}</div>`;
}
function showModal(title) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = "";
  $("#modal").showModal();
  return $("#modal-body");
}
function closeModal() {
  if ($("#modal").open) $("#modal").close();
}
async function bookingWidget(root, admin = false, onDone = null) {
  const info = await api("/api/public/services");
  currency = info.currency;
  today = info.today;
  timezone = info.timezone;
  if ($("#public-tz")) $("#public-tz").textContent = timezone;
  if (!info.services.length) {
    root.innerHTML = '<div class="empty">No services are currently available.</div>';
    return;
  }
  root.innerHTML = `<form class="booking-form">
    <label>Service
      <select name="service_id">
        ${info.services
          .map(
            (s) =>
              `<option value="${s.id}">${esc(s.name)} · ${
                s.duration
              } min · ${esc(money(s.price))}</option>`,
          )
          .join("")}
      </select>
    </label>
    <label>Date<input name="date" type="date" min="${today}" max="${shift(today, 90)}" value="${today}" required>
    </label>
    <label>Available times <span class="slot-grid" role="group" aria-label="Available times">
      </span>
    </label>
    <div class="two">
      <label>Full name<input name="name" placeholder="Jane Smith" maxlength="100" required autocomplete="name">
      </label>
      <label>Email
        <input
          type="email"
          name="email"
          placeholder="jane@example.com"
          required
          maxlength="254"
          autocomplete="email"
        >
      </label>
    </div>
    <label>Phone (optional)
      <input
        name="phone"
        type="tel"
        maxlength="40"
        placeholder="+1 555 000 0000"
        autocomplete="tel"
      >
    </label>
    <label>Notes (optional)<textarea name="notes" maxlength="500" placeholder="Anything we should know?">
      </textarea>
    </label>
    <button class="primary wide" type="submit" disabled>
      ${admin ? "Create appointment" : "Confirm appointment"}
      <span>→</span>
    </button>
    <p class="error" role="alert">
    </p>
    </form>`;
  const form = $("form", root),
    grid = $(".slot-grid", root),
    submit = $("button[type=submit]", root),
    error = $(".error", root);
  let selected = "",
    request = 0;
  async function loadSlots() {
    const id = ++request;
    selected = "";
    submit.disabled = true;
    error.textContent = "";
    grid.textContent = "Loading times…";
    try {
      const res = await api(
        `/api/public/slots?service_id=${encodeURIComponent(
          form.elements.service_id.value,
        )}&date=${encodeURIComponent(form.elements.date.value)}`,
      );
      if (id !== request) return;
      grid.innerHTML = res.slots.length
        ? res.slots
            .map(
              (s) =>
                `<button type="button" data-slot="${esc(s)}" aria-pressed="false">${timeLabel(s)}</button>`,
            )
            .join("")
        : '<span class="muted">No available times. Choose another date.</span>';
      $$("button", grid).forEach(
        (b) =>
          (b.onclick = () => {
            selected = b.dataset.slot;
            $$("button", grid).forEach((x) => {
              x.classList.toggle("active", x === b);
              x.setAttribute("aria-pressed", String(x === b));
            });
            submit.disabled = false;
          }),
      );
    } catch (e) {
      if (id === request) grid.textContent = e.message;
    }
  }
  form.elements.date.onchange = loadSlots;
  form.elements.service_id.onchange = loadSlots;
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (!selected) return;
    submit.disabled = true;
    error.textContent = "";
    const data = Object.fromEntries(new FormData(form));
    delete data.date;
    data.service_id = Number(data.service_id);
    data.start = selected;
    try {
      const result = await api(
        admin ? "/api/admin/appointments" : "/api/public/book",
        "POST",
        data,
      );
      if (onDone) {
        onDone();
        return;
      }
      root.innerHTML = `<div class="confirmation">
        <div class="confirmation-mark">✓</div>
        <h2>You're booked!</h2>
        <p class="muted">Save your confirmation details.</p>
        <div class="detail-box">
          <strong>${esc(result.service)}</strong>
          <span>${esc(dateLong(result.start))} · ${timeLabel(result.start)}–${timeLabel(result.end)}</span>
          <span>${esc(money(result.price))}</span>
          <small>Reference: ${esc(result.reference)}</small>
        </div>
        <button class="secondary" id="book-again">Book another session</button>
        </div>`;
      $("#book-again", root).onclick = () => bookingWidget(root);
    } catch (e) {
      if (e.status === 409) {
        await loadSlots();
        error.textContent = e.message;
      } else {
        error.textContent = e.message;
        submit.disabled = false;
      }
    }
  };
  await loadSlots();
}
function appointmentTable(items) {
  return items.length
    ? `<div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Customer</th>
            <th>Service</th>
            <th>Date & time</th>
            <th>Status</th>
            <th>Amount</th>
            <th>
            </th>
          </tr>
        </thead>
        <tbody>${items
          .map(
            (a) => `<tr>
            <td>
              <strong>${esc(a.customer)}</strong>
              <small>${esc(a.email)}</small>
            </td>
            <td>${esc(a.service_name)}</td>
            <td>${esc(dateLabel(a.start))}<small>${timeLabel(a.start)} – ${timeLabel(a.end)}</small>
            </td>
            <td>${statusBadge(a.status)}</td>
            <td>${esc(money(a.price))}</td>
            <td>
              <button class="small-button" data-appointment="${a.id}">Details ↗</button>
            </td>
          </tr>`,
          )
          .join("")}</tbody>
      </table>
      </div>`
    : '<div class="empty">No appointments match this view.</div>';
}
function wireAppointments(root, items) {
  $$("[data-appointment]", root).forEach(
    (b) =>
      (b.onclick = () =>
        appointmentDetails(items.find((a) => a.id === Number(b.dataset.appointment)))),
  );
}
function appointmentDetails(a) {
  const root = showModal("Appointment details");
  root.innerHTML = `<div class="form-grid">
    <div class="detail-box">
      <strong>${esc(a.customer)} · ${esc(a.service_name)}</strong>
      <span>${esc(a.email)} ${esc(a.phone)}</span>
      <span>${esc(dateLong(a.start))} · ${timeLabel(a.start)}–${timeLabel(a.end)}</span>
      <span>${esc(money(a.price))} · ${esc(a.reference)}</span>
      <div>${statusBadge(a.status)}</div>${a.notes ? `<p>${esc(a.notes)}</p>` : ""}</div>${
        a.status === "confirmed"
          ? `<form id="reschedule" class="form-grid">
      <label>Reschedule<input name="start" type="datetime-local" step="1800" value="${esc(a.start)}" required>
      </label>
      <button class="secondary" type="submit">Save new time</button>
    </form>
    <div class="form-actions">
      <button class="small-button" data-status="completed">Complete</button>
      <button class="small-button" data-status="no_show">No-show</button>
      <button class="small-button danger" data-status="cancelled">Cancel appointment</button>
    </div>`
          : ""
      }<p class="error" role="alert">
    </p>
    </div>`;
  async function change(data) {
    $$("button", root).forEach((b) => (b.disabled = true));
    try {
      await api(`/api/admin/appointments/${a.id}`, "PATCH", data);
      closeModal();
      toast("Appointment updated.");
      await render(current);
    } catch (e) {
      $(".error", root).textContent = e.message;
      $$("button", root).forEach((b) => (b.disabled = false));
    }
  }
  if ($("#reschedule", root))
    $("#reschedule", root).onsubmit = (e) => {
      e.preventDefault();
      change({ start: e.target.elements.start.value });
    };
  $$("[data-status]", root).forEach(
    (b) =>
      (b.onclick = () => {
        if (b.dataset.status === "cancelled" && !confirm("Cancel this appointment?")) return;
        change({ status: b.dataset.status });
      }),
  );
}
function metrics(data) {
  const s = data.stats;
  return `<div class="metrics">${[
    ["Today’s bookings", s.today, "Scheduled today", "▦"],
    ["Upcoming", s.upcoming, "Confirmed future sessions", "◷"],
    ["Monthly revenue", money(s.revenue), "Completed sessions only", "↗"],
    ["Customers", s.customers, "Total client records", "◎"],
  ]
    .map(
      (x) =>
        `<div class="metric">
          <div class="metric-top">${esc(x[0])}<span class="metric-icon">${x[3]}</span>
          </div>
          <div class="metric-value">${esc(x[1])}</div>
          <small>${esc(x[2])}</small>
          </div>`,
    )
    .join("")}</div>`;
}
async function render(view) {
  current = view;
  const version = ++renderVersion;
  const root = $("#content");
  $$("[data-view]").forEach((b) => b.classList.toggle("selected", b.dataset.view === view));
  $("#breadcrumb").textContent = view[0].toUpperCase() + view.slice(1);
  root.innerHTML = '<div class="empty">Loading workspace…</div>';
  try {
    if (view === "overview") {
      const d = await api("/api/admin/dashboard");
      if (version !== renderVersion) return;
      currency = d.currency;
      today = d.today;
      timezone = d.timezone;
      const max = Math.max(1, ...d.activity.map((x) => x.total));
      root.innerHTML =
        heading(
          "Good to see you.",
          "Here’s what’s happening at your studio today.",
          `<span class="date-tag">▦ ${esc(dateLong(today))}</span>`,
        ) +
        metrics(d) +
        `<div class="overview-grid">
          <section class="panel">
            <div class="panel-head">
              <div>
                <h2>Booking activity</h2>
                <p>Seven-day schedule at a glance</p>
              </div>
              <span class="muted">7 days</span>
            </div>
            <div class="chart">${d.activity
              .map(
                (x) => `<div class="bar-col ${x.day === today ? "today" : ""}">
                <b>${x.total}</b>
                <div class="bar-track">
                  <progress aria-label="${esc(dateLabel(x.day))}" value="${x.total}" max="${max}">
                  </progress>
                </div>
                <span>${esc(dateLabel(x.day))}</span>
              </div>`,
              )
              .join("")}</div>
          </section>
          <section class="panel">
            <div class="panel-head">
              <div>
                <h2>Quick actions</h2>
                <p>Keep your studio running smoothly</p>
              </div>
            </div>
            <div class="quick">
              <button data-quick="new">Create an appointment <span>→</span>
              </button>
              <button data-quick="calendar">Open your calendar <span>→</span>
              </button>
              <button data-quick="services">Manage services <span>→</span>
              </button>
              <button data-quick="export">Export appointments <span>↓</span>
              </button>
            </div>
          </section>
          </div>
          <section class="panel">
          <div class="panel-head">
            <div>
              <h2>Upcoming appointments</h2>
              <p>Your next confirmed sessions</p>
            </div>
            <button class="secondary" data-quick="appointments">View all →</button>
          </div>${appointmentTable(d.upcoming)}</section>`;
      wireAppointments(root, d.upcoming);
      $$("[data-quick]", root).forEach(
        (b) =>
          (b.onclick = () =>
            b.dataset.quick === "new"
              ? newBooking()
              : b.dataset.quick === "export"
                ? location.assign("/api/admin/export")
                : render(b.dataset.quick)),
      );
      return;
    }
    if (view === "appointments") {
      root.innerHTML =
        heading("Appointments", "Manage bookings, changes and appointment history.") +
        `<section class="panel">
          <div class="panel-head">
            <h2>All appointments</h2>
            <a class="secondary" id="export" href="/api/admin/export">↓ Export CSV</a>
          </div>
          <form class="filters" id="filters">
            <label>Search<input name="q" placeholder="Name, email or service">
            </label>
            <label>Status<select name="status">
                <option value="">All statuses</option>${Object.entries(statusName)
                  .map(([k, v]) => `<option value="${k}">${v}</option>`)
                  .join("")}</select>
            </label>
            <label>From<input name="from" type="date">
            </label>
            <label>To<input name="to" type="date">
            </label>
            <button class="primary">Apply</button>
            </form>
            <div id="results">
            </div>
            </section>`;
      const form = $("#filters");
      let request = 0;
      async function load() {
        const id = ++request;
        const query = new URLSearchParams(new FormData(form)).toString();
        try {
          const d = await api("/api/admin/appointments?" + query);
          if (version !== renderVersion || id !== request) return;
          $("#results").innerHTML = appointmentTable(d.appointments);
          wireAppointments($("#results"), d.appointments);
          $("#export").href = "/api/admin/export?" + query;
        } catch (e) {
          if (version === renderVersion) $("#results").textContent = e.message;
        }
      }
      form.onsubmit = (e) => {
        e.preventDefault();
        load();
      };
      await load();
      return;
    }
    if (view === "calendar") {
      if (!calendarStart) {
        const d = new Date(today + "T12:00:00");
        calendarStart = shift(today, -((d.getDay() + 6) % 7));
      }
      const end = shift(calendarStart, 6);
      const d = await api(`/api/admin/appointments?from=${calendarStart}&to=${end}`);
      if (version !== renderVersion) return;
      const items = d.appointments.filter((a) => a.status !== "cancelled");
      root.innerHTML =
        heading("Calendar", "A weekly view of your studio schedule.") +
        `<section class="panel">
          <div class="panel-head">
            <h2>${esc(dateLabel(calendarStart))} – ${esc(dateLabel(end))}</h2>
            <div class="calendar-controls">
              <button class="small-button" id="prev-week" aria-label="Previous week">←</button>
              <button class="small-button" id="current-week">Today</button>
              <button class="small-button" id="next-week" aria-label="Next week">→</button>
            </div>
          </div>
          <div class="calendar-grid">${Array.from({ length: 7 }, (_, i) => {
            const day = shift(calendarStart, i);
            return `<div class="calendar-day ${day === today ? "current" : ""}">
              <h3>${esc(
                new Date(day + "T12:00:00").toLocaleDateString("en-US", {
                  weekday: "short",
                }),
              )} ${esc(dateLabel(day))}</h3>
              ${items
                .filter((a) => a.start.startsWith(day))
                .sort((a, b) => a.start.localeCompare(b.start))
                .map(
                  (a) =>
                    `<button class="calendar-event" data-appointment="${a.id}">
                    <strong>${timeLabel(a.start)} · ${esc(a.customer)}</strong>
                    <small>${esc(a.service_name)}</small>
                    </button>`,
                )
                .join("")}</div>`;
          }).join("")}</div></section>`;
      wireAppointments(root, items);
      $("#prev-week").onclick = () => {
        calendarStart = shift(calendarStart, -7);
        render("calendar");
      };
      $("#next-week").onclick = () => {
        calendarStart = shift(calendarStart, 7);
        render("calendar");
      };
      $("#current-week").onclick = () => {
        calendarStart = "";
        render("calendar");
      };
      return;
    }
    if (view === "customers") {
      const d = await api("/api/admin/customers");
      if (version !== renderVersion) return;
      root.innerHTML =
        heading("Customers", "Your client directory and booking history.") +
        `<section class="panel">
          <div class="panel-head">
            <h2>Client directory · ${d.customers.length}</h2>
          </div>
          <div class="filters">
            <label>Find a customer<input id="customer-search" placeholder="Name, email or phone">
            </label>
          </div>
          <div id="customer-results">
          </div>
          </section>`;
      function list() {
        const q = $("#customer-search").value.toLowerCase();
        const items = d.customers.filter((c) =>
          [c.name, c.email, c.phone].some((v) => v.toLowerCase().includes(q)),
        );
        $("#customer-results").innerHTML = items.length
          ? `<div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Contact</th>
                  <th>Bookings</th>
                  <th>Latest booking</th>
                  <th>Lifetime revenue</th>
                  <th>
                  </th>
                </tr>
              </thead>
              <tbody>${items
                .map(
                  (c) => `<tr>
                  <td>
                    <strong>${esc(c.name)}</strong>
                  </td>
                  <td>${esc(c.email)}<small>${esc(c.phone || "—")}</small>
                  </td>
                  <td>${c.bookings}</td>
                  <td>${c.latest ? esc(dateLabel(c.latest)) : "—"}</td>
                  <td>${esc(money(c.revenue))}</td>
                  <td>
                    <button class="small-button" data-customer="${c.id}">Edit</button>
                  </td>
                </tr>`,
                )
                .join("")}</tbody>
            </table>
            </div>`
          : '<div class="empty">No customers found.</div>';
        $$("[data-customer]", $("#customer-results")).forEach(
          (b) =>
            (b.onclick = () =>
              customerModal(d.customers.find((c) => c.id === Number(b.dataset.customer)))),
        );
      }
      $("#customer-search").oninput = list;
      list();
      return;
    }
    if (view === "services") {
      const d = await api("/api/admin/services");
      if (version !== renderVersion) return;
      root.innerHTML =
        heading(
          "Services",
          "Configure the sessions customers can book.",
          '<button class="primary" id="new-service">＋ Add service</button>',
        ) +
        `<div class="cards">${d.services
          .map(
            (s) => `<section class="panel service-card">
            <span class="metric-icon">◇</span>
            <div>
              <h2>${esc(s.name)}</h2>
              <p>${s.active ? "Available for online booking" : "Hidden from online booking"}</p>
            </div>
            <div class="service-meta">
              <strong>${esc(money(s.price))}</strong>
              <span class="muted">${s.duration} min</span>
            </div>
            <button class="secondary" data-service="${s.id}">Edit service</button>
          </section>`,
          )
          .join("")}</div>`;
      $("#new-service").onclick = () => serviceModal();
      $$("[data-service]", root).forEach(
        (b) =>
          (b.onclick = () =>
            serviceModal(d.services.find((s) => s.id === Number(b.dataset.service)))),
      );
      return;
    }
  } catch (e) {
    if (version !== renderVersion) return;
    if (e.status === 401) {
      showLogin();
      return;
    }
    root.innerHTML = `<div class="empty">${esc(e.message)} <button class="small-button" id="retry">Retry</button>
      </div>`;
    $("#retry").onclick = () => render(view);
  }
}
function serviceModal(s) {
  const root = showModal(s ? "Edit service" : "Add service");
  root.innerHTML = `<form class="form-grid">
    <label>Name<input name="name" maxlength="100" required value="${esc(s?.name || "")}">
    </label>
    <div class="two">
      <label>Duration (minutes)
        <input
          name="duration"
          type="number"
          min="15"
          max="180"
          step="15"
          required
          value="${s?.duration || 30}"
        >
      </label>
      <label>Price (${esc(currency)})
        <input
          name="price"
          type="number"
          min="0"
          max="1000000"
          step="0.01"
          required
          value="${s ? s.price / 100 : 0}"
        >
      </label>
    </div>
    <label>Visibility<select name="active">
        <option value="true" ${s?.active !== 0 ? "selected" : ""}>Available</option>
        <option value="false" ${s?.active === 0 ? "selected" : ""}>Hidden</option>
      </select>
    </label>
    <button class="primary">Save service</button>
    <p class="error" role="alert">
    </p>
    </form>`;
  const form = $("form", root);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const b = $("button", form);
    b.disabled = true;
    const f = Object.fromEntries(new FormData(form));
    try {
      await api("/api/admin/services" + (s ? "/" + s.id : ""), s ? "PATCH" : "POST", {
        name: f.name,
        duration: Number(f.duration),
        price: Math.round(Number(f.price) * 100),
        active: f.active === "true",
      });
      closeModal();
      toast("Service saved.");
      render("services");
    } catch (e) {
      $(".error", form).textContent = e.message;
      b.disabled = false;
    }
  };
}
function customerModal(c) {
  const root = showModal("Edit customer");
  root.innerHTML = `<form class="form-grid">
    <label>Full name<input name="name" maxlength="100" required autocomplete="name" value="${esc(c.name)}">
    </label>
    <label>Email<input name="email" type="email" maxlength="254" required autocomplete="email" value="${esc(c.email)}">
    </label>
    <label>Phone<input name="phone" type="tel" maxlength="40" autocomplete="tel" value="${esc(c.phone || "")}">
    </label>
    <button class="primary">Save customer</button>
    <p class="error" role="alert">
    </p>
    </form>`;
  const form = $("form", root);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const b = $("button", form),
      fields = Object.fromEntries(new FormData(form));
    b.disabled = true;
    try {
      await api(`/api/admin/customers/${c.id}`, "PATCH", {
        name: fields.name,
        email: fields.email,
        phone: fields.phone,
      });
      closeModal();
      toast("Customer updated.");
      render("customers");
    } catch (error) {
      $(".error", form).textContent = error.message;
      b.disabled = false;
    }
  };
}
async function newBooking() {
  const root = showModal("New appointment");
  try {
    await bookingWidget(root, true, () => {
      closeModal();
      toast("Appointment created.");
      render(current);
    });
  } catch (e) {
    root.textContent = e.message;
  }
}
function showLogin() {
  csrf = null;
  $("#workspace").hidden = true;
  $("#login").hidden = false;
  $("#login-form").reset();
}
function showWorkspace() {
  $("#login").hidden = true;
  $("#workspace").hidden = false;
  render("overview");
}
async function boot() {
  if (document.body.dataset.page === "book") {
    try {
      await bookingWidget($("#booking-widget"));
    } catch (e) {
      const root = $("#booking-widget");
      root.innerHTML = `<div class="empty" role="alert">${esc(e.message)}<br>
        <button type="button" class="small-button" id="retry-booking">Try again</button>
        </div>`;
      $("#retry-booking").onclick = () => boot();
    }
    return;
  }
  $("#modal-close").onclick = closeModal;
  $$("[data-view]").forEach((b) => (b.onclick = () => render(b.dataset.view)));
  $("#new-booking").onclick = newBooking;
  $("#logout").onclick = async () => {
    try {
      await api("/api/logout", "POST", {});
      showLogin();
    } catch (e) {
      toast(e.message);
    }
  };
  $("#login-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target,
      b = $("button", f);
    b.disabled = true;
    $("#login-error").textContent = "";
    try {
      const d = await api("/api/login", "POST", { password: f.elements.password.value });
      csrf = d.csrf;
      showWorkspace();
    } catch (e) {
      $("#login-error").textContent = e.message;
    } finally {
      b.disabled = false;
    }
  };
  try {
    const d = await api("/api/session");
    csrf = d.csrf;
    if (csrf) showWorkspace();
    else showLogin();
  } catch (e) {
    showLogin();
    $("#login-error").textContent = e.message;
  }
}
boot();
