"""Local live web dashboard serving real-time video, map, telemetry, and reports."""

from __future__ import annotations

import json
import logging
import mimetypes
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import numpy as np

from pothole_detector.config import WebConfig
from pothole_detector.gps import GPSFix
from pothole_detector.model.detector import Detection
from pothole_detector.reporter import ReportGenerator, build_google_maps_route_url, summarize_records
from pothole_detector.storage import PotholeRecord, PotholeStore, draw_detections

logger = logging.getLogger(__name__)

_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{{ title }} — Local Live Dashboard</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <style>
    :root {
      --bg: #0b1120;
      --card: #162032;
      --card-2: #1e293b;
      --border: #334155;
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
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      padding: 20px;
    }
    .container { max-width: 1360px; margin: 0 auto; }
    header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 14px;
      margin-bottom: 16px;
    }
    .title-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    h1 { margin: 0; font-size: 1.5rem; }
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 700;
      background: rgba(56, 189, 248, 0.14);
      color: var(--accent);
      border: 1px solid rgba(56, 189, 248, 0.35);
    }
    .pill.live {
      background: rgba(34, 197, 94, 0.16);
      color: #86efac;
      border-color: rgba(34, 197, 94, 0.4);
    }
    .pulse {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: currentColor;
      animation: blink 1.4s infinite;
    }
    @keyframes blink { 0%, 100% { opacity: 1; } 50% { opacity: 0.3; } }
    .subtitle { color: var(--muted); font-size: 0.88rem; margin-top: 4px; }
    .actions { display: flex; gap: 8px; flex-wrap: wrap; }
    .btn {
      background: #0284c7;
      color: #fff;
      border: none;
      padding: 8px 13px;
      border-radius: 8px;
      text-decoration: none;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
    }
    .btn.secondary { background: var(--card-2); border: 1px solid var(--border); color: var(--text); }
    .btn.disabled { opacity: 0.45; pointer-events: none; }
    .telemetry {
      display: flex;
      flex-wrap: wrap;
      gap: 18px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 16px;
      margin-bottom: 16px;
      font-size: 0.86rem;
      color: var(--muted);
    }
    .telemetry strong { color: var(--text); }
    .kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .kpi {
      background: var(--card);
      border: 1px solid var(--border);
      border-top: 3px solid var(--accent);
      border-radius: 12px;
      padding: 14px 16px;
      box-shadow: 0 6px 18px rgba(0, 0, 0, 0.2);
    }
    .kpi.high { border-top-color: var(--high); }
    .kpi.medium { border-top-color: var(--medium); }
    .kpi.low { border-top-color: var(--low); }
    .kpi-label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-value { font-size: 1.75rem; font-weight: 800; margin-top: 4px; }
    .sev-bar {
      height: 8px; border-radius: 999px; overflow: hidden; display: flex;
      background: var(--card); border: 1px solid var(--border); margin-bottom: 16px;
    }
    .grid-2 {
      display: grid;
      grid-template-columns: minmax(300px, 1fr) minmax(320px, 1.35fr);
      gap: 16px;
      margin-bottom: 16px;
    }
    @media (max-width: 920px) { .grid-2 { grid-template-columns: 1fr; } }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
    }
    .card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 10px;
      gap: 10px;
      flex-wrap: wrap;
    }
    .card-title { font-weight: 700; font-size: 0.96rem; }
    .stream-box {
      position: relative;
      width: 100%;
      aspect-ratio: 4 / 3;
      background: #020617;
      border-radius: 8px;
      overflow: hidden;
      border: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .stream-box img { width: 100%; height: 100%; object-fit: contain; display: block; }
    .stream-placeholder { color: var(--muted); font-size: 0.9rem; text-align: center; padding: 20px; }
    #map { height: 100%; min-height: 360px; width: 100%; border-radius: 8px; }
    .legend { display: flex; gap: 14px; font-size: 0.82rem; color: var(--muted); margin-top: 8px; }
    .dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 5px; }
    .controls { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    select, input[type="search"] {
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 6px 10px;
      border-radius: 6px;
      font-size: 0.86rem;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
    th, td {
      padding: 9px 10px;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: middle;
    }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 0.74rem;
      font-weight: 700;
    }
    .badge-HIGH { background: rgba(239, 68, 68, 0.2); color: #fca5a5; }
    .badge-MEDIUM { background: rgba(245, 158, 11, 0.2); color: #fcd34d; }
    .badge-LOW { background: rgba(34, 197, 94, 0.2); color: #86efac; }
    .thumb {
      width: 108px;
      height: 68px;
      object-fit: cover;
      border-radius: 8px;
      border: 1px solid var(--border);
      cursor: pointer;
      transition: transform 0.12s ease;
    }
    .thumb:hover { transform: scale(1.04); }
    tbody tr:hover { background: rgba(56, 189, 248, 0.05); }
    .conf-wrap { display: flex; align-items: center; gap: 8px; min-width: 105px; }
    .conf-track { flex: 1; height: 7px; border-radius: 999px; background: var(--bg); overflow: hidden; }
    .conf-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #38bdf8, #22c55e); }
    .pin-btn {
      display: inline-block; padding: 5px 10px; border-radius: 7px;
      background: rgba(56, 189, 248, 0.12); border: 1px solid rgba(56, 189, 248, 0.35);
      color: var(--accent); text-decoration: none; font-size: 0.8rem; font-weight: 600;
    }
    .pin-btn:hover { background: rgba(56, 189, 248, 0.22); }
    a.map-link { color: var(--accent); text-decoration: none; font-weight: 600; }
    a.map-link:hover { text-decoration: underline; }
    .empty-msg { text-align: center; color: var(--muted); padding: 24px; }
    .modal {
      display: none;
      position: fixed;
      inset: 0;
      background: rgba(0, 0, 0, 0.82);
      z-index: 9999;
      align-items: center;
      justify-content: center;
      padding: 20px;
    }
    .modal.open { display: flex; }
    .modal img { max-width: 92vw; max-height: 88vh; border-radius: 10px; border: 1px solid var(--border); }
    @media print {
      body { background: #fff; color: #111; }
      .card, .kpi, .telemetry { background: #fff; border-color: #ddd; }
      .actions, .controls, .stream-card { display: none; }
    }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <div class="title-row">
          <h1>{{ title }}</h1>
          <span id="modePill" class="pill"><span class="pulse"></span> CONNECTING</span>
        </div>
        <div class="subtitle">Local Live Dashboard &bull; Auto-updates every 2s &bull; Free OpenStreetMap + Google Maps Links</div>
      </div>
      <div class="actions">
        <button id="stopBtn" class="btn" style="display:none;background:#dc2626;" onclick="stopInspection()">Finish &amp; Save Report</button>
        <a id="routeBtn" class="btn disabled" href="#" target="_blank" rel="noopener">Open Route in Google Maps</a>
        <a class="btn secondary" href="/download/csv">Export CSV</a>
        <a class="btn secondary" href="/download/geojson">Export GeoJSON</a>
        <a class="btn secondary" href="/download/html">Download Report HTML</a>
        <button class="btn secondary" onclick="window.print()">Print / PDF</button>
      </div>
    </header>

    <div class="telemetry">
      <span>Backend: <strong id="telBackend">-</strong></span>
      <span>FPS: <strong id="telFps">0.0</strong></span>
      <span>Frames: <strong id="telFrames">0</strong></span>
      <span>Live GPS: <strong id="telGps">Waiting...</strong></span>
      <span>GPS Source: <strong id="telGpsSrc">-</strong></span>
    </div>

    <section class="kpis">
      <div class="kpi"><div class="kpi-label">Total Potholes</div><div id="kpiTotal" class="kpi-value">0</div></div>
      <div class="kpi high"><div class="kpi-label">High Severity</div><div id="kpiHigh" class="kpi-value" style="color:var(--high)">0</div></div>
      <div class="kpi medium"><div class="kpi-label">Medium Severity</div><div id="kpiMed" class="kpi-value" style="color:var(--medium)">0</div></div>
      <div class="kpi low"><div class="kpi-label">Low Severity</div><div id="kpiLow" class="kpi-value" style="color:var(--low)">0</div></div>
      <div class="kpi"><div class="kpi-label">Avg Confidence</div><div id="kpiConf" class="kpi-value">0%</div></div>
    </section>
    <div class="sev-bar" title="Severity distribution">
      <div id="barHigh" style="width:0%;background:var(--high);transition:width 0.3s ease;"></div>
      <div id="barMed" style="width:0%;background:var(--medium);transition:width 0.3s ease;"></div>
      <div id="barLow" style="width:0%;background:var(--low);transition:width 0.3s ease;"></div>
    </div>

    <section class="grid-2">
      <div class="card stream-card">
        <div class="card-header">
          <span class="card-title">Live ESP32-CAM Detection Feed</span>
          <span id="streamStatus" style="font-size:0.8rem;color:var(--muted)">Waiting for frames</span>
        </div>
        <div class="stream-box">
          <img id="liveImg" src="/stream.mjpg" alt="Live camera feed"
               onload="onStreamLoad()"
               onerror="onStreamError()" />
          <div id="streamEmpty" class="stream-placeholder" style="display:none">
            No live camera stream active right now.<br/>
            Showing saved detections from the database below.
          </div>
        </div>
      </div>

      <div class="card" style="display:flex;flex-direction:column;">
        <div class="card-header">
          <span class="card-title">Detected Locations Map <span id="mapModeTag" style="font-size:0.78rem;color:var(--muted)">(OpenStreetMap)</span></span>
          <button class="btn secondary" style="padding:4px 10px;font-size:0.78rem" onclick="fitMap()">Fit All Pins</button>
        </div>
        <div id="map" style="flex:1;"></div>
        <div id="offlinePinInfo" style="display:none;margin-top:8px;padding:8px 10px;border-radius:8px;background:var(--bg);border:1px solid var(--border);font-size:0.82rem;"></div>
        <div class="legend">
          <span><span class="dot" style="background:var(--high)"></span>High</span>
          <span><span class="dot" style="background:var(--medium)"></span>Medium</span>
          <span><span class="dot" style="background:var(--low)"></span>Low</span>
          <span><span class="dot" style="background:var(--accent)"></span>Live GPS</span>
        </div>
      </div>
    </section>

    <section class="card">
      <div class="card-header">
        <span class="card-title">Detected Potholes Log</span>
        <div class="controls">
          <input id="searchInput" type="search" placeholder="Search ID, date, GPS..." oninput="renderTable()" />
          <select id="sevFilter" onchange="renderTable()">
            <option value="ALL">All Severities</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </select>
        </div>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Snapshot</th>
              <th>Timestamp</th>
              <th>Severity</th>
              <th>Confidence</th>
              <th>Coordinates</th>
              <th>GPS Source</th>
              <th>Google Maps (Free)</th>
            </tr>
          </thead>
          <tbody id="potholeTable"></tbody>
        </table>
      </div>
    </section>
  </div>

  <div id="imgModal" class="modal" onclick="this.classList.remove('open')">
    <img id="modalImg" src="" alt="Snapshot preview" />
  </div>

  <script>
    const sevColor = { HIGH: "#ef4444", MEDIUM: "#f59e0b", LOW: "#22c55e" };
    const hasLeaflet = (typeof L !== "undefined");

    let map = null;
    let markerLayer = null;
    let routeLayer = null;
    let liveMarker = null;
    let offlineCanvas = null;
    let offlineScreenPins = [];

    if (hasLeaflet) {
      map = L.map("map").setView([28.6139, 77.2090], 13);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap contributors"
      }).addTo(map);
      markerLayer = L.layerGroup().addTo(map);
      routeLayer = L.layerGroup().addTo(map);
    } else {
      document.getElementById("mapModeTag").textContent = "(Offline Coordinate Plot — no internet needed)";
      const mapDiv = document.getElementById("map");
      mapDiv.style.background = "#0b1120";
      mapDiv.style.border = "1px solid var(--border)";
      mapDiv.style.position = "relative";
      offlineCanvas = document.createElement("canvas");
      offlineCanvas.style.width = "100%";
      offlineCanvas.style.height = "100%";
      offlineCanvas.style.minHeight = "360px";
      offlineCanvas.style.display = "block";
      offlineCanvas.style.cursor = "pointer";
      mapDiv.appendChild(offlineCanvas);

      offlineCanvas.addEventListener("click", (ev) => {
        const rect = offlineCanvas.getBoundingClientRect();
        const cx = ev.clientX - rect.left;
        const cy = ev.clientY - rect.top;
        let hit = null;
        for (const pin of offlineScreenPins) {
          if (Math.hypot(pin.x - cx, pin.y - cy) <= 14) { hit = pin.rec; break; }
        }
        const info = document.getElementById("offlinePinInfo");
        if (hit) {
          info.style.display = "block";
          info.innerHTML = `<strong>Pothole #${hit.id} (${hit.severity})</strong> &bull; ${hit.latitude.toFixed(6)}, ${hit.longitude.toFixed(6)} &bull; Confidence ${(hit.confidence * 100).toFixed(0)}% &bull; <a class="map-link" href="${hit.google_maps_url}" target="_blank" rel="noopener">Open in Google Maps &nearr;</a>`;
        }
      });
    }

    let latestRecords = [];
    let latestLivePos = null;
    let mapInitialized = false;
    let lastMarkerSig = "";
    let mjpegFailures = 0;
    let snapshotPollTimer = null;
    let streamShowing = false;

    function onStreamLoad() {
      streamShowing = true;
      document.getElementById("streamEmpty").style.display = "none";
      document.getElementById("liveImg").style.display = "block";
    }

    function onStreamError() {
      streamShowing = false;
      mjpegFailures += 1;
      const img = document.getElementById("liveImg");
      img.style.display = "none";
      document.getElementById("streamEmpty").style.display = "block";
    }

    function ensureLiveVideo(isLive) {
      const img = document.getElementById("liveImg");
      if (!isLive) {
        if (snapshotPollTimer) { clearInterval(snapshotPollTimer); snapshotPollTimer = null; }
        return;
      }
      if (mjpegFailures >= 2) {
        if (!snapshotPollTimer) {
          snapshotPollTimer = setInterval(() => {
            img.src = "/frame.jpg?t=" + Date.now();
          }, 180);
        }
        return;
      }
      if (!streamShowing) {
        img.src = "/stream.mjpg?t=" + Date.now();
      }
    }

    async function stopInspection() {
      const btn = document.getElementById("stopBtn");
      btn.disabled = true;
      btn.textContent = "Saving Report...";
      try {
        await fetch("/api/stop", { method: "POST" });
        document.getElementById("modePill").className = "pill";
        document.getElementById("modePill").textContent = "REPORT SAVED";
        btn.style.display = "none";
        alert("Inspection finished! Your report is saved in the 'reports' folder. You can also click Print / PDF or Export CSV above.");
      } catch (e) {
        btn.disabled = false;
        btn.textContent = "Finish & Save Report";
      }
    }

    function fitMap() {
      if (!hasLeaflet) { drawOfflineMap(latestRecords, latestLivePos); return; }
      const pts = latestRecords.map(p => [p.latitude, p.longitude]);
      if (!pts.length && latestLivePos) pts.push(latestLivePos);
      if (!pts.length) return;
      if (pts.length === 1) map.setView(pts[0], 16);
      else map.fitBounds(pts, { padding: [30, 30] });
    }

    function openPreview(src) {
      document.getElementById("modalImg").src = src;
      document.getElementById("imgModal").classList.add("open");
    }

    function renderTable() {
      const tbody = document.getElementById("potholeTable");
      const sev = document.getElementById("sevFilter").value;
      const q = document.getElementById("searchInput").value.trim().toLowerCase();

      const filtered = latestRecords.filter(p => {
        if (sev !== "ALL" && p.severity !== sev) return false;
        if (!q) return true;
        return (
          String(p.id).includes(q) ||
          p.detected_at.toLowerCase().includes(q) ||
          p.gps_source.toLowerCase().includes(q) ||
          p.severity.toLowerCase().includes(q)
        );
      });

      if (!filtered.length) {
        tbody.innerHTML = '<tr><td colspan="8" class="empty-msg">No potholes recorded yet.</td></tr>';
        return;
      }

      tbody.innerHTML = filtered.slice().reverse().map(p => `
        <tr>
          <td><strong>#${p.id}</strong></td>
          <td><img class="thumb" src="/${p.snapshot_path}" alt="Pothole ${p.id}" onclick="openPreview('/${p.snapshot_path}')" /></td>
          <td>${p.detected_at}</td>
          <td><span class="badge badge-${p.severity}">${p.severity}</span></td>
          <td>
            <div class="conf-wrap">
              <div class="conf-track"><div class="conf-fill" style="width:${(p.confidence * 100).toFixed(0)}%"></div></div>
              <span>${(p.confidence * 100).toFixed(0)}%</span>
            </div>
          </td>
          <td>${p.latitude.toFixed(6)}, ${p.longitude.toFixed(6)}</td>
          <td>${p.gps_source}</td>
          <td><a class="pin-btn" href="${p.google_maps_url}" target="_blank" rel="noopener">View Pin &nearr;</a></td>
        </tr>
      `).join("");
    }

    function drawOfflineMap(records, livePos) {
      if (!offlineCanvas) return;
      const w = offlineCanvas.clientWidth || 500;
      const h = offlineCanvas.clientHeight || 360;
      if (offlineCanvas.width !== w || offlineCanvas.height !== h) {
        offlineCanvas.width = w;
        offlineCanvas.height = h;
      }
      const ctx = offlineCanvas.getContext("2d");
      ctx.clearRect(0, 0, w, h);

      // Subtle coordinate grid
      ctx.strokeStyle = "#1e293b";
      ctx.lineWidth = 1;
      for (let x = 40; x < w; x += 48) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke(); }
      for (let y = 40; y < h; y += 48) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); }

      const allPts = records.map(r => ({ lat: r.latitude, lon: r.longitude }));
      if (livePos) allPts.push({ lat: livePos[0], lon: livePos[1] });
      if (!allPts.length) {
        ctx.fillStyle = "#94a3b8";
        ctx.font = "14px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("Waiting for GPS coordinates or detections...", w / 2, h / 2);
        return;
      }

      let minLat = Math.min(...allPts.map(p => p.lat));
      let maxLat = Math.max(...allPts.map(p => p.lat));
      let minLon = Math.min(...allPts.map(p => p.lon));
      let maxLon = Math.max(...allPts.map(p => p.lon));
      const padLat = Math.max(0.0005, (maxLat - minLat) * 0.25);
      const padLon = Math.max(0.0005, (maxLon - minLon) * 0.25);
      minLat -= padLat; maxLat += padLat; minLon -= padLon; maxLon += padLon;

      const proj = (lat, lon) => [
        40 + ((lon - minLon) / (maxLon - minLon)) * (w - 80),
        (h - 40) - ((lat - minLat) / (maxLat - minLat)) * (h - 80),
      ];

      // Route polyline
      if (records.length > 1) {
        ctx.strokeStyle = "rgba(56, 189, 248, 0.7)";
        ctx.lineWidth = 2.5;
        ctx.setLineDash([6, 5]);
        ctx.beginPath();
        records.forEach((p, idx) => {
          const [px, py] = proj(p.latitude, p.longitude);
          if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        });
        ctx.stroke();
        ctx.setLineDash([]);
      }

      // Detection pins
      offlineScreenPins = [];
      records.forEach((p) => {
        const [px, py] = proj(p.latitude, p.longitude);
        offlineScreenPins.push({ x: px, y: py, rec: p });
        ctx.fillStyle = sevColor[p.severity] || "#38bdf8";
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(px, py, p.severity === "HIGH" ? 10 : 8, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#f8fafc";
        ctx.font = "bold 11px system-ui, sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(`#${p.id} ${p.severity}`, px + 12, py + 4);
      });

      // Live GPS dot
      if (livePos) {
        const [lx, ly] = proj(livePos[0], livePos[1]);
        ctx.fillStyle = "rgba(56, 189, 248, 0.28)";
        ctx.beginPath(); ctx.arc(lx, ly, 13, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "#38bdf8";
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(lx, ly, 6, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      }
    }

    function updateMap(records, livePos) {
      if (!hasLeaflet) {
        drawOfflineMap(records, livePos);
        return;
      }

      if (livePos) {
        if (!liveMarker) {
          liveMarker = L.circleMarker(livePos, {
            radius: 7, color: "#ffffff", weight: 2, fillColor: "#38bdf8", fillOpacity: 0.95
          }).addTo(map).bindPopup("Current Camera GPS");
        } else {
          liveMarker.setLatLng(livePos);
        }
      }

      const sig = records.map(r => `${r.id}:${r.severity}:${r.confidence}`).join("|");
      if (sig === lastMarkerSig) return;
      lastMarkerSig = sig;

      markerLayer.clearLayers();
      routeLayer.clearLayers();
      const latlngs = [];

      records.forEach(p => {
        latlngs.push([p.latitude, p.longitude]);
        const m = L.circleMarker([p.latitude, p.longitude], {
          radius: p.severity === "HIGH" ? 10 : p.severity === "MEDIUM" ? 8 : 6,
          color: "#ffffff",
          weight: 1.5,
          fillColor: sevColor[p.severity] || "#38bdf8",
          fillOpacity: 0.92
        }).addTo(markerLayer);

        m.bindPopup(`
          <div style="min-width:190px;color:#111">
            <strong>Pothole #${p.id} (${p.severity})</strong><br/>
            <small>${p.detected_at}</small><br/>
            Confidence: ${(p.confidence * 100).toFixed(0)}%<br/>
            <img src="/${p.snapshot_path}" style="width:100%;max-height:110px;object-fit:cover;margin:6px 0;border-radius:4px;" /><br/>
            <a href="${p.google_maps_url}" target="_blank" rel="noopener">Open in Google Maps &nearr;</a>
          </div>
        `);
      });

      if (latlngs.length > 1) {
        L.polyline(latlngs, { color: "#38bdf8", weight: 3, opacity: 0.65, dashArray: "6 6" }).addTo(routeLayer);
      }
      if (!mapInitialized && (latlngs.length > 0 || livePos)) {
        fitMap();
        mapInitialized = true;
      }
    }

    async function refreshData() {
      try {
        const res = await fetch("/api/data");
        if (!res.ok) return;
        const data = await res.json();

        const pill = document.getElementById("modePill");
        const stopBtn = document.getElementById("stopBtn");
        if (data.live) {
          pill.className = "pill live";
          pill.innerHTML = '<span class="pulse"></span> LIVE STREAM';
          document.getElementById("streamStatus").textContent = "Streaming";
          stopBtn.style.display = "inline-block";
        } else {
          pill.className = "pill";
          pill.textContent = "ARCHIVE VIEW";
          document.getElementById("streamStatus").textContent = "Offline";
          stopBtn.style.display = "none";
        }

        const tel = data.telemetry;
        document.getElementById("telBackend").textContent = tel.backend || "-";
        document.getElementById("telFps").textContent = Number(tel.fps || 0).toFixed(1);
        document.getElementById("telFrames").textContent = tel.frames || 0;
        document.getElementById("telGps").textContent = (tel.lat != null && tel.lon != null)
          ? `${Number(tel.lat).toFixed(5)}, ${Number(tel.lon).toFixed(5)}`
          : "Waiting...";
        document.getElementById("telGpsSrc").textContent = tel.gps_source || "-";

        const s = data.summary;
        document.getElementById("kpiTotal").textContent = s.total;
        document.getElementById("kpiHigh").textContent = s.high;
        document.getElementById("kpiMed").textContent = s.medium;
        document.getElementById("kpiLow").textContent = s.low;
        document.getElementById("kpiConf").textContent = `${Math.round((s.avg_conf || 0) * 100)}%`;
        const tot = Math.max(1, s.total || 0);
        document.getElementById("barHigh").style.width = `${s.total ? (s.high * 100 / tot).toFixed(1) : 0}%`;
        document.getElementById("barMed").style.width = `${s.total ? (s.medium * 100 / tot).toFixed(1) : 0}%`;
        document.getElementById("barLow").style.width = `${s.total ? (s.low * 100 / tot).toFixed(1) : 0}%`;

        const routeBtn = document.getElementById("routeBtn");
        if (data.route_url) {
          routeBtn.href = data.route_url;
          routeBtn.classList.remove("disabled");
        } else {
          routeBtn.href = "#";
          routeBtn.classList.add("disabled");
        }

        latestRecords = data.potholes || [];
        latestLivePos = (tel.lat != null && tel.lon != null) ? [Number(tel.lat), Number(tel.lon)] : null;
        ensureLiveVideo(Boolean(data.live));
        updateMap(latestRecords, latestLivePos);
        renderTable();
      } catch (err) {
        console.debug("Dashboard poll error:", err);
      }
    }

    refreshData();
    setInterval(refreshData, 2000);
  </script>
</body>
</html>
"""


@dataclass(slots=True)
class LiveTelemetry:
    """Runtime pipeline status displayed on the local dashboard."""

    live: bool = False
    backend: str = "archive"
    fps: float = 0.0
    frames: int = 0
    lat: float | None = None
    lon: float | None = None
    gps_source: str = "-"


def _record_to_dict(r: PotholeRecord) -> dict[str, object]:
    return {
        "id": r.id,
        "detected_at": r.detected_at,
        "latitude": r.latitude,
        "longitude": r.longitude,
        "severity": r.severity,
        "confidence": r.confidence,
        "area_ratio": r.area_ratio,
        "gps_source": r.gps_source,
        "snapshot_path": r.snapshot_path,
        "google_maps_url": r.google_maps_url,
    }


def _encode_jpeg(frame_bgr: np.ndarray) -> bytes | None:
    try:
        import cv2  # type: ignore

        ok, buf = cv2.imencode(".jpg", frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return buf.tobytes() if ok else None
    except ImportError:
        return None


class LocalWebDashboard:
    """Embedded HTTP server exposing live camera stream, map, API, and downloads."""

    def __init__(
        self,
        web_cfg: WebConfig,
        store: PotholeStore,
        reporter: ReportGenerator,
        backend_name: str = "archive",
    ) -> None:
        self.cfg = web_cfg
        self.store = store
        self.reporter = reporter
        self._lock = threading.Lock()
        self._frame_cond = threading.Condition(self._lock)
        self._latest_jpeg: bytes | None = None
        self._frame_seq = 0
        self._telemetry = LiveTelemetry(live=False, backend=backend_name)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._pipeline_stop_requested = False

    @property
    def pipeline_stop_requested(self) -> bool:
        return self._pipeline_stop_requested

    @property
    def url(self) -> str:
        port = self._server.server_address[1] if self._server else self.cfg.port
        host = "127.0.0.1" if self.cfg.host in ("0.0.0.0", "") else self.cfg.host
        return f"http://{host}:{port}"

    def update_live_frame(
        self,
        frame_bgr: np.ndarray,
        detections: list[Detection],
        fix: GPSFix,
        fps: float,
        frames_processed: int,
    ) -> None:
        """Push latest annotated frame and telemetry for connected browser clients."""
        annotated = draw_detections(frame_bgr, detections)
        jpeg = _encode_jpeg(annotated)
        with self._frame_cond:
            self._telemetry.live = True
            self._telemetry.fps = fps
            self._telemetry.frames = frames_processed
            self._telemetry.lat = fix.lat
            self._telemetry.lon = fix.lon
            self._telemetry.gps_source = fix.source
            if jpeg is not None:
                self._latest_jpeg = jpeg
                self._frame_seq += 1
                self._frame_cond.notify_all()

    def build_api_payload(self) -> dict[str, object]:
        """Build JSON payload for /api/data."""
        records = self.store.list_potholes()
        summary = summarize_records(records)
        with self._lock:
            tel = {
                "backend": self._telemetry.backend,
                "fps": round(self._telemetry.fps, 2),
                "frames": self._telemetry.frames,
                "lat": self._telemetry.lat,
                "lon": self._telemetry.lon,
                "gps_source": self._telemetry.gps_source,
            }
            is_live = self._telemetry.live

        return {
            "live": is_live,
            "telemetry": tel,
            "summary": {
                "total": summary.total,
                "high": summary.high,
                "medium": summary.medium,
                "low": summary.low,
                "avg_conf": summary.avg_conf,
            },
            "route_url": build_google_maps_route_url(records),
            "potholes": [_record_to_dict(r) for r in records],
        }

    def start(self) -> None:
        if self._server is not None:
            return
        self._stop_event.clear()
        dashboard = self

        from jinja2 import Template

        page_tpl = Template(_DASHBOARD_HTML)

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:
                return

            def _send_bytes(
                self,
                code: int,
                body: bytes,
                content_type: str,
                extra_headers: dict[str, str] | None = None,
            ) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path

                if path == "/":
                    html = page_tpl.render(title=dashboard.reporter.cfg.report_title).encode("utf-8")
                    self._send_bytes(200, html, "text/html; charset=utf-8")
                    return

                if path == "/api/data":
                    payload = json.dumps(dashboard.build_api_payload()).encode("utf-8")
                    self._send_bytes(200, payload, "application/json; charset=utf-8")
                    return

                if path == "/stream.mjpg":
                    self._handle_mjpeg()
                    return

                if path == "/frame.jpg":
                    self._handle_single_frame()
                    return

                if path.startswith("/snapshots/"):
                    self._handle_snapshot(unquote(path[len("/snapshots/") :]))
                    return

                if path in ("/download/csv", "/download/geojson", "/download/html"):
                    self._handle_download(path)
                    return

                self._send_bytes(404, b"Not Found", "text/plain; charset=utf-8")

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path == "/api/stop":
                    dashboard._pipeline_stop_requested = True
                    records = dashboard.store.list_potholes()
                    dashboard.reporter.generate(records)
                    payload = json.dumps({"status": "stopping", "total": len(records)}).encode("utf-8")
                    self._send_bytes(200, payload, "application/json; charset=utf-8")
                    return
                self._send_bytes(404, b"Not Found", "text/plain; charset=utf-8")

            def _handle_snapshot(self, rel_name: str) -> None:
                base = dashboard.store.snapshots_dir.resolve()
                target = (base / rel_name).resolve()
                if not target.is_relative_to(base) or not target.is_file():
                    self._send_bytes(404, b"Snapshot not found", "text/plain; charset=utf-8")
                    return
                ctype, _ = mimetypes.guess_type(str(target))
                self._send_bytes(200, target.read_bytes(), ctype or "application/octet-stream")

            def _handle_download(self, path: str) -> None:
                records = dashboard.store.list_potholes()
                generated = dashboard.reporter.generate(records)
                mapping = {
                    "/download/csv": (generated.csv_path, "text/csv; charset=utf-8", "potholes.csv"),
                    "/download/geojson": (generated.geojson_path, "application/geo+json; charset=utf-8", "potholes.geojson"),
                    "/download/html": (generated.html_path, "text/html; charset=utf-8", "pothole_report.html"),
                }
                file_path, ctype, dl_name = mapping[path]
                self._send_bytes(
                    200,
                    file_path.read_bytes(),
                    ctype,
                    extra_headers={"Content-Disposition": f'attachment; filename="{dl_name}"'},
                )

            def _handle_single_frame(self) -> None:
                with dashboard._lock:
                    jpg = dashboard._latest_jpeg
                if jpg is None:
                    self._send_bytes(204, b"", "text/plain; charset=utf-8")
                    return
                self._send_bytes(200, jpg, "image/jpeg")

            def _handle_mjpeg(self) -> None:
                with dashboard._frame_cond:
                    if dashboard._latest_jpeg is None:
                        dashboard._frame_cond.wait_for(
                            lambda: dashboard._stop_event.is_set() or dashboard._latest_jpeg is not None,
                            timeout=2.5,
                        )
                    has_stream = dashboard._telemetry.live or dashboard._latest_jpeg is not None
                if not has_stream:
                    self._send_bytes(404, b"Stream inactive", "text/plain; charset=utf-8")
                    return

                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()

                last_seq = -1
                try:
                    while not dashboard._stop_event.is_set():
                        with dashboard._frame_cond:
                            dashboard._frame_cond.wait_for(
                                lambda: dashboard._stop_event.is_set() or dashboard._frame_seq != last_seq,
                                timeout=1.0,
                            )
                            if dashboard._stop_event.is_set():
                                break
                            if dashboard._frame_seq == last_seq or dashboard._latest_jpeg is None:
                                continue
                            jpg = dashboard._latest_jpeg
                            last_seq = dashboard._frame_seq

                        header = (
                            f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpg)}\r\n\r\n"
                        ).encode("ascii")
                        self.wfile.write(header + jpg + b"\r\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

        self._server = ThreadingHTTPServer((self.cfg.host, self.cfg.port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="local-web-ui")
        self._thread.start()
        logger.info("Local web dashboard available at %s", self.url)

    def stop(self) -> None:
        self._stop_event.set()
        with self._frame_cond:
            self._frame_cond.notify_all()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> LocalWebDashboard:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()
