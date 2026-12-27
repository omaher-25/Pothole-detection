"""Automated report generation: Interactive Leaflet/OSM HTML report, CSV, GeoJSON & free Google Maps links."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Template

from pothole_detector.config import ReportConfig
from pothole_detector.storage import PotholeRecord

_HTML_TEMPLATE = Template(
    """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{{ title }}</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <style>
    :root {
      --bg: #090e1a;
      --card: #131c2e;
      --card-2: #1b263b;
      --border: #2a3952;
      --text: #f8fafc;
      --muted: #94a3b8;
      --high: #ef4444;
      --medium: #f59e0b;
      --low: #22c55e;
      --accent: #38bdf8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: radial-gradient(circle at top right, #111c33 0%, var(--bg) 55%);
      color: var(--text);
      padding: 24px;
      line-height: 1.45;
    }
    .container { max-width: 1280px; margin: 0 auto; }
    .hero {
      background: linear-gradient(135deg, rgba(2, 132, 199, 0.18), rgba(19, 28, 46, 0.95));
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 22px 24px;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      margin-bottom: 18px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.25);
    }
    h1 { margin: 0; font-size: 1.7rem; letter-spacing: -0.02em; }
    .meta-row { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 8px; align-items: center; }
    .meta-pill {
      display: inline-flex; align-items: center; gap: 6px;
      background: rgba(15, 23, 42, 0.65); border: 1px solid var(--border);
      padding: 4px 10px; border-radius: 999px; font-size: 0.8rem; color: var(--muted);
    }
    .actions { display: flex; gap: 10px; flex-wrap: wrap; }
    .btn {
      background: linear-gradient(135deg, #0284c7, #0ea5e9);
      color: #fff; border: none; padding: 10px 16px; border-radius: 10px;
      text-decoration: none; font-size: 0.86rem; font-weight: 600; cursor: pointer;
      transition: transform 0.12s ease, opacity 0.12s ease;
      display: inline-flex; align-items: center; gap: 6px;
    }
    .btn:hover { transform: translateY(-1px); opacity: 0.95; }
    .btn.secondary { background: var(--card-2); border: 1px solid var(--border); color: var(--text); }
    .btn.sm { padding: 5px 10px; font-size: 0.78rem; border-radius: 7px; }
    .alert-banner {
      background: rgba(239, 68, 68, 0.12);
      border: 1px solid rgba(239, 68, 68, 0.35);
      color: #fecaca;
      border-radius: 12px;
      padding: 12px 16px;
      margin-bottom: 18px;
      display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
      font-size: 0.9rem;
    }
    .kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }
    .kpi {
      background: var(--card);
      border: 1px solid var(--border);
      border-top: 3px solid var(--accent);
      border-radius: 14px;
      padding: 16px 18px;
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.18);
    }
    .kpi.high { border-top-color: var(--high); }
    .kpi.medium { border-top-color: var(--medium); }
    .kpi.low { border-top-color: var(--low); }
    .kpi-label { color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-value { font-size: 1.9rem; font-weight: 800; margin-top: 6px; }
    .kpi-sub { font-size: 0.78rem; color: var(--muted); margin-top: 4px; }
    .grid-main {
      display: grid;
      grid-template-columns: minmax(320px, 1.65fr) minmax(280px, 1fr);
      gap: 16px;
      margin-bottom: 18px;
    }
    @media (max-width: 960px) { .grid-main { grid-template-columns: 1fr; } }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px 18px;
      margin-bottom: 18px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.2);
    }
    .grid-main .card { margin-bottom: 0; }
    .card-title { font-weight: 700; font-size: 1rem; margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    #map { height: 420px; width: 100%; border-radius: 10px; border: 1px solid var(--border); }
    .legend { display: flex; gap: 16px; font-size: 0.82rem; color: var(--muted); margin-top: 10px; flex-wrap: wrap; }
    .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; }
    .donut-wrap { display: flex; align-items: center; gap: 18px; margin: 10px 0 16px; flex-wrap: wrap; }
    .donut-legend { flex: 1; min-width: 140px; display: flex; flex-direction: column; gap: 8px; font-size: 0.86rem; }
    .dl-row { display: flex; justify-content: space-between; align-items: center; }
    .stacked-bar { height: 10px; border-radius: 999px; overflow: hidden; display: flex; background: var(--bg); margin-bottom: 16px; }
    .priority-list { display: flex; flex-direction: column; gap: 8px; }
    .priority-item {
      display: flex; justify-content: space-between; align-items: center; gap: 10px;
      background: var(--card-2); border: 1px solid var(--border); border-radius: 10px; padding: 9px 12px;
      font-size: 0.84rem;
    }
    .filter-bar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; gap: 12px; flex-wrap: wrap; }
    .controls { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    select, input[type="search"] {
      background: var(--bg); color: var(--text); border: 1px solid var(--border);
      padding: 7px 11px; border-radius: 8px; font-size: 0.85rem;
    }
    .view-toggle { display: inline-flex; background: var(--bg); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; }
    .view-toggle button {
      background: transparent; color: var(--muted); border: none; padding: 6px 12px; font-size: 0.82rem; cursor: pointer; font-weight: 600;
    }
    .view-toggle button.active { background: #0284c7; color: #fff; }
    table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
    th, td { padding: 11px 12px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: middle; }
    th { color: var(--muted); font-weight: 600; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.03em; }
    tbody tr:hover { background: rgba(56, 189, 248, 0.05); }
    .badge {
      display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 700;
    }
    .badge-HIGH { background: rgba(239, 68, 68, 0.2); color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.35); }
    .badge-MEDIUM { background: rgba(245, 158, 11, 0.2); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.35); }
    .badge-LOW { background: rgba(34, 197, 94, 0.2); color: #86efac; border: 1px solid rgba(34, 197, 94, 0.35); }
    .thumb {
      width: 116px; height: 74px; object-fit: cover; border-radius: 8px;
      border: 1px solid var(--border); cursor: pointer; transition: transform 0.12s ease;
    }
    .thumb:hover { transform: scale(1.04); }
    .conf-wrap { display: flex; align-items: center; gap: 8px; min-width: 110px; }
    .conf-track { flex: 1; height: 7px; border-radius: 999px; background: var(--bg); overflow: hidden; }
    .conf-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #38bdf8, #22c55e); }
    .cards-grid {
      display: none;
      grid-template-columns: repeat(auto-fill, minmax(265px, 1fr));
      gap: 14px;
    }
    .ev-card {
      background: var(--card-2); border: 1px solid var(--border); border-radius: 12px;
      overflow: hidden; break-inside: avoid; display: flex; flex-direction: column;
    }
    .ev-card img { width: 100%; height: 160px; object-fit: cover; cursor: pointer; border-bottom: 1px solid var(--border); }
    .ev-body { padding: 12px; display: flex; flex-direction: column; gap: 7px; font-size: 0.84rem; }
    .ev-top { display: flex; justify-content: space-between; align-items: center; }
    a.map-link { color: var(--accent); text-decoration: none; font-weight: 600; }
    a.map-link:hover { text-decoration: underline; }
    .modal {
      display: none; position: fixed; inset: 0; background: rgba(0, 0, 0, 0.85);
      z-index: 9999; align-items: center; justify-content: center; padding: 20px;
    }
    .modal.open { display: flex; }
    .modal img { max-width: 92vw; max-height: 88vh; border-radius: 12px; border: 1px solid var(--border); }
    @media print {
      body { background: #fff; color: #111; padding: 8px; }
      .hero, .card, .kpi, .ev-card, .priority-item { background: #fff !important; border-color: #cbd5e1 !important; box-shadow: none !important; color: #111 !important; }
      .meta-pill { background: #f1f5f9; color: #334155; border-color: #cbd5e1; }
      .actions, .controls, .view-toggle { display: none !important; }
      a.map-link { color: #0369a1; }
      .kpi, .card, tr, .ev-card { break-inside: avoid; }
    }
  </style>
</head>
<body>
  <div class="container">
    <header class="hero">
      <div>
        <h1>{{ title }}</h1>
        <div class="meta-row">
          <span class="meta-pill">Generated: {{ generated_at }}</span>
          <span class="meta-pill">Detections: {{ summary.total }}</span>
          <span class="meta-pill">Condition: {% if summary.high > 0 %}Priority Repair Needed{% elif summary.medium > 0 %}Moderate Wear{% else %}Good{% endif %}</span>
        </div>
      </div>
      <div class="actions">
        {% if route_url %}
        <a class="btn" href="{{ route_url }}" target="_blank" rel="noopener">Open Route in Google Maps &nearr;</a>
        {% endif %}
        <button class="btn secondary" onclick="window.print()">Print / Save PDF</button>
      </div>
    </header>

    {% if summary.high > 0 %}
    <div class="alert-banner">
      <span><strong>Attention:</strong> {{ summary.high }} high-severity pothole{{ "s" if summary.high != 1 else "" }} detected and prioritized for repair.</span>
      <span style="font-size:0.82rem;opacity:0.9;">Click any Google Maps pin below for exact turn-by-turn navigation.</span>
    </div>
    {% endif %}

    <section class="kpis">
      <div class="kpi"><div class="kpi-label">Total Potholes</div><div class="kpi-value">{{ summary.total }}</div><div class="kpi-sub">Deduplicated locations</div></div>
      <div class="kpi high"><div class="kpi-label">High Severity</div><div class="kpi-value" style="color:var(--high)">{{ summary.high }}</div><div class="kpi-sub">Immediate attention</div></div>
      <div class="kpi medium"><div class="kpi-label">Medium Severity</div><div class="kpi-value" style="color:var(--medium)">{{ summary.medium }}</div><div class="kpi-sub">Monitor / schedule</div></div>
      <div class="kpi low"><div class="kpi-label">Low Severity</div><div class="kpi-value" style="color:var(--low)">{{ summary.low }}</div><div class="kpi-sub">Minor surface wear</div></div>
      <div class="kpi"><div class="kpi-label">Avg Confidence</div><div class="kpi-value">{{ "%.0f"|format(summary.avg_conf * 100) }}%</div><div class="kpi-sub">Model certainty</div></div>
    </section>

    <section class="grid-main">
      <div class="card">
        <div class="card-title">
          <span>Geolocated Pothole Map</span>
          <span id="mapTag" style="font-size:0.78rem;color:var(--muted);font-weight:500;">OpenStreetMap</span>
        </div>
        <div id="map"></div>
        <div class="legend">
          <span><span class="dot" style="background:var(--high)"></span>High Severity</span>
          <span><span class="dot" style="background:var(--medium)"></span>Medium Severity</span>
          <span><span class="dot" style="background:var(--low)"></span>Low Severity</span>
        </div>
      </div>

      <div class="card">
        <div class="card-title"><span>Severity Breakdown</span></div>
        <div class="donut-wrap">
          <svg id="donutSvg" width="124" height="124" viewBox="0 0 124 124"></svg>
          <div class="donut-legend">
            <div class="dl-row"><span><span class="dot" style="background:var(--high)"></span>High</span><strong>{{ summary.high }}</strong></div>
            <div class="dl-row"><span><span class="dot" style="background:var(--medium)"></span>Medium</span><strong>{{ summary.medium }}</strong></div>
            <div class="dl-row"><span><span class="dot" style="background:var(--low)"></span>Low</span><strong>{{ summary.low }}</strong></div>
          </div>
        </div>
        <div class="stacked-bar">
          {% if summary.total > 0 %}
          <div style="width:{{ (summary.high * 100 / summary.total)|round(1) }}%;background:var(--high)"></div>
          <div style="width:{{ (summary.medium * 100 / summary.total)|round(1) }}%;background:var(--medium)"></div>
          <div style="width:{{ (summary.low * 100 / summary.total)|round(1) }}%;background:var(--low)"></div>
          {% endif %}
        </div>
        <div class="card-title" style="font-size:0.9rem;margin-bottom:8px;"><span>Top Priority Locations</span></div>
        <div class="priority-list" id="priorityList"></div>
      </div>
    </section>

    <section class="card">
      <div class="filter-bar">
        <strong style="font-size:1.02rem;">Detected Potholes Log</strong>
        <div class="controls">
          <input id="searchInput" type="search" placeholder="Search ID, date, coords..." oninput="applyFilters()" />
          <select id="sevFilter" onchange="applyFilters()">
            <option value="ALL">All Severities</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </select>
          <div class="view-toggle">
            <button id="btnTable" class="active" onclick="setView('table')">Table</button>
            <button id="btnCards" onclick="setView('cards')">Photo Cards</button>
          </div>
        </div>
      </div>

      <div id="tableWrap" style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Evidence</th>
              <th>Timestamp</th>
              <th>Severity</th>
              <th>Confidence</th>
              <th>Coordinates</th>
              <th>Google Maps (Free)</th>
            </tr>
          </thead>
          <tbody id="potholeTable">
            {% for p in records %}
            <tr data-severity="{{ p.severity }}" data-search="{{ p.id }} {{ p.detected_at }} {{ p.latitude }} {{ p.longitude }} {{ p.severity }}">
              <td><strong>#{{ p.id }}</strong></td>
              <td><img class="thumb" src="{{ p.snapshot_path }}" alt="Pothole {{ p.id }}" onclick="openPreview('{{ p.snapshot_path }}')" /></td>
              <td>{{ p.detected_at }}</td>
              <td><span class="badge badge-{{ p.severity }}">{{ p.severity }}</span></td>
              <td>
                <div class="conf-wrap">
                  <div class="conf-track"><div class="conf-fill" style="width:{{ '%.0f'|format(p.confidence * 100) }}%"></div></div>
                  <span>{{ "%.0f"|format(p.confidence * 100) }}%</span>
                </div>
              </td>
              <td>{{ "%.6f"|format(p.latitude) }}, {{ "%.6f"|format(p.longitude) }}</td>
              <td><a class="btn sm secondary" href="{{ p.google_maps_url }}" target="_blank" rel="noopener">View Pin &nearr;</a></td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
      </div>

      <div id="cardsGrid" class="cards-grid">
        {% for p in records %}
        <div class="ev-card" data-severity="{{ p.severity }}" data-search="{{ p.id }} {{ p.detected_at }} {{ p.latitude }} {{ p.longitude }} {{ p.severity }}">
          <img src="{{ p.snapshot_path }}" alt="Pothole {{ p.id }}" onclick="openPreview('{{ p.snapshot_path }}')" />
          <div class="ev-body">
            <div class="ev-top">
              <strong>Pothole #{{ p.id }}</strong>
              <span class="badge badge-{{ p.severity }}">{{ p.severity }}</span>
            </div>
            <div style="color:var(--muted);font-size:0.78rem;">{{ p.detected_at }}</div>
            <div>Confidence: <strong>{{ "%.0f"|format(p.confidence * 100) }}%</strong> &bull; Area: {{ "%.1f"|format(p.area_ratio * 100) }}%</div>
            <div style="color:var(--muted);font-size:0.8rem;">{{ "%.6f"|format(p.latitude) }}, {{ "%.6f"|format(p.longitude) }}</div>
            <a class="map-link" href="{{ p.google_maps_url }}" target="_blank" rel="noopener">Open in Google Maps &nearr;</a>
          </div>
        </div>
        {% endfor %}
      </div>
    </section>
  </div>

  <div id="imgModal" class="modal" onclick="this.classList.remove('open')">
    <img id="modalImg" src="" alt="Snapshot preview" />
  </div>

  <script>
    const records = {{ records_json | safe }};
    const sevColor = { HIGH: "#ef4444", MEDIUM: "#f59e0b", LOW: "#22c55e" };

    function openPreview(src) {
      document.getElementById("modalImg").src = src;
      document.getElementById("imgModal").classList.add("open");
    }

    function setView(mode) {
      document.getElementById("tableWrap").style.display = mode === "table" ? "block" : "none";
      document.getElementById("cardsGrid").style.display = mode === "cards" ? "grid" : "none";
      document.getElementById("btnTable").classList.toggle("active", mode === "table");
      document.getElementById("btnCards").classList.toggle("active", mode === "cards");
    }

    function applyFilters() {
      const sev = document.getElementById("sevFilter").value;
      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      document.querySelectorAll("#potholeTable tr, #cardsGrid .ev-card").forEach((el) => {
        const matchSev = (sev === "ALL" || el.dataset.severity === sev);
        const matchQ = (!q || (el.dataset.search || "").toLowerCase().includes(q));
        el.style.display = (matchSev && matchQ) ? "" : "none";
      });
    }

    // Render SVG Donut Chart
    (function renderDonut() {
      const svg = document.getElementById("donutSvg");
      const total = records.length;
      const r = 46, cx = 62, cy = 62, circ = 2 * Math.PI * r;
      const counts = {
        HIGH: records.filter(x => x.severity === "HIGH").length,
        MEDIUM: records.filter(x => x.severity === "MEDIUM").length,
        LOW: records.filter(x => x.severity === "LOW").length,
      };
      let html = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#1e293b" stroke-width="14"/>`;
      if (total > 0) {
        let offset = 0;
        for (const key of ["HIGH", "MEDIUM", "LOW"]) {
          const len = (counts[key] / total) * circ;
          if (len > 0) {
            html += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${sevColor[key]}" stroke-width="14" stroke-dasharray="${len} ${circ - len}" stroke-dashoffset="${-offset}" transform="rotate(-90 ${cx} ${cy})"/>`;
            offset += len;
          }
        }
      }
      html += `<text x="${cx}" y="${cy + 5}" text-anchor="middle" fill="#f8fafc" font-size="20" font-weight="800">${total}</text>`;
      svg.innerHTML = html;
    })();

    // Render Top Priority List
    (function renderPriority() {
      const list = document.getElementById("priorityList");
      const rank = { HIGH: 3, MEDIUM: 2, LOW: 1 };
      const top = records.slice().sort((a, b) => (rank[b.severity] - rank[a.severity]) || (b.confidence - a.confidence)).slice(0, 3);
      if (!top.length) {
        list.innerHTML = '<div style="color:var(--muted);font-size:0.84rem;">No potholes logged in this report.</div>';
        return;
      }
      list.innerHTML = top.map(p => `
        <div class="priority-item">
          <div>
            <strong>#${p.id}</strong> <span class="badge badge-${p.severity}">${p.severity}</span>
            <div style="color:var(--muted);font-size:0.76rem;margin-top:2px;">${p.latitude.toFixed(5)}, ${p.longitude.toFixed(5)}</div>
          </div>
          <a class="map-link" href="${p.google_maps_url}" target="_blank" rel="noopener">Pin &nearr;</a>
        </div>
      `).join("");
    })();

    // Render Leaflet Map or Offline Coordinate Plot
    if (typeof L !== "undefined") {
      const defaultCenter = records.length ? [records[0].latitude, records[0].longitude] : [28.6139, 77.2090];
      const map = L.map("map").setView(defaultCenter, records.length ? 16 : 12);

      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap contributors"
      }).addTo(map);

      const latlngs = [];
      records.forEach((p) => {
        latlngs.push([p.latitude, p.longitude]);
        const marker = L.circleMarker([p.latitude, p.longitude], {
          radius: p.severity === "HIGH" ? 10 : p.severity === "MEDIUM" ? 8 : 6,
          color: "#ffffff", weight: 1.5,
          fillColor: sevColor[p.severity] || "#38bdf8", fillOpacity: 0.92
        }).addTo(map);

        marker.bindPopup(`
          <div style="min-width:200px;color:#111">
            <strong>Pothole #${p.id} (${p.severity})</strong><br/>
            <small>${p.detected_at}</small><br/>
            Confidence: ${(p.confidence * 100).toFixed(0)}%<br/>
            <img src="${p.snapshot_path}" style="width:100%;max-height:115px;object-fit:cover;margin:6px 0;border-radius:4px;" /><br/>
            <a href="${p.google_maps_url}" target="_blank" rel="noopener">Open in Google Maps &nearr;</a>
          </div>
        `);
      });

      if (latlngs.length > 1) {
        L.polyline(latlngs, { color: "#38bdf8", weight: 3, opacity: 0.7, dashArray: "6 6" }).addTo(map);
        map.fitBounds(latlngs, { padding: [30, 30] });
      }
    } else {
      document.getElementById("mapTag").textContent = "Offline Coordinate Plot";
      const mapEl = document.getElementById("map");
      mapEl.style.background = "#090e1a";
      const canvas = document.createElement("canvas");
      canvas.style.width = "100%"; canvas.style.height = "100%"; canvas.style.display = "block";
      mapEl.appendChild(canvas);
      const w = mapEl.clientWidth || 640, h = 420;
      canvas.width = w; canvas.height = h;
      const ctx = canvas.getContext("2d");
      ctx.strokeStyle = "#1e293b";
      for (let x = 40; x < w; x += 48) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke(); }
      for (let y = 40; y < h; y += 48) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); }
      if (records.length) {
        const minLat = Math.min(...records.map(r => r.latitude)) - 0.0005;
        const maxLat = Math.max(...records.map(r => r.latitude)) + 0.0005;
        const minLon = Math.min(...records.map(r => r.longitude)) - 0.0005;
        const maxLon = Math.max(...records.map(r => r.longitude)) + 0.0005;
        const proj = (lat, lon) => [
          48 + ((lon - minLon) / (maxLon - minLon)) * (w - 96),
          (h - 48) - ((lat - minLat) / (maxLat - minLat)) * (h - 96),
        ];
        if (records.length > 1) {
          ctx.strokeStyle = "rgba(56, 189, 248, 0.7)"; ctx.lineWidth = 2.5; ctx.setLineDash([6, 5]);
          ctx.beginPath();
          records.forEach((p, i) => { const [x, y] = proj(p.latitude, p.longitude); i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); });
          ctx.stroke(); ctx.setLineDash([]);
        }
        records.forEach(p => {
          const [x, y] = proj(p.latitude, p.longitude);
          ctx.fillStyle = sevColor[p.severity] || "#38bdf8"; ctx.strokeStyle = "#fff"; ctx.lineWidth = 2;
          ctx.beginPath(); ctx.arc(x, y, p.severity === "HIGH" ? 10 : 8, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
          ctx.fillStyle = "#f8fafc"; ctx.font = "bold 11px system-ui, sans-serif";
          ctx.fillText(`#${p.id} ${p.severity}`, x + 12, y + 4);
        });
      }
    }
  </script>
