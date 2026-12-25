/* KapıdaRota (E02) – Bütünleşik Ön Yüz Uygulaması (10 Zorunlu Modül + 5 Rapor + Bonuslar) */

const ROUTE_COLORS = ["#0f766e", "#2563eb", "#d97706", "#9333ea", "#dc2626", "#0891b2", "#4f46e5", "#059669"];

const state = {
  user: null,
  demoUsers: [],
  ortoolsAvailable: false,
  currentView: "dashboard",
  activeCharts: [],
  activeMaps: [],
  selectedPlanId: null,
  driverPhoneMode: false,
};

function toast(msg) {
  const area = document.getElementById("toastArea");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  area.appendChild(el);
  setTimeout(() => el.remove(), 3600);
}

async function api(url, options = {}) {
  const res = await fetch(url, options);
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
  if (!res.ok) {
    throw new Error(data.detail || `İstek hatası (${res.status})`);
  }
  return data;
}

function cleanupVisuals() {
  state.activeCharts.forEach((c) => { try { c.destroy(); } catch {} });
  state.activeCharts = [];
  state.activeMaps.forEach((m) => { try { m.remove(); } catch {} });
  state.activeMaps = [];
}

function fmtTL(val) {
  return `${Number(val || 0).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} TL`;
}

function statusPill(st) {
  const map = {
    DELIVERED: ["pill-green", "Teslim Edildi"],
    PARTIAL: ["pill-amber", "Kısmi Teslim"],
    FAILED: ["pill-red", "Başarısız"],
    RESCHEDULED: ["pill-blue", "Ertesi Güne Aktarıldı"],
    IN_TRANSIT: ["pill-blue", "Sürücü Yolda"],
    PLANNED: ["pill-blue", "Rotalandı"],
    PENDING: ["pill-gray", "Bekliyor"],
    UYGUN: ["pill-green", "Uygun"],
    KISITLI: ["pill-amber", "Kısıtlı (%85+)"],
    DOLU: ["pill-red", "Dolu / Kapalı"],
  };
  const [cls, lbl] = map[st] || ["pill-gray", st];
  return `<span class="pill ${cls}">${lbl}</span>`;
}

function applyRoleNav() {
  const role = state.user?.role || "MANAGER";
  document.querySelectorAll(".nav-item").forEach((el) => {
    const allowed = (el.dataset.roles || "").split(",");
    el.classList.toggle("hidden", !allowed.includes(role));
  });
  const canManage = ["MANAGER", "DISPATCHER"].includes(role);
  const rb = document.getElementById("resetEmptyBtn");
  const db = document.getElementById("restoreDemoBtn");
  if (rb) rb.style.display = canManage ? "inline-flex" : "none";
  if (db) db.style.display = canManage ? "inline-flex" : "none";
}

function getAllowedDefaultView(role) {
  if (role === "CUSTOMER") return "customer";
  if (role === "DRIVER") return "driver";
  return "dashboard";
}

async function initAuth() {
  const data = await api("/api/auth/me");
  state.user = data.user;
  state.demoUsers = data.demo_users;
  state.ortoolsAvailable = data.ortools_available;

  const sel = document.getElementById("roleSwitcher");
  sel.innerHTML = state.demoUsers
    .map((u) => `<option value="${u.username}" ${u.username === state.user.username ? "selected" : ""}>${u.full_name} [${u.role}]</option>`)
    .join("");
  applyRoleNav();
}

async function navigate(view) {
  const role = state.user?.role || "MANAGER";
  const navEl = document.querySelector(`.nav-item[data-view="${view}"]`);
  if (!navEl || navEl.classList.contains("hidden")) {
    view = getAllowedDefaultView(role);
  }
  state.currentView = view;
  window.location.hash = view;

  document.querySelectorAll(".nav-item").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
  const titles = {
    dashboard: "Dashboard – Operasyon Özeti (8 KPI)",
    customer: "Müşteri Sipariş Oluşturma ve Canlı Takip [Öğrenci A]",
    slots: "Slot Yönetimi, Kapasite Hesabı ve Doluluk Isı Haritası [Öğrenci A]",
    fleet: "Araç, Sürücü ve Depo Yönetimi [Öğrenci A]",
    distance: "Mesafe ve Süre Matrisi (Haversine & OSRM) [Öğrenci B]",
    vrp: "Rotalama Motoru (NN, Clarke–Wright, 2-opt, OR-Tools) [Öğrenci B]",
    map: "Harita Üzerinde Rota Gösterimi ve Elle Düzenleme [Öğrenci B]",
    driver: "Sürücü Mobil Teslimat Ekranı & Dijital İmza [Öğrenci A]",
    otif: "Teslimat Performansı ve OTIF Analizi [Öğrenci A]",
    scenarios: "Senaryo Analizi – Filo Büyüklüğü ve Slot Politikası [Ortak]",
    reports: "Zorunlu Rapor Merkezi (Rapor 1–5) & CSV Dışa Aktarma",
    settings: "Dinamik Parametre Ayarları & Savunma CSV Yükleyici",
  };
  document.getElementById("pageTitle").textContent = titles[view] || "KapıdaRota";
  document.getElementById("sidebar").classList.remove("open");

  cleanupVisuals();
  const root = document.getElementById("mainContent");
  root.innerHTML = `<div class="card">Veriler yükleniyor...</div>`;

  try {
    const loaders = {
      dashboard: renderDashboard,
      customer: renderCustomer,
      slots: renderSlots,
      fleet: renderFleet,
      distance: renderDistance,
      vrp: renderVRP,
      map: renderRouteMap,
      driver: renderDriver,
      otif: renderOTIF,
      scenarios: renderScenarios,
      reports: renderReports,
      settings: renderSettings,
    };
    await (loaders[view] || renderDashboard)(root);
  } catch (err) {
    root.innerHTML = `<div class="alert alert-danger">Hata: ${err.message}</div>`;
  }
}

