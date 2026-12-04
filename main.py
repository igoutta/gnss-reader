#!/usr/bin/env python3
"""Lee NMEA del u-blox, lo registra en journalctl y envía telemetría a Robio."""
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone

import pynmea2
import requests
import serial

PORT = "/dev/serial/by-id/usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00"
BAUD = 115200

SERVIDOR = "https://robio-ai.com"
ID_CARRO = "CAR-4A5869E2D9"
URL = f"{SERVIDOR}/api/ingest/vehicles/{ID_CARRO}/telemetry"
TOKEN = os.environ["ROBIOTEC_INGEST_TOKEN"]
INTERVALO_SEGUNDOS = 3

KNOTS_TO_KMH = 1.852


def main() -> None:
    ser = serial.Serial(PORT, BAUD, timeout=3)

    def _shutdown(signum, frame):
        ser.close()
        sys.exit(0)
    signal.signal(signal.SIGTERM, _shutdown)

    sesion = requests.Session()
    sesion.headers["X-Robiotec-Ingest-Token"] = TOKEN

    estado = {
        "fix": 0,
        "latitude": None,
        "longitude": None,
        "altitude_m": None,
        "satellites": "00",
        "hdop": "99.99",
        "speed": 0.0,
        "heading": 0.0,
    }
    ultimo_envio = 0.0

    try:
        for line in ser:
            txt = line.decode("ascii", errors="ignore").strip()
            if not txt.startswith("$"):
                continue
            tipo = txt[3:6]  # GGA, RMC, GSV, GSA, ...

            if tipo == "GGA":
                try:
                    msg = pynmea2.parse(txt)
                except pynmea2.ParseError:
                    continue
                estado["fix"] = msg.gps_qual
                estado["latitude"] = msg.latitude if msg.gps_qual > 0 else None
                estado["longitude"] = msg.longitude if msg.gps_qual > 0 else None
                estado["altitude_m"] = msg.altitude
                estado["satellites"] = msg.num_sats
                estado["hdop"] = msg.horizontal_dil
                print(json.dumps(estado), flush=True)

            elif tipo == "RMC":
                try:
                    msg = pynmea2.parse(txt)
                except pynmea2.ParseError:
                    continue
                if msg.spd_over_grnd is not None:
                    estado["speed"] = round(float(msg.spd_over_grnd) * KNOTS_TO_KMH, 2)
                if msg.true_course is not None:
                    estado["heading"] = float(msg.true_course)

            # Enviar cada INTERVALO_SEGUNDOS, solo si tenemos fix
            ahora = time.time()
            if estado["latitude"] is not None and ahora - ultimo_envio >= INTERVALO_SEGUNDOS:
                cuerpo = {
                    "latitude":  estado["latitude"],
                    "longitude": estado["longitude"],
                    "speed":     estado["speed"],
                    "heading":   estado["heading"],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
                try:
                    resp = sesion.post(URL, json=cuerpo, timeout=10)
                    resp.raise_for_status()
                    ultimo_envio = ahora
                    print(f"Enviado: {resp.status_code}", file=sys.stderr, flush=True)
                except requests.RequestException as error:
                    print(f"No se pudo enviar: {error}", file=sys.stderr, flush=True)
                    ultimo_envio = ahora  # no reintentar en ráfaga

    except KeyboardInterrupt:
        pass
    except serial.SerialException as e:
        print(f"Error de puerto serie: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        if ser.is_open:
            ser.close()


if __name__ == "__main__":
    main()
