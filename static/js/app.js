// Developer profile: update these values in one place when needed.
// Use a web URL or a Flask-served path for the photo.
const DEVELOPER_CONFIG = {
  name: "Juber Ansari",
  tagline: "Developed by Juber Ansari",
  photoUrl: "/static/images/juber.jpg",
  socials: {
    linkedin: "https://www.linkedin.com/in/juberansari/",
    github: "https://github.com/juberansari786",
    instagram: "https://www.instagram.com/er_juber_01/"
  }
};

// Chart instances are kept outside application data; the global alias preserves
// the dashboard's public chart registry without serializing Chart.js objects.
const chartInstances = {};
window.wasteCharts = chartInstances;

/* WasteLens client: all operational data is loaded from the Flask API. */
(() => {
  'use strict';

  const state = {
    data: { raw_materials: [], menu_items: [], orders: [], waste_logs: [], daily_reports: [], system_state: {}, ai_analytics: {} },
    activeTab: 'dashboard',
    wasteFilter: 'ALL',
    selectedReportId: null,
    trendDirty: true,
    dashboardDirty: true,
  };

  const BUCKET_META = {
    EXPIRY_WASTE: { label: 'Expiry waste', color: '#dc2626' },
    KITCHEN_OVERPREP: { label: 'Kitchen over-prep', color: '#d97706' },
    PLATE_LEFTOVER: { label: 'Plate leftover', color: '#2563eb' },
  };

  const pageCopy = {
    dashboard: ['Today’s operations', 'AI waste dashboard'],
    inventory: ['Stock room', 'Kitchen inventory'],
    menu: ['Recipe intelligence', 'Menu & recipes'],
    orders: ['Service desk', 'Orders & waste log'],
    reports: ['Night close', 'Daily reports & history'],
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const money = (value) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(Number(value || 0));
  const number = (value, digits = 2) => Number(value || 0).toLocaleString('en-IN', { maximumFractionDigits: digits });
  const safe = (value) => String(value ?? '').replace(/[&<>'"]/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' })[character]);
  const dateText = (date) => date || '—';

  function initDeveloperCard() {
    const loadImage = (id, source, fallback) => {
      const img = document.getElementById(id);
      if (!img) return;
      const showFallback = () => { img.hidden = true; if (fallback) fallback.hidden = false; };
      img.onerror = showFallback;
      img.onload = () => { img.hidden = false; if (fallback) fallback.hidden = true; };
      if (!source || source.startsWith('PASTE_')) { showFallback(); return; }
      img.src = source;
    };
    ['developer-photo', 'developer-chip-photo'].forEach((id) => {
      const img = document.getElementById(id);
      if (img) loadImage(id, DEVELOPER_CONFIG.photoUrl, img.nextElementSibling);
    });
    const nameElement = $('#developer-name');
    const taglineElement = $('#developer-tagline');
    if (nameElement) nameElement.textContent = DEVELOPER_CONFIG.name;
    if (taglineElement) taglineElement.textContent = DEVELOPER_CONFIG.tagline;
    Object.entries(DEVELOPER_CONFIG.socials).forEach(([name, url]) => {
      const link = $(`#social-${name}`);
      if (link && /^https?:\/\//i.test(url)) link.href = url;
      else if (link) link.hidden = true;
    });
    const card = $('#developer-card');
    const collapse = $('#developer-collapse');
    const expand = $('#developer-expand');
    if (!card || !collapse || !expand) return;
    collapse.addEventListener('click', () => {
      card.classList.add('is-collapsed');
      collapse.hidden = true;
      expand.hidden = false;
      expand.focus();
    });
    expand.addEventListener('click', () => {
      card.classList.remove('is-collapsed');
      expand.hidden = true;
      collapse.hidden = false;
      collapse.focus();
    });
  }

  function chartColors(chart) {
    const color = document.documentElement.dataset.theme === 'dark' ? '#cbd5e1' : '#475569';
    if (chart.options.plugins?.legend?.labels) chart.options.plugins.legend.labels.color = color;
    Object.values(chart.options.scales || {}).forEach((scale) => {
      if (scale.ticks) scale.ticks.color = color;
      if (scale.grid && scale.grid.display !== false && scale.grid.drawOnChartArea !== false) scale.grid.color = document.documentElement.dataset.theme === 'dark' ? 'rgba(203,213,225,.16)' : '#e2e8f0';
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    try { localStorage.setItem('wastelens_theme', theme); } catch (_) {}
    const themeButton = $('#theme-toggle-btn');
    if (themeButton) {
      themeButton.textContent = theme === 'dark' ? '☀️ Light' : '🌙 Dark';
      themeButton.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
    }
    Object.values(chartInstances).forEach((chart) => { if (chart) { chartColors(chart); chart.update('none'); } });
  }

  function initTheme() {
    let theme = 'light';
    try { if (localStorage.getItem('wastelens_theme') === 'dark') theme = 'dark'; } catch (_) {}
    applyTheme(theme);
    $('#theme-toggle-btn')?.addEventListener('click', () => {
      applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
    });
  }

  function initSidebarToggle() {
    const shell = $('.app-shell');
    const sidebar = $('#navigation-sidebar');
    const sidebarButton = $('#sidebar-toggle-btn');
    if (!shell || !sidebar || !sidebarButton) return;
    let collapsed = window.matchMedia('(max-width: 800px)').matches;
    try { const saved = localStorage.getItem('wastelens_sidebar_collapsed'); if (saved !== null) collapsed = saved === 'true'; } catch (_) {}
    const applySidebar = (save = false) => {
      shell.classList.toggle('sidebar-collapsed', collapsed);
      sidebar.inert = collapsed;
      sidebarButton.setAttribute('aria-expanded', String(!collapsed));
      sidebarButton.title = collapsed ? 'Maximize sidebar' : 'Minimize sidebar';
      if (save) { try { localStorage.setItem('wastelens_sidebar_collapsed', String(collapsed)); } catch (_) {} }
    };
    const toggle = () => { collapsed = !collapsed; applySidebar(true); };
    applySidebar();
    sidebarButton.addEventListener('click', toggle);
    document.addEventListener('keydown', (event) => {
      const target = event.target;
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'b' && !(target instanceof Element && target.closest('input, select, textarea, [contenteditable]:not([contenteditable="false"])'))) {
        event.preventDefault(); toggle();
      }
    });
  }

  function arrayOf(value) { return Array.isArray(value) ? value : []; }
  function currentDate() { return state.data.system_state?.current_date || state.data.current_date || ''; }
  function materials() { return arrayOf(state.data.raw_materials); }
  function menus() { return arrayOf(state.data.menu_items).filter((menu) => Number(menu.is_active ?? 1) === 1); }
  function orders() { return arrayOf(state.data.orders); }
  function wasteLogs() { return arrayOf(state.data.waste_logs); }
  function reports() { return arrayOf(state.data.daily_reports); }
  function analytics() { return state.data.ai_analytics || {}; }
  function findMaterial(id) { return materials().find((material) => Number(material.id) === Number(id)); }
  function findMenu(id) { return menus().find((menu) => Number(menu.id) === Number(id)); }

  function ingredientsFor(menu) {
    return arrayOf(menu?.recipes || menu?.ingredients).map((recipe) => ({
      ...recipe,
      raw_material_id: recipe.raw_material_id ?? recipe.material_id ?? recipe.id,
      qty_per_portion: Number(recipe.qty_per_portion ?? recipe.quantity ?? 0),
      material: recipe.raw_material || recipe.material || findMaterial(recipe.raw_material_id ?? recipe.material_id) || {
        id: recipe.raw_material_id ?? recipe.material_id,
        name: recipe.material_name || recipe.raw_material_name,
        unit: recipe.unit,
        unit_cost: recipe.unit_cost,
        current_qty: recipe.current_qty,
      },
    }));
  }

  function recipeCost(menu) {
    const explicit = menu?.recipe_cost ?? menu?.recipe_cost_per_portion;
    if (explicit !== undefined && explicit !== null) return Number(explicit);
    return ingredientsFor(menu).reduce((total, recipe) => total + (Number(recipe.qty_per_portion) * Number(recipe.material?.unit_cost || 0)), 0);
  }

  function totalWaste() { return wasteLogs().reduce((total, log) => total + Number(log.cost_loss || 0), 0); }
  function summaryByBucket() {
    return Object.keys(BUCKET_META).reduce((result, bucket) => {
      result[bucket] = wasteLogs().filter((log) => log.bucket_type === bucket).reduce((total, log) => total + Number(log.cost_loss || 0), 0);
      return result;
    }, {});
  }
  function atRiskValue() { return materials().filter((material) => material.status === 'EXPIRING_SOON' && Number(material.current_qty) > 0).reduce((total, material) => total + Number(material.current_qty) * Number(material.unit_cost), 0); }
  function varianceValue() { return materials().filter((material) => material.physical_qty !== null && material.physical_qty !== undefined && Number(material.physical_qty) < Number(material.current_qty)).reduce((total, material) => total + (Number(material.current_qty) - Number(material.physical_qty)) * Number(material.unit_cost), 0); }
  function efficiency() {
    const a = analytics();
    const direct = a.efficiency_score ?? a.kpis?.efficiency_score ?? a.kpis?.efficiency;
    if (direct !== undefined && direct !== null) return Number(direct);
    const cogs = menus().reduce((sum, menu) => sum + recipeCost(menu) * Number(menu.sold_portions || 0), 0);
    return Math.max(0, 100 - (totalWaste() / Math.max(cogs + totalWaste(), 1) * 100));
  }
  function statusFor(material) {
    if (material.status) return material.status;
    const date = new Date(`${currentDate()}T00:00:00`);
    const expiry = new Date(`${material.expiry_date}T00:00:00`);
    const gap = Math.round((expiry - date) / 86400000);
    return gap < 0 ? 'EXPIRED' : gap <= 2 ? 'EXPIRING_SOON' : 'FRESH';
  }

  async function request(path, options = {}) {
    const response = await fetch(path, {
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    });
    const contentType = response.headers.get('content-type') || '';
    const payload = contentType.includes('application/json') ? await response.json() : { message: await response.text() };
    if (!response.ok) throw new Error(payload.error || payload.message || `Request failed (${response.status})`);
    return payload;
  }

  function setLoading(loading) {
    const bar = $('#loading-bar');
    if (!bar) return;
    bar.classList.toggle('is-loading', loading);
    if (!loading) {
      bar.classList.add('is-complete');
      window.setTimeout(() => bar.classList.remove('is-complete'), 220);
    }
  }

  async function loadBootstrapData(message) {
    setLoading(true);
    try {
      state.data = await request('/api/bootstrap');
      renderAll();
      if (message) toast(message);
    } catch (error) {
      toast(error.message || 'Unable to refresh the dashboard.', 'error');
    } finally {
      setLoading(false);
    }
  }

  async function action(button, job, successMessage) {
    const label = button?.textContent;
    if (button) {
      button.disabled = true;
      button.dataset.busy = 'true';
      button.setAttribute('aria-busy', 'true');
      button.classList.add('is-busy');
      button.textContent = 'Saving…';
    }
    try {
      await job();
      await loadBootstrapData(successMessage);
      return true;
    } catch (error) {
      toast(error.message || 'That change could not be saved.', 'error');
      return false;
    } finally {
      if (button) {
        button.disabled = false;
        delete button.dataset.busy;
        button.removeAttribute('aria-busy');
        button.classList.remove('is-busy');
        if (label) button.textContent = label;
      }
    }
  }

  function toast(message, kind = 'success') {
    const element = document.createElement('div');
    element.className = `toast ${kind}`;
    element.textContent = message;
    $('#toast-region').append(element);
    window.setTimeout(() => element.remove(), 4400);
  }

  function destroyChart(name) {
    if (chartInstances[name]) {
      chartInstances[name].destroy();
      chartInstances[name] = null;
    }
  }

  function drawChart(name, canvasId, config) {
    destroyChart(name);
    const canvas = document.getElementById(canvasId);
    if (!canvas || !window.Chart) return;
    config.options = config.options || {};
    config.options.animation = { duration: 250 };
    chartInstances[name] = new window.Chart(canvas, config);
    chartColors(chartInstances[name]);
    chartInstances[name].update('none');
  }

  function renderHeader() {
    $('#operational-date').textContent = currentDate() || 'No active date';
    $('#header-efficiency').textContent = `${number(efficiency(), 1)}%`;
    $('#live-summary').textContent = `${orders().length} order${orders().length === 1 ? '' : 's'} • ${materials().length} tracked ingredients`;
  }

  function renderDashboard() {
    const bucketTotals = summaryByBucket();
    const total = totalWaste();
    $('#kpi-waste').textContent = money(total);
    $('#kpi-waste-detail').textContent = `${wasteLogs().length} logged waste event${wasteLogs().length === 1 ? '' : 's'}`;
    $('#kpi-efficiency').textContent = `${number(efficiency(), 1)}%`;
    $('#kpi-efficiency-detail').textContent = 'Waste-adjusted food cost';
    $('#kpi-risk').textContent = money(atRiskValue());
    const atRiskItems = materials().filter((material) => statusFor(material) === 'EXPIRING_SOON' && Number(material.current_qty) > 0).length;
    $('#kpi-risk-detail').textContent = atRiskItems ? `${atRiskItems} ingredient${atRiskItems === 1 ? '' : 's'} need priority` : 'No stock needs priority';
    $('#kpi-variance').textContent = money(varianceValue());
    const varianceCount = materials().filter((material) => material.physical_qty !== null && material.physical_qty !== undefined && Number(material.physical_qty) < Number(material.current_qty)).length;
    $('#kpi-variance-detail').textContent = varianceCount ? `${varianceCount} physical audit variance${varianceCount === 1 ? '' : 's'}` : 'No negative variance logged';
    $('#waste-chart-total').textContent = money(total);

    const buckets = Object.keys(BUCKET_META);
    drawChart('wasteDoughnut', 'waste-doughnut', {
      type: 'doughnut',
      data: { labels: buckets.map((bucket) => BUCKET_META[bucket].label), datasets: [{ data: buckets.map((bucket) => bucketTotals[bucket]), backgroundColor: buckets.map((bucket) => BUCKET_META[bucket].color), borderWidth: 3, borderColor: '#fff', hoverOffset: 3 }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: '68%', plugins: { legend: { display: false }, tooltip: { callbacks: { label: (context) => `${context.label}: ${money(context.raw)}` } } } },
    });
    $('#waste-chart-key').innerHTML = buckets.map((bucket) => `<span class="chart-key-item"><i aria-hidden="true" style="background:${BUCKET_META[bucket].color}"></i>${safe(BUCKET_META[bucket].label)} <strong>${safe(money(bucketTotals[bucket]))}</strong></span>`).join('');

    const byItem = new Map();
    wasteLogs().forEach((log) => byItem.set(log.reference_name || 'Unspecified item', (byItem.get(log.reference_name || 'Unspecified item') || 0) + Number(log.cost_loss || 0)));
    const topWaste = [...byItem.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);
    drawChart('wasteBar', 'waste-bar', {
      type: 'bar',
      data: { labels: topWaste.map(([name]) => name), datasets: [{ data: topWaste.map(([, cost]) => cost), backgroundColor: '#15803d', borderRadius: 5, maxBarThickness: 24 }] },
      options: { indexAxis: 'y', responsive: true, maintainAspectRatio: false, scales: { x: { beginAtZero: true, grid: { color: '#eef2f7' }, ticks: { font: { size: 10 }, callback: (value) => `₹${value}` } }, y: { grid: { display: false }, ticks: { font: { size: 10 }, callback: (value) => String(value).length > 21 ? `${String(value).slice(0, 20)}…` : value } } }, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (context) => money(context.raw) } } } },
    });

    renderWasteFilter();
    renderWasteAudit();
    renderInsights();
    state.dashboardDirty = false;
  }

  function renderWasteFilter() {
    const labels = { ALL: 'All', EXPIRY_WASTE: 'Expiry waste', KITCHEN_OVERPREP: 'Kitchen over-prep', PLATE_LEFTOVER: 'Plate leftover' };
    $('#waste-filter-pills').innerHTML = Object.entries(labels).map(([key, label]) => `<button class="filter-pill ${state.wasteFilter === key ? 'active' : ''}" type="button" data-waste-filter="${key}">${label}</button>`).join('');
  }

  function renderWasteAudit() {
    const filtered = state.wasteFilter === 'ALL' ? wasteLogs() : wasteLogs().filter((log) => log.bucket_type === state.wasteFilter);
    const body = $('#waste-audit-body');
    if (!filtered.length) {
      body.innerHTML = `<tr><td colspan="4"><div class="empty-state"><p>No waste records match this view.</p></div></td></tr>`;
      return;
    }
    body.innerHTML = filtered.slice().sort((a, b) => Number(b.cost_loss || 0) - Number(a.cost_loss || 0)).map((log) => `<tr>
      <td>${safe(log.reference_name || 'Unspecified')}<span class="stock-meta">${safe(BUCKET_META[log.bucket_type]?.label || log.bucket_type || 'Waste')}</span></td>
      <td>${safe(number(log.wasted_qty))} ${safe(log.unit || '')}</td>
      <td class="number-danger">${safe(money(log.cost_loss))}</td>
      <td><span class="reason-tag" title="${safe(log.reason_tag || '')}">${safe(log.reason_tag || 'No root cause')}</span></td>
    </tr>`).join('');
  }

  function normalizeInsight(item) {
    const toneMap = { RED: 'danger', AMBER: 'warning', GREEN: 'success', CRIMSON: 'variance', danger: 'danger', warning: 'warning', success: 'success', variance: 'variance', expiry: 'danger', shrinkage: 'variance' };
    return {
      tone: toneMap[String(item?.type || item?.severity || item?.tone || '').toLowerCase()] || toneMap[String(item?.type || '').toUpperCase()] || 'success',
      title: item?.title || 'Operational signal',
      text: item?.body || item?.message || item?.description || item?.recommendation || '',
      details: arrayOf(item?.details || item?.actions || item?.items).length ? arrayOf(item?.details || item?.actions || item?.items) : (item?.action ? [item.action] : []),
    };
  }

  function fallbackInsights() {
    const items = [];
    const expiring = materials().filter((material) => statusFor(material) === 'EXPIRING_SOON' && Number(material.current_qty) > 0);
    if (expiring.length) {
      const names = expiring.map((material) => material.name).join(', ');
      items.push({ type: 'RED', title: 'Expiry risk alert', message: `Use ${names} in priority dishes before their expiry window closes.`, details: expiring.map((material) => {
        const dishes = menus().filter((menu) => ingredientsFor(menu).some((recipe) => Number(recipe.raw_material_id) === Number(material.id))).map((menu) => menu.name);
        return `${material.name}: ${dishes.length ? `feature in ${dishes.join(', ')}` : 'not mapped to an active dish yet'}`;
      }) });
    }
    const variance = materials().filter((material) => material.physical_qty !== null && material.physical_qty !== undefined && Number(material.physical_qty) < Number(material.current_qty) * .95);
    if (variance.length) items.push({ type: 'CRIMSON', title: 'Shrinkage / variance alert', message: 'Physical counts sit more than 5% below theoretical stock. Recheck portioning, spillage, or unlogged usage.', details: variance.map((material) => `${material.name}: ${number(Number(material.current_qty) - Number(material.physical_qty))} ${material.unit} difference`) });
    const demand = menus().filter((menu) => Number(menu.planned_portions || 0) > 0 && Number(menu.sold_portions || 0) / Number(menu.planned_portions) >= .85);
    if (demand.length) items.push({ type: 'GREEN', title: 'Increase high-demand prep', message: 'These dishes are selling through their planned prep. Add 15–20% to tomorrow’s batch if demand is sustained.', details: demand.map((menu) => `${menu.name}: ${number(menu.sold_portions, 0)} of ${number(menu.planned_portions, 0)} planned sold`) });
    if (!items.length) items.push({ type: 'GREEN', title: 'Kitchen is ready for service', message: 'Keep recording production and plate return observations to unlock targeted waste recommendations.' });
    return items;
  }

  function renderInsights() {
    const raw = arrayOf(analytics().insights || analytics().action_cards || analytics().recommendations);
    const insights = (raw.length ? raw : fallbackInsights()).map(normalizeInsight);
    $('#insight-cards').innerHTML = insights.map((insight) => {
      const icon = { danger: '!', warning: '↘', success: '↗', variance: '≠' }[insight.tone] || '•';
      const details = insight.details.filter((detail) => detail !== null && detail !== undefined).slice(0, 3);
      return `<article class="insight-card insight-${safe(insight.tone)}"><div class="insight-title"><span class="insight-symbol" aria-hidden="true">${icon}</span><h4>${safe(insight.title)}</h4></div><p>${safe(insight.text)}</p>${details.length ? `<ul>${details.map((detail) => `<li>${safe(typeof detail === 'string' ? detail : detail.name || detail.message || JSON.stringify(detail))}</li>`).join('')}</ul>` : ''}</article>`;
    }).join('');
  }

  function renderInventory() {
    const body = $('#inventory-body');
    $('#inventory-count').textContent = `${materials().length} item${materials().length === 1 ? '' : 's'}`;
    if (!materials().length) {
      body.innerHTML = `<tr><td colspan="9"><div class="empty-state"><span class="empty-mark" aria-hidden="true">□</span><p>Add your first ingredient purchase to start the live stock ledger.</p></div></td></tr>`;
      return;
    }
    body.innerHTML = materials().map((material) => {
      const status = statusFor(material);
      const statusMeta = status === 'EXPIRED' ? ['Expired', 'status-expired'] : status === 'EXPIRING_SOON' ? ['Expires soon', 'status-expiring'] : ['Fresh', 'status-fresh'];
      const physical = material.physical_qty === null || material.physical_qty === undefined ? '' : material.physical_qty;
      return `<tr>
        <td>${safe(material.name)}<span class="stock-meta">${safe(material.category || 'General')}</span></td>
        <td>${number(material.opening_qty)} ${safe(material.unit)}</td>
        <td>${number(material.purchased_qty)} ${safe(material.unit)}</td>
        <td><strong>${number(material.current_qty)} ${safe(material.unit)}</strong></td>
        <td><div class="audit-cell"><input class="audit-input" data-physical-input="${material.id}" name="physical_qty" autocomplete="off" inputmode="decimal" type="number" min="0" step="0.01" value="${safe(physical)}" aria-label="Physical count for ${safe(material.name)}"><button class="button button-quiet" type="button" data-save-audit="${material.id}">Save</button></div></td>
        <td>${money(material.unit_cost)}</td>
        <td><strong>${money(Number(material.current_qty) * Number(material.unit_cost))}</strong></td>
        <td><span class="status-badge ${statusMeta[1]}">${statusMeta[0]}</span><span class="stock-meta">${dateText(material.expiry_date)}</span></td>
        <td>${status === 'EXPIRED' && Number(material.current_qty) > 0 ? `<button class="button button-danger table-action" type="button" data-expire-sweep="${material.id}">Move to waste</button>` : '—'}</td>
      </tr>`;
    }).join('');
  }

  function renderIngredientChoices(select, selectedId) {
    const eligible = materials().filter((material) => statusFor(material) !== 'EXPIRED' && Number(material.current_qty) > 0);
    select.innerHTML = `<option value="">Choose ingredient</option>${eligible.map((material) => `<option value="${material.id}" ${Number(selectedId) === Number(material.id) ? 'selected' : ''}>${safe(material.name)} (${number(material.current_qty)} ${safe(material.unit)})</option>`).join('')}`;
  }

  function addRecipeRow(selectedId = '') {
    const row = document.createElement('div');
    row.className = 'recipe-row';
    row.innerHTML = `<label>Ingredient<select class="recipe-material" name="raw_material_id[]" autocomplete="off" required></select></label><label>Qty / portion<input class="recipe-quantity" name="qty_per_portion[]" autocomplete="off" inputmode="decimal" type="number" min="0.001" step="0.001" required placeholder="0.00"></label><button class="icon-button remove-row" type="button" aria-label="Remove ingredient">×</button>`;
    renderIngredientChoices($('.recipe-material', row), selectedId);
    $('#recipe-rows').append(row);
  }

  function refreshRecipeChoices() {
    $$('.recipe-material').forEach((select) => {
      const previous = select.value;
      renderIngredientChoices(select, previous);
    });
  }

  function recomputeRecipePreview() {
    const rows = $$('.recipe-row');
    const cost = rows.reduce((total, row) => {
      const material = findMaterial($('.recipe-material', row).value);
      return total + (Number($('.recipe-quantity', row).value || 0) * Number(material?.unit_cost || 0));
    }, 0);
    const price = Number($('#menu-form [name="selling_price"]').value || 0);
    $('#new-recipe-cost').textContent = money(cost);
    $('#new-recipe-margin').textContent = price > 0 ? `${number(Math.max(-999, ((price - cost) / price) * 100), 1)}%` : '—';
  }

  function renderMenu() {
    refreshRecipeChoices();
    const risk = materials().filter((material) => statusFor(material) === 'EXPIRING_SOON' && Number(material.current_qty) > 0);
    $('#expiring-ingredient-pills').innerHTML = risk.length ? risk.map((material) => `<span class="ingredient-pill">${safe(material.name)}<button type="button" data-add-expiring="${material.id}">+ Add</button></span>`).join('') : '<span class="ingredient-pill">No expiring stock needs priority</span>';
    const container = $('#menu-cards');
    if (!menus().length) {
      container.innerHTML = '<div class="panel"><div class="empty-state"><span class="empty-mark" aria-hidden="true">⌁</span><p>Create a recipe to make it available in order entry.</p></div></div>';
      return;
    }
    container.innerHTML = menus().map((menu) => {
      const planned = Number(menu.planned_portions || 0);
      const sold = Number(menu.sold_portions || 0);
      const margin = menu.profit_margin !== undefined && menu.profit_margin !== null ? Number(menu.profit_margin) : (Number(menu.selling_price) ? ((Number(menu.selling_price) - recipeCost(menu)) / Number(menu.selling_price)) * 100 : 0);
      const cookable = menu.max_cookable_portions ?? menu.max_cookable ?? 0;
      const recipe = ingredientsFor(menu).map((ingredient) => `${ingredient.material?.name || ingredient.material_name || ingredient.raw_material_name || 'Ingredient'} (${number(ingredient.qty_per_portion)} ${ingredient.material?.unit || ingredient.unit || ''})`).join(', ');
      const progress = planned ? Math.min(100, (sold / planned) * 100) : 0;
      return `<article class="menu-card"><div class="menu-card-heading"><div><h3>${safe(menu.name)}</h3><span class="menu-price">${money(menu.selling_price)}</span></div><span class="mini-status ${margin >= 55 ? 'healthy' : margin >= 35 ? 'warning' : 'danger'}">${number(margin, 1)}% margin</span></div><p class="recipe-line" title="${safe(recipe)}">${safe(recipe || 'No ingredient map')}</p><div class="menu-stats"><div class="menu-stat"><span>Recipe cost</span><strong>${money(recipeCost(menu))}</strong></div><div class="menu-stat"><span>Sold / planned</span><strong>${number(sold, 0)} / ${number(planned, 0)}</strong></div><div class="menu-stat"><span>Cookable now</span><strong>${number(cookable, 0)}</strong></div></div><div class="progress-track" aria-label="${safe(menu.name)} sold ${number(progress, 0)} percent of planned"><span style="width:${progress}%"></span></div><div class="menu-card-actions"><span class="cookable">Live capacity from usable stock</span><button class="button button-quiet button-small delete-menu" type="button" data-delete-menu="${menu.id}">Remove</button></div></article>`;
    }).join('');
    refreshOverprepMenu();
    refreshOrderChoices();
  }

  function optionsForMenu(selectedId = '') {
    return `<option value="">Choose dish</option>${menus().filter((menu) => Number(menu.max_cookable_portions ?? 1) > 0).map((menu) => `<option value="${menu.id}" ${Number(selectedId) === Number(menu.id) ? 'selected' : ''}>${safe(menu.name)} — ${money(menu.selling_price)}</option>`).join('')}`;
  }

  function addOrderRow(selectedId = '', quantity = 1) {
    const row = document.createElement('div');
    row.className = 'order-row';
    row.innerHTML = `<label>Dish<select class="order-menu" name="menu_item_id[]" autocomplete="off" required>${optionsForMenu(selectedId)}</select></label><label>Qty<input class="order-quantity" name="quantity[]" autocomplete="off" inputmode="numeric" type="number" min="1" step="1" required value="${safe(quantity)}"></label><button class="icon-button remove-row" type="button" aria-label="Remove order item">×</button>`;
    $('#order-rows').append(row);
  }

  function refreshOrderChoices() {
    $$('.order-menu').forEach((select) => {
      const old = select.value;
      select.innerHTML = optionsForMenu(old);
    });
    recomputeOrderTotal();
  }

  function refreshOverprepMenu() {
    const select = $('#overprep-menu');
    if (!select) return;
    const old = select.value;
    select.innerHTML = `<option value="">Choose dish</option>${menus().map((menu) => `<option value="${menu.id}" ${Number(old) === Number(menu.id) ? 'selected' : ''}>${safe(menu.name)} (${money(recipeCost(menu))}/portion)</option>`).join('')}`;
  }

  function recomputeOrderTotal() {
    const total = $$('.order-row').reduce((sum, row) => sum + Number(findMenu($('.order-menu', row).value)?.selling_price || 0) * Number($('.order-quantity', row).value || 0), 0);
    $('#order-total').textContent = money(total);
  }

  function orderItems(order) { return arrayOf(order.items || order.order_items); }
  function renderOrders() {
    refreshOverprepMenu();
    refreshOrderChoices();
    const served = orders().filter((order) => String(order.status || '').toUpperCase() === 'SERVED');
    $('#served-count').textContent = `${served.length} waiting`;
    const container = $('#served-orders-list');
    if (!served.length) {
      container.innerHTML = '<div class="empty-state"><span class="empty-mark" aria-hidden="true">⊞</span><p>No served orders need a plate-return audit.</p></div>';
      return;
    }
    container.innerHTML = served.map((order) => {
      const items = orderItems(order).map((item) => `${item.quantity}× ${item.menu_item_name || item.menu_name || findMenu(item.menu_item_id)?.name || 'Dish'}`).join(', ');
      return `<article class="served-order"><div><div class="order-ident"><strong>${safe(order.order_number || `Order #${order.id}`)}</strong><span>${safe(order.table_or_customer || 'Walk-in')}</span></div><p title="${safe(items)}">${safe(items || 'Order items')}</p></div><div class="audit-actions"><select aria-label="Plate return reason for ${safe(order.order_number || order.id)}" data-reason-for="${order.id}"><option>Large Portion Size</option><option>Taste/Spice Issue</option><option>Kitchen Spoilage</option></select><button class="button plate-25" type="button" data-plate-audit="${order.id}" data-ratio="0.25">25% left</button><button class="button plate-50" type="button" data-plate-audit="${order.id}" data-ratio="0.5">50% left</button><button class="button plate-100" type="button" data-plate-audit="${order.id}" data-ratio="1">Untouched</button></div></article>`;
    }).join('');
  }

  function reportForCurrentDay() {
    const bucket = summaryByBucket();
    const revenue = orders().reduce((total, order) => total + Number(order.total_amount || 0), 0);
    return { total_orders: orders().length, total_revenue: revenue, expiry_waste_cost: bucket.EXPIRY_WASTE, overprep_waste_cost: bucket.KITCHEN_OVERPREP, plate_waste_cost: bucket.PLATE_LEFTOVER, total_waste_cost: totalWaste(), efficiency_score: efficiency() };
  }

  function renderReports() {
    const report = reportForCurrentDay();
    $('#report-date-label').textContent = currentDate() || 'Current operational day';
    $('#report-efficiency').textContent = `${number(report.efficiency_score, 1)}% efficient`;
    const entries = [['Served orders', number(report.total_orders, 0)], ['Revenue', money(report.total_revenue)], ['Expiry waste', money(report.expiry_waste_cost)], ['Over-prep', money(report.overprep_waste_cost)], ['Plate return', money(report.plate_waste_cost)], ['Total waste', money(report.total_waste_cost)]];
    $('#current-report-metrics').innerHTML = entries.map(([label, value]) => `<div class="report-metric"><span>${label}</span><strong>${safe(value)}</strong></div>`).join('');
    $('#archive-count').textContent = `${reports().length} saved day${reports().length === 1 ? '' : 's'}`;
    const body = $('#reports-body');
    if (!reports().length) {
      body.innerHTML = '<tr><td colspan="6"><div class="empty-state"><p>Closed operating days will appear here with a complete carry-forward audit.</p></div></td></tr>';
      $('#report-detail').hidden = true;
      return;
    }
    body.innerHTML = reports().map((entry) => `<tr><td>${safe(entry.report_date)}</td><td>${number(entry.total_orders, 0)}</td><td>${money(entry.total_revenue)}</td><td class="number-danger">${money(entry.total_waste_cost)}</td><td><span class="status-badge ${Number(entry.efficiency_score) >= 85 ? 'status-fresh' : Number(entry.efficiency_score) >= 75 ? 'status-expiring' : 'status-expired'}">${number(entry.efficiency_score, 1)}%</span></td><td><button class="button button-quiet detail-button" type="button" data-report-detail="${entry.id}">${Number(entry.id) === Number(state.selectedReportId) ? 'Hide' : 'View'}</button></td></tr>`).join('');
    renderReportDetail();
  }

  function asJsonArray(value) {
    if (Array.isArray(value)) return value;
    try { return JSON.parse(value || '[]'); } catch (_) { return []; }
  }

  function renderReportDetail() {
    const box = $('#report-detail');
    const report = reports().find((entry) => Number(entry.id) === Number(state.selectedReportId));
    if (!report) { box.hidden = true; return; }
    const carry = asJsonArray(report.carried_forward_json);
    const expired = asJsonArray(report.expired_items_json);
    const waste = asJsonArray(report.waste_breakdown_json);
    const item = (entry) => {
      if (typeof entry === 'string') return safe(entry);
      const name = entry.name || entry.reference_name || 'Recorded item';
      const qty = entry.quantity ?? entry.qty ?? entry.current_qty ?? entry.wasted_qty;
      const amount = qty == null ? '' : ` — ${number(qty)} ${safe(entry.unit || '')}`;
      const cost = entry.cost_loss == null ? '' : ` · ${safe(money(entry.cost_loss))}`;
      const reason = entry.reason_tag ? ` · ${safe(entry.reason_tag)}` : '';
      return `${safe(name)}${amount}${cost}${reason}`;
    };
    box.hidden = false;
    box.innerHTML = `<div class="report-metrics"><div class="report-metric"><span>Expiry waste</span><strong>${safe(money(report.expiry_waste_cost))}</strong></div><div class="report-metric"><span>Over-prep</span><strong>${safe(money(report.overprep_waste_cost))}</strong></div><div class="report-metric"><span>Plate return</span><strong>${safe(money(report.plate_waste_cost))}</strong></div></div><div class="report-detail-grid"><div><h4>Carried-forward stock</h4>${carry.length ? `<ul>${carry.map((entry) => `<li>${item(entry)}</li>`).join('')}</ul>` : '<p>No usable stock carried forward.</p>'}</div><div><h4>Expired items discarded</h4>${expired.length ? `<ul>${expired.map((entry) => `<li>${item(entry)}</li>`).join('')}</ul>` : '<p>No expiry sweep was needed.</p>'}</div><div><h4>Waste evidence</h4>${waste.length ? `<ul>${waste.map((entry) => `<li>${item(entry)}</li>`).join('')}</ul>` : '<p>No waste entries were recorded.</p>'}</div></div>`;
  }

  function renderTrend() {
    const historical = reports().slice().sort((a, b) => String(a.report_date).localeCompare(String(b.report_date)));
    const live = reportForCurrentDay();
    const includeLive = historical.length < 14 && currentDate() && (live.total_orders || live.total_waste_cost || !historical.length);
    const data = historical.slice(includeLive ? -13 : -14);
    if (includeLive) data.push({ report_date: currentDate(), ...live });
    drawChart('trend', 'trend-chart', {
      type: 'line',
      data: { labels: data.map((entry) => entry.report_date), datasets: [
        { label: 'Waste cost', data: data.map((entry) => Number(entry.total_waste_cost || 0)), borderColor: '#dc2626', backgroundColor: 'rgba(220,38,38,.10)', fill: true, tension: .32, pointRadius: 3, pointHoverRadius: 5, yAxisID: 'y' },
        { label: 'Efficiency', data: data.map((entry) => Number(entry.efficiency_score || 0)), borderColor: '#15803d', backgroundColor: 'rgba(21,128,61,.08)', fill: false, tension: .32, pointRadius: 3, pointHoverRadius: 5, yAxisID: 'y1' },
      ] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false }, scales: { x: { grid: { display: false }, ticks: { font: { size: 10 }, maxRotation: 0, autoSkip: true } }, y: { beginAtZero: true, position: 'left', grid: { color: '#eef2f7' }, ticks: { font: { size: 10 }, callback: (value) => `₹${value}` } }, y1: { beginAtZero: true, max: 100, position: 'right', grid: { drawOnChartArea: false }, ticks: { font: { size: 10 }, callback: (value) => `${value}%` } } }, plugins: { legend: { position: 'bottom', labels: { boxWidth: 8, usePointStyle: true, pointStyle: 'circle', font: { size: 11 } } }, tooltip: { callbacks: { label: (context) => context.dataset.yAxisID === 'y' ? `${context.dataset.label}: ${money(context.raw)}` : `${context.dataset.label}: ${number(context.raw, 1)}%` } } } },
    });
    state.trendDirty = false;
  }

  function renderAll() {
    renderHeader();
    state.dashboardDirty = true;
    if (state.activeTab === 'dashboard') renderDashboard();
    renderInventory();
    renderMenu();
    renderOrders();
    renderReports();
    state.trendDirty = true;
    if (state.activeTab === 'reports') renderTrend();
  }

  function showTab(tab, updateHash = true) {
    if (!pageCopy[tab]) return;
    state.activeTab = tab;
    $$('.tab-panel').forEach((panel) => { const current = panel.id === `tab-${tab}`; panel.hidden = !current; panel.classList.toggle('active', current); });
    $$('.nav-item').forEach((button) => { const current = button.dataset.tab === tab; button.classList.toggle('active', current); if (current) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current'); });
    $('#page-kicker').textContent = pageCopy[tab][0];
    $('#page-title').textContent = pageCopy[tab][1];
    if (updateHash && window.location.hash !== `#${tab}`) window.history.replaceState(null, '', `#${tab}`);
    if (tab === 'dashboard' && state.dashboardDirty && state.data.system_state?.current_date) renderDashboard();
    if (tab === 'reports') {
      if ((state.trendDirty || !chartInstances.trend) && state.data.system_state?.current_date) renderTrend();
    }
  }

  function openForm(id) { $(`#${id}`)?.classList.add('is-open'); $(`#${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  function closeForm(id) { $(`#${id}`)?.classList.remove('is-open'); }

  function bindNavigationAndForms() {
    document.addEventListener('click', async (event) => {
      if (!(event.target instanceof Element)) return;
      const nav = event.target.closest('[data-tab]');
      if (nav) { showTab(nav.dataset.tab); if (window.matchMedia('(max-width: 800px)').matches && !$('.app-shell')?.classList.contains('sidebar-collapsed')) $('#sidebar-toggle-btn')?.click(); return; }
      const tabTarget = event.target.closest('[data-tab-target]');
      if (tabTarget) { showTab(tabTarget.dataset.tabTarget); return; }
      const open = event.target.closest('[data-open-form]');
      if (open) { openForm(open.dataset.openForm); return; }
      const close = event.target.closest('[data-close-form]');
      if (close) { closeForm(close.dataset.closeForm); return; }
      const filter = event.target.closest('[data-waste-filter]');
      if (filter) { state.wasteFilter = filter.dataset.wasteFilter; renderWasteFilter(); renderWasteAudit(); return; }
      const addRisk = event.target.closest('[data-add-expiring]');
      if (addRisk) { openForm('menu-form'); addRecipeRow(addRisk.dataset.addExpiring); recomputeRecipePreview(); return; }
      if (event.target.closest('#add-recipe-row')) { addRecipeRow(); return; }
      if (event.target.closest('#add-order-row')) { addOrderRow(); recomputeOrderTotal(); return; }
      if (event.target.closest('.remove-row')) { event.target.closest('.recipe-row, .order-row')?.remove(); recomputeRecipePreview(); recomputeOrderTotal(); return; }
      const audit = event.target.closest('[data-save-audit]');
      if (audit) {
        const input = $(`[data-physical-input="${audit.dataset.saveAudit}"]`);
        if (!input || input.value === '') { toast('Enter a physical quantity before saving.', 'warning'); return; }
        await action(audit, () => request(`/api/inventory/${audit.dataset.saveAudit}/physical-audit`, { method: 'POST', body: JSON.stringify({ physical_qty: Number(input.value) }) }), 'Physical audit saved.');
        return;
      }
      const sweep = event.target.closest('[data-expire-sweep]');
      if (sweep) {
        const material = findMaterial(sweep.dataset.expireSweep);
        if (!window.confirm(`Move ${material?.name || 'this ingredient'} to expiry waste? This records its remaining stock as a loss.`)) return;
        await action(sweep, () => request(`/api/inventory/${sweep.dataset.expireSweep}/expire-sweep`, { method: 'POST', body: '{}' }), 'Expired stock moved to waste.');
        return;
      }
      const deleteMenu = event.target.closest('[data-delete-menu]');
      if (deleteMenu) {
        const menu = findMenu(deleteMenu.dataset.deleteMenu);
        if (!window.confirm(`Remove ${menu?.name || 'this menu item'} from active order entry? Its history stays intact.`)) return;
        await action(deleteMenu, () => request(`/api/menu/${deleteMenu.dataset.deleteMenu}`, { method: 'DELETE' }), 'Menu item removed from active service.');
        return;
      }
      const plate = event.target.closest('[data-plate-audit]');
      if (plate) {
        const reason = $(`[data-reason-for="${plate.dataset.plateAudit}"]`)?.value || 'Large Portion Size';
        await action(plate, () => request('/api/waste/plate-audit', { method: 'POST', body: JSON.stringify({ order_id: Number(plate.dataset.plateAudit), waste_ratio: Number(plate.dataset.ratio), reason_tag: reason }) }), 'Plate return audit recorded.');
        return;
      }
      const detail = event.target.closest('[data-report-detail]');
      if (detail) { state.selectedReportId = Number(state.selectedReportId) === Number(detail.dataset.reportDetail) ? null : Number(detail.dataset.reportDetail); renderReports(); return; }
      if (event.target.closest('#print-report-btn')) { showTab('reports'); window.print(); return; }
      const closeDay = event.target.closest('#day-close-btn');
      if (closeDay) {
        if (!window.confirm('Close this operational day? Expired stock is swept, the report is archived, and remaining usable stock is carried to tomorrow.')) return;
        await action(closeDay, () => request('/api/day-close', { method: 'POST', body: '{}' }), 'Day closed and usable stock carried forward.');
        return;
      }
      const demo = event.target.closest('#load-demo-btn');
      if (demo) {
        if (!window.confirm('Load the 14-day presentation dataset? This replaces the current operational records.')) return;
        await action(demo, () => request('/api/demo/load-14-days', { method: 'POST', body: '{}' }), '14-Day Presentation Dataset Loaded!');
        return;
      }
      const reset = event.target.closest('#reset-demo-btn');
      if (reset) {
        if (!window.confirm('Reset all operational records to a blank current day? This cannot be undone from the dashboard.')) return;
        await action(reset, () => request('/api/demo/reset', { method: 'POST', body: '{}' }), 'Blank presentation state loaded.');
      }
    });

    document.addEventListener('input', (event) => {
      if (event.target.matches('.recipe-material, .recipe-quantity, #menu-form [name="selling_price"]')) recomputeRecipePreview();
      if (event.target.matches('.order-menu, .order-quantity')) recomputeOrderTotal();
    });
    document.addEventListener('change', (event) => {
      if (event.target.matches('.recipe-material, .recipe-quantity, #menu-form [name="selling_price"]')) recomputeRecipePreview();
      if (event.target.matches('.order-menu, .order-quantity')) recomputeOrderTotal();
    });

    $('#inventory-form')?.addEventListener('submit', async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      if (!form.reportValidity()) return;
      const values = Object.fromEntries(new FormData(form));
      const quantity = Number(values.quantity);
      const success = await action($('button[type="submit"]', form), () => request('/api/inventory', { method: 'POST', body: JSON.stringify({ ...values, quantity, purchased_qty: quantity, unit_cost: Number(values.unit_cost) }) }), 'Inventory purchase saved.');
      if (success) { form.reset(); closeForm('inventory-form'); }
    });

    $('#menu-form')?.addEventListener('submit', async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      if (!form.reportValidity()) return;
      const ingredientRows = $$('.recipe-row', form);
      const ingredients = ingredientRows.map((row) => ({ raw_material_id: Number($('.recipe-material', row).value), qty_per_portion: Number($('.recipe-quantity', row).value) })).filter((item) => item.raw_material_id && item.qty_per_portion > 0);
      if (!ingredients.length) { toast('Map at least one ingredient with a quantity per portion.', 'warning'); return; }
      const values = Object.fromEntries(new FormData(form));
      const payload = { name: values.name, selling_price: Number(values.selling_price), planned_portions: Number(values.planned_portions), ingredients, recipes: ingredients };
      const success = await action($('button[type="submit"]', form), () => request('/api/menu', { method: 'POST', body: JSON.stringify(payload) }), 'Recipe saved and added to active service.');
      if (success) { form.reset(); $('#recipe-rows').innerHTML = ''; addRecipeRow(); recomputeRecipePreview(); closeForm('menu-form'); }
    });

    $('#order-form')?.addEventListener('submit', async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      if (!form.reportValidity()) return;
      const items = $$('.order-row', form).map((row) => ({ menu_item_id: Number($('.order-menu', row).value), quantity: Number($('.order-quantity', row).value) })).filter((item) => item.menu_item_id && item.quantity > 0);
      if (!items.length) { toast('Add at least one dish to serve an order.', 'warning'); return; }
      const table = new FormData(form).get('table_or_customer');
      const success = await action($('button[type="submit"]', form), () => request('/api/orders', { method: 'POST', body: JSON.stringify({ table_or_customer: table, items }) }), 'Order accepted and stock deducted.');
      if (success) { form.reset(); $('#order-rows').innerHTML = ''; addOrderRow(); recomputeOrderTotal(); }
    });

    $('#overprep-form')?.addEventListener('submit', async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      if (!form.reportValidity()) return;
      const values = Object.fromEntries(new FormData(form));
      const success = await action($('button[type="submit"]', form), () => request('/api/waste/overprep', { method: 'POST', body: JSON.stringify({ menu_item_id: Number(values.menu_item_id), unsold_portions: Number(values.unsold_portions), reason_tag: values.reason_tag }) }), 'Kitchen over-prep waste recorded.');
      if (success) { form.reset(); refreshOverprepMenu(); }
    });
  }

  function initialiseForms() {
    addRecipeRow();
    addOrderRow();
    recomputeRecipePreview();
    recomputeOrderTotal();
  }

  document.addEventListener('DOMContentLoaded', () => {
    initTheme();
    initSidebarToggle();
    initDeveloperCard();
    bindNavigationAndForms();
    initialiseForms();
    const initialTab = window.location.hash.slice(1);
    if (pageCopy[initialTab]) showTab(initialTab, false);
    window.addEventListener('hashchange', () => {
      const requested = window.location.hash.slice(1);
      if (pageCopy[requested]) showTab(requested, false);
    });
    loadBootstrapData();
  });
})();