/* ==================== 1. DASHBOARD ==================== */
async function renderDashboard(root) {
  const data = await api("/api/dashboard");
  const k = data.kpis;
  const hm = data.heatmap;

  root.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card" title="Bugünün 5 slotundaki toplam sipariş sayısı">
        <div class="kpi-label">1. Bugünkü Sipariş Sayısı</div>
        <div class="kpi-value">${k.today_orders}</div>
        <div class="kpi-sub">Tarih: ${data.target_date}</div>
      </div>
      <div class="kpi-card" title="Onaylı rotaların toplam km ve kullanılan aktif araç sayısı">
        <div class="kpi-label">2. Planlanan Toplam Mesafe & Araç</div>
        <div class="kpi-value">${k.planned_total_km} km</div>
        <div class="kpi-sub">Aktif Araç: <strong>${k.vehicles_used}</strong> · ZP İhlali: ${k.tw_violations_today}</div>
      </div>
      <div class="kpi-card" title="Rota doluluk = max(hacim kullanımı, ağırlık kullanımı)">
        <div class="kpi-label">3. Ortalama Araç Doluluğu</div>
        <div class="kpi-value">%${k.avg_utilization_pct}</div>
        <div class="kpi-sub">max(Hacim, Ağırlık) ortalaması</div>
      </div>
      <div class="kpi-card" title="(km*km_maliyet + sürücü_saati*ücret + sabit_maliyet) / sipariş">
        <div class="kpi-label">4. Sipariş Başına Maliyet</div>
        <div class="kpi-value">${fmtTL(k.cost_per_order_tl)}</div>
        <div class="kpi-sub">Onaylı günlük dağılım</div>
      </div>
      <div class="kpi-card" title="OTIF = Zamanında ve Eksiksiz / Toplam Deneme (Son 7 Gün)">
        <div class="kpi-label">5. OTIF & Zamanında (Son 7 Gün)</div>
        <div class="kpi-value">%${k.otif_7d_pct}</div>
        <div class="kpi-sub">Zamanında Teslim: <strong>%${k.on_time_7d_pct}</strong></div>
      </div>
      <div class="kpi-card" title="İlk denemede eksiksiz teslim oranı">
        <div class="kpi-label">6. İlk Denemede Başarı</div>
        <div class="kpi-value">%${k.first_attempt_7d_pct}</div>
        <div class="kpi-sub">Son 7 günlük teslimatlar</div>
      </div>
      <div class="kpi-card" title="Gerçekleşen varış - Planlanan varış ortalaması">
        <div class="kpi-label">7. Ort. Varış Sapması</div>
        <div class="kpi-value">${k.avg_arrival_deviation_min > 0 ? "+" : ""}${k.avg_arrival_deviation_min} dk</div>
        <div class="kpi-sub">Planlanan–Gerçekleşen fark</div>
      </div>
      <div class="kpi-card" title="Bugünkü teslimatı biten / sahada kalan durak sayısı">
        <div class="kpi-label">8. Canlı Rota Durumu</div>
        <div class="kpi-value">${k.completed_stops} / ${k.completed_stops + k.remaining_stops}</div>
        <div class="kpi-sub">Tamamlanan: ${k.completed_stops} · Kalan: ${k.remaining_stops}</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3 class="card-title">Bugünkü Slot Dağılımı ve Kapasite</h3></div>
        <div class="chart-wrap"><canvas id="dashSlotChart"></canvas></div>
      </div>
      <div class="card">
        <div class="card-header"><h3 class="card-title">Son 7 Gün Başarısızlık Nedenleri</h3></div>
        <div class="chart-wrap"><canvas id="dashFailChart"></canvas></div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <h3 class="card-title">Son 7 Gün Slot Doluluk Isı Haritası (Uyarı Eşiği: %${hm.warning_threshold_pct})</h3>
        <button class="btn btn-outline btn-sm" onclick="navigate('slots')">Slot Yönetimine Git →</button>
      </div>
      ${buildHeatmapTableHtml(hm)}
    </div>
  `;

  state.activeCharts.push(
    new Chart(document.getElementById("dashSlotChart"), {
      type: "bar",
      data: {
        labels: data.slot_distribution.map((s) => s.slot_label),
        datasets: [
          { label: "Rezerve Sipariş", data: data.slot_distribution.map((s) => s.reserved_count), backgroundColor: "#0f766e" },
          { label: "Slot Kapasitesi", data: data.slot_distribution.map((s) => s.capacity), backgroundColor: "#cbd5e1" },
        ],
      },
      options: { responsive: true, maintainAspectRatio: false },
    })
  );

  const reasons = data.failure_reasons_7d || [];
  if (reasons.length) {
    state.activeCharts.push(
      new Chart(document.getElementById("dashFailChart"), {
        type: "doughnut",
        data: {
          labels: reasons.map((r) => r.reason),
          datasets: [{ data: reasons.map((r) => r.count), backgroundColor: ["#dc2626", "#f59e0b", "#2563eb", "#7c3aed", "#0891b2"] }],
        },
        options: { responsive: true, maintainAspectRatio: false },
      })
    );
  } else {
    document.getElementById("dashFailChart").parentElement.innerHTML =
      `<div class="alert alert-info" style="margin-top:80px;text-align:center">Son 7 günde kayıtlı başarısız teslimat bulunmuyor.</div>`;
  }
}

function buildHeatmapTableHtml(hm) {
  const cols = hm.slot_labels || [];
  let html = `<div class="table-wrap"><table><thead><tr><th>Tarih</th>`;
  cols.forEach((c) => { html += `<th>${c}</th>`; });
  html += `</tr></thead><tbody>`;
  hm.dates.forEach((d) => {
    const rowSlots = hm.rows[d] || [];
    html += `<tr><td><strong>${d}</strong></td>`;
    cols.forEach((lbl) => {
      const s = rowSlots.find((x) => x.slot_label === lbl);
      if (!s) { html += `<td>-</td>`; return; }
      let cls = "heat-low";
      if (s.utilization_pct >= 100 || s.is_closed) cls = "heat-full";
      else if (s.utilization_pct >= hm.warning_threshold_pct) cls = "heat-warn";
      else if (s.utilization_pct >= 55) cls = "heat-mid";
      const fee = s.price_adjustment_tl > 0 ? ` (+${s.price_adjustment_tl}₺)` : s.price_adjustment_tl < 0 ? ` (${s.price_adjustment_tl}₺)` : "";
      html += `<td><div class="heat-cell ${cls}">${s.reserved_count}/${s.capacity} (%${s.utilization_pct})${fee}</div></td>`;
    });
    html += `</tr>`;
  });
  html += `</tbody></table></div>`;
  return html;
}

/* ==================== 2. MÜŞTERİ SİPARİŞ & TAKİP [Öğrenci A] ==================== */
async function renderCustomer(root) {
  const data = await api("/api/customer/catalog");
  let selectedSlotId = (data.slots.find((s) => s.status !== "DOLU") || {}).id || null;
  let customPoint = null;
  const basket = {};
  data.products.slice(0, 3).forEach((p) => { basket[p.id] = 1; });

  root.innerHTML = `
    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3 class="card-title">1. Ürün Sepeti Oluştur</h3><span class="muted small">Tarih: ${data.slot_date}</span></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Ürün</th><th>Koli / Ağırlık</th><th>Fiyat</th><th>Adet</th></tr></thead>
            <tbody id="custProdBody">
              ${data.products.map((p) => `
                <tr>
                  <td><strong>${p.name}</strong> ${p.requires_cold ? '<span class="pill pill-blue">Soğuk</span>' : ''}</td>
                  <td>${p.box_volume} koli · ${p.weight_kg} kg</td>
                  <td>${fmtTL(p.unit_price)}</td>
                  <td><input type="number" min="0" max="20" value="${basket[p.id] || 0}" data-pid="${p.id}" class="prod-qty" style="width:68px" /></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
        <div id="basketSummary" class="alert alert-info" style="margin-top:10px"></div>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">2. Teslimat Adresi & Zaman Dilimi (Slot)</h3></div>
        <div class="form-stack">
          ${state.user.role !== "CUSTOMER" ? `
          <div class="form-row">
            <label>Yeni Müşteri Adı (İsteğe bağlı – boş bırakırsan kayıtlı müşteri kullanılır)
              <input id="custCustomName" placeholder="ör. Müşteri-1 Kötekli" />
            </label>
            <label>Mahalle
              <select id="custCustomNh">
                <option value="Kötekli">Kötekli</option>
                <option value="Kampüs Çevresi">Kampüs Çevresi</option>
                <option value="Orhaniye">Orhaniye</option>
                <option value="Emirbeyazıt">Emirbeyazıt</option>
                <option value="Muslihittin">Muslihittin</option>
                <option value="Karamehmet">Karamehmet</option>
              </select>
            </label>
          </div>` : ""}
          <label>Kayıtlı Adres Seçin (veya aşağıda haritaya tıklayarak yeni konum belirleyin)
            <select id="custAddrSelect">
              ${data.addresses.map((a) => `<option value="${a.id}">${a.neighborhood} – ${a.street_label} (${a.lat.toFixed(4)}, ${a.lon.toFixed(4)})</option>`).join("")}
              <option value="CUSTOM">📍 Haritadan Seçilen Özel Konum</option>
            </select>
          </label>
          <div id="custMap" class="map-box-sm"></div>
          <div class="muted small" id="custMapNote">Haritada Menteşe bölgesine tıklayarak özel teslimat koordinatı seçebilirsiniz.</div>
        </div>

        <h4 style="margin:14px 0 8px">3. Uygun Zaman Dilimi Seçin (Dolu Slot Kapalıdır)</h4>
        <div class="slot-grid" id="custSlotsGrid">
          ${data.slots.map((s) => {
            const isFull = s.status === "DOLU";
            const fillCls = isFull ? "full" : s.status === "KISITLI" ? "warn" : "";
            const feeTxt = s.price_adjustment_tl > 0 ? `+${s.price_adjustment_tl} TL Ek Ücret` : s.price_adjustment_tl < 0 ? `${s.price_adjustment_tl} TL Teşvik İndirimi` : "Standart Ücret";
            return `
              <div class="slot-card ${isFull ? "disabled" : ""} ${s.id === selectedSlotId ? "selected" : ""}" data-sid="${s.id}" data-full="${isFull ? 1 : 0}">
                <div style="display:flex;justify-content:space-between;align-items:center">
                  <strong>${s.slot_label}</strong>
                  ${statusPill(s.status)}
                </div>
                <div class="progress-bar"><div class="progress-fill ${fillCls}" style="width:${Math.min(100, s.utilization_pct)}%"></div></div>
                <div class="small muted">Kalan: ${s.remaining}/${s.capacity} · ${feeTxt}</div>
              </div>
            `;
          }).join("")}
        </div>
        <button class="btn btn-primary" id="submitOrderBtn" style="margin-top:14px;width:100%">Siparişi Onayla ve Slotu Rezerve Et</button>
      </div>
    </div>

    <div class="card">
      <div class="card-header"><h3 class="card-title">Siparişlerim ve Canlı Teslimat Takibi</h3></div>
      ${data.orders.filter((o) => o.eta_notification).map((o) => `
        <div class="alert alert-success">🚚 <strong>${o.order_no}:</strong> ${o.eta_notification}</div>
      `).join("")}
      <div class="table-wrap">
        <table>
          <thead><tr><th>Sipariş No</th><th>Müşteri</th><th>Tarih / Slot</th><th>Adres</th><th>Yük</th><th>Tutar</th><th>Durum</th><th>Tahmini / Gerçek Varış</th></tr></thead>
          <tbody>
            ${!data.orders.length ? `<tr><td colspan="8" class="muted" style="text-align:center;padding:16px">Henüz sipariş bulunmuyor. Yukarıdan ürün ve slot seçerek ilk siparişi oluşturabilirsiniz.</td></tr>` : data.orders.map((o) => `
              <tr>
                <td><strong>${o.order_no}</strong></td>
                <td>${o.customer_name || "-"}</td>
                <td>${o.order_date} · ${o.slot_label}</td>
                <td>${o.neighborhood} (${o.street_label})</td>
                <td>${o.total_boxes} koli / ${o.total_weight_kg} kg</td>
                <td>${fmtTL(o.basket_amount_tl + o.slot_fee_tl)}</td>
                <td>${statusPill(o.status)} ${o.has_signature ? '<span class="pill pill-green">✍️ İmzalı</span>' : ''}</td>
                <td>${o.actual_arrival_hhmm ? `Teslim: <strong>${o.actual_arrival_hhmm}</strong>` : (o.planned_arrival_hhmm ? `Tahmini: ${o.planned_arrival_hhmm}` : "-")}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  function updateBasketSummary() {
    let boxes = 0, kg = 0, tl = 0;
    document.querySelectorAll(".prod-qty").forEach((inp) => {
      const pid = Number(inp.dataset.pid);
      const q = Math.max(0, Number(inp.value || 0));
      basket[pid] = q;
      const p = data.products.find((x) => x.id === pid);
      if (p && q > 0) { boxes += p.box_volume * q; kg += p.weight_kg * q; tl += p.unit_price * q; }
    });
    document.getElementById("basketSummary").innerHTML =
      `Sepet Özeti: <strong>${boxes.toFixed(2)} koli</strong> · <strong>${kg.toFixed(1)} kg</strong> · Ürün Toplamı: <strong>${fmtTL(tl)}</strong>`;
  }
  updateBasketSummary();
  document.querySelectorAll(".prod-qty").forEach((inp) => inp.addEventListener("input", updateBasketSummary));

  document.querySelectorAll(".slot-card").forEach((card) => {
    card.addEventListener("click", () => {
      if (card.dataset.full === "1") return;
      selectedSlotId = Number(card.dataset.sid);
      document.querySelectorAll(".slot-card").forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected");
    });
  });

  // Müşteri adres haritası
  const map = L.map("custMap").setView([data.depot.lat, data.depot.lon], 13);
  state.activeMaps.push(map);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap" }).addTo(map);
  L.marker([data.depot.lat, data.depot.lon]).addTo(map).bindPopup("🏪 Menteşe Market Merkez Depo");
  let customMarker = null;
  map.on("click", (e) => {
    customPoint = e.latlng;
    if (customMarker) map.removeLayer(customMarker);
    customMarker = L.marker([e.latlng.lat, e.latlng.lng]).addTo(map).bindPopup("📍 Seçilen Teslimat Adresi").openPopup();
    document.getElementById("custAddrSelect").value = "CUSTOM";
    document.getElementById("custMapNote").textContent = `Seçilen koordinat: ${e.latlng.lat.toFixed(5)}, ${e.latlng.lng.toFixed(5)}`;
  });

  document.getElementById("submitOrderBtn").addEventListener("click", async () => {
    if (!selectedSlotId) { toast("Lütfen uygun bir zaman dilimi seçin."); return; }
    const items = Object.entries(basket).filter(([, q]) => q > 0).map(([pid, q]) => ({ product_id: Number(pid), quantity: q }));
    if (!items.length) { toast("Sepete en az bir ürün ekleyin."); return; }
    const addrVal = document.getElementById("custAddrSelect").value;
    const customNameInp = document.getElementById("custCustomName");
    const customNhInp = document.getElementById("custCustomNh");
    const payload = { time_slot_id: selectedSlotId, items };
    if (customNameInp && customNameInp.value.trim()) {
      payload.custom_customer_name = customNameInp.value.trim();
      payload.custom_neighborhood = customNhInp ? customNhInp.value : "Kötekli";
      if (customPoint) {
        payload.custom_lat = customPoint.lat;
        payload.custom_lon = customPoint.lng;
      }
    } else if (addrVal === "CUSTOM" && customPoint) {
      payload.custom_lat = customPoint.lat;
      payload.custom_lon = customPoint.lng;
      payload.custom_neighborhood = customNhInp ? customNhInp.value : (customPoint.lat < 37.185 ? "Kötekli" : "Orhaniye");
      payload.custom_street = "Haritadan İşaretlenen Konum";
    } else {
      payload.address_id = Number(addrVal);
    }
    try {
      const res = await api("/api/customer/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      toast(`Sipariş oluşturuldu: ${res.order.order_no}`);
      await renderCustomer(root);
    } catch (e) {
      toast(e.message);
    }
  });
}

/* ==================== 3. SLOT YÖNETİMİ & ISI HARİTASI [Öğrenci A] ==================== */
async function renderSlots(root) {
  const hm = await api("/api/slots/heatmap?days=14");
  const latestDate = hm.dates[hm.dates.length - 1];
  const todaySlots = hm.rows[latestDate] || [];

  root.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">Dinamik Slot Kapasitesi Hesabı ve Eş Zamanlılık Testi</h3>
        <div class="toolbar" style="margin:0">
          <button class="btn btn-primary btn-sm" id="recalcSlotsBtn">Geçmiş Rotalardan Kapasite Hesapla</button>
          <button class="btn btn-accent btn-sm" id="concTestBtn">⚡ 8 Eş Zamanlı Rezervasyon Stres Testi</button>
        </div>
      </div>
      <div class="small muted">Formül: <code>Slot Kapasitesi = floor((Slottaki Araç Sayısı × 120 dk) / Ort. Teslimat Süresi)</code> · Uyarı Eşiği: <strong>%${hm.warning_threshold_pct}</strong></div>
      <div id="slotActionResult" style="margin-top:10px"></div>
    </div>

    <div class="card">
      <div class="card-header"><h3 class="card-title">Bugünkü Slotları Düzenle (${latestDate}) – Ek Ücret / İndirim & Kapasite</h3></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Slot</th><th>Dalga</th><th>Rezerve</th><th>Kapasite</th><th>Ek Ücret / İndirim (TL)</th><th>Durum</th><th>İşlem</th></tr></thead>
          <tbody>
            ${todaySlots.map((s) => `
              <tr>
                <td><strong>${s.slot_label}</strong></td>
                <td>${s.wave_label}</td>
                <td>${s.reserved_count} (%${s.utilization_pct})</td>
                <td><input type="number" id="cap_${s.id}" value="${s.capacity}" min="${s.reserved_count}" style="width:80px" /></td>
                <td><input type="number" step="0.5" id="fee_${s.id}" value="${s.price_adjustment_tl}" style="width:90px" /></td>
                <td>
                  <select id="cls_${s.id}">
                    <option value="0" ${!s.is_closed ? "selected" : ""}>Açık</option>
                    <option value="1" ${s.is_closed ? "selected" : ""}>Kapalı</option>
                  </select>
                </td>
                <td><button class="btn btn-outline btn-sm save-slot-btn" data-sid="${s.id}">Kaydet</button></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-header"><h3 class="card-title">Son 14 Gün Slot Doluluk Isı Haritası</h3></div>
      ${buildHeatmapTableHtml(hm)}
    </div>
  `;

  document.getElementById("recalcSlotsBtn").addEventListener("click", async () => {
    const res = await api("/api/slots/recalculate", { method: "POST" });
    document.getElementById("slotActionResult").innerHTML = `
      <div class="alert alert-success">
        Hesaplandı: <strong>${res.active_vehicles} araç × ${res.slot_duration_min} dk / ${res.avg_delivery_min} dk = ${res.recommended_capacity} sipariş/slot</strong> (${res.updated_slots} slot güncellendi).
      </div>`;
    toast("Slot kapasiteleri güncellendi.");
  });

  document.getElementById("concTestBtn").addEventListener("click", async () => {
    const firstId = todaySlots[0]?.id;
    if (!firstId) return;
    const res = await api(`/api/slots/${firstId}/concurrency-test`, { method: "POST" });
    document.getElementById("slotActionResult").innerHTML = `
      <div class="alert ${res.passed ? "alert-success" : "alert-danger"}">
        <strong>Eş Zamanlı Rezervasyon Kilit Testi:</strong> Kalan 1 kişilik slota aynı anda <strong>${res.threads_launched} iş parçacığı</strong> gönderildi →
        Başarılı: <strong>${res.succeeded}</strong>, Güvenle Reddedilen: <strong>${res.rejected_safely}</strong> (${res.passed ? "BAŞARILI – Çift rezervasyon engellendi" : "BAŞARISIZ"}).
      </div>`;
  });

  document.querySelectorAll(".save-slot-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sid = btn.dataset.sid;
      try {
        await api(`/api/slots/${sid}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            capacity: Number(document.getElementById(`cap_${sid}`).value),
            price_adjustment_tl: Number(document.getElementById(`fee_${sid}`).value),
            is_closed: Number(document.getElementById(`cls_${sid}`).value),
          }),
        });
        toast("Slot güncellendi.");
        await renderSlots(root);
      } catch (e) { toast(e.message); }
    });
  });
}

/* ==================== 4. ARAÇ, SÜRÜCÜ & DEPO YÖNETİMİ [Öğrenci A] ==================== */
async function renderFleet(root) {
  const data = await api("/api/fleet");
  const dep = data.depots[0];

  root.innerHTML = `
    <div class="card">
      <div class="card-header"><h3 class="card-title">Merkez Dağıtım Deposu</h3></div>
      <div class="form-row">
        <label>Depo Adı <input id="depName" value="${dep.name}" /></label>
        <label>Mahalle <input id="depNh" value="${dep.neighborhood}" /></label>
        <label>Enlem <input id="depLat" type="number" step="0.0001" value="${dep.lat}" /></label>
        <label>Boylam <input id="depLon" type="number" step="0.0001" value="${dep.lon}" /></label>
      </div>
      <div class="toolbar" style="margin-top:10px">
        <input id="depAddr" value="${dep.address_text}" style="flex:1" />
        <button class="btn btn-primary btn-sm" id="saveDepotBtn">Depo Bilgisini Güncelle</button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3 class="card-title">Soğutmalı Filo Araçları (${data.vehicles.length})</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Plaka</th><th>Model</th><th>Koli / kg</th><th>km / Sabit TL</th><th>Durum</th></tr></thead>
            <tbody>
              ${data.vehicles.map((v) => `
                <tr>
                  <td><strong>${v.plate_code}</strong></td>
                  <td>${v.model_label}</td>
                  <td>${v.capacity_boxes} koli · ${v.capacity_weight_kg} kg</td>
                  <td>${v.cost_per_km} ₺/km · ${v.daily_fixed_cost} ₺</td>
                  <td>${v.is_active ? '<span class="pill pill-green">Aktif</span>' : '<span class="pill pill-gray">Pasif</span>'}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
        <h4 style="margin:12px 0 6px">Yeni Araç Ekle</h4>
        <div class="form-row">
          <input id="vPlate" placeholder="48 MM 107" />
          <input id="vModel" placeholder="Panelvan M3" />
          <input id="vBox" type="number" placeholder="Koli (60)" value="60" />
          <input id="vKg" type="number" placeholder="Ağırlık (600)" value="600" />
          <input id="vKmCost" type="number" step="0.5" value="7.5" />
          <input id="vFix" type="number" value="820" />
        </div>
        <button class="btn btn-primary btn-sm" id="addVehBtn" style="margin-top:8px">+ Araç Ekle</button>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Sürücüler (${data.drivers.length})</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Kod</th><th>Ad / Vardiya</th><th>Saat Ücreti</th><th>Atanan Araç</th></tr></thead>
            <tbody>
              ${data.drivers.map((d) => `
                <tr>
                  <td><strong>${d.code}</strong></td>
                  <td>${d.alias_name} <span class="muted small">(${d.shift_type})</span></td>
                  <td>${fmtTL(d.hourly_wage)}/sa</td>
                  <td>${d.vehicle_plate || '<span class="muted">Yedek</span>'}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
        <h4 style="margin:12px 0 6px">Yeni Sürücü Ekle</h4>
        <div class="form-row">
          <input id="dCode" placeholder="DRV-09" />
          <input id="dName" placeholder="Sürücü-09" />
          <input id="dWage" type="number" value="185" />
          <select id="dShift"><option value="TAM_GUN">TAM_GUN</option><option value="SABAH">SABAH</option><option value="AKSAM">AKSAM</option></select>
        </div>
        <button class="btn btn-primary btn-sm" id="addDrvBtn" style="margin-top:8px">+ Sürücü Ekle</button>
      </div>
    </div>
  `;

  document.getElementById("saveDepotBtn").addEventListener("click", async () => {
    await api(`/api/depots/${dep.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: document.getElementById("depName").value,
        neighborhood: document.getElementById("depNh").value,
        lat: Number(document.getElementById("depLat").value),
        lon: Number(document.getElementById("depLon").value),
        address_text: document.getElementById("depAddr").value,
      }),
    });
    toast("Depo bilgileri güncellendi.");
  });

  document.getElementById("addVehBtn").addEventListener("click", async () => {
    try {
      await api("/api/vehicles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          plate_code: document.getElementById("vPlate").value,
          model_label: document.getElementById("vModel").value,
          capacity_boxes: Number(document.getElementById("vBox").value),
          capacity_weight_kg: Number(document.getElementById("vKg").value),
          cost_per_km: Number(document.getElementById("vKmCost").value),
          daily_fixed_cost: Number(document.getElementById("vFix").value),
        }),
      });
      toast("Yeni araç eklendi.");
      await renderFleet(root);
    } catch (e) { toast(e.message); }
  });

  document.getElementById("addDrvBtn").addEventListener("click", async () => {
    try {
      await api("/api/drivers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: document.getElementById("dCode").value,
          alias_name: document.getElementById("dName").value,
          hourly_wage: Number(document.getElementById("dWage").value),
          shift_type: document.getElementById("dShift").value,
        }),
      });
      toast("Yeni sürücü eklendi.");
      await renderFleet(root);
    } catch (e) { toast(e.message); }
  });
}

