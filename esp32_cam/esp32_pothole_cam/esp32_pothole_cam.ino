
/*
 * ESP32-CAM (AI-Thinker OV2640)
 * Standalone Road MJPEG + NEO-6M GPS Streamer
 *
 * VIDEO:
 *   http://192.168.4.1:81/stream
 *
 * GPS:
 *   http://192.168.4.1/gps
 *
 * HEALTH:
 *   http://192.168.4.1/
 *
 * GPS WIRING:
 *   NEO-6M VCC -> ESP32-CAM 5V
 *   NEO-6M GND -> ESP32-CAM GND
 *   NEO-6M TX  -> GPIO 14 (RX1)
 *   NEO-6M RX  -> GPIO 13 (TX1, optional)
 *
 * BOARD:
 *   AI Thinker ESP32-CAM
 *
 * PARTITION:
 *   Huge APP (3MB No OTA / 1MB SPIFFS)
 */

#include "esp_camera.h"
#include "esp_http_server.h"
#include <WiFi.h>
#include <string.h>
#include <stdio.h>

// =====================================================
// WIFI CONFIGURATION
// =====================================================

// 1 = ESP32 creates its own Wi-Fi access point
// 0 = Connect to an existing Wi-Fi network

#define USE_AP_MODE 1

const char* WIFI_SSID = "YOUR_HOTSPOT_SSID";
const char* WIFI_PASS = "YOUR_HOTSPOT_PASSWORD";

// ESP32 access point credentials
const char* AP_SSID = "ESP32-POTHOLE-CAM";
const char* AP_PASS = "12345678";

// =====================================================
// AI-THINKER ESP32-CAM PIN CONFIGURATION
// =====================================================

#define PWDN_GPIO_NUM       32
#define RESET_GPIO_NUM      -1

#define XCLK_GPIO_NUM        0
#define SIOD_GPIO_NUM       26
#define SIOC_GPIO_NUM       27

#define Y9_GPIO_NUM         35
#define Y8_GPIO_NUM         34
#define Y7_GPIO_NUM         39
#define Y6_GPIO_NUM         36
#define Y5_GPIO_NUM         21
#define Y4_GPIO_NUM         19
#define Y3_GPIO_NUM         18
#define Y2_GPIO_NUM          5

#define VSYNC_GPIO_NUM      25
#define HREF_GPIO_NUM       23
#define PCLK_GPIO_NUM       22

#define STATUS_LED_GPIO     33

// =====================================================
// GPS CONFIGURATION
// =====================================================

#define GPS_RX_PIN          13
#define GPS_TX_PIN          14
#define GPS_BAUD            9600

HardwareSerial GPSSerial(1);

portMUX_TYPE gpsMux = portMUX_INITIALIZER_UNLOCKED;

char lastGga[128] = "";
char lastRmc[128] = "";

char nmeaBuf[128] = "";
size_t nmeaIdx = 0;

unsigned long gpsBytesReceived = 0;

// =====================================================
// MJPEG STREAM CONFIGURATION
// =====================================================

#define PART_BOUNDARY "123456789000000000000987654321"

static const char* STREAM_CONTENT_TYPE =
    "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;

static const char* STREAM_BOUNDARY =
    "\r\n--" PART_BOUNDARY "\r\n";

static const char* STREAM_PART =
    "Content-Type: image/jpeg\r\n"
    "Content-Length: %u\r\n\r\n";

// =====================================================
// HTTP SERVER HANDLES
// =====================================================

httpd_handle_t stream_httpd = NULL;
httpd_handle_t info_httpd = NULL;

bool cameraOk = false;
esp_err_t cameraErr = ESP_OK;

// =====================================================
// VIDEO STREAM HANDLER
// =====================================================