</body>
</html>
"""
)


@dataclass(slots=True)
class ReportSummary:
    """Aggregated summary statistics for an inspection run."""

    total: int
    high: int
    medium: int
    low: int
    avg_conf: float


@dataclass(slots=True)
class GeneratedReports:
    """Paths to generated report artifacts."""

    html_path: Path
    csv_path: Path
    geojson_path: Path


def build_google_maps_route_url(records: list[PotholeRecord], max_waypoints: int = 10) -> str | None:
    """Build a free multi-stop Google Maps directions URL (no API key required)."""
    if not records:
        return None
    if len(records) == 1:
        return records[0].google_maps_url

    # Subsample evenly if there are more than max_waypoints stops
    if len(records) > max_waypoints:
        step = (len(records) - 1) / float(max_waypoints - 1)
        sampled = [records[int(round(i * step))] for i in range(max_waypoints)]
    else:
        sampled = records

    coords = "/".join(f"{r.latitude:.6f},{r.longitude:.6f}" for r in sampled)
    return f"https://www.google.com/maps/dir/{coords}"


def summarize_records(records: list[PotholeRecord]) -> ReportSummary:
    """Compute severity counts and average detection confidence."""
    high = sum(1 for r in records if r.severity == "HIGH")
    medium = sum(1 for r in records if r.severity == "MEDIUM")
    low = sum(1 for r in records if r.severity == "LOW")
    avg_conf = (sum(r.confidence for r in records) / len(records)) if records else 0.0
    return ReportSummary(total=len(records), high=high, medium=medium, low=low, avg_conf=avg_conf)


class ReportGenerator:
    """Generates HTML (Leaflet/OSM map), CSV, and GeoJSON reports from stored detections."""

    def __init__(self, cfg: ReportConfig) -> None:
        self.cfg = cfg
        self.output_dir = Path(cfg.output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate(self, records: list[PotholeRecord]) -> GeneratedReports:
        """Write HTML dashboard, CSV spreadsheet, and GeoJSON map layer."""
        html_path = self.output_dir / "pothole_report.html"
        csv_path = self.output_dir / "potholes.csv"
        geojson_path = self.output_dir / "potholes.geojson"

        self._write_html(html_path, records)
        self._write_csv(csv_path, records)
        self._write_geojson(geojson_path, records)
        return GeneratedReports(html_path=html_path, csv_path=csv_path, geojson_path=geojson_path)

    def _write_html(self, path: Path, records: list[PotholeRecord]) -> None:
        summary = summarize_records(records)
        route_url = build_google_maps_route_url(records)
        records_payload = [
            {
                "id": r.id,
                "detected_at": r.detected_at,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "severity": r.severity,
                "confidence": r.confidence,
                "area_ratio": r.area_ratio,
                "snapshot_path": r.snapshot_path,
                "google_maps_url": r.google_maps_url,
            }
            for r in records
        ]
        rendered = _HTML_TEMPLATE.render(
            title=self.cfg.report_title,
            generated_at=datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
            summary=summary,
            records=records,
            records_json=json.dumps(records_payload),
            route_url=route_url,
        )
        path.write_text(rendered, encoding="utf-8")

    @staticmethod
    def _write_csv(path: Path, records: list[PotholeRecord]) -> None:
        fieldnames = [
            "id",
            "detected_at",
            "latitude",
            "longitude",
            "severity",
            "confidence",
            "area_ratio",
            "gps_source",
            "snapshot_path",
            "google_maps_url",
        ]
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for r in records:
                writer.writerow(
                    {
                        "id": r.id,
                        "detected_at": r.detected_at,
                        "latitude": f"{r.latitude:.6f}",
                        "longitude": f"{r.longitude:.6f}",
                        "severity": r.severity,
                        "confidence": f"{r.confidence:.4f}",
                        "area_ratio": f"{r.area_ratio:.5f}",
                        "gps_source": r.gps_source,
                        "snapshot_path": r.snapshot_path,
                        "google_maps_url": r.google_maps_url,
                    }
                )

    @staticmethod
    def _write_geojson(path: Path, records: list[PotholeRecord]) -> None:
        features = [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [r.longitude, r.latitude],
                },
                "properties": {
                    "id": r.id,
                    "detected_at": r.detected_at,
                    "severity": r.severity,
                    "confidence": r.confidence,
                    "area_ratio": r.area_ratio,
                    "gps_source": r.gps_source,
                    "snapshot_path": r.snapshot_path,
                    "google_maps_url": r.google_maps_url,
                },
            }
            for r in records
        ]
        collection = {"type": "FeatureCollection", "features": features}
        path.write_text(json.dumps(collection, indent=2), encoding="utf-8")