/* ==================== 5. MESAFE MATRİSİ & OSRM [Öğrenci B] ==================== */
async function renderDistance(root, wave = "SABAH") {
  const data = await api(`/api/distance-matrix?wave_label=${wave}&limit=10`);

  root.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">Haversine × Yol Dolanma Katsayısı (k = ${data.detour_factor}) Mesafe ve Süre Matrisi</h3>
        <div class="toolbar" style="margin:0">
          <select id="dmWave">
            <option value="SABAH" ${wave === "SABAH" ? "selected" : ""}>Sabah Dalgası</option>
            <option value="OGLE" ${wave === "OGLE" ? "selected" : ""}>Öğle Dalgası</option>
            <option value="AKSAM" ${wave === "AKSAM" ? "selected" : ""}>Akşam Dalgası</option>
          </select>
          <button class="btn btn-primary btn-sm" id="dmReloadBtn">Matrisi Yenile</button>
          <button class="btn btn-accent btn-sm" id="osrmBtn">🛣️ Bonus: OSRM Karşılaştır</button>
        </div>
      </div>
      <div class="small muted">Dalga Ortalama Hızı: <strong>${data.speed_kmh} km/sa</strong> · Veritabanında Kayıtlı Çift: <strong>${data.stored_pairs_count}</strong></div>
      <div class="table-wrap" style="margin-top:10px">
        <table>
          <thead><tr><th>Nokta</th>${data.nodes.map((n, idx) => `<th>${idx === 0 ? "DEPO" : n.label.slice(-5)}</th>`).join("")}</tr></thead>
          <tbody>
            ${data.nodes.map((n, i) => `
              <tr>
                <td><strong>${i === 0 ? "DEPO" : n.label.slice(-5)}</strong> <span class="muted small">(${n.neighborhood})</span></td>
                ${data.distance_km[i].map((d, j) => `<td>${d.toFixed(2)} km<div class="muted small">${data.travel_min[i][j].toFixed(1)} dk</div></td>`).join("")}
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
    <div id="osrmArea"></div>
  `;

  document.getElementById("dmReloadBtn").addEventListener("click", async () => {
    const w = document.getElementById("dmWave").value;
    await renderDistance(root, w);
    toast(`${w} dalgası mesafe matrisi güncellendi.`);
  });

  document.getElementById("osrmBtn").addEventListener("click", async () => {
    const w = document.getElementById("dmWave").value;
    const cmp = await api(`/api/distance-matrix/osrm-compare?wave_label=${w}`);
    document.getElementById("osrmArea").innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Haversine × ${cmp.detour_factor} vs Gerçek Yol Mesafesi (${cmp.source})</h3><span class="pill pill-blue">Ortalama Sapma: %${cmp.avg_diff_pct}</span></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Çıkış</th><th>Hedef</th><th>Mahalle</th><th>Haversine × k (km)</th><th>Karayolu (km)</th><th>Fark (km)</th><th>Fark (%)</th></tr></thead>
            <tbody>
              ${cmp.pairs.map((p) => `
                <tr><td>${p.from_label}</td><td>${p.to_label}</td><td>${p.neighborhood}</td><td>${p.haversine_km}</td><td><strong>${p.road_km}</strong></td><td>${p.diff_km}</td><td>%${p.diff_pct}</td></tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;
  });
}

/* ==================== 6. ROTALAMA MOTORU (VRP) [Öğrenci B] ==================== */
async function renderVRP(root) {
  const dash = await api("/api/dashboard");
  const defaultDate = dash.target_date;
  const existing = await api(`/api/vrp/plans?plan_date=${defaultDate}`);

  root.innerHTML = `
    <div class="card">
      <div class="card-header"><h3 class="card-title">Kapasiteli ve Zaman Pencereli Araç Rotalama (CVRPTW) Çalıştır</h3></div>
      <div class="toolbar">
        <label class="small">Tarih:
          <select id="vrpDate">${dash.available_dates.map((d) => `<option value="${d}" ${d === defaultDate ? "selected" : ""}>${d}</option>`).join("")}</select>
        </label>
        <label class="small">Dalga:
          <select id="vrpWave">
            <option value="SABAH">Sabah Dalgası (10:00–14:00)</option>
            <option value="OGLE">Öğle Dalgası (14:00–18:00)</option>
            <option value="AKSAM">Akşam Dalgası (18:00–20:00)</option>
            <option value="TUM_GUN">Tüm Gün</option>
          </select>
        </label>
        <label class="small" style="display:flex;align-items:center;gap:5px">
          <input type="checkbox" id="vrpOrtools" ${state.ortoolsAvailable ? "checked" : ""} /> Bonus: OR-Tools Karşılaştırması
        </label>
        <button class="btn btn-primary" id="runVrpBtn">🧭 Tüm Yöntemleri Çalıştır ve Karşılaştır</button>
      </div>
      <div id="vrpLiveResult"></div>
    </div>

    <div class="card">
      <div class="card-header"><h3 class="card-title">Kayıtlı Rota Planları (${defaultDate})</h3></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>ID</th><th>Dalga</th><th>Algoritma</th><th>Sipariş</th><th>Araç</th><th>Toplam km</th><th>Doluluk</th><th>Maliyet</th><th>Sipariş Başı</th><th>ZP İhlali</th><th>Durum</th><th>İşlem</th></tr></thead>
          <tbody>
            ${existing.plans.map((p) => `
              <tr>
                <td>#${p.id}</td>
                <td>${p.wave_label}</td>
                <td><strong>${p.algorithm}</strong></td>
                <td>${p.total_orders}</td>
                <td>${p.vehicles_used}</td>
                <td>${Number(p.total_km).toFixed(2)} km</td>
                <td>%${(Number(p.avg_utilization) * 100).toFixed(1)}</td>
                <td>${fmtTL(p.total_cost_tl)}</td>
                <td>${fmtTL(p.cost_per_order_tl)}</td>
                <td>${p.tw_violations > 0 ? `<span class="pill pill-red">${p.tw_violations}</span>` : '<span class="pill pill-green">0</span>'}</td>
                <td>${p.is_approved ? '<span class="pill pill-green">Onaylı</span>' : '<span class="pill pill-gray">Taslak</span>'}</td>
                <td>
                  <button class="btn btn-outline btn-sm open-map-btn" data-pid="${p.id}">Harita</button>
                  ${!p.is_approved ? `<button class="btn btn-primary btn-sm approve-plan-btn" data-pid="${p.id}">Onayla</button>` : ""}
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  document.getElementById("runVrpBtn").addEventListener("click", async () => {
    const plan_date = document.getElementById("vrpDate").value;
    const wave_label = document.getElementById("vrpWave").value;
    const include_ortools = document.getElementById("vrpOrtools").checked;
    const area = document.getElementById("vrpLiveResult");
    area.innerHTML = `<div class="alert alert-info">Rotalama motoru çalışıyor...</div>`;
    try {
      const res = await api("/api/vrp/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan_date, wave_label, algorithms: ["NN", "CW", "CW_2OPT"], include_ortools }),
      });
      const cmp = res.comparison;
      const nnKm = (cmp.find((x) => x.algorithm === "NEAREST_NEIGHBOUR") || cmp[0]).total_km || 1;
      const cwItem = cmp.find((x) => x.algorithm.startsWith("CLARKE_WRIGHT"));
      area.innerHTML = `
        <h4 style="margin:10px 0 8px">Yöntem Karşılaştırma Sonuçları (${plan_date} · ${wave_label})</h4>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Yöntem</th><th>Araç</th><th>Toplam km</th><th>NN'e Göre Fark</th><th>Ort. Doluluk</th><th>Toplam Maliyet</th><th>Sipariş Başı</th><th>ZP İhlali</th><th>Süre</th><th>İşlem</th></tr></thead>
            <tbody>
              ${cmp.map((c) => {
                const diffPct = ((c.total_km - nnKm) / nnKm * 100).toFixed(1);
                return `
                  <tr>
                    <td><strong>${c.algorithm}</strong></td>
                    <td>${c.vehicles_used}</td>
                    <td><strong>${c.total_km} km</strong></td>
                    <td>${Number(diffPct) <= 0 ? `<span class="pill pill-green">${diffPct}%</span>` : `+${diffPct}%`}</td>
                    <td>%${c.avg_utilization_pct}</td>
                    <td>${fmtTL(c.total_cost_tl)}</td>
                    <td>${fmtTL(c.cost_per_order_tl)}</td>
                    <td>${c.tw_violations}</td>
                    <td>${c.solve_time_ms} ms</td>
                    <td>
                      <button class="btn btn-outline btn-sm open-map-btn" data-pid="${c.plan_id}">Haritada Aç</button>
                      <button class="btn btn-primary btn-sm approve-plan-btn" data-pid="${c.plan_id}">Onayla</button>
                    </td>
                  </tr>
                `;
              }).join("")}
            </tbody>
          </table>
        </div>
        ${cwItem && cwItem.rejected_merges.length ? `
          <div class="alert alert-warn" style="margin-top:10px">
            <strong>Clarke–Wright Reddedilen Birleştirmeler (İlk 5):</strong>
            ${cwItem.rejected_merges.slice(0, 5).map((rm) => `<code>${rm.stop_i}↔${rm.stop_j}</code> (Tasarruf: ${rm.saving_km} km, Neden: <strong>${rm.reason}</strong>)`).join(" · ")}
          </div>` : ""}
      `;
      bindPlanButtons(root);
    } catch (e) {
      area.innerHTML = `<div class="alert alert-danger">${e.message}</div>`;
    }
  });

  bindPlanButtons(root);
}

function bindPlanButtons(root) {
  root.querySelectorAll(".open-map-btn").forEach((b) => {
    b.addEventListener("click", () => {
      state.selectedPlanId = Number(b.dataset.pid);
      navigate("map");
    });
  });
  root.querySelectorAll(".approve-plan-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      const res = await api(`/api/vrp/plans/${b.dataset.pid}/approve`, { method: "POST" });
      const info = (res.assigned_drivers || []).join(", ");
      toast(info ? `Plan #${b.dataset.pid} onaylandı ve gönderildi: ${info}` : `Rota planı #${b.dataset.pid} onaylandı.`);
      await renderVRP(root);
    });
  });
}

/* ==================== 7. HARİTA & ELLE ROTA DÜZENLEME [Öğrenci B] ==================== */
async function renderRouteMap(root) {
  const plansData = await api("/api/vrp/plans");
  const fleet = await api("/api/fleet");
  let pid = state.selectedPlanId || (plansData.plans.find((p) => p.is_approved) || plansData.plans[0])?.id;
  if (!pid) { root.innerHTML = `<div class="alert alert-warn">Henüz kayıtlı rota planı yok.</div>`; return; }

  const detail = await api(`/api/vrp/plans/${pid}`);
  const routes = detail.routes;

  root.innerHTML = `
    <div class="card">
      <div class="toolbar" style="margin:0">
        <label class="small">Plan Seç:
          <select id="mapPlanSel">
            ${plansData.plans.map((p) => `<option value="${p.id}" ${p.id === pid ? "selected" : ""}>#${p.id} · ${p.plan_date} · ${p.wave_label} · ${p.algorithm} (${Number(p.total_km).toFixed(1)} km)</option>`).join("")}
          </select>
        </label>
        <span class="pill pill-blue">Toplam: ${Number(detail.plan.total_km).toFixed(2)} km</span>
        <span class="pill pill-green">Maliyet: ${fmtTL(detail.plan.total_cost_tl)}</span>
        <span class="pill ${detail.plan.tw_violations > 0 ? "pill-red" : "pill-green"}">ZP İhlali: ${detail.plan.tw_violations}</span>
        <button class="btn btn-primary btn-sm" id="mapApproveBtn">${detail.plan.is_approved ? "✅ Onaylı Plan" : "Planı Onayla ve Sürücüye Gönder"}</button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3 class="card-title">Muğla Menteşe Rotaları (Leaflet + OpenStreetMap)</h3></div>
        <div id="routeLeafletMap" class="map-box"></div>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Elle Durak Taşıma & Anlık Kısıt Kontrolü</h3></div>
        <div class="form-row">
          <label>Taşınacak Durak (Sipariş)
            <select id="moveStopSel">
              ${routes.flatMap((r) => r.stops.map((s) => `<option value="${s.order_id}|${r.id}">Rota ${r.route_index} (#${s.stop_sequence}) – ${s.order_no} (${s.neighborhood}, ${s.slot_label})</option>`)).join("")}
            </select>
          </label>
          <label>Hedef Rota
            <select id="moveTargetRoute">
              ${routes.map((r) => `<option value="${r.id}">Rota ${r.route_index} – ${r.plate_code} (%${r.utilization_pct} dolu)</option>`).join("")}
            </select>
          </label>
          <label>Hedef Sıra
            <input type="number" id="moveTargetPos" value="1" min="1" />
          </label>
        </div>
        <button class="btn btn-primary btn-sm" id="moveStopBtn" style="margin-top:10px">Durağı Taşı ve Kısıtları Yeniden Hesapla</button>
        <div id="moveWarnBox" style="margin-top:10px"></div>

        <h4 style="margin:14px 0 8px">Rota Özetleri ve Araç/Sürücü Ataması</h4>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Rota</th><th>Araç / Sürücü</th><th>Durak</th><th>Doluluk</th><th>Mesafe</th><th>Maliyet</th><th>ZP İhlali</th></tr></thead>
            <tbody>
              ${routes.map((r, idx) => `
                <tr>
                  <td><span class="pill" style="background:${ROUTE_COLORS[idx % ROUTE_COLORS.length]};color:#fff">Rota ${r.route_index}</span></td>
                  <td><strong>${r.plate_code}</strong><div class="muted small">${r.driver_name}</div></td>
                  <td>${r.total_stops}</td>
                  <td>%${r.utilization_pct} <div class="muted small">${r.total_boxes}/${r.capacity_boxes} koli</div></td>
                  <td>${Number(r.total_km).toFixed(2)} km</td>
                  <td>${fmtTL(r.total_cost_tl)}</td>
                  <td>${r.tw_violations > 0 ? `<span class="pill pill-red">${r.tw_violations}</span>` : '<span class="pill pill-green">0</span>'}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  const map = L.map("routeLeafletMap").setView([detail.depot.lat, detail.depot.lon], 13);
  state.activeMaps.push(map);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap" }).addTo(map);
  L.circleMarker([detail.depot.lat, detail.depot.lon], { radius: 9, color: "#0f172a", fillColor: "#f59e0b", fillOpacity: 1 })
    .addTo(map)
    .bindPopup(`<strong>🏪 ${detail.depot.name}</strong>`);

  const allLatLngs = [[detail.depot.lat, detail.depot.lon]];
  routes.forEach((r, idx) => {
    const color = ROUTE_COLORS[idx % ROUTE_COLORS.length];
    const pts = [[detail.depot.lat, detail.depot.lon]];
    r.stops.forEach((st) => {
      pts.push([st.lat, st.lon]);
      allLatLngs.push([st.lat, st.lon]);
      L.circleMarker([st.lat, st.lon], { radius: 6, color, fillColor: color, fillOpacity: 0.85 })
        .addTo(map)
        .bindPopup(`<strong>Rota ${r.route_index} · Durak #${st.stop_sequence}</strong><br/>${st.order_no} (${st.neighborhood})<br/>Slot: ${st.slot_label}<br/>Varış: ${st.planned_arrival_hhmm} (${st.tw_feasible ? "Uygun" : "İHLAL"})`);
    });
    pts.push([detail.depot.lat, detail.depot.lon]);
    L.polyline(pts, { color, weight: 4, opacity: 0.8 }).addTo(map);
  });
  if (allLatLngs.length > 1) map.fitBounds(allLatLngs, { padding: [25, 25] });

  document.getElementById("mapPlanSel").addEventListener("change", (e) => {
    state.selectedPlanId = Number(e.target.value);
    renderRouteMap(root);
  });

  document.getElementById("mapApproveBtn").addEventListener("click", async () => {
    const res = await api(`/api/vrp/plans/${pid}/approve`, { method: "POST" });
    const info = (res.assigned_drivers || []).join(", ");
    toast(info ? `Plan #${pid} onaylandı ve gönderildi: ${info}` : `Plan #${pid} onaylandı.`);
    await renderRouteMap(root);
  });

  document.getElementById("moveStopBtn").addEventListener("click", async () => {
    const [oid, srcRid] = document.getElementById("moveStopSel").value.split("|").map(Number);
    const tgtRid = Number(document.getElementById("moveTargetRoute").value);
    const pos = Number(document.getElementById("moveTargetPos").value);
    try {
      const res = await api("/api/routes/move-stop", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ order_id: oid, source_route_id: srcRid, target_route_id: tgtRid, target_position: pos }),
      });
      if (res.warnings.length) {
        toast(res.warnings.join(" "));
      } else {
        toast("Durak taşındı, tüm kapasite ve zaman penceresi kısıtları uygun!");
      }
      await renderRouteMap(root);
    } catch (e) { toast(e.message); }
  });
}