static esp_err_t stream_handler(httpd_req_t* req) {

if (!cameraOk) {
    httpd_resp_set_status(req, "503 Service Unavailable");
    httpd_resp_set_type(req, "text/plain");

    httpd_resp_send(
        req,
        "Camera not initialized",
        strlen("Camera not initialized")
    );

    return ESP_FAIL;
}

    esp_err_t res = ESP_OK;

    camera_fb_t* fb = NULL;

    char part_buf[64];

    res = httpd_resp_set_type(req, STREAM_CONTENT_TYPE);

    if (res != ESP_OK) {
        return res;
    }

    httpd_resp_set_hdr(
        req,
        "Access-Control-Allow-Origin",
        "*"
    );

    httpd_resp_set_hdr(
        req,
        "Cache-Control",
        "no-cache"
    );

    while (true) {

        // Capture camera frame
        fb = esp_camera_fb_get();

        if (!fb) {

            Serial.println("ERROR: Camera capture failed");

            res = ESP_FAIL;
            break;
        }

        // Prepare JPEG frame header
        size_t hlen = snprintf(
            part_buf,
            sizeof(part_buf),
            STREAM_PART,
            (unsigned int)fb->len
        );

        // Send MJPEG boundary
        res = httpd_resp_send_chunk(
            req,
            STREAM_BOUNDARY,
            strlen(STREAM_BOUNDARY)
        );

        // Send JPEG header
        if (res == ESP_OK) {

            res = httpd_resp_send_chunk(
                req,
                part_buf,
                hlen
            );
        }

        // Send JPEG image data
        if (res == ESP_OK) {

            res = httpd_resp_send_chunk(
                req,
                (const char*)fb->buf,
                fb->len
            );
        }

        // Always return framebuffer
        esp_camera_fb_return(fb);
        fb = NULL;

        // Stop if client disconnects or transmission fails
        if (res != ESP_OK) {
            break;
        }
    }

    return res;
}

// =====================================================
// ROOT / HEALTH CHECK HANDLER
// =====================================================

static esp_err_t index_handler(httpd_req_t* req) {

    char msg[256];

    snprintf(
        msg,
        sizeof(msg),
        "{"
        "\"device\":\"esp32-pothole-cam\","
        "\"camera_ok\":%s,"
        "\"camera_err\":\"0x%x\","
        "\"stream_port\":81,"
        "\"stream_path\":\"/stream\","
        "\"gps_path\":\"/gps\""
        "}",

        cameraOk ? "true" : "false",
        (unsigned int)cameraErr
    );

    httpd_resp_set_type(req, "application/json");

    httpd_resp_set_hdr(
        req,
        "Access-Control-Allow-Origin",
        "*"
    );

    return httpd_resp_send(
        req,
        msg,
        strlen(msg)
    );
}

// =====================================================
// GPS DATA HANDLER
// =====================================================

static esp_err_t gps_handler(httpd_req_t* req) {

    char ggaCopy[128];
    char rmcCopy[128];

    unsigned long bytesCopy = 0;

    // Safely copy GPS data from main loop
    portENTER_CRITICAL(&gpsMux);

    strncpy(
        ggaCopy,
        lastGga,
        sizeof(ggaCopy) - 1
    );

    ggaCopy[sizeof(ggaCopy) - 1] = '\0';

    strncpy(
        rmcCopy,
        lastRmc,
        sizeof(rmcCopy) - 1
    );

    rmcCopy[sizeof(rmcCopy) - 1] = '\0';

    bytesCopy = gpsBytesReceived;

    portEXIT_CRITICAL(&gpsMux);

    char respBuf[340];

    snprintf(
        respBuf,
        sizeof(respBuf),
        "{"
        "\"gga\":\"%s\","
        "\"rmc\":\"%s\","
        "\"bytes\":%lu"
        "}",

        ggaCopy,
        rmcCopy,
        bytesCopy
    );

    httpd_resp_set_type(req, "application/json");

    httpd_resp_set_hdr(
        req,
        "Access-Control-Allow-Origin",
        "*"
    );

    httpd_resp_set_hdr(
        req,
        "Cache-Control",
        "no-cache"
    );

    return httpd_resp_send(
        req,
        respBuf,
        strlen(respBuf)
    );
}

// =====================================================
// START HTTP SERVERS
// =====================================================

