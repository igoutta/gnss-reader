#!/usr/bin/env python3
"""Lee NMEA del u-blox, lo registra en journalctl y envía telemetría a Robio."""

import json
import os
import signal
import sys
import time
from datetime import UTC, datetime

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


def _estado_inicial() -> dict:
    return {
        "fix": 0,
        "latitude": None,
        "longitude": None,
        "altitude_m": None,
        "satellites": "00",
        "hdop": "99.99",
        "speed": 0.0,
        "heading": 0.0,
    }


def _parse(txt: str):
    """Devuelve el mensaje NMEA parseado o None si es inválido."""
    try:
        return pynmea2.parse(txt)
    except pynmea2.ParseError:
        return None


def _actualizar_gga(txt: str, estado: dict) -> None:
    msg = _parse(txt)
    if msg is None:
        return
    con_fix = msg.gps_qual > 0
    estado["fix"] = msg.gps_qual
    estado["latitude"] = msg.latitude if con_fix else None
    estado["longitude"] = msg.longitude if con_fix else None
    estado["altitude_m"] = msg.altitude if con_fix else None
    estado["satellites"] = msg.num_sats
    estado["hdop"] = msg.horizontal_dil
    print(json.dumps(estado), flush=True)


def _actualizar_rmc(txt: str, estado: dict) -> None:
    msg = _parse(txt)
    if msg is None:
        return
    if msg.spd_over_grnd is not None:
        estado["speed"] = round(float(msg.spd_over_grnd) * KNOTS_TO_KMH, 2)
    if msg.true_course is not None:
        estado["heading"] = float(msg.true_course)


def _enviar(sesion: requests.Session, estado: dict) -> None:
    cuerpo = {
        "latitude": estado["latitude"],
        "longitude": estado["longitude"],
        "speed": estado["speed"],
        "heading": estado["heading"],
        "timestamp": datetime.now(UTC).isoformat(),
    }
    try:
        resp = sesion.post(URL, json=cuerpo, timeout=10)
        resp.raise_for_status()
        print(f"Enviado: {resp.status_code}", file=sys.stderr, flush=True)
    except requests.RequestException as error:
        print(f"No se pudo enviar: {error}", file=sys.stderr, flush=True)


def _procesar_linea(
    line: bytes,
    estado: dict,
    sesion: requests.Session,
    ultimo_envio: float,
) -> float:
    """Procesa una línea NMEA y devuelve el timestamp del último envío."""
    txt = line.decode("ascii", errors="ignore").strip()
    if not txt.startswith("$"):
        return ultimo_envio

    tipo = txt[3:6]
    if tipo == "GGA":
        _actualizar_gga(txt, estado)
    elif tipo == "RMC":
        _actualizar_rmc(txt, estado)

    ahora = time.time()
    hay_fix = estado["latitude"] is not None
    toca_enviar = ahora - ultimo_envio >= INTERVALO_SEGUNDOS
    if hay_fix and toca_enviar:
        _enviar(sesion, estado)
        return ahora
    return ultimo_envio


def main() -> None:
    ser = serial.Serial(PORT, BAUD, timeout=3)

    def _shutdown(signum, frame):
        ser.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)

    sesion = requests.Session()
    sesion.headers["X-Robiotec-Ingest-Token"] = TOKEN

    estado = _estado_inicial()
    ultimo_envio = 0.0

    try:
        for line in ser:
            ultimo_envio = _procesar_linea(line, estado, sesion, ultimo_envio)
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
