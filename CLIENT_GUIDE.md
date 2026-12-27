# Road Pothole Detector — Simple Windows Guide

No coding or technical setup needed—everything runs with a double-click.

---

## Step 1: One-Time Setup (Internet Required Once)
1. Right-click **`pothole_detector_client.zip`** and click **Extract All...** (extract it anywhere, e.g. Desktop or Documents).
2. Open the extracted folder and double-click **`start_detector`**.
   - If Windows asks for permission to install Python or packages, click **Yes** and wait ~1–2 minutes.
   - Once finished, two shortcuts are placed on your **Desktop** automatically:
     - **Road Pothole Detector**
     - **View Pothole Reports**
   - *(If you don't have the camera turned on yet, you can close the window after setup finishes.)*

---

## Step 2: Using It on the Road
1. **Plug in the camera box** to a 5V power bank or car USB charger.
   - Wait **30–60 seconds outdoors** for the GPS module's small LED to start blinking (that means GPS is locked).
2. **Connect your Windows Wi-Fi** to:
   - **Wi-Fi Name:** `ESP32-POTHOLE-CAM`
   - **Password:** `12345678`
3. Double-click **Road Pothole Detector** on your Desktop.
   - Your browser will open **`http://127.0.0.1:8080`** automatically showing the live road video, map pins, and pothole count.
4. When your drive is finished, click the red **Finish & Save Report** button on the webpage.

---

## Step 3: View, Print PDF, or Open Google Maps
- All reports are saved automatically inside the **`reports`** folder:
  - **`pothole_report.html`** — Double-click to open the full visual report in any browser (click **Print / Save PDF** to save as PDF).
  - **`potholes.csv`** — Opens in Microsoft Excel with Google Maps links for every pothole.
- Or double-click **View Pothole Reports** on your Desktop anytime to browse the dashboard and open full street maps + Google Maps links once back on normal internet Wi-Fi.