void startCameraServers() {

    // ---------------------------------------------
    // SERVER 1: Port 80 (GPS + Health)
    // ---------------------------------------------

    httpd_config_t config = HTTPD_DEFAULT_CONFIG();

    config.server_port = 80;

    httpd_uri_t index_uri = {
        .uri = "/",
        .method = HTTP_GET,
        .handler = index_handler,
        .user_ctx = NULL
    };

    httpd_uri_t gps_uri = {
        .uri = "/gps",
        .method = HTTP_GET,
        .handler = gps_handler,
        .user_ctx = NULL
    };

    esp_err_t ret = httpd_start(
        &info_httpd,
        &config
    );

    if (ret == ESP_OK) {

        Serial.println("HTTP server started on port 80");

        ret = httpd_register_uri_handler(
            info_httpd,
            &index_uri
        );

        if (ret != ESP_OK) {
            Serial.printf("Root URI registration failed: 0x%x\n", ret);
        }

        ret = httpd_register_uri_handler(
            info_httpd,
            &gps_uri
        );

        if (ret != ESP_OK) {
            Serial.printf("GPS URI registration failed: 0x%x\n", ret);
        }

    } else {

        Serial.printf("HTTP server startup failed: 0x%x\n", ret);
    }

    // ---------------------------------------------
    // SERVER 2: Port 81 (MJPEG Video)
    // ---------------------------------------------

    config.server_port = 81;

    // Separate control port for second HTTP server
    config.ctrl_port += 1;

    httpd_uri_t stream_uri = {
        .uri = "/stream",
        .method = HTTP_GET,
        .handler = stream_handler,
        .user_ctx = NULL
    };

    ret = httpd_start(
        &stream_httpd,
        &config
    );

    if (ret == ESP_OK) {

        Serial.println("MJPEG server started on port 81");

        ret = httpd_register_uri_handler(
            stream_httpd,
            &stream_uri
        );

        if (ret != ESP_OK) {
            Serial.printf("Stream URI registration failed: 0x%x\n", ret);
        }

    } else {

        Serial.printf("MJPEG server startup failed: 0x%x\n", ret);
    }
}

// =====================================================
// CAMERA INITIALIZATION
// =====================================================

void initializeCamera() {

    camera_config_t config = {};

    config.ledc_channel = LEDC_CHANNEL_0;
    config.ledc_timer = LEDC_TIMER_0;

    config.pin_d0 = Y2_GPIO_NUM;
    config.pin_d1 = Y3_GPIO_NUM;
    config.pin_d2 = Y4_GPIO_NUM;
    config.pin_d3 = Y5_GPIO_NUM;
    config.pin_d4 = Y6_GPIO_NUM;
    config.pin_d5 = Y7_GPIO_NUM;
    config.pin_d6 = Y8_GPIO_NUM;
    config.pin_d7 = Y9_GPIO_NUM;

    config.pin_xclk = XCLK_GPIO_NUM;
    config.pin_pclk = PCLK_GPIO_NUM;
    config.pin_vsync = VSYNC_GPIO_NUM;
    config.pin_href = HREF_GPIO_NUM;

    config.pin_sccb_sda = SIOD_GPIO_NUM;
    config.pin_sccb_scl = SIOC_GPIO_NUM;

    config.pin_pwdn = PWDN_GPIO_NUM;
    config.pin_reset = RESET_GPIO_NUM;

    // Retained original XCLK setting
    config.xclk_freq_hz = 10000000;

    config.pixel_format = PIXFORMAT_JPEG;

    // ---------------------------------------------
    // FRAME BUFFER CONFIGURATION
    // ---------------------------------------------

    if (psramFound()) {

        Serial.println("PSRAM detected");

        config.frame_size = FRAMESIZE_VGA;
        config.jpeg_quality = 14;

        config.fb_count = 1;
        config.fb_location = CAMERA_FB_IN_PSRAM;

        config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;

    } else {

        Serial.println("WARNING: PSRAM not detected");

        config.frame_size = FRAMESIZE_CIF;
        config.jpeg_quality = 16;

        config.fb_count = 1;
        config.fb_location = CAMERA_FB_IN_DRAM;

        config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
    }

    // Initialize camera
    cameraErr = esp_camera_init(&config);

    cameraOk = (cameraErr == ESP_OK);

    if (cameraOk) {

        Serial.println("Camera initialized successfully");

        // LED ON
        digitalWrite(STATUS_LED_GPIO, LOW);

    } else {

        Serial.printf(
            "Camera initialization failed: 0x%x\n",
            (unsigned int)cameraErr
        );

        // LED OFF
        digitalWrite(STATUS_LED_GPIO, HIGH);
    }
}

// =====================================================
// WIFI INITIALIZATION
// =====================================================

