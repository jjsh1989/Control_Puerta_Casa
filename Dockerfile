FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Madrid
# Menos memoria: glibc abre una reserva de memoria por hilo (el panel usa muchos: directo, avisos…)
# y la memoria queda repartida y sin devolver. Con 2 reservas el consumo es mucho más estable.
ENV MALLOC_ARENA_MAX=2
RUN pip install --no-cache-dir "cryptography==51.0.1" "websocket-client==1.9.2" "paho-mqtt==2.2.0" "fido2==2.3.0" \
    && apt-get update && apt-get install -y --no-install-recommends tzdata ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home puerta

WORKDIR /app
COPY alertas.py bateria.py bot_puerta.py camara.py copias.py cuentas.py dispositivos.py extras.py ha.py latido.py luz_auto.py nuki_codigos.py nuki_extra.py passkeys.py telegram.py waha.py panel.py panel.html ./
COPY fuentes ./fuentes
# Compilado ahora: con el disco de solo lectura del contenedor, si no, se compilaría en cada arranque
RUN python -m compileall -q /app
RUN mkdir -p /app/datos && chown -R puerta:puerta /app/datos

USER puerta
ENV PANEL_ESCUCHAR=0.0.0.0 PANEL_PUERTO=8765
EXPOSE 8765
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/api/yo',timeout=4)" || exit 1
CMD ["python", "panel.py"]