/* ==================== 8. SÜRÜCÜ MOBİL EKRANI [Öğrenci A] ==================== */
async function renderDriver(root, driverIdOverride = null) {
  const qs = driverIdOverride ? `?driver_id_override=${driverIdOverride}` : "";
  const data = await api(`/api/driver/my-route${qs}`);

  root.innerHTML = `
    <div class="toolbar">
      ${state.user.role !== "DRIVER" ? `
        <label class="small">Sürücü Seç:
          <select id="drvSwitchSel">${data.all_drivers.map((d) => `<option value="${d.id}" ${d.id === data.driver.id ? "selected" : ""}>${d.alias_name}</option>`).join("")}</select>
        </label>` : `<span class="pill pill-blue">Sürücü Koruması Aktif: Yalnızca kendi rotanızı görüyorsunuz</span>`}
      <button class="btn btn-outline btn-sm" id="phoneToggleBtn">${state.driverPhoneMode ? "🖥️ Geniş Görünüm" : "📱 Telefon Önizleme (390px)"}</button>
    </div>

    <div class="driver-shell ${state.driverPhoneMode ? "phone-frame" : ""}">
      <div class="card" style="background:linear-gradient(135deg,#0f766e,#0369a1);color:#fff">
        <div style="font-weight:800;font-size:16px">${data.driver.alias_name}</div>
        <div class="small" style="opacity:0.9">Tarih: ${data.plan_date} · Toplam Rota: ${data.routes.length}</div>
      </div>

      ${!data.routes.length ? `<div class="alert alert-warn">${data.has_draft_plans ? "Taslak rota planı var ama henüz onaylanmadı! Önce <strong>Rotalama Motoru</strong> veya <strong>Harita</strong> ekranından <em>'Planı Onayla'</em> butonuna basın." : "Bugün için bu sürücüye atanmış onaylı rota bulunmuyor."}</div>` : ""}
      ${data.routes.map((r) => `
        <div class="card">
          <div class="card-header">
            <h4 class="card-title">🚐 ${r.plate_code} · ${r.wave_label} Dalgası</h4>
            <span class="pill pill-blue">${r.stops.length} Durak · ${Number(r.total_km).toFixed(1)} km</span>
          </div>
          ${r.stops.map((st) => {
            const isDone = ["DELIVERED", "PARTIAL"].includes(st.order_status);
            const isFail = ["FAILED", "RESCHEDULED"].includes(st.order_status);
            return `
              <div class="stop-card ${isDone ? "done" : isFail ? "failed" : ""}">
                <div style="display:flex;justify-content:space-between;align-items:center">
                  <strong>#${st.stop_sequence} · ${st.order_no}</strong>
                  ${statusPill(st.order_status)}
                </div>
                <div class="small" style="margin:4px 0"><strong>${st.neighborhood}</strong> – ${st.street_label}</div>
                <div class="small muted">Slot: <strong>${st.slot_label}</strong> · Plan Varış: <strong>${st.planned_arrival_hhmm}</strong> · ${st.total_boxes} koli (${st.total_weight_kg} kg)</div>

                ${!isDone && !isFail ? `
                  <div style="margin-top:8px;padding-top:8px;border-top:1px solid #e2e8f0">
                    <div class="small muted" style="margin-bottom:4px">✍️ Bonus: Teslimat Kanıtı Dijital İmza (Parmağınızla/Fareyle Çizin):</div>
                    <canvas class="sig-canvas" id="sig_${st.order_id}" width="340" height="100"></canvas>
                    <div class="toolbar" style="margin:8px 0 4px">
                      <button class="btn btn-primary btn-sm drv-act" data-oid="${st.order_id}" data-arr="${st.planned_arrival_min}" data-out="DELIVERED">✅ Teslim Edildi</button>
                      <button class="btn btn-warning btn-sm drv-act" data-oid="${st.order_id}" data-arr="${st.planned_arrival_min}" data-out="PARTIAL">📦 Kısmi</button>
                      <button class="btn btn-danger btn-sm drv-act" data-oid="${st.order_id}" data-arr="${st.planned_arrival_min}" data-out="FAILED">❌ Başarısız</button>
                    </div>
                    <select id="reason_${st.order_id}" class="select-compact" style="width:100%">
                      ${data.failure_reasons.map((fr) => `<option value="${fr.code}">${fr.label}</option>`).join("")}
                    </select>
                  </div>
                ` : `<div class="small muted" style="margin-top:6px">Kayıt: ${st.actual_arrival_hhmm || "-"} ${st.failure_reason ? `(${st.failure_reason})` : ""}</div>`}
              </div>
            `;
          }).join("")}
        </div>
      `).join("")}
    </div>
  `;

  document.getElementById("phoneToggleBtn").addEventListener("click", () => {
    state.driverPhoneMode = !state.driverPhoneMode;
    renderDriver(root, data.driver.id);
  });
  const drvSel = document.getElementById("drvSwitchSel");
  if (drvSel) drvSel.addEventListener("change", () => renderDriver(root, Number(drvSel.value)));

  // İmza kanvaslarını etkinleştir
  document.querySelectorAll(".sig-canvas").forEach((cv) => {
    const ctx = cv.getContext("2d");
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 2;
    let drawing = false;
    const pos = (e) => {
      const rect = cv.getBoundingClientRect();
      const pt = e.touches ? e.touches[0] : e;
      return { x: (pt.clientX - rect.left) * (cv.width / rect.width), y: (pt.clientY - rect.top) * (cv.height / rect.height) };
    };
    const start = (e) => { drawing = true; const p = pos(e); ctx.beginPath(); ctx.moveTo(p.x, p.y); cv.dataset.signed = "1"; };
    const move = (e) => { if (!drawing) return; e.preventDefault(); const p = pos(e); ctx.lineTo(p.x, p.y); ctx.stroke(); };
    const end = () => { drawing = false; };
    cv.addEventListener("mousedown", start); cv.addEventListener("mousemove", move); window.addEventListener("mouseup", end);
    cv.addEventListener("touchstart", start, { passive: false }); cv.addEventListener("touchmove", move, { passive: false }); cv.addEventListener("touchend", end);
  });

  document.querySelectorAll(".drv-act").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const oid = Number(btn.dataset.oid);
      const out = btn.dataset.out;
      const arr = Number(btn.dataset.arr);
      const cv = document.getElementById(`sig_${oid}`);
      const sig = cv && cv.dataset.signed === "1" ? cv.toDataURL("image/png") : null;
      const reason = document.getElementById(`reason_${oid}`).value;
      const res = await api("/api/driver/deliver", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          order_id: oid,
          outcome: out,
          actual_arrival_min: arr,
          missing_items_count: out === "PARTIAL" ? 1 : 0,
          failure_reason: out === "FAILED" ? reason : null,
          proof_signature_svg: sig,
          auto_reschedule_failed: true,
        }),
      });
      if (res.delivery.rescheduled) {
        toast(`Başarısız teslimat ertesi gün ${res.delivery.rescheduled.slot_label} slotuna otomatik aktarıldı!`);
      } else {
        toast(`Teslimat kaydedildi: ${out}`);
      }
      await renderDriver(root, data.driver.id);
    });
  });
}

