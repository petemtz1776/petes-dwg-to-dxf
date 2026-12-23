
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# Dependencias para compilar LibreDWG
RUN apt-get update && apt-get install -y \
    build-essential \
    autoconf \
    automake \
    libtool \
    pkg-config \
    texinfo \
    python3 \
    python3-dev \
    swig \
    help2man \
    git \
    ca-certificates \
    curl \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Descargar LibreDWG
WORKDIR /build

RUN git clone https://github.com/LibreDWG/libredwg.git

WORKDIR /build/libredwg

# Compilar e instalar
RUN ./autogen.sh \
    && ./configure --enable-release \
    && make -j2 \
    && make install \
    && ldconfig

# Verificar instalación
RUN dwg2dxf --version

# Directorio de la aplicación
WORKDIR /app