void initializeWiFi() {

    WiFi.persistent(false);

#if USE_AP_MODE

    Serial.println("Starting Wi-Fi Access Point...");

    WiFi.mode(WIFI_AP);

    WiFi.setSleep(false);

    delay(100);

    bool ap_ok = WiFi.softAP(
        AP_SSID,
        AP_PASS
    );

    if (!ap_ok) {

        Serial.println("First AP startup failed. Retrying...");

        WiFi.softAPdisconnect(true);

        WiFi.mode(WIFI_OFF);

        delay(300);

        WiFi.mode(WIFI_AP);

        WiFi.setSleep(false);

        delay(200);

        ap_ok = WiFi.softAP(
            AP_SSID,
            AP_PASS
        );
    }

    delay(200);

    IPAddress ip = WiFi.softAPIP();

    if (ap_ok) {

        Serial.println("Wi-Fi AP started successfully");

        Serial.printf("SSID: %s\n", AP_SSID);
        Serial.printf("Password: %s\n", AP_PASS);
        Serial.printf("IP Address: %s\n", ip.toString().c_str());

    } else {

        Serial.println("ERROR: Wi-Fi AP startup failed");
    }

#else

    Serial.println("Connecting to existing Wi-Fi...");

    WiFi.mode(WIFI_STA);

    WiFi.setSleep(false);

    WiFi.begin(
        WIFI_SSID,
        WIFI_PASS
    );

    Serial.print("Connecting");

    while (WiFi.status() != WL_CONNECTED) {

        delay(400);

        Serial.print(".");
    }

    Serial.println();

    Serial.println("Wi-Fi connected successfully");

    Serial.printf(
        "IP Address: %s\n",
        WiFi.localIP().toString().c_str()
    );

#endif
}

// =====================================================
// SETUP
// =====================================================

void setup() {

    Serial.begin(115200);

    delay(300);

    Serial.println();
    Serial.println("================================");
    Serial.println(" ESP32-CAM POTHOLE DETECTOR");
    Serial.println(" MJPEG + NEO-6M GPS STREAMER");
    Serial.println("================================");

    // Initialize status LED
    pinMode(STATUS_LED_GPIO, OUTPUT);

    digitalWrite(
        STATUS_LED_GPIO,
        HIGH
    );

    // Initialize GPS UART1
    GPSSerial.begin(
        GPS_BAUD,
        SERIAL_8N1,
        GPS_RX_PIN,
        GPS_TX_PIN
    );

    Serial.println("GPS UART initialized");

    // Initialize Wi-Fi first
    Serial.printf(
        "Free heap: %u bytes\n",
        ESP.getFreeHeap()
    );

    Serial.printf(
        "PSRAM found: %s\n",
        psramFound() ? "YES" : "NO"
    );

    initializeWiFi();

    // Initialize camera
    initializeCamera();

    // Start both HTTP servers
    startCameraServers();

    Serial.println();
    Serial.println("================================");
    Serial.println(" SYSTEM INITIALIZATION COMPLETE");
    Serial.println("================================");

#if USE_AP_MODE

    Serial.println("Health: http://192.168.4.1/");
    Serial.println("GPS:    http://192.168.4.1/gps");
    Serial.println("Video:  http://192.168.4.1:81/stream");

#endif
}

// =====================================================
// MAIN LOOP - GPS NMEA PROCESSING
// =====================================================

void loop() {

    while (GPSSerial.available() > 0) {

        char c = (char)GPSSerial.read();

        // Thread-safe GPS byte counter
        portENTER_CRITICAL(&gpsMux);

        gpsBytesReceived++;

        portEXIT_CRITICAL(&gpsMux);

        // Ignore carriage return
        if (c == '\r') {
            continue;
        }

        // End of NMEA sentence
        if (c == '\n') {

            nmeaBuf[nmeaIdx] = '\0';

            if (nmeaIdx > 6 && nmeaBuf[0] == '$') {

                // Process GGA sentence
                if (strncmp(nmeaBuf + 3, "GGA", 3) == 0) {

                    portENTER_CRITICAL(&gpsMux);

                    strncpy(
                        lastGga,
                        nmeaBuf,
                        sizeof(lastGga) - 1
                    );

                    lastGga[sizeof(lastGga) - 1] = '\0';

                    portEXIT_CRITICAL(&gpsMux);
                }

                // Process RMC sentence
                else if (strncmp(nmeaBuf + 3, "RMC", 3) == 0) {

                    portENTER_CRITICAL(&gpsMux);

                    strncpy(
                        lastRmc,
                        nmeaBuf,
                        sizeof(lastRmc) - 1
                    );

                    lastRmc[sizeof(lastRmc) - 1] = '\0';

                    portEXIT_CRITICAL(&gpsMux);
                }
            }

            // Reset NMEA buffer
            nmeaIdx = 0;
        }

        // Store incoming NMEA characters
        else if (nmeaIdx < sizeof(nmeaBuf) - 1) {

            nmeaBuf[nmeaIdx++] = c;
        }

        // Buffer overflow protection
        else {

            nmeaIdx = 0;
        }
    }

    delay(5);
}