/* ==================== 9. TESLİMAT PERFORMANSI & OTIF [Öğrenci A] ==================== */
async function renderOTIF(root, qs = "") {
  const data = await api(`/api/analytics/otif${qs}`);
  const s = data.summary;

  root.innerHTML = `
    <div class="card">
      <div class="toolbar" style="margin:0">
        <select id="otifSlot"><option value="">Tüm Slotlar</option>${data.filters.slots.map((x) => `<option value="${x}">${x}</option>`).join("")}</select>
        <select id="otifNh"><option value="">Tüm Mahalleler</option>${data.filters.neighborhoods.map((x) => `<option value="${x}">${x}</option>`).join("")}</select>
        <select id="otifDrv"><option value="">Tüm Sürücüler</option>${data.filters.drivers.map((x) => `<option value="${x.id}">${x.alias_name}</option>`).join("")}</select>
        <button class="btn btn-primary btn-sm" id="otifFilterBtn">Filtrele</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Toplam Teslimat Denemesi</div><div class="kpi-value">${s.total_attempts}</div></div>
      <div class="kpi-card"><div class="kpi-label">Zamanında Teslim (On-Time)</div><div class="kpi-value">%${s.on_time_rate_pct}</div></div>
      <div class="kpi-card"><div class="kpi-label">Eksiksiz Teslim (In-Full)</div><div class="kpi-value">%${s.in_full_rate_pct}</div></div>
      <div class="kpi-card"><div class="kpi-label">OTIF Oranı</div><div class="kpi-value" style="color:var(--primary)">%${s.otif_rate_pct}</div></div>
      <div class="kpi-card"><div class="kpi-label">İlk Denemede Başarı</div><div class="kpi-value">%${s.first_attempt_success_rate_pct}</div></div>
      <div class="kpi-card"><div class="kpi-label">Ort. Varış Sapması</div><div class="kpi-value">${s.avg_arrival_deviation_min} dk</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3 class="card-title">Slot Bazında OTIF ve Zamanında Teslim</h3></div>
        <div class="chart-wrap"><canvas id="otifSlotChart"></canvas></div>
      </div>
      <div class="card">
        <div class="card-header"><h3 class="card-title">Başarısızlık Nedenleri Dağılımı</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Neden Kodu</th><th>Adet</th><th>Pay (%)</th></tr></thead>
            <tbody>${s.failure_reasons.map((r) => `<tr><td><strong>${r.reason}</strong></td><td>${r.count}</td><td>%${r.share_pct}</td></tr>`).join("")}</tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header"><h3 class="card-title">Rota Bazında Planlanan–Gerçekleşen Varış Sapması (Son 20 Rota)</h3></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Rota ID</th><th>Tarih</th><th>Sürücü</th><th>Ölçülen Durak</th><th>Ort. Sapma (dk)</th><th>Maks. Gecikme (dk)</th></tr></thead>
          <tbody>
            ${data.route_deviations.slice(0, 20).map((rd) => `
              <tr><td>#${rd.route_id}</td><td>${rd.order_date}</td><td>${rd.driver_name}</td><td>${rd.stops_measured}</td><td>${rd.avg_deviation_min} dk</td><td>${rd.max_delay_min} dk</td></tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  state.activeCharts.push(
    new Chart(document.getElementById("otifSlotChart"), {
      type: "bar",
      data: {
        labels: data.by_slot.map((x) => x.group),
        datasets: [
          { label: "OTIF (%)", data: data.by_slot.map((x) => x.otif_pct), backgroundColor: "#0f766e" },
          { label: "Zamanında (%)", data: data.by_slot.map((x) => x.on_time_pct), backgroundColor: "#2563eb" },
        ],
      },
      options: { responsive: true, maintainAspectRatio: false, scales: { y: { min: 0, max: 100 } } },
    })
  );

  document.getElementById("otifFilterBtn").addEventListener("click", () => {
    const p = new URLSearchParams();
    const sl = document.getElementById("otifSlot").value;
    const nh = document.getElementById("otifNh").value;
    const dr = document.getElementById("otifDrv").value;
    if (sl) p.set("slot_label", sl);
    if (nh) p.set("neighborhood", nh);
    if (dr) p.set("driver_id", dr);
    renderOTIF(root, p.toString() ? `?${p.toString()}` : "");
  });
}

