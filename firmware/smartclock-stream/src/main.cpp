// SmartClock Stream Firmware fuer GeekMagic SmallTV Ultra (ESP8266, ST7789 240x240)
// Der PC rendert alle Seiten und streamt nur geaenderte Bildbereiche per TCP (Port 7777).
// Nichts wird in den Flash geschrieben (ausser Einstellungen bei Aenderung).
// Ohne PC-Verbindung zeigt die Uhr eine eigene NTP-Uhrzeit.

#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266HTTPClient.h>
#include <ESP8266HTTPUpdateServer.h>
#include <ESP8266mDNS.h>
#include <WiFiManager.h>
#include <EEPROM.h>
#include <TFT_eSPI.h>
#include <TJpg_Decoder.h>
#include <qrcode.h>                  // ricmoo/QRCode: QR-Codes fuer die Einrichtung
#include <time.h>
extern "C" {
#include <user_interface.h>   // wifi_set_country
}

#define FW_VERSION   "1.5.0"
#define HOSTNAME     "smartclock"
#define BL_PIN       5
#define STREAM_PORT  7777
#define JPEG_MAX     16000
#define CHUNK_PX     512
#define READ_TIMEOUT 3000
#define TZ_BERLIN    "CET-1CEST,M3.5.0,M10.5.0/3"
#define BOOT_TRY_MS     60000UL     // nach dem Einschalten so lange ins gespeicherte WLAN (Router braucht nach Stromausfall laenger)
#define RETRY_MS        30000UL     // Hotspot offen: alle 30 s erneut ins gespeicherte WLAN
#define LOST_REBOOT_MS  300000UL    // WLAN im Betrieb 5 min weg -> Neustart (dann Hotspot + weitere Versuche)
#define LOG_LINES       30
#define WX_EVERY_MS     900000UL       // Wetter ohne PC: alle 15 min
#define WX_RETRY_MS     120000UL       // nach Fehler: in 2 min erneut
#define WX_MAX_AGE_MS   10800000UL     // aelter als 3 h -> nicht mehr zeigen
#define SETUP_FLAG      0x57494649UL   // "WIFI" im RTC-Speicher: nach Neustart direkt Einrichtung zeigen
#define AUTH_USER       "admin"        // Benutzername fuer Einstellungsseite und Update (Passwort frei waehlbar)
#define SEC_ADDR        32             // Passwort-Block im EEPROM, hinter den Einstellungen (alte Bytes bleiben unberuehrt)
#define PASS_MIN        8              // WPA2 verlangt mindestens 8 Zeichen
#define PASS_MAX        32
#define RESET_POWERS    3              // so oft kurz hintereinander Strom an -> Passwort weg (Notausgang)
#define RESET_WINDOW_MS 10000UL        // ... jeweils innerhalb dieser Zeit nach dem Einschalten

enum PacketType : uint8_t { PKT_RECT = 1, PKT_BRIGHTNESS = 2, PKT_PING = 3, PKT_SETTINGS = 4, PKT_FILL = 5 };
enum Encoding   : uint8_t { ENC_RAW = 0, ENC_RLE = 1, ENC_JPEG = 2 };

struct __attribute__((packed)) Header {
  uint8_t  m0, m1, type, enc;   // 'S','C'
  uint16_t x, y, w, h;
  uint32_t len;
};

struct Settings {
  uint32_t magic;
  uint8_t  brightness;   // 0..100
  uint8_t  invert;       // Farbinvertierung des Panels
  uint8_t  rotation;     // 0..3
  uint8_t  blActiveLow;  // Hintergrundbeleuchtung LOW-aktiv
  uint16_t fallbackSec;  // Sekunden ohne Bild bis zur eigenen Uhr
  uint8_t  lang;         // 0 = Deutsch, 1 = Englisch (belegt nur das bisherige Fuellbyte, Groesse bleibt 12)
  uint8_t  reserved;
  float    lat, lon;     // Ort fuer das Wetter ohne PC (vom PC-Programm, gerundet); 0/0 = aus
};
static const uint32_t CFG_MAGIC = 0x53435331;

// Passwort + Datenschutz-Schalter, eigener Block (ab 1.5.0). Leeres Passwort = alles offen wie bis 1.4.0.
struct Secure {
  uint32_t magic;
  char     pass[PASS_MAX + 1];
  uint8_t  hideSsid;     // 1 = WLAN-Name/BSSID nicht in /status
  uint8_t  powerCount;   // Notausgang: Zahl der schnellen Einschaltvorgaenge
};
static const uint32_t SEC_MAGIC = 0x53435032;
Secure sec;
bool hasPass() { return sec.pass[0] != 0; }

TFT_eSPI tft;
ESP8266WebServer http(80);
ESP8266HTTPUpdateServer updater;
WiFiServer streamServer(STREAM_PORT);
WiFiClient client;
Settings cfg;

// Text in der eingestellten Sprache (Display, Protokoll, Portal)
inline const char* L(const char* de, const char* en) { return cfg.lang == 1 ? en : de; }

static uint16_t pixbuf[CHUNK_PX];
uint32_t lastFrameMs = 0;
bool fallbackActive = true;
bool needsFull = true;
int lastDrawnMinute = -1;

// Wetter ohne PC (Open-Meteo, nur solange der PC nichts schickt)
struct Weather { bool ok; float t, tmax, tmin; int code; bool day; uint32_t at; };
Weather wx = {false, 0, 0, 0, 0, true, 0};
bool wxShown = false;
bool wxEnabled() { return !(cfg.lat == 0.0f && cfg.lon == 0.0f); }
bool wxValid() { return wxEnabled() && wx.ok && millis() - wx.at < WX_MAX_AGE_MS; }
uint32_t framesRx = 0, bytesRx = 0, errorsRx = 0;

// ------------------------------------------------------------------ WLAN-Zustand + Protokoll
WiFiManager wm;
WiFiEventHandler onDisc;
bool servicesUp = false, portalUp = false;
uint32_t lastTryMs = 0, wifiLostMs = 0, portalSinceMs = 0;
volatile uint32_t disconnects = 0;
volatile uint8_t lastReason = 0;
uint8_t loggedReason = 0;
bool lastWifiOk = false;
String logLines[LOG_LINES];
uint8_t logHead = 0, logCount = 0;

void logLine(const String& msg) {
  String l = String(millis() / 1000) + "s  " + msg;
  Serial.println(l);
  logLines[logHead] = l;
  logHead = (logHead + 1) % LOG_LINES;
  if (logCount < LOG_LINES) logCount++;
}

String reasonText(uint8_t r) {
  switch (r) {
    case 0:   return "-";
    case 201: return L("WLAN nicht gefunden", "network not found");
    case 202: return L("Anmeldung abgelehnt", "connection refused");
    case 15:  return L("Passwort falsch?", "wrong password?");
    case 204: return L("Handshake fehlgeschlagen", "handshake failed");
    case 200: return L("Funkverbindung abgerissen", "radio link lost");
    case 2:   return L("Anmeldung abgelaufen", "authentication expired");
    case 4:   return L("vom Router getrennt (inaktiv)", "dropped by router (idle)");
    case 8:   return L("abgemeldet", "disassociated");
    default:  return "Code " + String(r);
  }
}

