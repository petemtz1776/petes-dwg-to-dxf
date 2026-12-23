
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PATH="/opt/venv/bin:${PATH}"

# ==========================================
# 1. DEPENDENCIAS DEL SISTEMA
# ==========================================

RUN apt-get update && apt-get install -y \
    build-essential \
    autoconf \
    automake \
    libtool \
    libtool-bin \
    pkg-config \
    texinfo \
    perl \
    git \
    ca-certificates \
    python3 \
    python3-venv \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

# ==========================================
# 2. ENTORNO PYTHON
# ==========================================

RUN python3 -m venv /opt/venv

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ==========================================
# 3. DESCARGAR LIBREDWG
# ==========================================

WORKDIR /build

RUN git clone --depth 1 \
    https://github.com/LibreDWG/libredwg.git

WORKDIR /build/libredwg

# ==========================================
# 4. COMPILAR LIBREDWG
# ==========================================

RUN sh ./autogen.sh \
    && ./configure \
       --enable-release \
       --disable-bindings \
       --disable-docs \
    && make -j1 \
    && make install \
    && ldconfig

# ==========================================
# 5. VERIFICAR MOTOR
# ==========================================

RUN command -v dwg2dxf \
    && dwg2dxf --version

# ==========================================
# 6. COPIAR APLICACION
# ==========================================

WORKDIR /app

COPY main.py .

# ==========================================
# 7. USUARIO DE EJECUCION
# ==========================================

RUN useradd --create-home appuser \
    && chown -R appuser:appuser /app

USER appuser

# ==========================================
# 8. INICIAR API
# ==========================================

EXPOSE 10000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]