/* ==================== 10. SENARYO ANALİZİ [Ortak] ==================== */
async function renderScenarios(root) {
  root.innerHTML = `
    <div class="card">
      <div class="card-header"><h3 class="card-title">4 Haftalık Geçmiş Veri Üzerinde Senaryo Simülasyonu</h3></div>
      <div class="toolbar">
        <label class="small">Akşam Slotu Kayma Oranı (%): <input type="number" id="scShift" value="25" min="0" max="60" style="width:75px" /></label>
        <label class="small">Akşam Ek Ücreti (TL): <input type="number" id="scFee" value="29.90" step="1" style="width:85px" /></label>
        <label class="small">Dönem (Gün): <input type="number" id="scDays" value="28" min="7" max="28" style="width:70px" /></label>
        <button class="btn btn-primary" id="runScBtn">🧪 Senaryoları Çalıştır</button>
      </div>
      <div id="scOutput"><div class="alert alert-info">Simülasyon çalıştırılıyor (28 günlük veri üzerinde 4–8 araç ve slot politikası)...</div></div>
    </div>
  `;

  async function execScenario() {
    const out = document.getElementById("scOutput");
    out.innerHTML = `<div class="alert alert-info">Simülasyon hesaplanıyor...</div>`;
    const data = await api("/api/scenarios/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        evening_shift_rate: Number(document.getElementById("scShift").value) / 100.0,
        evening_surcharge_tl: Number(document.getElementById("scFee").value),
        lookback_days: Number(document.getElementById("scDays").value),
      }),
    });

    out.innerHTML = `
      <div class="alert alert-success"><strong>Karar Destek Önerisi:</strong> ${data.recommendation}</div>
      ${!data.fleet_scenarios.length ? "" : `
      <div class="grid-2">
        <div>
          <h4>1. Filo Büyüklüğü Karşılaştırması (4–8 Araç)</h4>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Filo</th><th>Toplam km</th><th>Toplam Maliyet</th><th>Sipariş Başı</th><th>ZP İhlali</th><th>Doluluk</th></tr></thead>
              <tbody>
                ${data.fleet_scenarios.map((f) => `
                  <tr>
                    <td><strong>${f.label}</strong></td>
                    <td>${f.total_km} km</td>
                    <td>${fmtTL(f.total_cost_tl)}</td>
                    <td><strong>${fmtTL(f.cost_per_order_tl)}</strong></td>
                    <td>${f.tw_violations > 0 ? `<span class="pill pill-red">${f.tw_violations}</span>` : '<span class="pill pill-green">0</span>'}</td>
                    <td>%${f.avg_utilization_pct}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
        <div class="chart-wrap"><canvas id="scFleetChart"></canvas></div>
      </div>

      <h4 style="margin-top:16px">2. Akşam Slotu Ek Ücret Politikası Karşılaştırması</h4>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Politika</th><th>Toplam km</th><th>Dağıtım Maliyeti</th><th>Sipariş Başı</th><th>ZP İhlali</th><th>Doluluk</th><th>Ek Slot Geliri</th><th>Net Maliyet</th></tr></thead>
          <tbody>
            ${data.slot_policy_scenarios.map((p) => `
              <tr>
                <td><strong>${p.policy}</strong></td>
                <td>${p.total_km} km</td>
                <td>${fmtTL(p.total_cost_tl)}</td>
                <td>${fmtTL(p.cost_per_order_tl)}</td>
                <td>${p.tw_violations}</td>
                <td>%${p.avg_utilization_pct}</td>
                <td>${fmtTL(p.surcharge_revenue_tl)}</td>
                <td><strong>${fmtTL(p.net_cost_tl)}</strong></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
      `}
    `;

    cleanupVisuals();
    if (data.fleet_scenarios.length) {
      state.activeCharts.push(
        new Chart(document.getElementById("scFleetChart"), {
          type: "bar",
          data: {
            labels: data.fleet_scenarios.map((f) => `${f.fleet_size} Araç`),
            datasets: [
              { label: "Sipariş Başı Maliyet (TL)", data: data.fleet_scenarios.map((f) => f.cost_per_order_tl), backgroundColor: "#0f766e", yAxisID: "y" },
              { label: "ZP İhlali (Adet)", data: data.fleet_scenarios.map((f) => f.tw_violations), backgroundColor: "#dc2626", yAxisID: "y1" },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
              y: { position: "left", title: { display: true, text: "TL / Sipariş" } },
              y1: { position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "İhlal Sayısı" } },
            },
          },
        })
      );
    }
  }

  document.getElementById("runScBtn").addEventListener("click", execScenario);
  await execScenario();
}