void setCountryEU() {
  // Kanaele 1-13 (Europa). Ohne das sieht der ESP8266 je nach Voreinstellung nur 1-11,
  // und die FRITZ!Box springt im Automatikbetrieb gelegentlich auf Kanal 12 oder 13.
  wifi_country_t c;
  memset(&c, 0, sizeof(c));
  strcpy(c.cc, "DE");
  c.schan = 1;
  c.nchan = 13;
  c.policy = WIFI_COUNTRY_POLICY_MANUAL;
  wifi_set_country(&c);
}

// ------------------------------------------------------------------ Einstellungen
void saveSettings() {
  EEPROM.put(0, cfg);
  EEPROM.commit();
}

void saveSecure() {
  EEPROM.put(SEC_ADDR, sec);
  EEPROM.commit();
}

bool validPass(const String& p) {          // nur einfache Zeichen: kein Escaping in QR-Code und URL noetig
  if (p.length() < PASS_MIN || p.length() > PASS_MAX) return false;
  for (size_t i = 0; i < p.length(); i++) {
    unsigned char c = p[i];
    if (!isalnum(c) && !(c && strchr("-_.!?#+*@", c))) return false;
  }
  return true;
}

void loadSecure() {
  EEPROM.get(SEC_ADDR, sec);
  if (sec.magic != SEC_MAGIC) {            // erster Start mit 1.5.0: ohne Passwort, wie bisher
    memset(&sec, 0, sizeof(sec));
    sec.magic = SEC_MAGIC;
    saveSecure();
  }
  sec.pass[PASS_MAX] = 0;
  if (hasPass() && !validPass(String(sec.pass))) { sec.pass[0] = 0; saveSecure(); }
}

void loadSettings() {
  EEPROM.begin(128);
  EEPROM.get(0, cfg);
  if (cfg.magic != CFG_MAGIC || cfg.rotation > 3 || cfg.brightness > 100) {
    cfg = {CFG_MAGIC, 70, 1, 0, 1, 90, 0, 0, 0.0f, 0.0f};
    saveSettings();
  }
  if (isnan(cfg.lat) || isnan(cfg.lon) || fabsf(cfg.lat) > 90 || fabsf(cfg.lon) > 180) {   // alte Firmware: Bytes ungenutzt
    cfg.lat = cfg.lon = 0.0f;
    saveSettings();
  }
  if (cfg.lang > 1) { cfg.lang = 0; cfg.reserved = 0; saveSettings(); }
}

void setBacklight(uint8_t level) {
  if (level > 100) level = 100;
  uint8_t duty = cfg.blActiveLow ? 100 - level : level;
  if (duty == 0)        digitalWrite(BL_PIN, LOW);
  else if (duty >= 100) digitalWrite(BL_PIN, HIGH);
  else                  analogWrite(BL_PIN, duty);
}

void applyDisplaySettings() {
  tft.setRotation(cfg.rotation);
  tft.invertDisplay(cfg.invert);
  needsFull = true;
}

// ------------------------------------------------------------------ Anzeige-Helfer
void drawCentered(const String& text, int y, uint8_t font, uint16_t color) {
  tft.setTextColor(color, TFT_BLACK);
  tft.setTextDatum(MC_DATUM);
  tft.drawString(text, 120, y, font);
}

void showMessage(const String& l1, const String& l2 = "", const String& l3 = "", const String& l4 = "") {
  tft.fillScreen(TFT_BLACK);
  drawCentered(l1, 70, 4, TFT_ORANGE);
  if (l2.length()) drawCentered(l2, 115, 2, TFT_WHITE);
  if (l3.length()) drawCentered(l3, 140, 2, TFT_WHITE);
  if (l4.length()) drawCentered(l4, 175, 2, TFT_DARKGREY);
  needsFull = true;
}

// QR-Code mit weissem Rand (Ruhezone) zeichnen; x/y = linke obere Ecke, scale = Pixel pro Modul
uint8_t qrVersion(const String& text) {     // kleinste Version (ECC_LOW, Bytes): 3 = 53, 4 = 78, 5 = 106 Zeichen
  return text.length() <= 53 ? 3 : text.length() <= 78 ? 4 : 5;
}
int qrSize(const String& text, int scale) { return (17 + 4 * qrVersion(text)) * scale + 4 * scale; }

int drawQR(const String& text, int x, int y, int scale) {
  QRCode qr;
  uint8_t ver = qrVersion(text);
  uint8_t buf[qrcode_getBufferSize(5)];
  if (qrcode_initText(&qr, buf, ver, ECC_LOW, text.c_str()) != 0) return 0;
  int quiet = 2 * scale, size = qr.size * scale + 2 * quiet;
  tft.fillRect(x, y, size, size, TFT_WHITE);
  for (uint8_t my = 0; my < qr.size; my++)
    for (uint8_t mx = 0; mx < qr.size; mx++)
      if (qrcode_getModule(&qr, mx, my)) tft.fillRect(x + quiet + mx * scale, y + quiet + my * scale, scale, scale, TFT_BLACK);
  return size;
}

float numAfter(const String& b, const char* key, int from) {
  int i = b.indexOf(key, from);
  if (i < 0) return NAN;
  i += strlen(key);
  while (i < (int)b.length() && (b[i] == ' ' || b[i] == '[' || b[i] == ':')) i++;
  return b.substring(i, i + 12).toFloat();
}

void fetchWeather() {
  if (!wxEnabled() || WiFi.status() != WL_CONNECTED) return;
  char url[260];
  snprintf(url, sizeof(url), "http://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f"
           "&current=temperature_2m,weather_code,is_day&daily=temperature_2m_max,temperature_2m_min"
           "&forecast_days=1&timezone=auto", cfg.lat, cfg.lon);
  WiFiClient c;
  HTTPClient h;
  h.setTimeout(5000);
  bool ok = false;
  int code = -1;
  if (h.begin(c, url)) {
    code = h.GET();
    if (code == 200) {
      String b = h.getString();
      int cur = b.indexOf("\"current\":{"), day = b.indexOf("\"daily\":{");
      if (cur >= 0 && day >= 0) {
        float t = numAfter(b, "\"temperature_2m\":", cur), wc = numAfter(b, "\"weather_code\":", cur);
        float d = numAfter(b, "\"is_day\":", cur);
        float mx = numAfter(b, "\"temperature_2m_max\":", day), mn = numAfter(b, "\"temperature_2m_min\":", day);
        if (!isnan(t) && !isnan(wc)) {
          wx = {true, t, isnan(mx) ? t : mx, isnan(mn) ? t : mn, (int)wc, isnan(d) || d > 0.5f, millis()};
          ok = true;
        }
      }
    }
    h.end();
  }
  if (!ok) {
    wx.at = millis() - (WX_EVERY_MS - WX_RETRY_MS);    // in 2 min nochmal
    logLine(String(L("Wetter: Abruf fehlgeschlagen (HTTP ", "Weather: fetch failed (HTTP ")) + String(code) + ")");
  }
}

void wxCloud(int cx, int cy, uint16_t col) {
  tft.fillCircle(cx - 10, cy + 2, 9, col);
  tft.fillCircle(cx + 2, cy - 5, 12, col);
  tft.fillCircle(cx + 13, cy + 3, 8, col);
  tft.fillRoundRect(cx - 19, cy + 2, 40, 10, 5, col);
}

