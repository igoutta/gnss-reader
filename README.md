# gnss-reader — Telemetría GNSS para Robiotec

Servicio que lee posiciones GPS/GNSS de un receptor **u-blox (CUAV C-RTK 9PS)**
por USB, las convierte a JSON y las envía a la plataforma de telemetría
Robio-AI cada 3 segundos.

Pensado para correr en una **Raspberry Pi 4B** con Raspberry Pi OS (Bookworm
o superior), gestionado por **systemd** y accesible por **SSH** vía clave +
mDNS (`gnss.local`).

---

## 📋 Tabla de contenidos

1. [Arquitectura](#-arquitectura)
2. [Hardware y software requerido](#-hardware-y-software-requerido)
3. [Instalación](#-instalación)
4. [Configuración](#-configuración)
5. [Despliegue como servicio](#-despliegue-como-servicio)
6. [Formato del payload](#-formato-del-payload)
7. [Operación](#-operación)
8. [Acceso remoto (SSH + mDNS)](#-acceso-remoto-ssh--mdns)
9. [WiFi automático](#-wifi-automático)
10. [Troubleshooting](#-troubleshooting)
11. [Estructura del repositorio](#-estructura-del-repositorio)

---

## 🏗️ Arquitectura

```
┌──────────────────┐   USB (NMEA)   ┌──────────────┐   HTTPS   ┌─────────────┐
│  CUAV C-RTK 9PS  │ ─────────────► │ Raspberry Pi │ ────────► │  robio-ai   │
│  (u-blox F9P)    │   115200 bps   │  nmea.py     │  JSON     │  telemetry  │
└──────────────────┘                │  (systemd)   │  cada 3s  └─────────────┘
                                    └──────────────┘
                                           │
                                           ▼
                                     journalctl logs
```

- **Sensor**: emite NMEA 0183 (`$GNGGA`, `$GNRMC`, `$GPGSV`, …) por el puerto
  USB virtual (CDC-ACM, aparece como `/dev/ttyACM0`).
- **Script** (`nmea.py`): abre el puerto, parsea NMEA con `pynmea2`, combina
  las tramas `GGA` (posición + fix) y `RMC` (velocidad + rumbo), y envía el
  resultado a la API cada 3 s.
- **systemd**: mantiene el proceso vivo, lo reinicia si falla y lo arranca al
  encender la Pi.
- **Observabilidad**: todas las lecturas y envíos van a `journalctl`.

---

## 🔧 Hardware y software requerido

### Hardware

| Elemento | Detalle |
|---|---|
| Receptor GNSS | CUAV C-RTK 9PS (u-blox ZED-F9P) |
| Host | Raspberry Pi 4B |
| Conexión | USB-C del receptor al puerto USB de la Pi |
| Antena | Activa, con vista al cielo (necesaria para fix) |

### Software

| Componente | Versión mínima |
|---|---|
| Raspberry Pi OS | Bookworm (Debian 12) |
| Python | 3.11 |
| [uv](https://docs.astral.sh/uv/) | última estable |
| Dependencias Python | `pynmea2`, `pyserial`, `requests` (ver `pyproject.toml`) |

Instalación de `uv` en la Pi:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc
```

---

## 🚀 Instalación

```bash
# 1. Clonar el repositorio
cd ~
git clone <url-del-repo> gnss-reader
cd gnss-reader

# 2. Sincronizar dependencias (crea .venv automáticamente)
uv sync

# 3. Verificar que el sensor aparece en el sistema
ls -l /dev/serial/by-id/
# Debe aparecer algo como:
# usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00 -> ../../ttyACM0
```

Si el enlace `by-id` **no** existe, el receptor no está conectado o no está
alimentado. Revisa el cable y que el LED del receptor encienda.

> **Nota**: el script usa la ruta `by-id` en lugar de `/dev/ttyACM0` para que
> la conexión sobreviva a reinicios aunque otros dispositivos USB alteren la
> numeración de `ttyACM*`.

---

## ⚙️ Configuración

### Variables de entorno

El script requiere **una** variable de entorno obligatoria:

| Variable | Obligatoria | Descripción |
|---|---|---|
| `ROBIOTEC_INGEST_TOKEN` | Sí | Token de servicio para autenticar contra la API de Robio |

En desarrollo se puede exportar directamente:

```bash
export ROBIOTEC_INGEST_TOKEN="tu_token"
uv run nmea.py
```

En producción se usa un `EnvironmentFile` de systemd (ver siguiente sección).

### Parámetros editables en `nmea.py`

| Constante | Valor por defecto | Descripción |
|---|---|---|
| `PORT` | `/dev/serial/by-id/usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00` | Ruta del puerto serie |
| `BAUD` | `115200` | Velocidad del puerto (el 9PS usa 115200 por USB) |
| `SERVIDOR` | `https://robio-ai.com` | Base de la API |
| `ID_CARRO` | `CAR-4A5869E2D9` | Identificador del vehículo en la plataforma |
| `INTERVALO_SEGUNDOS` | `3` | Frecuencia de envío |

---

## 🔌 Despliegue como servicio

### 1. Fichero de entorno

Crea el fichero con el token **fuera del repositorio**, con permisos restringidos:

```bash
sudo tee /etc/gnss-reader.env > /dev/null <<'EOF'
ROBIOTEC_INGEST_TOKEN=tu_token_real_aqui
EOF
sudo chmod 600 /etc/gnss-reader.env
sudo chown root:root /etc/gnss-reader.env
```

### 2. Servicio systemd

Copia el fichero del repositorio:

```bash
sudo cp systemd/gnss-reader.service /etc/systemd/system/
sudo systemctl daemon-reload
```

Contenido de `systemd/gnss-reader.service`:

```ini
[Unit]
Description=GNSS NMEA Reader + Robio Telemetry
After=multi-user.target systemd-udev-settle.service dev-ttyACM0.device
Wants=dev-ttyACM0.device

[Service]
Type=simple
User=robiotest
Group=dialout
WorkingDirectory=/home/robiotest/gnss-reader
EnvironmentFile=/etc/gnss-reader.env
ExecStart=/home/robiotest/gnss-reader/.venv/bin/python /home/robiotest/gnss-reader/nmea.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Directivas clave:

| Directiva | Por qué |
|---|---|
| `After=...dev-ttyACM0.device` | Espera a que `udev` cree el dispositivo antes de arrancar |
| `Wants=dev-ttyACM0.device` | Fuerza a systemd a levantar la dependencia |
| `Restart=always` | Reinicia si el proceso muere (sensor desconectado, error de red, …) |
| `RestartSec=3` | Espera 3 s entre reintentos para no saturar |
| `Group=dialout` | Permiso de lectura del puerto serie |
| `EnvironmentFile=...` | Inyecta el token sin escribirlo en el código |

### 3. Habilitar y arrancar

```bash
sudo systemctl enable --now gnss-reader.service
sudo systemctl status gnss-reader.service
```

### 4. Ver el log en vivo

```bash
journalctl -u gnss-reader -f
```

---

## 📦 Formato del payload

El script envía un `POST` a:

```
https://robio-ai.com/api/ingest/vehicles/CAR-4A5869E2D9/telemetry
```

Con la cabecera `X-Robiotec-Ingest-Token: <token>` y cuerpo JSON:

```json
{
  "latitude": -2.1159838,
  "longitude": -79.9385461,
  "speed": 12.35,
  "heading": 187.4,
  "timestamp": "2026-12-04T21:34:12.345678+00:00"
}
```

| Campo | Unidad | Origen |
|---|---|---|
| `latitude` | grados decimales | `$GNGGA` |
| `longitude` | grados decimales | `$GNGGA` |
| `speed` | km/h | `$GNRMC.spd_over_grnd` × 1.852 (nudos → km/h) |
| `heading` | grados (0–360, norte verdadero) | `$GNRMC.true_course` |
| `timestamp` | ISO 8601 UTC | reloj de la Raspberry al momento del envío |

**Respuesta esperada**: `201 Created` si el token es válido y el payload correcto.

### Reglas de envío

- Se envía **cada 3 segundos**.
- **Solo si hay fix** (`latitude` no es `null`). Si el receptor pierde señal,
  no se envían posiciones inválidas.
- Si la petición falla, se registra el error y **no** se reintenta en ráfaga;
  se espera al siguiente ciclo.

---

## 🧭 Operación

### Comandos habituales

```bash
# Estado del servicio
sudo systemctl status gnss-reader

# Ver últimas 50 líneas del log
journalctl -u gnss-reader -n 50

# Log en vivo
journalctl -u gnss-reader -f

# Reiniciar
sudo systemctl restart gnss-reader

# Parar / arrancar
sudo systemctl stop gnss-reader
sudo systemctl start gnss-reader

# Deshabilitar el arranque automático
sudo systemctl disable gnss-reader
```

### Lectura del log

Salida típica con fix:

```
{"fix": 4, "latitude": -2.1159838, "longitude": -79.9385461, ...}
Enviado: 201
```

Salida típica sin fix (antena sin cielo):

```
{"fix": 0, "latitude": null, "longitude": null, "altitude_m": null, "satellites": "00", "hdop": "99.99", "speed": 0.0, "heading": 0.0}
```

| `fix` | Significado |
|---|---|
| `0` | Sin fix |
| `1` | GPS estándar (autónomo) |
| `2` | DGPS |
| `4` | **RTK fijo** (máxima precisión, requiere base o NTRIP) |
| `5` | RTK flotante |

---

## 🔐 Acceso remoto (SSH + mDNS)

La Pi se anuncia en la red local como **`gnss.local`** mediante Avahi
(mDNS). El acceso SSH usa autenticación por clave.

### Preparación de la Pi (una sola vez)

```bash
# Avahi
sudo apt install avahi-daemon avahi-utils -y
sudo systemctl enable --now avahi-daemon

# Hostname persistente
sudo hostnamectl set-hostname gnss
```

**Importante**: en Raspberry Pi OS con cloud-init activo, `/etc/hosts` se
regenera al arrancar desde la plantilla de cloud-init. Para que el cambio
persista, edita la plantilla:

```bash
sudo nano /etc/cloud/templates/hosts.debian.tmpl
```

Localiza la línea `127.0.1.1 {{fqdn}} {{hostname}}` y sustitúyela por:

```
127.0.1.1 gnss
```

Y asegúrate de que `/etc/hosts` también lo refleja:

```bash
grep 127.0.1.1 /etc/hosts   # debe mostrar: 127.0.1.1 gnss
```

Reinicia para confirmar que persiste:

```bash
sudo reboot
```

### Desde el cliente (Linux/macOS/Windows)

1. **Generar par de claves**:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/gnss_pi_key -C "gnss-pi"
   ```

2. **Copiar la clave pública a la Pi**:

   ```bash
   ssh-copy-id -i ~/.ssh/gnss_pi_key.pub robiotest@<IP_DE_LA_PI>
   ```

   En Windows sin `ssh-copy-id`, hacer en dos pasos:

   ```powershell
   type $env:USERPROFILE\.ssh\gnss_pi_key.pub | ssh -i $env:USERPROFILE\.ssh\gnss_pi_key robiotest@<IP_DE_LA_PI> "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
   ```

3. **Añadir al `~/.ssh/config`**:

   ```sshconfig
   Host gnss
       HostName gnss.local
       User robiotest
       IdentityFile ~/.ssh/gnss_pi_key
       IdentitiesOnly yes
   ```

4. **Conectar**:

   ```bash
   ssh gnss
   ```

> ⚠️ `gnss.local` resuelve **solo dentro de la misma red local** (mDNS no
> atraviesa routers). Para acceso desde fuera de la LAN se necesita una VPN
> (WireGuard, Tailscale, …); no forma parte de este repositorio.

---

## 📶 WiFi automático

Para guardar una red WiFi **sin estar cerca de ella** (NetworkManager):

```bash
sudo nmcli connection add type wifi con-name "Robiotec Drones" \
    ifname wlan0 ssid "Robiotec Drones"
sudo nmcli connection modify "Robiotec Drones" \
    wifi-sec.key-mgmt wpa-psk wifi-sec.psk "TU_CONTRASEÑA"
sudo nmcli connection modify "Robiotec Drones" connection.autoconnect yes
```

Verificar:

```bash
nmcli connection show                      # debe aparecer "Robiotec Drones"
nmcli --show-secrets connection show "Robiotec Drones" | grep psk
```

Cuando la red esté en rango, la Pi se conectará sola (por `autoconnect yes`).
Para comprobar:

```bash
nmcli connection show --active
ip a show wlan0
```

> El SSID se escribe **exactamente** como aparezca en `nmcli device wifi list`
> (sensible a mayúsculas y espacios).

---

## 🩺 Troubleshooting

### No aparece `/dev/serial/by-id/usb-u-blox_...`

- Cable USB defectuoso o puerto sin alimentación.
- Sensor apagado: el LED debe encender al conectar.
- Revisar con `dmesg | tail -20` al enchufar.

### El log dice `fix: 0` indefinidamente

- Antena sin vista al cielo → sacar al exterior.
- Primera vez (cold start): puede tardar **5–15 min** en fijar.
- Comprobar satélites con `journalctl -u gnss-reader -f | grep GSV`.

### `No se pudo enviar: 401 / 403`

- Token incorrecto o caducado en `/etc/gnss-reader.env`.
- Revisar que systemd lee el fichero: `sudo systemctl show gnss-reader | grep Environment`.

### `No se pudo enviar: ConnectionError`

- Sin red: `nmcli connection show --active` debe mostrar la WiFi conectada.
- DNS caído: `ping robio-ai.com` desde la Pi.

### `No se pudo enviar: 500`

- Problema del servidor de Robio; reintentar más tarde. El script seguirá
  intentándolo cada 3 s en cuanto haya fix.

### El puerto está ocupado por otro proceso

```bash
sudo lsof /dev/ttyACM0
```

`gpsd` es la causa más habitual. Si está corriendo:

```bash
sudo systemctl stop gpsd.socket gpsd.service
sudo systemctl disable gpsd.socket gpsd.service
```

### `speed` o `heading` siempre a `0.0`

- `heading` solo es fiable por encima de ~2–3 km/h. A baja velocidad fluctuará.
- `speed` requiere que llegue `$GNRMC` con fix válido. Si `fix == 0`, no habrá
  velocidad útil.

---

## 🗂️ Estructura del repositorio

```
gnss-reader/
├── README.md                  # esta documentación
├── pyproject.toml             # dependencias y metadatos (gestionado por uv)
├── uv.lock                    # lockfile reproducible (versionar)
├── .gitignore
├── nmea.py                    # script principal
├── env.example                # plantilla del EnvironmentFile
└── systemd/
    └── gnss-reader.service    # unidad systemd lista para instalar
```

---

## 📜 Licencia

Uso interno Robiotec. Todos los derechos reservados.