/* ==================== 11. RAPOR MERKEZİ (1–5) ==================== */
async function renderReports(root, activeNo = 1) {
  const data = await api(`/api/reports/${activeNo}`);

  root.innerHTML = `
    <div class="card">
      <div class="toolbar" style="margin:0">
        ${[
          [1, "Rapor 1: Günlük Rota Planı [B]"],
          [2, "Rapor 2: Yöntem Karşılaştırma [B]"],
          [3, "Rapor 3: Teslimat Performansı [A]"],
          [4, "Rapor 4: Filo Kullanımı [A]"],
          [5, "Rapor 5: Senaryo Analizi [A+B]"],
        ].map(([no, lbl]) => `
          <button class="btn ${no === activeNo ? "btn-primary" : "btn-outline"} btn-sm rep-tab" data-no="${no}">${lbl}</button>
        `).join("")}
        <a class="btn btn-accent btn-sm" href="/api/reports/${activeNo}/export.csv">⬇️ CSV / Excel İndir</a>
      </div>
    </div>

    <div class="card">
      <div class="card-header"><h3 class="card-title">${data.title}</h3><span class="muted small">Kayıt: ${data.rows.length}</span></div>
      <div class="table-wrap">
        <table>
          <thead><tr>${data.columns.map((c) => `<th>${c}</th>`).join("")}</tr></thead>
          <tbody>
            ${data.rows.slice(0, 120).map((r) => `<tr>${data.columns.map((c) => `<td>${r[c] ?? ""}</td>`).join("")}</tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  document.querySelectorAll(".rep-tab").forEach((b) => {
    b.addEventListener("click", () => renderReports(root, Number(b.dataset.no)));
  });
}