void wxSun(int cx, int cy, int r) {
  for (int i = 0; i < 8; i++) {
    float a = i * PI / 4;
    tft.drawLine(cx + cosf(a) * (r + 3), cy + sinf(a) * (r + 3), cx + cosf(a) * (r + 8), cy + sinf(a) * (r + 8), TFT_YELLOW);
  }
  tft.fillCircle(cx, cy, r, TFT_YELLOW);
}

void wxMoon(int cx, int cy, int r) {
  tft.fillCircle(cx, cy, r, 0xFFF0);
  tft.fillCircle(cx + r / 2, cy - r / 3, r, TFT_BLACK);
}

void drawWxIcon(int cx, int cy, int code, bool day) {
  const uint16_t BLUE = 0x5D1F;
  if (code <= 1) {                                       // klar
    if (day) wxSun(cx, cy, 11); else wxMoon(cx, cy, 13);
  } else if (code == 2) {                                // teils bewoelkt
    if (day) wxSun(cx - 9, cy - 8, 8); else wxMoon(cx - 9, cy - 8, 9);
    wxCloud(cx + 4, cy + 6, TFT_LIGHTGREY);
  } else if (code == 3) {
    wxCloud(cx, cy, TFT_LIGHTGREY);
  } else if (code == 45 || code == 48) {                 // Nebel
    for (int i = 0; i < 4; i++) tft.fillRoundRect(cx - 20 + (i % 2) * 4, cy - 12 + i * 8, 36, 4, 2, TFT_LIGHTGREY);
  } else if ((code >= 71 && code <= 77) || code == 85 || code == 86) {   // Schnee
    wxCloud(cx, cy - 6, TFT_LIGHTGREY);
    for (int i = 0; i < 3; i++) { tft.fillCircle(cx - 10 + i * 10, cy + 14, 2, TFT_WHITE); tft.fillCircle(cx - 5 + i * 10, cy + 21, 2, TFT_WHITE); }
  } else if (code >= 95) {                               // Gewitter
    wxCloud(cx, cy - 6, TFT_DARKGREY);
    tft.fillTriangle(cx + 2, cy + 6, cx - 6, cy + 18, cx + 1, cy + 18, TFT_YELLOW);
    tft.fillTriangle(cx - 1, cy + 16, cx + 6, cy + 16, cx - 3, cy + 28, TFT_YELLOW);
  } else {                                               // Regen, Niesel, Schauer
    wxCloud(cx, cy - 6, TFT_LIGHTGREY);
    for (int i = 0; i < 3; i++) tft.drawLine(cx - 8 + i * 9, cy + 12, cx - 12 + i * 9, cy + 22, BLUE),
                                tft.drawLine(cx - 7 + i * 9, cy + 12, cx - 11 + i * 9, cy + 22, BLUE);
  }
}

// Temperatur mit Gradzeichen (die eingebauten Schriften haben kein °); x/y = links oben, gibt Breite zurueck
int drawTemp(int x, int y, float v, uint8_t font, uint16_t col) {
  String txt = String((int)lroundf(v));
  if (txt == "-0") txt = "0";
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(col, TFT_BLACK);
  int w = tft.drawString(txt, x, y, font);
  int r = font >= 4 ? 3 : 2;
  tft.drawCircle(x + w + r + 1, y + r + 1, r, col);
  return w + 2 * r + 3;
}

void drawWeatherRow(int y) {
  drawWxIcon(72, y + 22, wx.code, wx.day);
  int x = 126;
  drawTemp(x, y, wx.t, 4, TFT_WHITE);
  int w = drawTemp(x, y + 30, wx.tmin, 2, 0x5D1F);
  tft.setTextDatum(TL_DATUM);
  tft.setTextColor(TFT_DARKGREY, TFT_BLACK);
  int ws = tft.drawString(" / ", x + w, y + 30, 2);
  drawTemp(x + w + ws, y + 30, wx.tmax, 2, TFT_ORANGE);
}

void drawFallbackClock(bool force) {
  time_t now = time(nullptr);
  if (now < 1700000000) {  // noch keine NTP-Zeit
    if (force) showMessage("SmartClock", L("Warte auf PC ...", "Waiting for PC ..."), WiFi.localIP().toString(), "Stream-Port 7777");
    return;
  }
  struct tm t;
  localtime_r(&now, &t);
  bool w = wxValid();
  if (w != wxShown) { wxShown = w; force = true; }
  if (!force && t.tm_min == lastDrawnMinute) return;
  lastDrawnMinute = t.tm_min;
  static const char* WD_DE[] = {"So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"};
  static const char* WD_EN[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
  const char* const* WD = cfg.lang == 1 ? WD_EN : WD_DE;
  char hm[6], date[20];
  snprintf(hm, sizeof(hm), "%02d:%02d", t.tm_hour, t.tm_min);
  snprintf(date, sizeof(date), "%s %02d.%02d.%04d", WD[t.tm_wday], t.tm_mday, t.tm_mon + 1, t.tm_year + 1900);
  if (force) tft.fillScreen(TFT_BLACK);
  tft.setTextPadding(230);
  drawCentered(hm, w ? 52 : 100, 7, TFT_WHITE);          // 7-Segment-Schrift
  drawCentered(date, w ? 102 : 160, 4, TFT_LIGHTGREY);
  if (WiFi.status() == WL_CONNECTED) {
    drawCentered(L("PC nicht verbunden", "PC not connected"), w ? 207 : 205, 2, TFT_DARKGREY);
    drawCentered(WiFi.localIP().toString(), w ? 227 : 225, w ? 1 : 2, TFT_DARKGREY);
  } else {
    drawCentered(L("WLAN weg - verbinde ...", "Wi-Fi lost - reconnecting ..."), 212, 2, TFT_ORANGE);
  }
  tft.setTextPadding(0);
  if (w && force) drawWeatherRow(128);
  needsFull = true;
}

// ------------------------------------------------------------------ Stream-Empfang
bool readExact(uint8_t* buf, size_t n) {
  size_t got = 0;
  uint32_t start = millis();
  while (got < n) {
    int avail = client.available();
    if (avail > 0) {
      got += client.read(buf + got, min((size_t)avail, n - got));
      start = millis();
    } else {
      if (!client.connected() || millis() - start > READ_TIMEOUT) return false;
      delay(0);
    }
  }
  bytesRx += n;
  return true;
}

bool jpegOutput(int16_t x, int16_t y, uint16_t w, uint16_t h, uint16_t* bitmap) {
  if (y >= tft.height()) return false;
  tft.pushImage(x, y, w, h, bitmap);
  return true;
}

bool receiveRaw(const Header& h) {
  uint32_t total = (uint32_t)h.w * h.h;
  if (h.len != total * 2) return false;
  tft.startWrite();
  tft.setAddrWindow(h.x, h.y, h.w, h.h);
  bool ok = true;
  while (total) {
    uint32_t n = min(total, (uint32_t)CHUNK_PX);
    if (!readExact((uint8_t*)pixbuf, n * 2)) { ok = false; break; }
    tft.pushPixels(pixbuf, n);    // Bytes kommen bereits in Display-Reihenfolge (big endian)
    total -= n;
  }
  tft.endWrite();
  return ok;
}

bool receiveRle(const Header& h) {
  if (h.len % 3) return false;
  uint32_t remaining = h.len, pixels = 0, total = (uint32_t)h.w * h.h;
  uint8_t* raw = (uint8_t*)pixbuf;
  const uint32_t maxBytes = (sizeof(pixbuf) / 3) * 3;
  tft.startWrite();
  tft.setAddrWindow(h.x, h.y, h.w, h.h);
  bool ok = true;
  while (remaining) {
    uint32_t n = min(remaining, maxBytes);
    if (!readExact(raw, n)) { ok = false; break; }
    for (uint32_t i = 0; i < n; i += 3) {
      uint8_t count = raw[i];
      uint16_t color = ((uint16_t)raw[i + 1] << 8) | raw[i + 2];
      pixels += count;
      if (pixels > total) { ok = false; break; }
      tft.pushBlock(color, count);
    }
    if (!ok) break;
    remaining -= n;
  }
  tft.endWrite();
  return ok && pixels == total;
}

bool receiveJpeg(const Header& h) {
  if (h.len == 0 || h.len > JPEG_MAX) return false;
  uint8_t* jpg = (uint8_t*)malloc(h.len);
  if (!jpg) return false;
  bool ok = readExact(jpg, h.len);
  if (ok) {
    tft.setSwapBytes(true);
    ok = TJpgDec.drawJpg(h.x, h.y, jpg, h.len) == JDR_OK;
    tft.setSwapBytes(false);
  }
  free(jpg);
  return ok;
}

void drainPayload(uint32_t len) {
  uint8_t* raw = (uint8_t*)pixbuf;
  while (len) {
    uint32_t n = min(len, (uint32_t)sizeof(pixbuf));
    if (!readExact(raw, n)) return;
    len -= n;
  }
}

void handlePacket() {
  Header h;
  if (!readExact((uint8_t*)&h, sizeof(h))) { client.stop(); return; }
  if (h.m0 != 'S' || h.m1 != 'C') { errorsRx++; client.stop(); return; }
  bool ok = true;
  char reply = 'K';
  switch (h.type) {
    case PKT_RECT: {
      if (h.w == 0 || h.h == 0 || h.x + h.w > tft.width() || h.y + h.h > tft.height()) {
        drainPayload(h.len); ok = false; break;
      }
      if (fallbackActive) { fallbackActive = false; }
      if      (h.enc == ENC_RAW)  ok = receiveRaw(h);
      else if (h.enc == ENC_RLE)  ok = receiveRle(h);
      else if (h.enc == ENC_JPEG) ok = receiveJpeg(h);
      else { drainPayload(h.len); ok = false; }
      if (ok) {
        framesRx++;
        lastFrameMs = millis();
        if (h.x == 0 && h.y == 0 && h.w == tft.width() && h.h == tft.height()) needsFull = false;
      }
      break;
    }
    case PKT_BRIGHTNESS:
      cfg.brightness = min((int)h.x, 100);
      setBacklight(cfg.brightness);
      drainPayload(h.len);
      break;
    case PKT_PING:
      drainPayload(h.len);
      reply = (needsFull || fallbackActive) ? 'F' : 'K';
      if (!fallbackActive) lastFrameMs = millis();
      break;
    case PKT_FILL:
      tft.fillScreen(h.x);
      drainPayload(h.len);
      fallbackActive = false;
      lastFrameMs = millis();
      break;
    default:
      drainPayload(h.len);
      ok = false;
  }
  if (!ok) { errorsRx++; reply = 'E'; }
  client.write((uint8_t)reply);
}

void serviceStream() {
  if (streamServer.hasClient()) {
    WiFiClient incoming = streamServer.accept();
    if (client && client.connected()) client.stop();   // neueste Verbindung gewinnt
    client = incoming;
    client.setNoDelay(true);
    needsFull = true;
  }
  if (client && client.connected()) {
    uint8_t guard = 0;
    while (client.available() >= (int)sizeof(Header) && guard++ < 16) {
      handlePacket();
      if (!client.connected()) break;
    }
  }
  bool stale = millis() - lastFrameMs > (uint32_t)cfg.fallbackSec * 1000UL;
  if (!fallbackActive && stale) {
    fallbackActive = true;
    lastDrawnMinute = -1;
    drawFallbackClock(true);
  } else if (fallbackActive) {
    if (wxEnabled() && WiFi.status() == WL_CONNECTED && (!wx.at || millis() - wx.at > WX_EVERY_MS)) {
      fetchWeather();                                    // blockiert ~1 s, nur ohne PC-Bild
      lastDrawnMinute = -1;
    }
    bool ok = WiFi.status() == WL_CONNECTED;
    if (ok != lastWifiOk) { lastWifiOk = ok; lastDrawnMinute = -1; }
    drawFallbackClock(lastDrawnMinute < 0);
  }
}

// ------------------------------------------------------------------ HTTP
static const char SETTINGS_PAGE[] PROGMEM = R"HTML(<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SmartClock</title><style>
body{margin:0;background:#0d0c0a;color:#e8e2d4;font:15px/1.45 "Segoe UI",system-ui,sans-serif}
main{max-width:560px;margin:auto;padding:18px}h1{color:#d4a94a;font-size:22px;margin:4px 0 2px}
.sub{color:#8d8572;margin-bottom:14px}section{background:#17150f;border:1px solid #3a3222;border-radius:12px;padding:14px 16px;margin:12px 0}
h2{font-size:13px;letter-spacing:.08em;color:#d4a94a;margin:0 0 10px}.row{display:flex;justify-content:space-between;padding:3px 0;border-bottom:1px solid #221e15}
.row:last-child{border:0}.k{color:#8d8572}.ok{color:#6fd18a}.warn{color:#f0b550}.bad{color:#ef6b5a}
button{background:#2a2416;color:#e8e2d4;border:1px solid #5a4b2c;border-radius:8px;padding:8px 12px;margin:4px 4px 0 0;font:inherit;cursor:pointer}
button.on{background:#d4a94a;color:#111;border-color:#d4a94a}button.danger{border-color:#8a3a30;color:#ef6b5a}
input[type=range]{width:100%;accent-color:#d4a94a}summary{cursor:pointer}input[type=number],input[type=password]{width:80px;background:#0d0c0a;color:#e8e2d4;border:1px solid #5a4b2c;border-radius:6px;padding:6px}input[type=password]{width:46%;margin:6px 2% 0 0;box-sizing:border-box}
.hint{color:#8d8572;font-size:13px;margin-top:6px}pre{background:#0d0c0a;padding:10px;border-radius:8px;max-height:260px;overflow:auto;font-size:12px;white-space:pre-wrap}
a{color:#d4a94a}.lang{float:right}</style></head><body><main>
<div class="lang"><button data-l="de" onclick="cmd('/config?lang=de')">DE</button><button data-l="en" onclick="cmd('/config?lang=en')">EN</button></div>
<h1>SmartClock</h1><div class="sub" id="fw">…</div>
<section><h2 data-en="STATUS">STATUS</h2>
<div class="row"><span class="k" data-en="PC app">PC-Programm</span><span id="pc">…</span></div>
<div class="row"><span class="k" data-en="Wi-Fi">WLAN</span><span id="ssid">…</span></div>
<div class="row"><span class="k" data-en="Signal / channel">Signal / Kanal</span><span id="sig">…</span></div>
<div class="row"><span class="k" data-en="IP address">IP-Adresse</span><span id="ip">…</span></div>
<div class="row"><span class="k" data-en="Drops / last reason">Abbrüche / letzter Grund</span><span id="disc">…</span></div>
<div class="row"><span class="k" data-en="Running for">Läuft seit</span><span id="up">…</span></div>
<div class="row"><span class="k" data-en="Weather without PC">Wetter ohne PC</span><span id="wx">…</span></div></section>
<section><h2 data-en="DISPLAY">ANZEIGE</h2>
<div class="row"><span class="k" data-en="Brightness">Helligkeit</span><span id="brv">…</span></div>
<input type="range" id="brt" min="0" max="100" onchange="cmd('/set?brt='+this.value)" oninput="brv.textContent=this.value+' %'">
<div class="hint" data-en="For testing. In everyday use the PC app sets the brightness for day and night.">Zum Testen. Im Alltag stellt das PC-Programm die Helligkeit nach Tag und Nacht ein.</div>
<div style="margin-top:12px"><span class="k" data-en="Rotate image">Bild drehen</span><br>
<button data-r="0" onclick="cmd('/config?rotation=0')">0°</button><button data-r="1" onclick="cmd('/config?rotation=1')">90°</button>
<button data-r="2" onclick="cmd('/config?rotation=2')">180°</button><button data-r="3" onclick="cmd('/config?rotation=3')">270°</button></div>
<details style="margin-top:10px"><summary class="k" data-en="Only for display problems">Nur bei Bildfehlern</summary>
<button id="inv" onclick="cmd('/config?invert='+(st.invert?0:1))">…</button>
<button id="bl" onclick="cmd('/config?bl_low='+(st.bl_active_low?0:1))">…</button>
<div class="hint" data-en="Black shows as white → toggle colour inversion. Display stays dark → toggle backlight.">Schwarz erscheint weiß → Farbumkehr umschalten. Display bleibt dunkel → Hintergrundlicht umschalten.</div></details>
<div style="margin-top:10px"><span class="k" data-en="Show own clock when the PC is silent for">Eigene Uhr, wenn der PC so lange still ist</span><br>
<input type="number" id="fb" min="5" max="3600"> <span data-en="seconds">Sekunden</span> <button onclick="cmd('/config?fallback='+fb.value)" data-en="Save">Speichern</button></div></section>
<section><h2 data-en="SECURITY">SICHERHEIT</h2>
<div class="row"><span class="k" data-en="Password">Passwort</span><span id="auth">…</span></div>
<input type="password" id="pw1" maxlength="32" autocomplete="new-password" data-ph="Neues Passwort|New password">
<input type="password" id="pw2" maxlength="32" autocomplete="new-password" data-ph="Wiederholen|Repeat">
<button onclick="setPw()" data-en="Save password">Passwort speichern</button><button id="pwoff" class="danger" onclick="clearPw()" data-en="Remove password">Passwort entfernen</button>
<div class="hint" data-en="Protects this page, the firmware update and the setup hotspot (WPA2). User name: admin. 8–32 characters: A–Z a–z 0–9 - _ . ! ? # + * @. Forgotten? Plug the clock in 3 times within 10 seconds each – the password is removed.">Schützt diese Seite, das Firmware-Update und den Einrichtungs-Hotspot (WPA2). Benutzername: admin. 8–32 Zeichen: A–Z a–z 0–9 - _ . ! ? # + * @. Vergessen? Die Uhr 3-mal hintereinander einstecken, jeweils innerhalb von 10 Sekunden – dann ist das Passwort weg.</div>
<div class="hint warn" data-en="Note: the PC app does not send the password yet. With a password it can no longer change language and location on the clock (the picture keeps working).">Hinweis: Das PC-Programm sendet das Passwort noch nicht. Mit Passwort kann es Sprache und Ort der Uhr nicht mehr ändern (das Bild läuft weiter).</div>
<div style="margin-top:10px"><button id="hs" onclick="cmd('/security?hide_ssid='+(st.hide_ssid?0:1))">…</button></div></section>
<section><h2 data-en="LOG">PROTOKOLL</h2><pre id="log">…</pre><button onclick="loadLog()" data-en="Refresh">Aktualisieren</button></section>
<section><h2 data-en="MAINTENANCE">WARTUNG</h2>
<button onclick="ask(T('Uhr neu starten?','Restart the clock?'),'/reboot')" data-en="Restart">Neu starten</button>
<button onclick="ask(T('WLAN neu einrichten? Die Uhr öffnet den Hotspot SmartClock-Setup. Meldet sich niemand an, kehrt sie von selbst ins bisherige WLAN zurück.','Set up Wi-Fi again? The clock opens the hotspot SmartClock-Setup. If nobody joins, it returns to the current Wi-Fi by itself.'),'/wifisetup')" data-en="Set up Wi-Fi again">WLAN neu einrichten</button>
<button onclick="location.href='/update'" data-en="Firmware update">Firmware-Update</button>
<button class="danger" onclick="ask(T('WLAN-Daten wirklich löschen? Die Uhr vergisst WLAN-Name und Passwort und startet mit der Einrichtung (QR-Code). Gedacht zum Weitergeben oder Verkaufen.','Really erase the Wi-Fi credentials? The clock forgets network name and password and starts with setup (QR code). Meant for giving away or selling.'),'/wififorget')" data-en="Forget Wi-Fi (to give away)">WLAN vergessen (zum Weitergeben)</button>
<div class="hint"><span data-en="Status as JSON:">Status als JSON:</span> <a href="/status">/status</a> · <span data-en="Log:">Protokoll:</span> <a href="/log">/log</a></div></section>
</main><script>
let st={},EN=false;const $=i=>document.getElementById(i);const T=(de,en)=>EN?en:de;
function lang(){document.documentElement.lang=EN?'en':'de';document.querySelectorAll('[data-en]').forEach(e=>{if(e.dataset.de===undefined)e.dataset.de=e.innerHTML;e.innerHTML=EN?e.dataset.en:e.dataset.de});
document.querySelectorAll('[data-l]').forEach(b=>b.classList.toggle('on',b.dataset.l===(EN?'en':'de')));
document.querySelectorAll('[data-ph]').forEach(e=>e.placeholder=e.dataset.ph.split('|')[EN?1:0])}
function dur(s){let d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return (d?d+T(' T ',' d '):'')+h+' h '+m+' min'}
async function load(){try{st=await (await fetch('/status')).json()}catch(e){$('pc').innerHTML='<span class=bad>'+T('Uhr antwortet nicht','Clock not responding')+'</span>';return}
if(EN!==(st.lang==='en')){EN=st.lang==='en';lang();loadLog()}
$('fw').textContent=st.firmware;$('pc').innerHTML=st.stream_client?'<span class=ok>'+T('verbunden','connected')+'</span>':'<span class=warn>'+T('nicht verbunden','not connected')+'</span>';
$('ssid').textContent=st.ssid||'–';let q=st.rssi>-60?T('gut','good'):st.rssi>-72?T('mittel','fair'):T('schwach','weak');
$('sig').innerHTML='<span class='+(st.rssi>-60?'ok':st.rssi>-72?'warn':'bad')+'>'+q+' ('+st.rssi+' dBm)</span> · '+T('Kanal ','channel ')+st.channel;
$('ip').textContent=st.ip;
$('wx').innerHTML=st.wx_on?('<span class=ok>'+T('an','on')+'</span>'+(st.wx_temp!==null?' · '+st.wx_temp.toFixed(1)+' °C':'')):'<span class=warn>'+T('aus – Ort kommt vom PC-Programm','off – location comes from the PC app')+'</span>';$('disc').textContent=st.disconnects+' · '+st.last_reason;$('up').textContent=dur(st.uptime_s);
if(document.activeElement!==$('brt')){$('brt').value=st.brightness;$('brv').textContent=st.brightness+' %'}
document.querySelectorAll('[data-r]').forEach(b=>b.classList.toggle('on',+b.dataset.r===st.rotation));
$('inv').textContent=T('Farbumkehr: ','Colour inversion: ')+(st.invert?T('an','on'):T('aus','off'));$('bl').textContent=T('Hintergrundlicht: ','Backlight: ')+(st.bl_active_low?'LOW':'HIGH');
if(document.activeElement!==$('fb'))$('fb').value=st.fallback_s;
$('auth').innerHTML=st.auth?'<span class=ok>'+T('aktiv','active')+'</span>':'<span class=warn>'+T('keins – jeder im WLAN kann ändern','none – anyone on the Wi-Fi can change settings')+'</span>';$('pwoff').style.display=st.auth?'':'none';
$('hs').textContent=T('WLAN-Name im Status: ','Wi-Fi name in status: ')+(st.hide_ssid?T('ausgeblendet','hidden'):T('sichtbar','visible'))}
async function sec(body){const r=await fetch('/security',{method:'POST',body:new URLSearchParams(body)});if(!r.ok){alert(await r.text());return false}return true}
async function setPw(){const a=$('pw1').value;if(a!==$('pw2').value){alert(T('Die Passwörter sind verschieden.','Passwords do not match.'));return}
if(!/^[A-Za-z0-9_.!?#+*@-]{8,32}$/.test(a)){alert(T('8–32 Zeichen, nur A–Z a–z 0–9 - _ . ! ? # + * @','8–32 characters, only A–Z a–z 0–9 - _ . ! ? # + * @'));return}
if(await sec({pass:a})){alert(T('Gespeichert. Der Browser fragt gleich nach Benutzer (admin) und Passwort.','Saved. Your browser will now ask for user (admin) and password.'));location.reload()}}
async function clearPw(){if(confirm(T('Passwort entfernen? Danach ist die Uhr wieder offen.','Remove the password? The clock will be open again.'))&&await sec({pass:''}))load()}
async function loadLog(){$('log').textContent=await (await fetch('/log')).text()||T('(leer)','(empty)')}
async function cmd(u){await fetch(u);load()}
async function ask(t,u){if(confirm(t)){await fetch(u).catch(()=>{});$('pc').textContent=T('startet neu …','restarting …')}}
lang();load();loadLog();setInterval(load,3000);
</script></body></html>)HTML";

String statusJson() {
  String s = "{";
  s += "\"firmware\":\"smartclock-stream " FW_VERSION "\",";
  s += "\"version\":\"" FW_VERSION "\",";
  s += "\"lang\":\"" + String(cfg.lang == 1 ? "en" : "de") + "\",";
  s += "\"wx_on\":" + String(wxEnabled() ? "true" : "false") + ",";
  s += "\"lat\":" + String(cfg.lat, 2) + ",\"lon\":" + String(cfg.lon, 2) + ",";
  s += "\"wx_temp\":" + (wx.ok ? String(wx.t, 1) : String("null")) + ",";
  s += "\"wx_age_s\":" + (wx.ok ? String((millis() - wx.at) / 1000) : String("null")) + ",";
  s += "\"ip\":\"" + WiFi.localIP().toString() + "\",";
  s += "\"ssid\":\"" + (sec.hideSsid ? String("") : WiFi.SSID()) + "\",";
  s += "\"bssid\":\"" + (sec.hideSsid ? String("") : WiFi.BSSIDstr()) + "\",";
  s += "\"auth\":" + String(hasPass() ? "true" : "false") + ",\"hide_ssid\":" + String(sec.hideSsid ? "true" : "false") + ",";
  s += "\"channel\":" + String(WiFi.channel()) + ",";
  s += "\"rssi\":" + String(WiFi.RSSI()) + ",";
  s += "\"disconnects\":" + String(disconnects) + ",";
  s += "\"last_reason\":\"" + reasonText(lastReason) + "\",";
  s += "\"wifi_lost_s\":" + String(wifiLostMs ? (millis() - wifiLostMs) / 1000 : 0) + ",";
  s += "\"heap\":" + String(ESP.getFreeHeap()) + ",";
  s += "\"uptime_s\":" + String(millis() / 1000) + ",";
  s += "\"stream_client\":" + String(client && client.connected() ? "true" : "false") + ",";
  s += "\"fallback\":" + String(fallbackActive ? "true" : "false") + ",";
  s += "\"frames\":" + String(framesRx) + ",\"bytes\":" + String(bytesRx) + ",\"errors\":" + String(errorsRx) + ",";
  s += "\"brightness\":" + String(cfg.brightness) + ",\"invert\":" + String(cfg.invert) + ",";
  s += "\"rotation\":" + String(cfg.rotation) + ",\"bl_active_low\":" + String(cfg.blActiveLow) + ",";
  s += "\"fallback_s\":" + String(cfg.fallbackSec) + "}";
  return s;
}

// true = darf; sonst wurde schon die Passwortabfrage (401) geschickt. Ohne Passwort ist alles offen.
bool authed() {
  if (!hasPass() || http.authenticate(AUTH_USER, sec.pass)) return true;
  http.requestAuthentication();
  return false;
}

void setupHttp() {
  http.on("/", []() { if (!authed()) return; http.send_P(200, "text/html; charset=utf-8", SETTINGS_PAGE); });
  http.on("/status", []() { http.send(200, "application/json", statusJson()); });
  // Kompatibel zum bisherigen Skript: /set?brt=NN (andere Parameter werden ignoriert)
  http.on("/set", []() {
    if (http.hasArg("brt")) {
      uint8_t v = constrain(http.arg("brt").toInt(), 0, 100);
      setBacklight(v);
      if (v != cfg.brightness) { cfg.brightness = v; saveSettings(); }
    }
    http.send(200, "text/plain", "OK");
  });
  http.on("/config", []() {
    if (!authed()) return;
    bool changed = false;
    if (http.hasArg("invert"))   { cfg.invert = http.arg("invert").toInt() ? 1 : 0; changed = true; }
    if (http.hasArg("rotation")) { cfg.rotation = constrain(http.arg("rotation").toInt(), 0, 3); changed = true; }
    if (http.hasArg("bl_low"))   { cfg.blActiveLow = http.arg("bl_low").toInt() ? 1 : 0; changed = true; }
    if (http.hasArg("fallback")) { cfg.fallbackSec = constrain(http.arg("fallback").toInt(), 5, 3600); changed = true; }
    if (http.hasArg("lang"))     { cfg.lang = (http.arg("lang") == "en" || http.arg("lang") == "1") ? 1 : 0; changed = true; }
    if (http.hasArg("lat") && http.hasArg("lon")) {      // Ort fuer das Wetter ohne PC; lat=0&lon=0 schaltet es aus
      float a = http.arg("lat").toFloat(), b = http.arg("lon").toFloat();
      if (fabsf(a) <= 90 && fabsf(b) <= 180) { cfg.lat = a; cfg.lon = b; wx.ok = false; wx.at = 0; changed = true; }
    }
    if (changed) {
      saveSettings();
      applyDisplaySettings();
      setBacklight(cfg.brightness);
      if (client && client.connected()) {
        needsFull = true;                  // PC streamt: nur neues Vollbild anfordern (Ping meldet 'F'), nicht umschalten
      } else {
        fallbackActive = true;
        drawFallbackClock(true);
      }
    }
    http.send(200, "application/json", statusJson());
  });
  http.on("/log", []() {
    if (!authed()) return;
    String out;
    for (uint8_t i = 0; i < logCount; i++) {
      out += logLines[(logHead + LOG_LINES - logCount + i) % LOG_LINES];
      out += "\n";
    }
    http.send(200, "text/plain; charset=utf-8", out);
  });
  http.on("/wifisetup", []() {          // Einrichtung oeffnen, ohne das gespeicherte WLAN zu loeschen
    if (!authed()) return;
    uint32_t flag = SETUP_FLAG;
    ESP.rtcUserMemoryWrite(0, &flag, sizeof(flag));
    http.send(200, "text/plain", L("Einrichtung startet", "Starting setup"));
    logLine(L("WLAN-Einrichtung angefordert", "Wi-Fi setup requested"));
    delay(300);
    ESP.restart();
  });
  http.on("/wififorget", []() {         // WLAN-Name + Passwort loeschen (Weitergeben/Verkaufen)
    if (!authed()) return;
    sec.pass[0] = 0; sec.hideSsid = 0; saveSecure();   // beim Weitergeben auch das Geraete-Passwort entfernen
    http.send(200, "text/plain", L("WLAN-Daten werden geloescht", "Erasing Wi-Fi credentials"));
    logLine(L("WLAN-Daten geloescht", "Wi-Fi credentials erased"));
    delay(300);
    WiFi.persistent(true);
    WiFi.disconnect(true);               // mit persistent: leere Zugangsdaten in den Speicher
    ESP.eraseConfig();                   // SDK-Bereich mit den WLAN-Daten leeren
    delay(300);
    ESP.restart();
  });
  http.on("/reboot", []() { if (!authed()) return; http.send(200, "text/plain", L("Neustart", "Restarting")); delay(300); ESP.restart(); });
  // Passwort setzen/aendern/entfernen (pass leer = entfernen) und SSID ausblenden; per POST von der Einstellungsseite
  http.on("/security", []() {
    if (!authed()) return;
    if (http.hasArg("hide_ssid")) { sec.hideSsid = http.arg("hide_ssid").toInt() ? 1 : 0; saveSecure(); }
    if (http.hasArg("pass")) {
      String p = http.arg("pass");
      if (p.length() && !validPass(p)) {
        http.send(400, "text/plain; charset=utf-8",
                  L("Passwort: 8 bis 32 Zeichen, nur A-Z a-z 0-9 - _ . ! ? # + * @",
                    "Password: 8 to 32 characters, only A-Z a-z 0-9 - _ . ! ? # + * @"));
        return;
      }
      memset(sec.pass, 0, sizeof(sec.pass));
      strncpy(sec.pass, p.c_str(), PASS_MAX);
      saveSecure();
      updater.updateCredentials(hasPass() ? AUTH_USER : "", sec.pass);
      logLine(hasPass() ? L("Passwort gesetzt", "Password set") : L("Passwort entfernt", "Password removed"));
    }
    http.send(200, "application/json", statusJson());
  });
  updater.setup(&http, "/update", hasPass() ? AUTH_USER : "", sec.pass);   // leer = ohne Passwort
  http.begin();
}

// ------------------------------------------------------------------ WLAN-Ablauf
// Grundsatz: Die Uhr bleibt nie im Einrichtungsmodus haengen. Ist der Hotspot offen,
// versucht sie im Hintergrund weiter das gespeicherte WLAN und schliesst ihn von selbst.

void startServices() {
  if (servicesUp) return;
  configTime(TZ_BERLIN, "pool.ntp.org", "time.google.com");
  MDNS.begin(HOSTNAME);
  MDNS.addService("http", "tcp", 80);
  setupHttp();
  streamServer.begin();
  streamServer.setNoDelay(true);
  servicesUp = true;
}

void showConnected() {
  String ip = WiFi.localIP().toString();
  tft.fillScreen(TFT_BLACK);
  drawCentered(L("Verbunden!", "Connected!"), 20, 4, TFT_GREEN);
  drawQR("http://" + ip + "/", 120 - 49, 40, 3);          // 29 Module * 3 + Rand = 99 px
  drawCentered(ip, 160, 4, TFT_WHITE);
  drawCentered(L("PC-Programm: Uhr suchen", "PC app: Find clock"), 192, 2, TFT_LIGHTGREY);
  drawCentered(L("QR = Einstellungen am Handy", "QR = settings on your phone"), 214, 2, TFT_DARKGREY);
  needsFull = true;
  logLine(String(L("WLAN verbunden: ", "Wi-Fi connected: ")) + WiFi.SSID() + ", IP " + WiFi.localIP().toString() +
          String(L(", Kanal ", ", channel ")) + String(WiFi.channel()) + ", " + String(WiFi.RSSI()) + " dBm");
  lastDrawnMinute = -1;
  lastFrameMs = millis();
}

bool tryStoredWifi(uint32_t ms) {
  String ssid = WiFi.SSID();
  if (!ssid.length()) { logLine(L("kein gespeichertes WLAN", "no saved Wi-Fi")); return false; }
  logLine(String(L("verbinde mit ", "connecting to ")) + ssid);
  WiFi.begin();
  uint32_t t0 = millis();
  int shown = -1;
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < ms) {
    int left = (ms - (millis() - t0)) / 1000;
    if (left / 5 != shown) {           // alle 5 s Anzeige auffrischen
      shown = left / 5;
      String why = "Firmware " FW_VERSION;
      if (lastReason) why = reasonText(lastReason);
      showMessage(L("Verbinde ...", "Connecting ..."), ssid, String(left) + " s", why);
    }
    delay(100);
  }
  if (WiFi.status() != WL_CONNECTED) logLine(String(L("kein WLAN nach ", "no Wi-Fi after ")) + String(ms / 1000) + " s: " + reasonText(lastReason));
  return WiFi.status() == WL_CONNECTED;
}

void showPortal() {
  String ssid = WiFi.SSID();
  tft.fillScreen(TFT_BLACK);
  drawCentered(L("WLAN einrichten", "Wi-Fi setup"), 14, 2, TFT_ORANGE);
  String qr = "WIFI:T:nopass;S:SmartClock-Setup;;";
  if (hasPass()) { qr = "WIFI:T:WPA;S:SmartClock-Setup;P:"; qr += sec.pass; qr += ";;"; }
  int scale = qrVersion(qr) == 3 ? 4 : 3;                          // 132 px bzw. hoechstens 123 px
  drawQR(qr, 120 - qrSize(qr, scale) / 2, 28, scale);
  drawCentered(L("1. QR scannen oder mit WLAN", "1. Scan QR or join Wi-Fi"), 172, 2, TFT_WHITE);
  drawCentered("SmartClock-Setup", 190, 2, TFT_WHITE);
  drawCentered(L("2. Seite oeffnet sich (192.168.4.1)", "2. Page opens (192.168.4.1)"), 208, 1, TFT_LIGHTGREY);
  if (ssid.length()) drawCentered(String(L("sucht weiter: ", "still trying: ")) + ssid, 228, 1, TFT_DARKGREY);
  needsFull = true;
}

void startPortal() {
  WiFi.mode(WIFI_AP_STA);
  setCountryEU();
  static const char* menu[] = {"wifi", "info", "restart"};   // ohne "Update"/"Exit": weniger Verwirrung
  wm.setMenu(menu, 3);
  wm.setTitle(L("SmartClock einrichten", "SmartClock setup"));
  wm.setClass("invert");               // dunkles Design
  wm.setCustomMenuHTML(L("<p style='text-align:left'>So geht's: <b>Configure WiFi</b> antippen, dein WLAN waehlen, "
                         "Passwort eingeben, <b>Save</b>. Die Uhr verbindet sich danach selbst und zeigt ihre IP.</p>",
                         "<p style='text-align:left'>How to: tap <b>Configure WiFi</b>, pick your network, "
                         "enter the password, <b>Save</b>. The clock then connects by itself and shows its IP.</p>"));
  wm.setConfigPortalBlocking(false);
  wm.setConfigPortalTimeout(0);        // offen lassen - wir schliessen selbst, sobald das WLAN da ist
  wm.setConnectTimeout(20);
  wm.startConfigPortal("SmartClock-Setup", hasPass() ? sec.pass : NULL);   // mit Passwort: WPA2, sonst offen
  portalUp = true;
  portalSinceMs = lastTryMs = millis();
  logLine(hasPass() ? L("Hotspot SmartClock-Setup offen (mit Passwort)", "Hotspot SmartClock-Setup open (with password)")
                    : L("Hotspot SmartClock-Setup offen", "Hotspot SmartClock-Setup open"));
  showPortal();
}

void finishPortal() {
  if (wm.getConfigPortalActive()) wm.stopConfigPortal();
  WiFi.mode(WIFI_STA);
  setCountryEU();
  portalUp = false;
  logLine(String(L("Hotspot geschlossen nach ", "Hotspot closed after ")) + String((millis() - portalSinceMs) / 1000) + " s");
  startServices();
  showConnected();
}

void serviceWifi() {
  if (lastReason != loggedReason) {               // Ereignisse kommen aus dem WLAN-Callback, hier protokollieren
    loggedReason = lastReason;
    if (lastReason) logLine(String(L("WLAN getrennt: ", "Wi-Fi disconnected: ")) + reasonText(lastReason));
  }
  if (portalUp) {
    wm.process();
    if (WiFi.status() == WL_CONNECTED) { finishPortal(); return; }
    // nur probieren, wenn gerade niemand am Hotspot haengt (der Kanalwechsel wuerde ihn stoeren)
    if (WiFi.SSID().length() && WiFi.softAPgetStationNum() == 0 && millis() - lastTryMs > RETRY_MS) {
      lastTryMs = millis();
      WiFi.begin();
      showPortal();
    }
    return;
  }
  if (WiFi.status() != WL_CONNECTED) {
    if (!wifiLostMs) { wifiLostMs = millis() | 1; logLine(L("WLAN weg", "Wi-Fi lost")); }
    if (millis() - wifiLostMs > LOST_REBOOT_MS) {
      logLine(L("WLAN seit 5 min weg -> Neustart", "Wi-Fi lost for 5 min -> restart"));
      delay(300);
      ESP.restart();
    }
  } else if (wifiLostMs) {
    logLine(String(L("WLAN wieder da nach ", "Wi-Fi back after ")) + String((millis() - wifiLostMs) / 1000) + String(L(" s, Kanal ", " s, channel ")) + String(WiFi.channel()));
    wifiLostMs = 0;
  }
}

// ------------------------------------------------------------------ Setup / Loop
void setup() {
  Serial.begin(115200);
  pinMode(BL_PIN, OUTPUT);
  analogWriteRange(100);
  analogWriteFreq(5000);
  loadSettings();
  loadSecure();
  bool passReset = false;
  // Nur echtes Einschalten zaehlt (kein Neustart per Software, Watchdog oder Absturz)
  uint32_t rr = ESP.getResetInfoPtr()->reason;
  bool powerOn = rr == REASON_DEFAULT_RST || rr == REASON_EXT_SYS_RST;
  if (powerOn && sec.powerCount < 255) { sec.powerCount++; saveSecure(); }   // wird nach RESET_WINDOW_MS im loop() zurueckgesetzt
  else if (!powerOn && sec.powerCount) { sec.powerCount = 0; saveSecure(); }
  if (sec.powerCount >= RESET_POWERS) {
    passReset = hasPass();
    sec.pass[0] = 0; sec.hideSsid = 0; sec.powerCount = 0;
    saveSecure();
  }

  tft.init();
  tft.setSwapBytes(false);
  applyDisplaySettings();
  tft.fillScreen(TFT_BLACK);
  setBacklight(cfg.brightness);
  showMessage("SmartClock", "Firmware " FW_VERSION, L("Verbinde mit WLAN ...", "Connecting to Wi-Fi ..."));
  logLine(String(L("Start, Firmware " FW_VERSION ", Grund: ", "Start, firmware " FW_VERSION ", reason: ")) + ESP.getResetReason());
  if (passReset) {
    logLine(L("Passwort per Notausgang entfernt", "Password removed via power-cycle reset"));
    showMessage(L("Passwort entfernt", "Password removed"), L("Uhr ist wieder offen", "Clock is open again"));
    delay(3000);
  }

  TJpgDec.setJpgScale(1);
  TJpgDec.setCallback(jpegOutput);

  WiFi.persistent(true);
  WiFi.mode(WIFI_STA);
  setCountryEU();
  WiFi.setSleepMode(WIFI_NONE_SLEEP);  // kein Funk-Schlaf: stabiler, Uhr haengt ohnehin am Netzteil
  WiFi.hostname(HOSTNAME);
  WiFi.setAutoReconnect(true);
  onDisc = WiFi.onStationModeDisconnected([](const WiFiEventStationModeDisconnected& e) {
    disconnects++;
    lastReason = (uint8_t)e.reason;
  });

  uint32_t flag = 0;
  ESP.rtcUserMemoryRead(0, &flag, sizeof(flag));
  bool setupWanted = flag == SETUP_FLAG;
  if (setupWanted) {
    flag = 0;
    ESP.rtcUserMemoryWrite(0, &flag, sizeof(flag));
    logLine(L("Einrichtung auf Wunsch", "Setup on request"));
  }

  if (!setupWanted && tryStoredWifi(BOOT_TRY_MS)) {
    startServices();
    showConnected();
  } else {
    startPortal();                     // Hotspot auf, im Hintergrund weiter versuchen
  }
}

void loop() {
  if (sec.powerCount && millis() > RESET_WINDOW_MS) { sec.powerCount = 0; saveSecure(); }   // normaler Start: Zaehler zuruecksetzen
  serviceWifi();
  if (servicesUp && !portalUp) {
    http.handleClient();
    MDNS.update();
    serviceStream();
  }
}