/* ==================== 12. AYARLAR & SAVUNMA CSV YÜKLEYİCİ ==================== */
async function renderSettings(root) {
  const data = await api("/api/parameters");

  root.innerHTML = `
    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Dinamik Sistem Parametreleri (Koda Gömülü Sabit Yoktur)</h3>
          <button class="btn btn-primary btn-sm" id="saveParamsBtn">Parametreleri Kaydet</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Parametre</th><th>Değer</th><th>Birim</th></tr></thead>
            <tbody>
              ${data.parameters.map((p) => `
                <tr>
                  <td><strong>${p.label}</strong><div class="muted small">${p.description}</div></td>
                  <td><input type="number" step="0.05" class="param-inp" data-key="${p.key}" value="${p.value}" style="width:95px" /></td>
                  <td>${p.unit}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Savunma Canlı CSV Yükleme ve Rotalama Testi</h3>
          <a class="btn btn-outline btn-sm" href="/api/csv/sample">⬇️ 6 Duraklı Referans CSV İndir</a>
        </div>
        <p class="small muted">Savunmada verilen yeni CSV dosyasını (<code>order_no, customer, neighborhood, lat, lon, boxes, weight_kg, slot_start, slot_end</code>) yükleyerek anında mesafe matrisi ve tüm VRP algoritmalarını çalıştırabilirsiniz.</p>
        <div class="toolbar">
          <input type="file" id="csvFileInp" accept=".csv,.txt" />
          <button class="btn btn-primary btn-sm" id="uploadCsvBtn">CSV Yükle ve Çöz</button>
        </div>
        <div id="csvResultArea"></div>
      </div>
    </div>
  `;

  document.getElementById("saveParamsBtn").addEventListener("click", async () => {
    const updates = {};
    document.querySelectorAll(".param-inp").forEach((inp) => {
      updates[inp.dataset.key] = Number(inp.value);
    });
    await api("/api/parameters", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ updates }),
    });
    toast("Parametreler güncellendi! Tüm hesaplamalar yeni değerleri kullanacaktır.");
  });

  document.getElementById("uploadCsvBtn").addEventListener("click", async () => {
    const fileInp = document.getElementById("csvFileInp");
    if (!fileInp.files.length) { toast("Lütfen bir CSV dosyası seçin."); return; }
    const fd = new FormData();
    fd.append("file", fileInp.files[0]);
    const area = document.getElementById("csvResultArea");
    area.innerHTML = `<div class="alert alert-info">CSV işleniyor ve rotalanıyor...</div>`;
    try {
      const res = await api("/api/csv/upload?include_ortools=true", { method: "POST", body: fd });
      area.innerHTML = `
        <div class="alert alert-success"><strong>${res.stop_count} durak</strong> çözüldü (k_dolanma=${res.detour_factor}, hız=${res.speed_kmh} km/sa).</div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Algoritma</th><th>Araç</th><th>Toplam km</th><th>Maliyet</th><th>Doluluk</th><th>ZP İhlali</th><th>Rota Dizilimi</th></tr></thead>
            <tbody>
              ${res.solutions.map((s) => `
                <tr>
                  <td><strong>${s.algorithm}</strong></td>
                  <td>${s.vehicles_used}</td>
                  <td><strong>${s.total_km} km</strong></td>
                  <td>${fmtTL(s.total_cost_tl)}</td>
                  <td>%${s.avg_utilization_pct}</td>
                  <td>${s.tw_violations}</td>
                  <td class="small">${s.routes.map((r) => `R${r.route_index}: [${r.stops.map((x) => `${x.order_no}(${x.planned_arrival_hhmm})`).join("→")}]`).join("<br/>")}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      `;
    } catch (e) {
      area.innerHTML = `<div class="alert alert-danger">${e.message}</div>`;
    }
  });
}

/* ==================== BAŞLATMA & OLAYLAR ==================== */
document.addEventListener("DOMContentLoaded", async () => {
  await initAuth();

  document.querySelectorAll(".nav-item").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.preventDefault();
      navigate(el.dataset.view);
    });
  });

  document.getElementById("roleSwitcher").addEventListener("change", async (e) => {
    const data = await api("/api/auth/switch-role", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: e.target.value }),
    });
    state.user = data.user;
    applyRoleNav();
    toast(`Aktif kullanıcı: ${state.user.full_name} (${state.user.role})`);
    navigate(getAllowedDefaultView(state.user.role));
  });

  document.getElementById("resetEmptyBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/system/reset-empty", { method: "POST" });
      state.selectedPlanId = null;
      toast(res.message);
      await navigate("customer");
    } catch (e) { toast(e.message); }
  });

  document.getElementById("restoreDemoBtn").addEventListener("click", async () => {
    try {
      toast("4 haftalık örnek veri geri yükleniyor...");
      const res = await api("/api/system/restore-demo", { method: "POST" });
      state.selectedPlanId = null;
      toast(res.message);
      await navigate("dashboard");
    } catch (e) { toast(e.message); }
  });

  document.getElementById("menuToggle").addEventListener("click", () => {
    document.getElementById("sidebar").classList.toggle("open");
  });

  const modal = document.getElementById("loginModal");
  document.getElementById("openLoginBtn").addEventListener("click", () => modal.classList.remove("hidden"));
  document.getElementById("closeLoginBtn").addEventListener("click", () => modal.classList.add("hidden"));
  document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: document.getElementById("loginUser").value,
          password: document.getElementById("loginPass").value,
        }),
      });
      state.user = res.user;
      document.getElementById("roleSwitcher").value = state.user.username;
      applyRoleNav();
      modal.classList.add("hidden");
      toast(`Hoş geldiniz, ${state.user.full_name}`);
      navigate(getAllowedDefaultView(state.user.role));
    } catch (err) { toast(err.message); }
  });

  const initialHash = (window.location.hash || "").replace("#", "") || getAllowedDefaultView(state.user.role);
  await navigate(initialHash);
});
